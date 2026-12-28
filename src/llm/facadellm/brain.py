"""The brain: writes one turn at a time, streamed and parsed while it is being written.

The local backends, same model files:

* `direct`  Ollama's own llama-server.exe started by the sidecar on the model's GGUF from the Ollama store: one slot, quantised KV
            cache, no vision projector. Saves the ~0.6 s that Ollama's router needs per request (notes/story_engine.md).
* `ollama`  POST /api/chat. Used when the direct server cannot start (other GPU, a chat format we do not know).

The output is constrained by a JSON schema in both (turn_schema, local_schema), so the format cannot break. Exactly one turn is
written at a time (Brain has one worker thread); the director's questions (`side`) give way to it at once.
"""
import ctypes
import difflib
import http.client
import json
import logging
import os
import queue
import re
import socket
import struct
import subprocess
import threading
import time
from urllib.parse import urlparse

log = logging.getLogger("facade-llm")

NO_WINDOW = 0x08000000
MOODS = {"neutral": 0, "happy": 1, "angry": 2, "anxious": 3, "hurt": 4, "impatient": 5}
MOOD_ALIAS = {"embarrassed": "anxious", "nervous": "anxious", "panicked": "anxious", "scared": "anxious", "annoyed": "impatient", "irritated": "impatient", "sarcastic": "impatient", "sad": "hurt",
              "upset": "hurt", "furious": "angry", "mad": "angry", "amused": "happy", "charming": "happy", "warm": "happy", "tender": "happy", "excited": "happy", "proud": "happy", "shocked": "anxious", "surprised": "anxious", "confused": "anxious", "worried": "anxious", "guilty": "hurt", "ashamed": "hurt", "tired": "hurt", "lonely": "hurt",
              "cold": "impatient", "bitter": "impatient", "dry": "neutral", "calm": "neutral", "curious": "neutral", "serious": "neutral", "playful": "happy", "flattered": "happy", "relieved": "happy",
              "laughing": "happy", "disgusted": "angry", "outraged": "angry"}
WHO = {"grace": 0, "trip": 1}
# verbs the model may pick; the rest of the protocol's verbs belong to the engine
VERBS = ("-", "approach_player", "approach_spouse", "step_back", "turn_away", "face_player", "face_spouse", "cross_arms",
         "hands_on_hips", "open_arms", "point", "shrug", "plead", "dismiss", "suggest", "think", "clear_throat", "go_bar",
         "go_window", "go_couch", "go_kitchen", "storm_kitchen", "go_italy_picture", "go_wedding_picture", "go_paintings", "come_back",
         "sip", "make_drinks", "cry")


class BrainError(Exception):
    hard = False                # asking again cannot help: a limit, a key, a sign-in


class TooBig(BrainError):
    """The model does not fit into the graphics memory beside the voices; it would write two words a second."""


class _Mem(ctypes.Structure):
    _fields_ = [("n", ctypes.c_uint32), ("load", ctypes.c_uint32)] + [(k, ctypes.c_uint64) for k in (
        "phys", "free_phys", "commit", "free_commit", "virt", "free_virt", "ext")]


def free_commit_mb():
    """MB that Windows can still promise to programs (memory + page file), or None."""
    try:
        m = _Mem()
        m.n = ctypes.sizeof(m)
        return int(m.free_commit / 1048576) if ctypes.WinDLL("kernel32").GlobalMemoryStatusEx(ctypes.byref(m)) else None
    except Exception:
        return None


def nice(kind, model):
    """How the player knows a model: 'Claude Opus 5.6', 'DeepSeek Flash', 'gemma4:12b'."""
    m = str(model or "")
    if kind == "claude":
        x = re.match(r"claude-([a-z]+)-(\d+)(?:-(\d+))?$", m)
        return "Claude %s %s" % (x.group(1).capitalize(), ".".join(n for n in x.groups()[1:] if n)) if x else m or "Claude"
    if kind == "deepseek":
        return "DeepSeek " + " ".join(w.capitalize() for w in re.sub(r"^deepseek-?", "", m).split("-")) if m.startswith("deepseek") else m or "DeepSeek"
    return re.sub(r":latest$", "", m.rsplit("/", 1)[-1])


def friendly(e, who="the language model"):
    """One sentence for the player, without the full stop. who: the writer as the player knows him."""
    t = str(e)
    if re.search(r"requires more (?:system )?memory|bad_alloc|bad allocation|error loading model|0xc0000409|out of memory|CUDA error|MEM_COMMIT|failed to load", t, re.I):
        f = free_commit_mb()
        return "not enough free memory for the language model%s. Close other programs and try again" % (
            " (%.1f GB free, about 10 needed)" % (f / 1024.0) if f is not None else "")
    if re.search(r"^timeout$|timed out|TimeoutError", t, re.I):
        return "%s did not answer in time" % who
    if re.search(r"wrote no line|broken JSON", t):
        return "%s answered, but not with lines for Grace and Trip" % who
    if re.search(r"gaierror|getaddrinfo", t):
        return "%s could not be reached. This computer seems to be offline" % t.split(" could not")[0]
    t = re.sub(r" \([A-Za-z]\w+\)", "", t.split("\n")[0])
    if re.search(r"https? \d{3}|[{}]|\w+Error\b|Errno|WinError|0x[0-9a-f]+|\(code ", t):
        return "%s stopped with an error (see Status in the launcher)" % who
    return t[:180]


# ------------------------------------------------------------------------------------------------------ model store
def model_dir():
    return os.environ.get("OLLAMA_MODELS") or os.path.join(os.path.expanduser("~"), ".ollama", "models")


def ollama_dir():
    for base in (os.environ.get("LOCALAPPDATA"), os.environ.get("ProgramFiles")):
        for sub in (("Programs", "Ollama"), ("Ollama",)):
            d = os.path.join(base or "", *sub)
            if base and os.path.isfile(os.path.join(d, "ollama.exe")):
                return d
    return None


def installed_models():
    root = os.path.join(model_dir(), "manifests")
    out = []
    for d, _, files in os.walk(root):
        for f in files:
            parts = os.path.relpath(os.path.join(d, f), root).split(os.sep)
            if len(parts) < 3:
                continue
            host, rest, tag = parts[0], parts[1:-1], parts[-1]
            name = "/".join(rest[1:] if host == "registry.ollama.ai" and rest[0] == "library" else
                            rest if host == "registry.ollama.ai" else [host] + rest)
            out.append("%s:%s" % (name, tag))
    return sorted(out)


def _gguf(path):
    """The key/value header of a GGUF file (long arrays as their length), and as "gpu" the bytes that go to the graphics card."""
    fmt = {0: "B", 1: "b", 2: "H", 3: "h", 4: "I", 5: "i", 6: "f", 7: "?", 10: "Q", 11: "q", 12: "d"}
    with open(path, "rb") as f:
        def num(c):
            return struct.unpack("<" + c, f.read(struct.calcsize("<" + c)))[0]

        def value(t):
            if t == 8:
                return f.read(num("Q")).decode("utf-8", "replace")
            if t != 9:
                return num(fmt[t])
            t, n = num("I"), num("Q")
            if t == 8:
                for _ in range(n):
                    f.seek(num("Q"), 1)
                return n
            d = f.read(n * struct.calcsize("<" + fmt[t]))
            return list(struct.unpack("<%d%s" % (n, fmt[t]), d)) if n < 500 else n
        if f.read(4) != b"GGUF":
            raise ValueError("not a GGUF file")
        num("I")
        tensors, out, at = num("Q"), {}, []
        for _ in range(num("Q")):
            k = f.read(num("Q")).decode("utf-8", "replace")
            out[k] = value(num("I"))
        for _ in range(tensors):
            k = f.read(num("Q")).decode("utf-8", "replace")
            for _ in range(num("I")):
                num("Q")
            num("I")
            at.append((num("Q"), k))
        at = sorted(at) + [(os.path.getsize(path) - f.tell(), "")]
        # word tables stay in normal memory, eyes and ears are not loaded at all
        out["gpu"] = sum(b[0] - a[0] for a, b in zip(at, at[1:]) if not re.match(r"(?:per_layer_)?token_embd|[av]\.|mm\.", a[1]))
        return out


# What marks a chat format in a template -> the whole prompt of one question. Models that think out loud get an empty thought.
CHAT = (("<|start_header_id|>", "<|start_header_id|>system<|end_header_id|>\n\n%s<|eot_id|><|start_header_id|>user<|end_header_id|>\n\n%s<|eot_id|><|start_header_id|>assistant<|end_header_id|>\n\n"),
        ("<|turn>", "<|turn>system\n%s<turn|>\n<|turn>user\n%s<turn|>\n<|turn>model\n<|channel>thought\n<channel|>"),
        ("<start_of_turn>", "<start_of_turn>user\n%s\n\n%s<end_of_turn>\n<start_of_turn>model\n"),
        ("[INST]", "[INST] %s\n\n%s[/INST]"),
        ("<\uff5cUser\uff5c>", "%s<\uff5cUser\uff5c>%s<\uff5cAssistant\uff5c><think>\n\n</think>\n\n"),
        ("<|im_start|>", "<|im_start|>system\n%s<|im_end|>\n<|im_start|>user\n%s<|im_end|>\n<|im_start|>assistant\n"))


def resolve_model(name):
    """Ollama model name -> {name, family, model, draft (or None), bytes, draft_bytes, ctx, chat, kv}. Raises BrainError when it cannot run here.
    bytes: what goes to the graphics card; ctx: tokens the model can read; chat: its prompt format (CHAT) or None; kv: MB of memory per 1000 tokens."""
    base, _, tag = name.rpartition(":") if ":" in name.split("/")[-1] else (name, "", "latest")
    parts = base.split("/")
    if len(parts) < 2 or "." not in parts[0]:
        parts = ["registry.ollama.ai"] + (["library"] if len(parts) == 1 else []) + parts
    path = os.path.join(model_dir(), "manifests", *parts, tag)
    if not os.path.isfile(path):
        raise BrainError("the model %s is not installed. Run: ollama pull %s" % (name, name))
    with open(path, encoding="utf-8") as f:
        man = json.load(f)

    def blob(digest):
        return os.path.join(model_dir(), "blobs", digest.replace(":", "-"))

    if not man.get("layers"):
        raise BrainError("%s runs on Ollama's servers, not on this computer. Choose another model" % name)
    out = {"name": name, "model": None, "draft": None, "draft_bytes": 0, "family": "", "template": ""}
    for layer in man["layers"]:
        kind = layer["mediaType"].rsplit(".", 1)[-1]
        if kind in ("model", "draft"):
            out[kind] = blob(layer["digest"])
            if kind == "draft":
                out["draft_bytes"] = layer.get("size", 0)
        elif kind == "template":
            with open(blob(layer["digest"]), encoding="utf-8", errors="replace") as f:
                out["template"] = f.read()
    if not out["model"] or not os.path.isfile(out["model"]):
        raise BrainError("the files of model %s are incomplete. Run: ollama pull %s" % (name, name))
    g = _gguf(out["model"])
    out["bytes"] = g["gpu"]
    fam = out["family"] = g.get("general.architecture", "")

    def k(key, default=0):
        return g.get("%s.%s" % (fam, key), default)
    text = {"gemma4": "<|turn>"}.get(fam, "") + str(g.get("tokenizer.chat_template") or "") + out["template"]
    out["chat"] = next((c for mark, c in CHAT if mark in text), None)
    if out["chat"] and out["chat"].startswith("<|im_start|>") and ("<think>" in text or fam.startswith("qwen3")):
        out["chat"] += "<think>\n\n</think>\n\n"
    out["ctx"] = int(k("context_length", 4096))
    out["words"] = g.get("tokenizer.ggml.tokens") or 0
    n, heads = k("block_count", 32), k("attention.head_count_kv", 8)
    out["layers"] = n
    heads = heads if isinstance(heads, list) else [heads] * n
    size = k("attention.key_length") or k("embedding_length", 4096) // max(1, k("attention.head_count", 32))
    slide = k("attention.sliding_window_pattern", [])
    slide = slide if isinstance(slide, list) else []
    full = [h for i, h in enumerate(heads[:n - k("attention.shared_kv_layers")]) if not (i < len(slide) and slide[i])]
    out["kv"] = sum(full) * size * 2 * 1.0625 * 1000 / 1048576     # 8 bit
    return out


def least_mb(info, cfg):
    """The same with a short context and without the draft model."""
    return need_mb(info, min(int(cfg["num_ctx"]), info["ctx"], 6144), False)


def need_mb(info, ctx, draft=True):
    """Graphics memory a model wants: weights, KV cache, a table over all words per server and draft model (within 0.2 GB of what was
    measured), and 1 GB that has to stay free: with half a GB Windows moves things in and out, and the first word takes 5 s."""
    draft = draft and info["draft_bytes"]
    return int((info["bytes"] + (draft or 0)) / 1048576 + info["kv"] * ctx / 1000 + info.get("words", 0) * 512 * 4 / 1048576 * (2 if draft else 1) + 1000)


VOICE_MB = {"breeze": 4250, "qwen3": 1900}      # graphics memory of the acting voices and of the plainer realistic ones (notes/voice.md)


def voice_beside(cfg, held=0, have=("breeze", "qwen3")):
    """Which voices can speak beside this model, best first: "breeze", "qwen3" or "kokoro" (on the processor); TooBig when it does not even fit beside
    the smallest. held: MB that the voices have taken already. have: the voice models on this computer."""
    info, g = resolve_model(cfg["model"]), gpu_memory()
    if g is None:
        return "breeze"
    free, need = g[1] - g[0] + held, least_mb(info, cfg)
    log.info("brain: %s needs %d MB, %d of %d MB graphics memory are free without voices", info["name"], need, free, g[1])
    small = 0
    for v in ("breeze", "qwen3", "kokoro"):
        if v in have:
            small = VOICE_MB.get(v, 0)
            if free - small >= need:
                return v
    raise TooBig("%s needs %.1f GB of graphics memory, but only %.1f GB are free beside the voices" % (info["name"], need / 1024, max(0, free - small) / 1024))


def fit(cfg, info):
    """The settings with which this model fits beside the voices (a shorter context, no draft model), or TooBig. Ollama's own models go first."""
    g = gpu_memory()
    if g is None:
        return cfg
    want = min(int(cfg["num_ctx"]), info["ctx"])
    if g[1] - g[0] < need_mb(info, want):
        unload_ollama_models(cfg["url"])
        for _ in range(24):         # the model of an evening before may still be going
            g = gpu_memory() or g
            if g[1] - g[0] >= need_mb(info, want):
                break
            time.sleep(0.25)
    free = g[1] - g[0]
    log.info("brain: %s wants %d MB, %d of %d MB graphics memory are free, %s MB of commit free", info["name"], need_mb(info, want), free, g[1], free_commit_mb())
    for ctx, draft, need in ((want, True, need_mb(info, want)), (want, False, need_mb(info, want, False)), (min(want, 6144), False, least_mb(info, cfg))):
        if need <= free:
            return dict(cfg, num_ctx=ctx, draft=draft and cfg.get("draft", True))
    raise TooBig("%s needs %.1f GB of graphics memory, but only %.1f GB are free beside the voices" % (info["name"], least_mb(info, cfg) / 1024, max(0, free) / 1024))


def fit_partly(cfg, info):
    """For the drama manager, who may take ten seconds: as many layers on the graphics card as there is room for, the rest runs on the
    processor. TooBig when that is less than a third."""
    try:
        return fit(cfg, info)
    except TooBig:
        g, ctx = gpu_memory(), min(int(cfg["num_ctx"]), info["ctx"])
        per = (info["bytes"] / 1048576 + info["kv"] * ctx / 1000) / (info["layers"] + 1)
        n = int((g[1] - g[0] - 1900 - info.get("words", 0) * 512 * 4 / 1048576) / per)
        ram = free_commit_mb()
        if n * 3 < info["layers"] or ram is not None and ram < info["bytes"] / 1048576 + 3000:
            raise
        log.info("brain: %d of %d layers of %s on the graphics card", n, info["layers"], info["name"])
        return dict(cfg, num_ctx=ctx, draft=False, ngl=n)


def gpu_memory():
    """(used, total) MiB of the first NVIDIA GPU, or None."""
    try:
        o = subprocess.run(["nvidia-smi", "--query-gpu=memory.used,memory.total", "--format=csv,noheader,nounits"],
                           capture_output=True, text=True, timeout=6, creationflags=NO_WINDOW).stdout
        a, b = o.strip().splitlines()[0].split(",")
        return int(a), int(b)
    except Exception:
        return None


# --------------------------------------------------------------------------------------------------------- processes
class _Limits(ctypes.Structure):
    _fields_ = [("a", ctypes.c_int64), ("b", ctypes.c_int64), ("LimitFlags", ctypes.c_uint32), ("c", ctypes.c_size_t),
                ("d", ctypes.c_size_t), ("e", ctypes.c_uint32), ("f", ctypes.c_size_t), ("g", ctypes.c_uint32),
                ("h", ctypes.c_uint32), ("io", ctypes.c_uint64 * 6), ("m", ctypes.c_size_t * 4)]


_job = None


def tie_to_us(proc):
    """The child dies with this process, however this process dies (kill-on-close job object)."""
    global _job
    try:
        k = ctypes.WinDLL("kernel32", use_last_error=True)
        k.CreateJobObjectW.restype = ctypes.c_void_p
        k.SetInformationJobObject.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_void_p, ctypes.c_uint32]
        k.AssignProcessToJobObject.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
        if _job is None:
            _job = k.CreateJobObjectW(None, None)
            lim = _Limits()
            lim.LimitFlags = 0x2000
            k.SetInformationJobObject(_job, 9, ctypes.byref(lim), ctypes.sizeof(lim))
        if not k.AssignProcessToJobObject(_job, int(proc._handle)):
            log.warning("job object: error %d", ctypes.get_last_error())
    except Exception as e:
        log.warning("job object: %s", e)


def http_json(url, path, body=None, timeout=5):
    u = urlparse(url)
    c = http.client.HTTPConnection(u.hostname, u.port or 80, timeout=timeout)
    try:
        if body is None:
            c.request("GET", path)
        else:
            c.request("POST", path, json.dumps(body).encode("utf-8"), {"Content-Type": "application/json"})
        r = c.getresponse()
        d = r.read()
        if r.status != 200:
            raise BrainError("http %d: %s" % (r.status, d[:300].decode("utf-8", "replace")))
        return json.loads(d) if d.strip() else {}
    finally:
        c.close()


def ollama_running(url):
    try:
        return bool(http_json(url, "/api/version", timeout=2).get("version"))
    except Exception:
        return False


def ensure_ollama(url, progress=lambda s: None, log_dir=None):
    """Start `ollama serve` without a window when nothing answers at url. Returns True when it answers."""
    if ollama_running(url):
        return True
    d = ollama_dir()
    if not d:
        raise BrainError("Ollama is not installed (ollama.com)")
    progress("starting Ollama")
    env = dict(os.environ)
    u = urlparse(url)
    if u.hostname in ("localhost", "127.0.0.1"):
        env["OLLAMA_HOST"] = "127.0.0.1:%d" % (u.port or 11434)
    env.setdefault("OLLAMA_FLASH_ATTENTION", "1")
    env.setdefault("OLLAMA_KV_CACHE_TYPE", "q8_0")
    env["OLLAMA_NUM_PARALLEL"] = "1"
    out = subprocess.DEVNULL
    try:
        if log_dir:
            out = open(os.path.join(log_dir, "ollama-serve.log"), "wb")
        subprocess.Popen([os.path.join(d, "ollama.exe"), "serve"], env=env, stdin=subprocess.DEVNULL, stdout=out,
                         stderr=subprocess.STDOUT, creationflags=NO_WINDOW | 0x00000200)
    except OSError as e:
        log.warning("ollama serve: %s", e)
    t0 = time.monotonic()
    tried_app = False
    while time.monotonic() - t0 < 40:
        if ollama_running(url):
            return True
        if not tried_app and time.monotonic() - t0 > 15:
            tried_app = True
            app = os.path.join(d, "ollama app.exe")
            if os.path.isfile(app):
                subprocess.Popen([app], creationflags=NO_WINDOW | 0x00000200, stdin=subprocess.DEVNULL,
                                 stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        time.sleep(0.4)
    raise BrainError("Ollama did not start (see logs/ollama-serve.log)")


def unload_ollama_models(url):
    """Free the graphics memory held by models of a running Ollama server. They load again on their next use."""
    try:
        for m in http_json(url, "/api/ps", timeout=2).get("models", []):
            log.info("unloading %s from Ollama to make room", m.get("name"))
            http_json(url, "/api/generate", {"model": m.get("name"), "keep_alive": 0}, timeout=20)
    except Exception as e:
        log.debug("unload: %s", e)


# ----------------------------------------------------------------------------------------------------------- schemas
def turn_schema(n_min, n_max, reveals=(), ends=(), read=True):
    """One turn of a strong writer: lines, and what they change. read: first a short private note on what the guest means."""
    line = {"type": "string", "pattern": r'^(Grace>(guest|Trip|nobody)|Trip>(guest|Grace|nobody)) (%s)[0-3] (%s): [^"\\*()]{2,190}$' % (
        "|".join(MOODS), "|".join(VERBS))}
    num = {"enum": [-2, -1, 0, 1, 2]}
    p = {"read": {"type": "string", "pattern": r'^[^"\\]{3,60}$'}, "lines": {"type": "array", "items": line, "minItems": n_min, "maxItems": n_max},
         "reveal": {"enum": [""] + [x for x in reveals if x]}, "fact": {"type": "string", "pattern": r'^[^"\\]{0,90}$'}}
    for k in ("tension", "grace", "trip", "bond"):
        p[k] = num
    p["end"] = {"enum": [""] + [x for x in ends if x]}
    if not read:
        del p["read"]
    return {"type": "object", "additionalProperties": False, "required": list(p), "properties": p}


LINE_MAX = 150              # characters of a small model's line, more or less (see local_schema)


def local_schema(n, lead, to_guest=False, openings=()):
    """One turn of a small model: n lines, Grace and Trip take turns, `lead` begins (and speaks to the guest, if asked).
    openings: first words of line 1, 2.. to choose from (or None), for what has to be said plainly: "Get out", "I'm leaving".
    Everything is decided beforehand: an open choice between two forms halves the speed."""
    def line(who, to, first):
        # After . ? ! only a space or the end, an apostrophe only inside a word: else they slip out of the string into lists of their own.
        return {"type": "string", "pattern": r"^%s>(%s) (%s)[1-3]: %s(%s|[a-z]'[a-z]|[,;:\u2014] ?|(\.{1,3}|[?!]{1,2}) ){2,%d}(\.{1,3}|[?!]{1,2}|\u2014)$" % (
            who, to, "|".join(MOODS), r"(%s)([,.!] | )" % "|".join(first) if first else "[A-Z]", r"[^\"'\\.,;:?!*()\[\]<>{}|_#/=\n\u2014\u2026]", LINE_MAX)}
    two = ["Grace", "Trip"] if lead == "grace" else ["Trip", "Grace"]
    return {"type": "object", "additionalProperties": False, "required": ["lines"], "properties": {"lines": {
        "type": "array", "prefixItems": [line(two[i % 2], "guest" if to_guest and i == 0 else "guest|" + two[1 - i % 2], openings[i] if i < len(openings) else None) for i in range(n)]}}}


# ------------------------------------------------------------------------------------------------ incremental parser
class Line:
    __slots__ = ("index", "who", "to", "mood", "strength", "do", "text", "how")

    def __init__(self, index, who, to, mood, strength, do):
        self.index, self.who, self.to, self.mood, self.strength, self.do, self.text = index, who, to, mood, strength, do, ""
        self.how = ""               # a direction for the voice

    def head(self):
        return "%s>%s %s%d %s" % (self.who.capitalize(), self.to.capitalize() if self.to in WHO else self.to, self.mood,
                                  self.strength, self.do)


HEAD_RE = re.compile(r"^\s*(grace|trip)\b\s*>?\s*([^:]{0,120}?)\s*:(?:\s|$)", re.I)
DO_ALIAS = {"laugh": "-", "smile": "-", "nod": "-", "sigh": "-", "none": "-", "sit": "go_couch", "sit_down": "go_couch", "go_sit": "go_couch", "walk_away": "turn_away", "look_away": "turn_away",
            "leave": "go_kitchen", "storm_off": "storm_kitchen", "storm_out": "storm_kitchen", "hug": "approach_player", "kiss": "approach_player", "pour": "make_drinks", "pour_drinks": "make_drinks", "refill": "make_drinks",
            "make_drink": "make_drinks", "pour_drink": "make_drinks", "mix_drinks": "make_drinks", "mix_drink": "make_drinks", "get_drinks": "make_drinks", "get_drink": "make_drinks",
            "drink": "sip", "take_drink": "sip", "point_at": "point", "approach": "approach_player", "approach_guest": "approach_player", "face_guest": "face_player", "throw_hands": "open_arms",
            "stand_up": "-", "freeze": "step_back", "gasp": "step_back", "back_away": "step_back", "slam": "dismiss", "wave_off": "dismiss", "cry_softly": "cry", "sob": "cry", "go_painting": "go_paintings",
            "go_photo": "go_italy_picture", "go_picture": "go_wedding_picture", "look_down": "turn_away", "beg": "plead", "touch_face": "think", "rub_neck": "clear_throat", "suggest": "suggest"}


SPOUSE = ("spouse", "husband", "wife", "partner")


def parse_head(who, rest):
    """'guest hurt1 turn_away' in any order, with unknown words -> (to, mood, strength, do). Nothing is ever dropped."""
    to = mood = do = None
    st = 1
    rest = re.sub(r"^\s*(grace|trip)(?=[a-z]+[0-3]\b)", r"\1 ", rest, flags=re.I)       # "Gracehappy2"
    for i, w in enumerate(re.split(r"[\s,>]+", rest.strip().lower())):
        m = re.match(r"^([a-z]+)([0-3])$", w)
        if m or w in MOODS or w in MOOD_ALIAS:
            k = m.group(1) if m else w
            if mood is None:
                mood = k if k in MOODS else MOOD_ALIAS.get(k, "neutral")
                st = int(m.group(2)) if m else 1
        elif w in "0123" and w:
            st = int(w)
        elif w == "-" or w in VERBS or w in DO_ALIAS or "_" in w:
            do = w if w in VERBS else DO_ALIAS.get(w, "-")
        elif i == 0:
            to = "nobody" if w in ("nobody", "none", "self", "himself", "herself", "air", "window") else "trip" if w in SPOUSE and who == "grace" else "grace" if w in SPOUSE else next(
                iter(difflib.get_close_matches(w, ("grace", "trip"), 1, 0.75)), "guest")         # misspelt; nobody the player can be is called anything like it
    return (to if to and to != who else "guest"), mood or "neutral", st, do or "-"


ABBREV = re.compile(r"(?:\b(?:Mr|Mrs|Ms|Dr|St|vs|etc|Jr|No|Ave|a\.m|p\.m)|\b[A-Z])\.$")
STAGE = re.compile(r"\*[^*]*\*|\([^)]*\)|\[[^\]]*\]")


def clean_line(text):
    """What the mouth says: no stage directions, no wrapping quotes, no speaker prefix, tidy spaces."""
    t = STAGE.sub(" ", text).replace("*", "").replace("\u2019", "'").replace("\u2018", "'")      # some models write I\u2019ll: everything here looks for I'll
    t = re.sub(r"\s+", " ", t).strip()
    t = re.sub(r"^(?:Grace|Trip)\s*:\s*", "", t)
    t = re.sub(r"^[-\u2013\u2014]\s+|(?<=[.!?\u2026])\s+[-\u2013]\s+(?=[A-Z])", " ", t).strip()
    t = re.sub(r"\s+([,.!?;:\u2026])", r"\1", t)
    if len(t) > 2 and t[0] in "\"\u201c" and t[-1] in "\"\u201d" and not re.search("[\"\u201c\u201d]", t[1:-1]):
        t = t[1:-1].strip()
    t = re.sub(r"\s*(--|\u2013)\s*$", "\u2014", t).replace(" -- ", "\u2014").replace("--", "\u2014")
    t = re.sub(r"\s+\u2014$", "\u2014", t)
    return t.strip()


def sentence_break(buf):
    """Index after the first complete sentence in buf (a sentence is complete only once the next one has begun), or -1."""
    for m in re.finditer(r"(?:[.!?\u2026]+[\"'\u201d\u2019]?|\u2014)\s+(?=\S)", buf):
        head = buf[:m.start()] + m.group().rstrip()
        if ABBREV.search(head) or len(re.findall(r"\w+", head)) < 1 or len(head) < 6:
            continue
        nxt = buf[m.end():m.end() + 1]
        if re.search(r"(\.\.\.|\u2026|\u2014)$", head) and not nxt.isupper():
            continue        # a hesitation, not an end
        if nxt.islower():
            continue
        return m.end()
    return -1


class TurnParser:
    """feed(text) -> events, as early as they are certain:
        ("read", str) ("head", Line) ("sentence", Line, text, last_of_line) ("line", Line)
    Tolerates pretty printing, objects instead of strings, a missing head, and truncated output."""

    def __init__(self):
        self.raw = []
        self.stack = []             # '{' or '['
        self.in_str = self.esc = False
        self.uni = None
        self.buf = ""               # current string, decoded
        self.key = None
        self.expect_key = False
        self.lines = []
        self.cur = None             # Line being streamed
        self.sent = 0               # chars of buf already emitted
        self.skip = False
        self.obj = {}               # fields of a {"who":..,"say":..} style line
        self.values = {}

    def _in_lines(self):
        return self.key == "lines" and self.stack[-1:] == ["["]

    def feed(self, text):
        out = []
        self.raw.append(text)
        for c in text:
            if self.in_str:
                self._str_char(c, out)
            elif c == '"':
                self.in_str, self.buf, self.sent, self.cur, self.skip = True, "", 0, None, False
            elif c in "{[":
                self.stack.append(c)
                self.expect_key = c == "{"
                if c == "{" and self.key == "lines":
                    self.obj = {}
            elif c in "}]":
                if self.stack:
                    self.stack.pop()
                if c == "}" and self.obj.get("say") and self.key_outer_lines():
                    self._object_line(out)
                self.expect_key = False
                if c == "}" or (c == "]" and len(self.stack) <= 1):
                    self.key = "lines" if self.stack[-1:] == ["["] else None
            elif c == ":":
                self.expect_key = False
            elif c == ",":
                self.expect_key = self.stack[-1:] == ["{"]
        return out

    def key_outer_lines(self):
        return self.stack[-1:] == ["["]

    def _str_char(self, c, out):
        if self.uni is not None:
            self.uni += c
            if len(self.uni) == 4:
                try:
                    self.buf += chr(int(self.uni, 16))
                except ValueError:
                    pass
                self.uni = None
            return
        if self.esc:
            self.esc = False
            if c == "u":
                self.uni = ""
            else:
                self.buf += {"n": " ", "t": " ", "r": " ", "b": "", "f": ""}.get(c, c)
                self._progress(out)
            return
        if c == "\\":
            self.esc = True
        elif c == '"':
            self.in_str = False
            self._str_end(out)
        else:
            self.buf += c
            self._progress(out)

    def _progress(self, out):
        if not self._in_lines() or self.skip:
            return
        if self.cur is None:
            if ": " not in self.buf and len(self.buf) < 125:
                return
            m = HEAD_RE.match(self.buf)
            if not m:
                self.skip = len(self.buf) >= 125
                return
            if m.end() == len(self.buf) and not self.buf.endswith(" "):
                return
            who = m.group(1).lower()
            how = re.search(r"\[([^\[\]]{2,60})\]", m.group(2))
            self.cur = Line(len(self.lines), who, *parse_head(who, re.sub(r"\[[^\]]*\]?", " ", m.group(2))))
            self.cur.how = how.group(1).strip().lower() if how else ""
            self.sent = m.end()
            out.append(("head", self.cur))
        rest = self.buf[self.sent:]
        i = sentence_break(rest)
        if i > 0:
            t = clean_line(rest[:i])
            self.sent += i
            if t:
                self.cur.text = (self.cur.text + " " + t).strip()
                out.append(("sentence", self.cur, t, False))

    def _str_end(self, out):
        if self.expect_key:
            if self.obj is not None and self.stack[-1:] == ["{"] and len(self.stack) > 1:
                self.obj["_k"] = self.buf
            else:
                self.key = self.buf
            return
        if self._in_lines():
            if self.cur is None and not self.skip:
                self._progress(out)
            if self.cur is not None:
                t = clean_line(self.buf[self.sent:])
                if t:
                    self.cur.text = (self.cur.text + " " + t).strip()
                    out.append(("sentence", self.cur, t, True))
                if self.cur.text:
                    self.lines.append(self.cur)
                    out.append(("line", self.cur))
                self.cur = None
            return
        if len(self.stack) > 1 and "_k" in self.obj:
            self.obj[self.obj["_k"]] = self.buf
            return
        if self.key:
            self.values[self.key] = self.buf
            if self.key == "read":
                out.append(("read", self.buf))

    def _object_line(self, out):
        o, self.obj = self.obj, {}
        who = str(o.get("who", "grace")).lower()
        if who not in WHO:
            return
        to = str(o.get("to", "guest")).lower()
        ln = Line(len(self.lines), who, to if to in ("guest", "grace", "trip", "nobody") and to != who else "guest",
                  o.get("mood") if o.get("mood") in MOODS else "neutral", 1, o.get("do") if o.get("do") in VERBS else "-")
        ln.text = clean_line(o["say"])
        if ln.text:
            self.lines.append(ln)
            out += [("head", ln), ("sentence", ln, ln.text, True), ("line", ln)]

    def result(self):
        """The turn's fields; from the parsed JSON when it is complete, else from what was seen."""
        raw = "".join(self.raw)
        try:
            d = json.loads(raw)
            if not isinstance(d, dict):
                d = {}
        except ValueError:
            d = dict(self.values)
            for k in ("tension", "grace", "trip", "bond"):
                m = re.search(r'"%s"\s*:\s*(-?\d+)' % k, raw)
                if m:
                    d[k] = int(m.group(1))
        out = {"read": str(d.get("read", ""))[:120], "reveal": str(d.get("reveal", "") or ""),
               "fact": str(d.get("fact", "") or "")[:120], "end": str(d.get("end", "") or "")}
        for k in ("tension", "grace", "trip", "bond"):
            try:
                out[k] = max(-2, min(2, int(d.get(k, 0))))
            except (TypeError, ValueError):
                out[k] = 0
        return out


# --------------------------------------------------------------------------------------------------------- backends
class _Stream:
    """One streaming HTTP response; close() from any thread aborts it."""

    def __init__(self, host, port, path, body, timeout, first_timeout):
        self.conn = http.client.HTTPConnection(host, port, timeout=first_timeout)
        self.closed = False
        self.timeout = timeout
        try:
            self.conn.request("POST", path, json.dumps(body, ensure_ascii=False).encode("utf-8"),
                              {"Content-Type": "application/json"})
            self.sock = self.conn.sock
            self.resp = self.conn.getresponse()
        except (OSError, http.client.HTTPException) as e:
            self.conn.close()
            raise BrainError("%s: %s" % (type(e).__name__, e))
        if self.resp.status != 200:
            msg = self.resp.read()[:400].decode("utf-8", "replace")
            self.conn.close()
            raise BrainError("http %d: %s" % (self.resp.status, msg))
        if self.sock:
            self.sock.settimeout(timeout)

    def lines(self):
        try:
            while not self.closed:
                ln = self.resp.readline()
                if not ln:
                    return
                ln = ln.strip()
                if ln:
                    yield ln
        except (OSError, http.client.HTTPException, ValueError, AttributeError) as e:
            if not self.closed:
                raise BrainError("%s: %s" % (type(e).__name__, e))

    def close(self):
        self.closed = True
        s = self.sock
        try:
            if s:
                s.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass
        try:
            self.conn.close()
        except Exception:
            pass


class LocalBackend:
    """What both local servers share: one model, one graphics card, one thing at a time."""
    small = True                # the writer needs the short brief (local.py)
    online = False

    def __init__(self, cfg, log_dir):
        self.cfg, self.log_dir, self.info = cfg, log_dir, None
        self.asking, self.turns = None, 0       # the director's running question; how many turns have been asked for

    def ctx(self):
        return min(int(self.cfg["num_ctx"]), self.info["ctx"] if self.info else 1 << 20)

    def generate(self, messages, spec, opts, register, slot=0):
        self.turns += 1
        self.hush()
        return self._generate(messages, spec, opts, register, slot)

    def side(self, system, text, schema, limit=30.0, tokens=200):
        """The director's question, as a dict. It begins with the writer's own prompt, so the cache stays warm, and it is dropped the
        moment somebody has to answer the guest (-> None)."""
        from .drama import parse_object
        mine, out, t0, turn = [], [], time.monotonic(), self.turns

        def register(st):
            mine.append(st)
            self.asking = st
            if self.turns != turn:
                self.hush()
        try:
            for t in self._generate([{"role": "system", "content": system}, {"role": "user", "content": text}], {"schema": schema},
                                    {"max_tokens": tokens, "temperature": 0.6}, register):
                out.append(t)
                if time.monotonic() - t0 > limit:
                    self.hush()
        except BrainError:
            if not (mine and mine[0].closed):
                raise
        done = mine and self.asking is mine[0]
        if done:
            self.asking = None
        return parse_object("".join(out)) if done else None

    def hush(self):
        st, self.asking = self.asking, None
        if st:
            st.close()

    prefetch = hush             # the guest is typing: the card has to be free when the line arrives


class DirectBackend(LocalBackend):
    """llama-server.exe from the Ollama installation, owned by this process."""
    name = "direct"

    def __init__(self, cfg, log_dir):
        LocalBackend.__init__(self, cfg, log_dir)
        self.proc = None
        self.port = 0

    def start(self, progress=lambda s: None):
        c = self.cfg
        self.info = resolve_model(c["model"])
        if not self.info["chat"]:
            raise BrainError("the chat format of %s is not known here" % c["model"])
        d = ollama_dir()
        exe = os.path.join(d or "", "lib", "ollama", "llama-server.exe")
        if not d or not os.path.isfile(exe):
            raise BrainError("no llama-server.exe in the Ollama installation")
        lib = os.path.dirname(exe)
        cudas = sorted((x for x in os.listdir(lib) if x.startswith("cuda_v")), reverse=True)
        if not cudas or gpu_memory() is None:
            raise BrainError("no NVIDIA GPU for the direct server")
        s = socket.socket()
        s.bind(("127.0.0.1", 0))
        self.port = s.getsockname()[1]
        s.close()
        args = [exe, "--model", self.info["model"], "--host", "127.0.0.1", "--port", str(self.port), "--no-webui", "--offline",
                "-c", str(self.ctx() * int(c["parallel"])), "-np", str(c["parallel"]), "-ctk", c["kvType"], "-ctv", c["kvType"],
                "--flash-attn", "on", "-b", "1024", "-ub", "512", "--load-mode", "mmap", "--cache-ram", "0",
                "--ctx-checkpoints", "3", "--reasoning", "off", "-ngl", str(c.get("ngl") or 99)]
        if self.info["draft"] and c.get("draft", True):
            args += ["--spec-type", "draft-mtp", "--spec-draft-n-max", "3", "--spec-draft-backend-sampling",
                     "--spec-draft-model", self.info["draft"], "--spec-draft-ngl", "99"]
        env = dict(os.environ)
        cuda = os.path.join(lib, cudas[0])
        env["PATH"] = lib + os.pathsep + cuda + os.pathsep + env.get("PATH", "")
        env["GGML_BACKEND_PATH"] = os.path.join(cuda, "ggml-cuda.dll")
        progress("loading %s" % self.info["name"])
        self.log_path = os.path.join(self.log_dir, c.get("logName") or "facade-brain.log") if self.log_dir else os.devnull
        t0 = time.monotonic()
        with open(self.log_path, "wb") as lf:
            self.proc = subprocess.Popen(args, cwd=lib, env=env, stdin=subprocess.DEVNULL, stdout=lf, stderr=subprocess.STDOUT,
                                         creationflags=NO_WINDOW)
        tie_to_us(self.proc)
        last = 0
        while time.monotonic() - t0 < 240:
            if self.proc.poll() is not None:
                raise BrainError("the model server stopped (code %s): %s" % (self.proc.returncode, self._tail()))
            try:
                if http_json("http://127.0.0.1:%d" % self.port, "/health", timeout=2).get("status") == "ok":
                    log.info("brain: %s ready on port %d after %.1f s, context %d, gpu %s", self.info["name"], self.port,
                             time.monotonic() - t0, self.ctx(), gpu_memory())
                    return
            except Exception:
                pass
            if time.monotonic() - t0 - last > 5:
                last = time.monotonic() - t0
                progress("loading %s, %d s" % (self.info["name"], last))
            time.sleep(0.15)
        raise BrainError("the model did not load within 240 s")

    def _tail(self):
        try:
            with open(self.log_path, "rb") as f:
                t = f.read()[-3000:].decode("utf-8", "replace").strip().splitlines()
            bad = [x for x in t if re.search(r"error|fail|fatal|memory", x, re.I)]
            return (bad or t)[-1][-200:]
        except Exception:
            return ""

    def alive(self):
        return self.proc is not None and self.proc.poll() is None

    def _prompt(self, messages):
        """Always one system text and one question: the evening is told anew every time."""
        return self.info["chat"] % (messages[0]["content"], "\n\n".join(m["content"] for m in messages[1:]))

    def _generate(self, messages, spec, opts, register, slot=0):
        c = self.cfg
        body = {"prompt": self._prompt(messages), "stream": True, "cache_prompt": True, "id_slot": slot,
                "n_predict": opts.get("max_tokens", c["maxTokens"]), "temperature": opts.get("temperature", c["temperature"]),
                "top_k": c["topK"], "top_p": c["topP"], "min_p": c["minP"]}
        if spec.get("schema"):
            body["json_schema"] = spec["schema"]
        st = _Stream("127.0.0.1", self.port, "/completion", body, 30, 60)
        register(st)
        usage = {}
        for ln in st.lines():
            if not ln.startswith(b"data:"):
                if ln.startswith(b"error") or b'"error"' in ln:
                    raise BrainError(ln[:300].decode("utf-8", "replace"))
                continue
            d = json.loads(ln[5:])
            if "error" in d:
                raise BrainError(str(d["error"])[:300])
            if d.get("content"):
                yield d["content"]
            if d.get("stop"):
                t = d.get("timings", {})
                usage = {"prompt": d.get("tokens_evaluated"), "new": t.get("prompt_n"), "out": t.get("predicted_n"),
                         "prompt_ms": int(t.get("prompt_ms", 0)), "tps": round(t.get("predicted_per_second", 0), 1),
                         "limit": d.get("stop_type") == "limit"}
                break
        st.usage = usage
        if not st.closed:
            st.close()
            st.closed = False       # it ended by itself

    def warm(self, messages):
        body = {"prompt": self._prompt(messages + [{"role": "user", "content": ""}]), "cache_prompt": True, "id_slot": 0, "n_predict": 0}
        http_json("http://127.0.0.1:%d" % self.port, "/completion", body, timeout=120)

    def close(self):
        p, self.proc = self.proc, None
        if p and p.poll() is None:
            try:
                p.kill()
            except OSError:
                pass


class OllamaBackend(LocalBackend):
    name = "ollama"

    def __init__(self, cfg, log_dir):
        LocalBackend.__init__(self, cfg, log_dir)
        u = urlparse(cfg["url"])
        self.host, self.port = u.hostname, u.port or 11434
        self.last_abort = 0.0
        self.think = True

    def start(self, progress=lambda s: None):
        ensure_ollama(self.cfg["url"], progress, self.log_dir)
        want = self.cfg["model"]
        self.info = resolve_model(want)
        progress("loading %s" % want)
        http_json(self.cfg["url"], "/api/generate", {"model": want, "keep_alive": self.cfg["keepAlive"],
                                                     "options": {"num_ctx": self.ctx()}}, timeout=300)
        for m in http_json(self.cfg["url"], "/api/ps").get("models", []):
            if m.get("name", "").split(":latest")[0] == want.split(":latest")[0] and m.get("size_vram", 0) < 0.9 * m.get("size", 1):
                unload_ollama_models(self.cfg["url"])
                raise TooBig("%s needs %.1f GB of graphics memory, and only %.1f GB of it fit" % (want, m["size"] / 1073741824, m.get("size_vram", 0) / 1073741824))

    def alive(self):
        return ollama_running(self.cfg["url"])

    def _body(self, messages, opts, n):
        c = self.cfg
        b = {"model": c["model"], "messages": messages, "stream": True, "keep_alive": c["keepAlive"],
             "options": {"num_ctx": self.ctx(), "num_predict": n, "temperature": opts.get("temperature", c["temperature"]),
                         "top_k": c["topK"], "top_p": c["topP"], "min_p": c["minP"], "repeat_penalty": 1.0, "presence_penalty": 0.0}}
        if self.think:
            b["think"] = False
        return b

    def _generate(self, messages, spec, opts, register, slot=0):
        # a request sent right after an abort lands on a cold slot and re-reads the whole prompt
        wait = 0.06 - (time.monotonic() - self.last_abort)
        if wait > 0:
            time.sleep(wait)
        b = self._body(messages, opts, opts.get("max_tokens", self.cfg["maxTokens"]))
        if spec.get("schema"):
            b["format"] = spec["schema"]
        try:
            st = _Stream(self.host, self.port, "/api/chat", b, 30, 120)
        except BrainError as e:
            if "think" in str(e) and self.think:
                self.think = False
                b.pop("think")
                st = _Stream(self.host, self.port, "/api/chat", b, 30, 120)
            else:
                raise
        register(st)
        st.usage = {}
        for ln in st.lines():
            d = json.loads(ln)
            if d.get("error"):
                raise BrainError(str(d["error"])[:300])
            t = (d.get("message") or {}).get("content", "")
            if t:
                yield t
            if d.get("done"):
                ev = d.get("eval_duration") or 1
                st.usage = {"prompt": d.get("prompt_eval_count"), "out": d.get("eval_count"),
                            "prompt_ms": int((d.get("prompt_eval_duration") or 0) / 1e6),
                            "tps": round((d.get("eval_count") or 0) / (ev / 1e9), 1), "limit": d.get("done_reason") == "length"}
                break
        if st.closed:
            self.last_abort = time.monotonic()
        else:
            st.close()
            st.closed = False       # it ended by itself

    def warm(self, messages):
        b = self._body(messages, {}, 1)
        b["stream"] = False
        http_json(self.cfg["url"], "/api/chat", b, timeout=180)

    def close(self):
        pass


# ------------------------------------------------------------------------------------------------------------ brain
class Job:
    _n = 0

    def __init__(self, kind, messages, spec, opts=None, tag=None):
        Job._n += 1
        self.id = Job._n
        self.kind, self.messages, self.spec, self.opts, self.tag = kind, messages, spec, opts or {}, tag
        self.cancelled = threading.Event()
        self.stream = None
        self.t0 = time.monotonic()
        self.t_first = self.t_sentence = self.t_done = None
        self.usage = {}
        self.text = ""
        self.hard = False


def start_local(cfg, log_dir, progress=lambda s: None):
    """(running backend, its settings) for the model cfg["model"], or an exception."""
    info, err = resolve_model(cfg["model"]), None
    for kind in {"direct": ("direct",), "ollama": ("ollama",)}.get(cfg["backend"], ("direct", "ollama")):
        b = None
        try:
            b = (DirectBackend if kind == "direct" else OllamaBackend)((fit_partly if cfg.get("partly") else fit)(cfg, info) if kind == "direct" else cfg, log_dir)
            b.start(progress)
            log.info("brain backend: %s, model %s", b.name, cfg["model"])
            return b, cfg
        except Exception as e:
            if b:
                b.close()
            if isinstance(e, TooBig):
                raise
            err = e
            log.warning("brain backend %s: %s", kind, e)
    raise err if isinstance(err, BrainError) else BrainError(str(err))


def split_spec(text):
    """'claude:claude-opus-5-6' -> ('claude', 'claude-opus-5-6')"""
    k, _, m = str(text).partition(":")
    return k, m


def writes(cfg):
    """(kind, model) of the writer in the settings: claude, deepseek or local."""
    k = cfg["backend"]
    return (k, cfg["claudeModel"]) if k == "claude" else (k, cfg["cloudModel"]) if k == "deepseek" else ("local", cfg["model"])


def directs(model):
    """Is this local model good enough to run the drama alone (data/local_models.json, tested by hand)? The others answer the card's questions."""
    try:
        with open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data", "local_models.json"), encoding="utf-8") as f:
            d = json.load(f)
        return bool((d.get(model) or d.get(model + ":latest") or {}).get("directs"))
    except (OSError, ValueError):
        return False


def cfg_for(cfg, kind, model):
    """The story engine's settings with this model as the one that is asked."""
    return dict(cfg, backend="claude", claudeModel=model) if kind == "claude" else dict(cfg, backend="deepseek", cloudModel=model) if kind == "deepseek" else dict(
        cfg, backend=cfg["backend"] if cfg["backend"] in ("direct", "ollama") else "auto", model=model)


def open_backend(cfg, log_dir, progress=lambda s: None):
    """(running backend, its settings) for exactly the model in the settings; nobody else takes over. BrainError: a sentence for the player."""
    kind, model = writes(cfg)
    if kind == "local":
        return start_local(cfg, log_dir, progress)
    from . import claude_cli, cloud
    b = (claude_cli.ClaudeBackend if kind == "claude" else cloud.DeepSeekBackend)(cfg, log_dir, BrainError, VERBS, MOODS)
    try:
        b.start(progress)
    except BaseException:
        b.close()
        raise
    log.info("brain backend: %s, model %s", b.name, b.model)
    return b, cfg


def warm_up(backend, messages):
    """Online the warm-up is only a head start, and a busy service is no reason to stop. For a model on this PC it is the first real work, and a key
    or a credit does not come back by itself: those are said at once."""
    try:
        backend.warm(messages)
    except Exception as e:
        if not getattr(backend, "online", False) or getattr(e, "hard", False):
            raise
        log.warning("brain: warm-up failed, going on: %s", e)


class Brain:
    """One worker thread. submit() cancels whatever runs. post(job, kind, *data) is called from the worker:
        ("ev", parser event) while a turn streams, then exactly one of ("done", result) or ("error", message);
        nothing after a cancel."""

    def __init__(self, cfg, log_dir, post, progress=None):
        self.cfg, self.log_dir, self.post = cfg, log_dir, post
        self.progress = progress or (lambda s: None)
        self.backend = None
        self.q = queue.Queue()
        self.lock = threading.Lock()
        self.current = None
        self.closed = False
        self.thread = threading.Thread(target=self._run, name="brain", daemon=True)
        self.thread.start()

    # -- life cycle
    def start(self):
        """Blocking: bring a backend up. Raises BrainError with a sentence fit for the user."""
        self.notice = ""
        want = self.cfg["backend"]
        why = ""
        if self.cfg.get("standIn") != "auto":          # nobody takes over by himself
            try:
                try:
                    self.backend, self.cfg = open_backend(self.cfg, self.log_dir, self.progress)
                except BrainError as e:
                    if e.hard or want not in ("claude", "deepseek"):
                        raise
                    log.warning("brain: %s, once more", e)      # a hiccup of the network
                    self.backend, self.cfg = open_backend(self.cfg, self.log_dir, self.progress)
            except TooBig as e:
                raise TooBig("%s. Choose a smaller model%s" % (e, self._smaller([self.cfg["model"]])))
            return self.backend.name
        for kind in {"claude": ("claude", "deepseek"), "deepseek": ("deepseek",)}.get(want, ()):
            from . import claude_cli, cloud
            b = (claude_cli.ClaudeBackend if kind == "claude" else cloud.DeepSeekBackend)(self.cfg, self.log_dir, BrainError, VERBS, MOODS)
            try:
                b.start(self.progress)
                self.backend = b
                if why:
                    self.notice = "%s DeepSeek writes tonight." % why
                log.info("brain backend: %s, model %s", b.name, b.model)
                return b.name
            except Exception as e:
                b.close()
                log.warning("brain backend %s: %s", kind, e)
                why = "%s is not available (%s)." % ("Claude" if kind == "claude" else "DeepSeek", friendly(e, "it"))
        if why:
            self.notice = why + " A local model writes tonight."
            self.progress(self.notice)
        names = [self.cfg["model"]] + [m for m in self.cfg["fallbackModels"] if m != self.cfg["model"]]
        first = None
        for name in names:
            try:
                if first:
                    self.progress("%s is not here, trying %s" % (names[0], name))
                return self._start_local(dict(self.cfg, model=name))
            except TooBig as e:
                if not why:             # the player chose this model: say so instead of taking another one
                    raise TooBig("%s. Choose a smaller model%s" % (e, self._smaller(names)))
                first = first or e
            except BrainError as e:
                log.warning("brain: %s: %s", name, e)
                first = first or e
                if name == names[0] and self._installed(name):
                    raise
        raise first

    def _start_local(self, cfg):
        self.backend, self.cfg = start_local(cfg, self.log_dir, self.progress)
        return self.backend.name

    def _smaller(self, names):
        """', for example X': an installed one that fits."""
        for n in names[1:] + [m for m in installed_models() if m not in names]:
            try:
                fit(self.cfg, resolve_model(n))
                return ", for example %s" % n
            except BrainError:
                pass
        return " or other voices"

    @staticmethod
    def _installed(name):
        try:
            return bool(resolve_model(name))
        except BrainError:
            return False

    def revive(self):
        """Restart a dead backend. Blocking; returns True when it is up."""
        b = self.backend
        try:
            if b is not None and b.alive():
                return True
            if b is not None:
                b.close()
            self.start()
            return True
        except Exception as e:
            log.warning("brain could not be restarted: %s", e)
            return False

    def busy(self):
        return self.current is not None or not self.q.empty()

    # -- work
    def submit(self, job):
        self.cancel()
        with self.lock:
            self.current = job
        self.q.put(job)
        return job

    def cancel(self):
        with self.lock:
            j, self.current = self.current, None
        if j:
            j.cancelled.set()
            st = j.stream
            if st:
                st.close()

    def _run(self):
        while not self.closed:
            job = self.q.get()
            if job is None:
                return
            if job.cancelled.is_set():
                continue
            try:
                self._do(job)
            except Exception as e:
                if not job.cancelled.is_set():
                    log.warning("brain %s: %s", job.kind, e)
                    job.hard = bool(getattr(e, "hard", False))
                    self._finish(job)
                    self.post(job, "error", str(e))
            finally:
                self._finish(job)

    def _finish(self, job):
        with self.lock:
            if self.current is job:
                self.current = None

    def _do(self, job):
        def register(st):
            job.stream = st
            if job.cancelled.is_set():
                st.close()

        if self.backend is None:
            raise BrainError("no model loaded")
        job.t0 = time.monotonic()
        parser = TurnParser() if job.kind == "turn" else None
        try:
            for piece in self.backend.generate(job.messages, job.spec, job.opts, register):
                if job.cancelled.is_set():
                    return
                if job.t_first is None:
                    job.t_first = time.monotonic()
                job.text += piece
                if parser:
                    for ev in parser.feed(piece):
                        if ev[0] == "sentence" and job.t_sentence is None:
                            job.t_sentence = time.monotonic()
                        self.post(job, "ev", ev)
        except BrainError:
            if job.cancelled.is_set():
                return
            raise
        if job.cancelled.is_set():
            return
        job.t_done = time.monotonic()
        job.usage = getattr(job.stream, "usage", {}) or {}
        log.info("brain %s: first token %d ms, first sentence %s ms, done %d ms %s", job.kind,
                 1000 * ((job.t_first or job.t_done) - job.t0),
                 int(1000 * (job.t_sentence - job.t0)) if job.t_sentence else "-", 1000 * (job.t_done - job.t0), job.usage)
        if parser:
            if not parser.lines:
                raise BrainError("the model wrote no line: %s" % job.text[:120])
            res = parser.result()
        else:
            try:
                res = json.loads(job.text)
            except ValueError:
                raise BrainError("the model wrote broken JSON: %s" % job.text[:120])
        self._finish(job)
        self.post(job, "done", res)

    def warm(self, messages):
        if self.backend:
            warm_up(self.backend, messages)

    def close(self):
        self.closed = True
        self.cancel()
        self.q.put(None)
        if self.backend:
            self.backend.close()
