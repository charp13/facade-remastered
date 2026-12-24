"""Façade voice worker: a separate process that turns text into speech for the AI sidecar (notes/voice.md).

Started by facadellm/tts_neural.py with this folder's own venv:
    python -u voice_worker.py --parent <pid> --log <file> --tiers breeze,gpu,gpu-small,cpu,kokoro
stdin : one JSON object per line   {"op":"say","id":1,"text":..,"voice":"vera","mood":"angry","strength":2,"how":"whispers",...}
                                   {"op":"cancel","id":1} {"op":"status"} {"op":"bye"}
stdout: one JSON object per line; {"t":"audio","id":1,"n":960} is followed by n bytes of int16 mono PCM at 24 kHz.
Exits on stdin EOF, on "bye", or when the parent process dies.
"""
import argparse
import ctypes
import hashlib
import json
import os
import queue
import shutil
import sys
import threading
import time
import traceback

HERE = os.path.dirname(os.path.abspath(__file__))
for _k, _d in (("TEMP", "tmp"), ("TMP", "tmp"), ("HF_HOME", "cache/hf"), ("NUMBA_CACHE_DIR", "cache/numba")):
    os.environ[_k] = os.path.join(HERE, *_d.split("/"))
    os.makedirs(os.environ[_k], exist_ok=True)
os.environ["HF_HUB_OFFLINE"] = os.environ["TRANSFORMERS_OFFLINE"] = "1"
sys.path.insert(0, HERE)

import numpy as np  # noqa: E402

SR = 24000
T0 = time.monotonic()


def log(msg):
    print("%9.3f %s" % (time.monotonic() - T0, msg), file=sys.stderr, flush=True)


# ------------------------------------------------------------------------------------------------------------ helpers
def gpu_memory():
    """(free MB, total MB) of the first NVIDIA GPU, or None. NVML ships with the driver."""
    try:
        nv = ctypes.WinDLL("nvml.dll")

        class Mem(ctypes.Structure):
            _fields_ = [("total", ctypes.c_ulonglong), ("free", ctypes.c_ulonglong), ("used", ctypes.c_ulonglong)]
        if nv.nvmlInit_v2():
            return None
        h, m = ctypes.c_void_p(), Mem()
        if nv.nvmlDeviceGetHandleByIndex_v2(0, ctypes.byref(h)) or nv.nvmlDeviceGetMemoryInfo(h, ctypes.byref(m)):
            return None
        return int(m.free >> 20), int(m.total >> 20)
    except Exception:
        return None


def gpu_unusable():
    """Why the first NVIDIA card cannot run the CUDA 13 engines, or "" when it can. The engines themselves do not say so: with
    no usable card breeze-server goes on with the processor, far too slowly, and on a card before RTX 20 / GTX 16 it stops."""
    try:
        nv = ctypes.WinDLL("nvml.dll")          # comes with the driver
        h, a, b = ctypes.c_void_p(), ctypes.c_int(), ctypes.c_int()
        if nv.nvmlInit_v2() or nv.nvmlDeviceGetHandleByIndex_v2(0, ctypes.byref(h)):
            return "no NVIDIA graphics card"
        if not nv.nvmlDeviceGetCudaComputeCapability(h, ctypes.byref(a), ctypes.byref(b)) and (a.value, b.value) < (7, 5):
            return "the NVIDIA graphics card is too old (RTX 20, GTX 16 or newer needed)"
        if not nv.nvmlSystemGetCudaDriverVersion_v2(ctypes.byref(a)) and a.value < 13000:
            return "the NVIDIA driver is too old (version 580 or newer needed)"
    except (OSError, AttributeError):           # no driver, or one from before these functions
        return "no NVIDIA graphics card"
    return ""


def own_vram(pid=0):
    """Dedicated GPU memory of a process (default: this one) in MB (Windows performance counters), or None."""
    try:
        pdh = ctypes.WinDLL("pdh.dll")
        q, c = ctypes.c_void_p(), ctypes.c_void_p()
        path = "\\GPU Process Memory(pid_%d_*)\\Dedicated Usage" % (pid or os.getpid())
        n = ctypes.c_ulong(0)
        pdh.PdhExpandWildCardPathW(None, path, None, ctypes.byref(n), 0)
        if not n.value:
            return None
        buf = ctypes.create_unicode_buffer(n.value)
        if pdh.PdhExpandWildCardPathW(None, path, buf, ctypes.byref(n), 0):
            return None
        total = 0
        for p in [x for x in buf[:].split("\0") if x]:
            class Val(ctypes.Structure):
                _fields_ = [("status", ctypes.c_ulong), ("v", ctypes.c_longlong)]
            v = Val()
            pdh.PdhOpenQueryW(None, None, ctypes.byref(q))
            if not pdh.PdhAddEnglishCounterW(q, p, None, ctypes.byref(c)):
                pdh.PdhCollectQueryData(q)
                if not pdh.PdhGetFormattedCounterValue(c, 0x400, None, ctypes.byref(v)):
                    total += v.v
            pdh.PdhCloseQuery(q)
        return int(total >> 20)
    except Exception:
        return None


class Tidy:
    """Streaming clean-up of one line: cuts leading silence, holds back trailing silence, shortens dead air inside the
    line, applies gain and a soft limiter. float32 in, float32 out."""
    F = SR // 100                       # 10 ms

    def __init__(self, gain_db=0.0, gate_db=-46.0, lead_ms=20, tail_ms=120, max_gap_ms=900):
        self.g = 10 ** (gain_db / 20)
        self.gate = gate_db
        self.lead, self.tail, self.gap = lead_ms // 10, tail_ms // 10, max_gap_ms // 10
        self.rest = np.zeros(0, np.float32)
        self.quiet = []                 # frames held back since the last audible one
        self.begun = False
        self.fade = 0

    def feed(self, x):
        x = np.concatenate([self.rest, x * self.g])
        k = len(x) // self.F
        self.rest = x[k * self.F:]
        out = []
        for fr in x[: k * self.F].reshape(k, self.F):
            if 20 * np.log10(np.sqrt(np.mean(fr * fr)) + 1e-9) > self.gate:
                if not self.begun:
                    self.begun = True
                    pre = self.quiet[-self.lead:] if self.lead else []
                    if pre:
                        pre[0] = pre[0] * np.linspace(0, 1, self.F, dtype=np.float32)
                    out += pre
                else:
                    q = self.quiet
                    if len(q) > self.gap:
                        q = q[: self.gap // 2] + q[-(self.gap - self.gap // 2):]
                    out += q
                self.quiet = []
                out.append(fr)
            else:
                self.quiet.append(fr)
        return self._limit(np.concatenate(out)) if out else None

    def finish(self):
        if not self.begun:
            return None
        q = self.quiet[: self.tail]
        if self.rest.size and len(q) < self.tail:
            q = q + [self.rest]
        if not q:
            return None
        y = np.concatenate(q)
        return self._limit(y * np.linspace(1, 0, len(y), dtype=np.float32) ** 0.5)

    @staticmethod
    def _limit(y):
        a = np.abs(y)
        if a.max() > 0.8:
            y = np.where(a > 0.8, np.sign(y) * (0.8 + 0.18 * np.tanh((a - 0.8) / 0.18)), y)
        return y.astype(np.float32)


class Stretch:
    """Streaming tempo change without pitch change (WSOLA). speed > 1 = faster."""

    def __init__(self, speed):
        self.speed = speed
        self.n = int(SR * 0.030)
        self.h = self.n // 2
        self.seek = int(SR * 0.008)
        self.win = np.hanning(self.n + 1)[: self.n].astype(np.float32)
        self.buf = np.zeros(0, np.float32)
        self.pos = 0.0
        self.tail = None                # overlap half of the last frame
        self.want = None                # natural continuation to match

    def feed(self, x, last=False):
        self.buf = np.concatenate([self.buf, x])
        if last:
            self.buf = np.concatenate([self.buf, np.zeros(self.n + 2 * self.seek, np.float32)])
        out = []
        while int(self.pos) + self.n + self.h + 2 * self.seek <= len(self.buf):
            p = int(self.pos)
            if self.want is not None:
                lo = max(0, p - self.seek)
                seg = self.buf[lo: p + self.seek + self.h]
                c = np.correlate(seg, self.want, "valid")
                e = np.sqrt(np.convolve(seg ** 2, np.ones(self.h, np.float32), "valid") + 1e-6)
                p = lo + int(np.argmax(c / e))
            fr = self.buf[p: p + self.n] * self.win
            out.append(fr[: self.h] + self.tail if self.tail is not None else self.buf[p: p + self.h] * 1.0)
            self.tail = fr[self.h:]
            self.want = self.buf[p + self.h: p + self.n].copy()
            self.pos += self.h * self.speed
        cut = max(0, int(self.pos) - self.seek)
        self.buf = self.buf[cut:]
        self.pos -= cut
        return np.concatenate(out) if out else np.zeros(0, np.float32)


# ------------------------------------------------------------------------------------------------------------ engines
class BreezeEngine:
    """Breeze TTS 2 (3B) on ggml: speaks in one of our own designed voices (voices/<name>.wav + .txt) and follows a free
    direction such as "whispers" or "shouting, voice breaking". Runs as breeze-server.exe, a child of this process."""
    TIERS = {"breeze": ("breeze", "breeze-tts-2-q8_0.gguf", 4700)}
    MOODS = {
        "happy": ("warmly, with a smile in the voice", "cheerful, delighted, almost laughing", "ecstatic, bursting with laughter"),
        "angry": ("irritated, clipped, holding back anger", "openly angry, voice raised, sharp", "furious, shouting"),
        "anxious": ("uneasy, a little nervous", "anxious, too fast, short of breath", "panicking, voice trembling"),
        "rejected": ("quiet, wounded", "deeply hurt, close to tears", "voice breaking, crying"),
        "impatient": ("dry, sarcastic", "exasperated, impatient", "fed up, snapping loudly")}

    def __init__(self, tier):
        self.name, model, need = self.TIERS[tier]
        self.device = "gpu"
        exe, path = os.path.join(HERE, "breeze", "breeze-server.exe"), os.path.join(HERE, "models", model)
        for p in (exe, path):
            if not os.path.exists(p):
                raise RuntimeError("not installed: " + os.path.basename(p))
        why = gpu_unusable()
        if why:
            raise RuntimeError(why)
        for _ in range(12):             # after a crash the old process takes a moment to give its memory back
            mem = gpu_memory()
            if mem is None or mem[0] >= need:
                break
            time.sleep(0.4)
        else:
            raise RuntimeError("only %d MB of video memory free, %d needed" % (mem[0], need))
        from breeze_client import Breeze
        cache, vd = os.path.join(HERE, "cache", "breeze"), os.path.join(HERE, "voices")
        os.makedirs(cache, exist_ok=True)
        # an encoded reference clip is kept as cache/breeze/<name>-<hash>.breeze: encoding takes about 0.7 s per voice
        clips, self.voices = {}, {}
        for f in sorted(os.listdir(vd)):
            if f.endswith(".wav"):
                with open(os.path.join(vd, f), "rb") as w, open(os.path.join(vd, f[:-4] + ".txt"), encoding="utf-8") as t:
                    clips[f[:-4]] = (w.read(), t.read().strip())
                self.voices[f[:-4]] = "%s-%s" % (f[:-4], hashlib.sha1(b"|".join((clips[f[:-4]][0], clips[f[:-4]][1].encode()))).hexdigest()[:10])
        for f in os.listdir(cache):
            if f.endswith(".breeze") and f[:-7] not in self.voices.values():
                os.remove(os.path.join(cache, f))
        self.b = Breeze(exe, path, cache, log=os.path.join(HERE, "tmp", "breeze.log"), wait=90,
                        dll_dir=os.path.join(HERE, "bin"))
        for n, vid in self.voices.items():
            if not os.path.exists(os.path.join(cache, vid + ".breeze")):
                self.b.add_voice(vid, *clips[n])
        if not self.voices:
            raise RuntimeError("no voices installed")
        self.any_voice = sorted(self.voices)[0]
        self.vram_pid = self.b.p.pid

    GUIDE = 2.0             # how hard a direction pushes: 1 = a hint, 2 = clearly, above 3 it gets harsh

    def direction(self, r):
        """(what the actor is told, guidance). A direction from the script wins over the mood."""
        how = (r.get("how") or "").strip().strip("[]().").strip()
        if not how and r["mood"] in self.MOODS and r["strength"] > 0:
            how = self.MOODS[r["mood"]][min(3, r["strength"]) - 1]
        return ("Speak in this way: %s." % how, self.GUIDE) if how else ("Speak naturally, conversationally.", 1.0)

    def say(self, r, emit, cancelled):
        if r["voice"] not in self.voices:
            raise RuntimeError("voice %r is not installed" % r["voice"])
        speed = float(r.get("speed", 1.0))
        st = Stretch(speed) if abs(speed - 1) > .01 else None
        tidy = Tidy(gate_db=-57.0, lead_ms=40, tail_ms=180)       # a whisper starts and ends very softly
        text = r.get("tagged") or r["text"]
        seed = r.get("seed", -1)
        if seed < 0:
            seed = int.from_bytes(os.urandom(3), "little")
        told, guide = self.direction(r)
        for x in self.b.stream(text, told, self.voices[r["voice"]], cfg=guide, seed=seed, cancelled=cancelled,
                               max_new_tokens=int(12.5 * (4 + len(text.split()) * .9))):
            y = tidy.feed(st.feed(x) if st else x)
            if y is not None:
                emit(y)
        if not cancelled():
            for y in ((tidy.feed(st.feed(np.zeros(0, np.float32), last=True)) if st else None), tidy.finish()):
                if y is not None:
                    emit(y)

    def warm(self):
        """The first line of each kind builds its compute plans: do that now, not in the first lines of the evening."""
        text = "I keep telling you, it was never about the furniture, it was about you and me, and what we wanted, all those years ago."
        for mood, k in (("angry", 2), ("neutral", 0)):
            self.say({"text": text, "voice": self.any_voice, "mood": mood, "strength": k, "seed": 5}, lambda y: None, lambda: False)

    def close(self):
        self.b.close()


class QwenEngine:
    """Qwen3-TTS Base (in-context cloning of our own synthetic voices, voices/*.npz) on ggml, streaming per frame."""
    TIERS = {"gpu": ("qwen3", "CUDA0", "qwen-talker-1.7b-base-Q4_K_M.gguf", 1900),
             "gpu-small": ("qwen3-small", "CUDA0", "qwen-talker-0.6b-base-Q4_K_M.gguf", 1350),
             "cpu": ("qwen3-cpu", "CPU", "qwen-talker-0.6b-base-Q4_K_M.gguf", 0)}
    # prosody comes from the mood clip; these only add what a stage actor would do with level (dB)
    LEVEL = {"neutral": (0, 0, 0, 0), "happy": (0, 0, .5, 1), "angry": (0, .5, 1.5, 2.5), "anxious": (0, -.5, 0, .5),
             "rejected": (0, -1, -1.5, -1.5), "impatient": (0, 0, .5, 1)}

    def __init__(self, tier):
        self.name, device, talker, need = self.TIERS[tier]
        path = os.path.join(HERE, "models", talker)
        codec = os.path.join(HERE, "models", "qwen-tokenizer-12hz-Q8_0.gguf")
        for p in (path, codec, os.path.join(HERE, "bin", "qwen.dll")):
            if not os.path.exists(p):
                raise RuntimeError("not installed: " + os.path.basename(p))
        self.device = "gpu" if device != "CPU" else "cpu"
        if need:
            mem = gpu_memory()
            if mem is None:
                raise RuntimeError("no NVIDIA GPU")
            if mem[0] < need:
                raise RuntimeError("only %d MB of video memory free, %d needed" % (mem[0], need))
        from qwen_native import QwenTTS
        self.q = QwenTTS(os.path.join(HERE, "bin"), path, codec, device=device,
                         log=lambda lv, m: log("[qwen] " + m) if lv >= 2 or "KVCache" in m or "backend" in m else None)
        self.voices = {}
        for f in os.listdir(os.path.join(HERE, "voices")):
            if f.endswith(".npz"):
                d = np.load(os.path.join(HERE, "voices", f), allow_pickle=False)
                self.voices[f[:-4]] = {k: d[k] for k in d.files}
        if not self.voices:
            raise RuntimeError("no voices installed")
        self.any_voice = sorted(self.voices)[0]
        self.dim = {"gpu": 2048}.get(tier, 1024)

    def refs(self, voice, mood, strength):
        v = self.voices.get(voice)
        if v is None:
            raise RuntimeError("voice %r is not installed" % voice)
        key = "neutral0" if mood == "neutral" or strength <= 0 or mood not in self.LEVEL else "%s%d" % (mood, min(3, strength))
        return v["spk%d" % self.dim], v[key + "_codes"].astype(np.int32), str(v[key + "_text"])

    def say(self, r, emit, cancelled):
        spk, codes, ref_text = self.refs(r["voice"], r["mood"], r["strength"])
        words = len(r["text"].split())
        tidy = Tidy(self.LEVEL.get(r["mood"], (0,) * 4)[min(3, max(0, r["strength"]))])
        speed = float(r.get("speed", 1.0))
        st = Stretch(speed) if abs(speed - 1) > .01 else None
        q = queue.Queue()
        res = {}

        def run():
            try:
                res["done"] = self.q.synth(r["text"], q.put, cancelled, ref=(spk, codes), ref_text=ref_text,
                                           seed=r.get("seed", -1), max_new_tokens=int(12.5 * (3 + words * .85)))
            except Exception as e:
                res["error"] = e
            q.put(None)
        t = threading.Thread(target=run, name="synth")
        t.start()
        while True:
            x = q.get()
            if x is None:
                break
            if cancelled():
                continue
            y = tidy.feed(st.feed(x) if st else x)
            if y is not None:
                emit(y)
        t.join()
        if "error" in res:
            raise res["error"]
        if not cancelled():
            if st:
                y = tidy.feed(st.feed(np.zeros(0, np.float32), last=True))
                if y is not None:
                    emit(y)
            y = tidy.finish()
            if y is not None:
                emit(y)


def near_espeak():
    """eSpeak reads the path of its data as ANSI text and has room for 159 bytes. From this folder the path is short and has no letters such as "é"
    in it, wherever the installation lies; phonemizer would make it absolute again, so it is changed where phonemizer hands it over."""
    from phonemizer.backend.espeak.api import EspeakAPI
    usual = EspeakAPI._data_path_argument
    os.chdir(HERE)

    def near(data_path, version, tempdir=None):
        try:
            p = os.path.relpath(str(data_path), HERE)
            if os.path.isfile(os.path.join(p, "phontab")):
                return p.encode("ascii")
        except ValueError:                      # another drive, or other letters below this folder
            pass
        return usual(data_path, version, tempdir)
    EspeakAPI._data_path_argument = staticmethod(near)


class KokoroEngine:
    """Kokoro-82M on onnxruntime (CPU). No emotion control: mood only changes tempo and level. Speaks clause by clause."""
    name, device = "kokoro", "cpu"
    MOOD = {"neutral": (1.0, 0), "happy": (1.06, .5), "angry": (1.10, 1.5), "anxious": (1.12, 0), "rejected": (.90, -1.5),
            "impatient": (1.10, .5)}

    def __init__(self, tier=None):
        m, v = (os.path.join(HERE, "models", f) for f in ("kokoro-v1.0.onnx", "voices-v1.0.bin"))
        for p in (m, v):
            if not os.path.exists(p):
                raise RuntimeError("not installed: " + os.path.basename(p))
        import onnxruntime as ort
        from kokoro_onnx import Kokoro
        try:
            ort.disable_telemetry_events()          # Microsoft's build for Windows can count its uses
        except Exception:
            pass
        so = ort.SessionOptions()
        so.intra_op_num_threads = min(8, max(2, (os.cpu_count() or 4) // 2))
        near_espeak()
        self.k = Kokoro.from_session(ort.InferenceSession(m, so, providers=["CPUExecutionProvider"]), v)

    def style(self, name):
        """'af_heart' or a mix 'af_heart:0.6+af_nicole:0.4'."""
        out = 0
        for part in name.split("+"):
            n, _, w = part.partition(":")
            out = out + self.k.get_voice_style(n) * float(w or 1)
        return out

    def say(self, r, emit, cancelled):
        sp, db = self.MOOD.get(r["mood"], (1.0, 0))
        k = min(3, max(0, r["strength"])) / 2.0
        speed = float(np.clip((1 + (sp - 1) * k) * float(r.get("speed", 1.0)), .5, 2.0))
        style = self.style(r["kokoro"])
        for c in r.get("clauses") or [r["text"]]:
            if cancelled():
                return
            a, sr = self.k.create(c, voice=style, speed=speed, lang="en-us")
            tidy = Tidy(db * k, lead_ms=20, tail_ms=140 if c[-1:] in ",;" else 260)
            for y in (tidy.feed(np.asarray(a, np.float32)), tidy.finish()):
                if y is not None and not cancelled():
                    emit(y)


# ------------------------------------------------------------------------------------------------------------- worker
class Worker:
    def __init__(self, out, tiers):
        self.out, self.tiers = out, tiers
        self.wlock = threading.Lock()
        self.jobs = queue.Queue()
        self.cancelled = set()
        self.engine = None
        self.errors = []

    def send(self, obj, data=None):
        b = json.dumps(obj, ensure_ascii=True).encode("ascii") + b"\n"
        with self.wlock:
            self.out.write(b if data is None else b + data)
            self.out.flush()

    def load(self):
        for tier in self.tiers:
            t = time.monotonic()
            self.send({"t": "loading", "tier": tier})
            try:
                e = KokoroEngine() if tier == "kokoro" else BreezeEngine(tier) if tier in BreezeEngine.TIERS else QwenEngine(tier)
                # one full silent line: compiles GPU kernels, fills caches, proves that it works
                got = []
                r = {"text": "Okay, so, this is the first line of the evening.", "voice": getattr(e, "any_voice", ""), "mood": "neutral",
                     "strength": 0, "kokoro": "af_heart", "seed": 1}
                guard = threading.Timer(25, self._too_slow, args=(tier,))
                guard.daemon = True
                if tier == "cpu":
                    guard.start()
                try:
                    e.say(r, got.append, lambda: False)
                finally:
                    guard.cancel()
                if sum(map(len, got)) < SR // 2:
                    raise RuntimeError("test line came out empty")
                if hasattr(e, "warm"):
                    e.warm()
                self.engine = e
                self.tier = tier
                log("ready: %s in %.2f s" % (e.name, time.monotonic() - t))
                return True
            except Exception as ex:
                log("tier %s failed: %s\n%s" % (tier, ex, traceback.format_exc()))
                self.errors.append("%s: %s" % (tier, ex))
        return False

    def _too_slow(self, tier):
        # the engine cannot be interrupted while it reads the reference: leave, the sidecar starts the next tier
        self.send({"t": "skip", "tier": tier, "error": "the processor is too busy or too slow"})
        quit_now()

    def status(self):
        return {"t": "ready", "engine": self.engine.name, "tier": self.tier, "device": self.engine.device,
                "vram_mb": own_vram(getattr(self.engine, "vram_pid", 0)) if self.engine.device == "gpu" else 0, "sample_rate": SR, "skipped": self.errors,
                "pid": os.getpid()}

    def run(self):
        if not self.load():
            self.send({"t": "failed", "error": "; ".join(self.errors)[:600]})
            return
        self.send(self.status())
        while True:
            r = self.jobs.get()
            if r is None:
                return
            if r["op"] == "status":
                self.send(self.status())
                continue
            i = r["id"]
            t = time.monotonic()
            st = {"first": None, "n": 0}
            stop = lambda: i in self.cancelled

            def emit(y):
                b = (np.clip(y, -1, 1) * 32767).astype("<i2").tobytes()
                if st["first"] is None:
                    st["first"] = time.monotonic() - t
                st["n"] += len(b) // 2
                self.send({"t": "audio", "id": i, "n": len(b)}, b)
            try:
                if not stop():
                    self.engine.say(r, emit, stop)
                self.send({"t": "done", "id": i, "ms": int((time.monotonic() - t) * 1000), "samples": st["n"],
                           "first_ms": int((st["first"] or 0) * 1000), "cancelled": stop()})
                log("line %d: first %d ms, %d ms for %d ms of audio%s" % (
                    i, (st["first"] or 0) * 1000, (time.monotonic() - t) * 1000, st["n"] * 1000 // SR,
                    " (cancelled)" if stop() else ""))
            except Exception as ex:
                log("line %d failed: %s\n%s" % (i, ex, traceback.format_exc()))
                self.send({"t": "error", "id": i, "error": str(ex)[:300]})
            self.cancelled.discard(i)

    def read(self, inp):
        for line in iter(inp.readline, b""):
            try:
                r = json.loads(line)
            except ValueError:
                continue
            if r.get("op") == "cancel":
                self.cancelled.add(r.get("id"))
            elif r.get("op") == "bye":
                break
            elif r.get("op") in ("say", "status"):
                self.jobs.put(r)
        log("input closed")
        quit_now()


def quit_now(code=0):
    # not sys.exit: the CUDA and speech threads must not delay the end of the game
    k = ctypes.WinDLL("kernel32")
    k.GetCurrentProcess.restype = ctypes.c_void_p
    k.TerminateProcess.argtypes = [ctypes.c_void_p, ctypes.c_uint]
    k.TerminateProcess(k.GetCurrentProcess(), code)


def watch(pid):
    k = ctypes.WinDLL("kernel32")
    k.OpenProcess.restype = ctypes.c_void_p
    k.WaitForSingleObject.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
    h = k.OpenProcess(0x100000, False, pid)
    if h:
        k.WaitForSingleObject(h, 0xFFFFFFFF)
        quit_now()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--parent", type=int, default=0)
    ap.add_argument("--log", default="")
    ap.add_argument("--tiers", default="breeze,gpu,gpu-small,cpu,kokoro")
    o = ap.parse_args()
    # the protocol gets private copies of stdin/stdout; anything a library prints goes to the log
    inp, out = os.fdopen(os.dup(0), "rb"), os.fdopen(os.dup(1), "wb")
    fd = os.open(o.log or os.devnull, os.O_WRONLY | os.O_CREAT | os.O_TRUNC)
    os.dup2(fd, 1)
    os.dup2(fd, 2)
    sys.stdout = sys.stderr = open(2, "w", encoding="utf-8", errors="replace", buffering=1, closefd=False)
    if o.parent:
        threading.Thread(target=watch, args=(o.parent,), daemon=True).start()
    for d in os.listdir(os.environ["TEMP"]):            # left behind by a worker that was killed (espeak-ng copies)
        if d.startswith("tmp"):
            shutil.rmtree(os.path.join(os.environ["TEMP"], d), ignore_errors=True)
    w = Worker(out, [t for t in o.tiers.split(",") if t])
    log("worker pid %d, tiers %s" % (os.getpid(), o.tiers))
    threading.Thread(target=w.read, args=(inp,), daemon=True).start()
    try:
        w.run()
    except OSError as e:
        log("pipe closed: %s" % e)
    quit_now()


if __name__ == "__main__":
    main()
