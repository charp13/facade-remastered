"""Sidecar configuration (spec §4 CONFIG). Defaults match the spec; CONFIG messages deep-merge over them."""
import copy
import re

MODELS = ("claude-opus-5-5", "claude-sonnet-5-5", "claude-haiku-5-5")
EFFORTS = ("low", "medium", "high", "xhigh", "max")
PROVIDERS = ("claude", "ollama", "none")
TTS_ENGINES = ("auto", "breeze", "qwen3", "qwen3-cpu", "kokoro", "sapi", "none")

DEFAULTS = {
    "mode": "",                  # "remaster" = the story engine runs: do not warm the older helpers' model
    "provider": "none",          # Java sends its ai.provider in CONFIG right after READY
    "models": {"nlu": "claude-opus-5-5", "answer": "claude-opus-5-5", "director": "claude-opus-5-5"},
    "effort": {"nlu": "low", "answer": "low", "director": "medium"},
    "ollama": {"url": "http://localhost:11434", "model": "gemma4:12b",
               "num_ctx": 8192, "keep_alive": "30m", "think": False, "warm": True},
    # engine: auto (best realistic neural voice that runs; says so when it had to fall back) | qwen3 | qwen3-cpu | kokoro
    # | sapi | none. grace/trip: a voice name from tts_neural.VOICES; SAPI names still work for engine sapi and are ignored
    # by the neural engines. rate -10..10. pitch: SAPI only. wavRate: sample rate of the WAV files (the game wants 22050).
    # checkTakes: finish and check each line before handing it out (false = stream it while it is being made).
    # room 0..1: light room reverb for StreamPlayer (off: the game engine does distance and position itself).
    "tts": {"engine": "auto", "grace": "marlowe", "trip": "teddy",
            "rate": 0, "volume": 100, "pitch": {"grace": 1, "trip": -1}, "wavRate": 22050, "room": 0.0,
            "checkTakes": True,
            # cast: "<voice model>:<voice>" for each of them (cast.py, notes/choices.md); empty = worked out from the other fields
            "cast": {"grace": "", "trip": ""},
            # online: "elevenlabs" speaks while there is a key and credit (eleven.py), else the engine above
            "online": "", "elevenModel": "eleven_v4_turbo", "elevenGrace": "", "elevenTrip": ""},
    "deadlines": {"nlu": 1500, "answer": 6000, "director": 20000},
    # the live story engine of remaster mode (notes/story_engine.md)
    "scene": {
        "model": "",                 # "" = ollama.model (what the launcher sets); fallbackModels when it is not installed
        "fallbackModels": ["gemma4:12b", "gemma4:latest", "llama3:latest", "qwen3.5:9b"],
        "backend": "auto",           # claude | deepseek | auto (a model on this PC: direct, else ollama) | direct (own llama-server.exe from the Ollama folder) | ollama (/api/chat)
        "cloudModel": "deepseek-flash", "cloudTemperature": 0.8,      # backend deepseek (facadellm/cloud.py)
        "claudeModel": "claude-opus-5-6", "claudeEffort": "low",      # backend claude (facadellm/claude_cli.py)
        "num_ctx": 8192, "parallel": 1, "kvType": "q8_0", "draft": True, "keepAlive": "30m",
        "temperature": 0.9, "topK": 64, "topP": 0.95, "minP": 0.05, "maxTokens": 320,      # models on this PC
        "director": True,
        "script": "",                # the player's own texts: util/mod/scripts/<script>.json (book.py), "" = the standard ones
        "drama": "same",             # who runs the drama: same (the writer's model) | cards (no AI) | claude:<model> | deepseek:<model> | local:<ollama name>
        "standIn": "ask",            # when somebody cannot go on: ask the player | auto (the next best one takes over)
        "openAfterMs": 20000,        # Trip opens the door by himself after this long without a knock
        "typingHoldMs": 30000,       # so long nothing new is begun while the guest types
        "lineHoldMs": 8000,          # and so long a line that is ready waits for it
        "firstSentenceTimeoutMs": 12000,
        "onlineFirstSentenceTimeoutMs": 90000,      # the same for an online writer before the evening: a busy service lets a request wait
        "onlineAnswerTimeoutMs": 30000,             # and during the evening; then the player is asked
        "slowNoticeMs": 8000,        # so long the player waits for an online writer without a word
        "slotsFile": "",             # default data/slots.json
        "transcripts": True, "transcriptDir": ""},      # default <mod root>/stageplays
    "options": {},               # ai.opt.* of the settings, as text: book.OPTIONS
    # extras (optional in CONFIG)
    "fallbacks": True,           # Claude server-side refusal fallback (fallbacks:"default") on Opus/Sonnet
    "mouth": {"frameMs": 50, "gateDb": -42.0},
    "audioHoldMs": 8000,         # drop synthesized audio if no PLAY arrives within this time
}


def deep_merge(base, over):
    out = copy.deepcopy(base)
    for k, v in (over or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = deep_merge(out[k], v)
        else:
            out[k] = copy.deepcopy(v)
    return out


def normalize(cfg):
    """Validate and coerce a merged config. Returns (cfg, warnings)."""
    warn = []
    if cfg.get("provider") not in PROVIDERS:
        warn.append("unknown provider %r -> none" % cfg.get("provider"))
        cfg["provider"] = "none"
    for role in ("nlu", "answer", "director"):
        m = str(cfg["models"].get(role) or DEFAULTS["models"][role])
        if not m.startswith("claude-"):
            warn.append("model %s=%r is not a Claude model id" % (role, m))
        cfg["models"][role] = m
        e = str(cfg["effort"].get(role) or DEFAULTS["effort"][role]).lower()
        if e not in EFFORTS:
            warn.append("effort %s=%r -> %s" % (role, e, DEFAULTS["effort"][role]))
            e = DEFAULTS["effort"][role]
        cfg["effort"][role] = e
        try:
            d = int(cfg["deadlines"].get(role) or DEFAULTS["deadlines"][role])
        except (TypeError, ValueError):
            d = DEFAULTS["deadlines"][role]
        cfg["deadlines"][role] = max(100, min(d, 120000))
    t = cfg["tts"]
    for k in ("grace", "trip"):
        # STATUS reports voice names with '_' for spaces; accept that form back
        t[k] = str(t.get(k) or DEFAULTS["tts"][k]).replace("_", " ").strip()
    try:
        t["rate"] = max(-10, min(10, int(t.get("rate", 0))))
    except (TypeError, ValueError):
        t["rate"] = 0
    try:
        t["volume"] = max(0, min(100, int(t.get("volume", 100))))
    except (TypeError, ValueError):
        t["volume"] = 100
    t["engine"] = str(t.get("engine") or "auto").lower()
    if t["engine"] not in TTS_ENGINES:
        warn.append("unknown tts engine %r -> auto" % t["engine"])
        t["engine"] = "auto"
    t["cast"] = {w: str((t.get("cast") or {}).get(w) or "").strip() if isinstance(t.get("cast"), dict) else "" for w in ("grace", "trip")}
    for k, lo, hi, cast in (("wavRate", 8000, 48000, int), ("room", 0.0, 1.0, float)):
        try:
            t[k] = max(lo, min(hi, cast(t.get(k, DEFAULTS["tts"][k]))))
        except (TypeError, ValueError):
            t[k] = DEFAULTS["tts"][k]
    s, d = cfg["scene"], DEFAULTS["scene"]
    for k, v in d.items():
        if isinstance(v, bool):
            s[k] = bool(s.get(k, v))
        elif isinstance(v, (int, float)):
            try:
                s[k] = type(v)(s.get(k, v))
            except (TypeError, ValueError):
                warn.append("scene.%s=%r -> %r" % (k, s.get(k), v))
                s[k] = v
        elif isinstance(v, str):
            s[k] = str(s.get(k) or v)
        elif not isinstance(s.get(k), list):
            s[k] = v
    if s["backend"] not in ("auto", "direct", "ollama", "deepseek", "claude"):
        warn.append("scene.backend %r -> auto" % s["backend"])
        s["backend"] = "auto"
    if s["standIn"] not in ("ask", "auto"):
        warn.append("scene.standIn %r -> ask" % s["standIn"])
        s["standIn"] = "ask"
    if s["drama"] not in ("same", "cards") and not re.match(r"(claude|deepseek|local):\S", s["drama"]):
        warn.append("scene.drama %r -> same" % s["drama"])
        s["drama"] = "same"
    o = cfg.get("options") if isinstance(cfg.get("options"), dict) else {}
    cfg["options"] = {str(k)[:40]: str(v)[:200] for k, v in list(o.items())[:60] if v is not None}
    s["num_ctx"] = max(6144, min(65536, s["num_ctx"]))
    s["parallel"] = max(1, min(4, s["parallel"]))
    cfg["ollama"]["url"] = str(cfg["ollama"].get("url") or DEFAULTS["ollama"]["url"]).rstrip("/")
    cfg["ollama"]["model"] = str(cfg["ollama"].get("model") or DEFAULTS["ollama"]["model"]).strip()
    s["url"] = cfg["ollama"]["url"]
    s["model"] = s["model"].strip()
    return cfg, warn


def scene(cfg):
    """The story engine's settings with the model name filled in and the player's options in "opts"; the options win over the numbers here."""
    from .book import options
    given = cfg.get("options") or {}
    o = options(given)
    s = dict(cfg["scene"], opts=o)
    s["model"] = s["model"] or cfg["ollama"]["model"]
    s["script"] = str(s.get("script") or cfg.get("script") or given.get("script") or "").strip()
    if "door" in given:
        s["openAfterMs"] = 1000 * o["door"]
    if o["think"]:
        s["claudeThink"], s["firstSentenceTimeoutMs"] = True, max(s["firstSentenceTimeoutMs"], 32000)
    heat = {"low": 0.65, "high": 1.25}.get(o["creativity"], 1.0)
    s["heat"], s["temperature"] = heat, round(s["temperature"] * heat, 3)
    s["transcripts"] = s["transcripts"] and o["transcripts"]
    return s
