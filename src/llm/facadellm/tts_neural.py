"""Neural speech for the sidecar: starts and supervises the voice worker (llm/voice/voice_worker.py, its own venv) and
offers it as a tts engine. See notes/voice.md.

Tiers, best first; the worker takes the first one that loads:
    breeze     Breeze TTS 2, 3B, on the graphics card: acts, follows free directions ("whispers", "voice breaking")
    gpu        Qwen3-TTS 1.7B on the graphics card        gpu-small  Qwen3-TTS 0.6B on the graphics card
    cpu        Qwen3-TTS 0.6B on the processor            kokoro     Kokoro-82M on the processor (no emotions)
If no tier works, or the worker keeps dying, lines are spoken by Windows SAPI.
"""
import ctypes
import json
import logging
import os
import queue
import re
import subprocess
import threading
import time
import wave

import numpy as np

from .tts_stream import resample
from .tts_text import normalize_speech, split_clauses

log = logging.getLogger("facade-llm")

SAMPLE_RATE = 24000
MOODS = ("neutral", "happy", "angry", "anxious", "rejected", "impatient")

# name -> who it was made for, description, the Kokoro voice (or mix) that stands in for it. Every voice is
# voices/<name>.wav + .txt (what the acting model speaks like) and voices/<name>.npz (the same person for Qwen3-TTS).
VOICES = {
    "marlowe": {"who": "grace", "about": "low, husky, velvety rasp", "kokoro": "af_bella:0.6+af_kore:0.4"},
    "sloane": {"who": "grace", "about": "cool, smoky, quick and dry", "kokoro": "af_heart:0.6+af_nicole:0.4"},
    "june": {"who": "grace", "about": "low, warm, melodic, teasing", "kokoro": "af_heart"},
    "brooks": {"who": "trip", "about": "warm, buoyant, a little hoarse", "kokoro": "am_michael"},
    "teddy": {"who": "trip", "about": "bright, sunny, cracks when upset", "kokoro": "am_michael:0.6+am_puck:0.4"},
    "chase": {"who": "trip", "about": "sunny, rough edge, too confident", "kokoro": "am_fenrir"},
}
DEFAULT_VOICE = {"grace": "marlowe", "trip": "teddy"}
TIERS = {"auto": "breeze,gpu,gpu-small,cpu,kokoro", "breeze": "breeze,gpu,gpu-small,cpu,kokoro", "qwen3": "gpu,gpu-small,cpu,kokoro", "qwen3-cpu": "cpu,kokoro", "kokoro": "kokoro"}


def voice_dir():
    """The built voice folder (util/mod/llm/voice), also when running from src/llm."""
    llm = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    root = os.path.dirname(os.path.dirname(llm))
    for d in (os.environ.get("FACADE_VOICE_DIR"), os.path.join(llm, "voice"),
              os.path.join(root, "util", "mod", "llm", "voice")):
        if d and os.path.exists(os.path.join(d, "venv", "Scripts", "python.exe")):
            return d
    return None


def installed():
    d = voice_dir()
    return bool(d and os.path.exists(os.path.join(d, "voice_worker.py")))


def here():
    """The voice models whose files are on this computer: breeze, qwen3, kokoro."""
    try:
        names = [n.lower() for n in os.listdir(os.path.join(voice_dir(), "models"))] if installed() else []
    except OSError:
        return []
    return [m for m, first, end in (("breeze", "breeze", ".gguf"), ("qwen3", "qwen-talker", ".gguf"), ("kokoro", "kokoro", ".onnx"))
            if any(n.startswith(first) and n.endswith(end) for n in names)]


def pick_voice(cfg, speaker):
    """Voice for a speaker: tts.<speaker> when that names a neural voice (an old SAPI name is ignored), else default."""
    w = str(cfg["tts"].get(speaker) or "").replace("_", " ").strip().lower()
    return w if w in VOICES else DEFAULT_VOICE.get(speaker, "marlowe")


# -- mastering: every line leaves at a comfortable loudness and with the same tone colour as the voice's other lines
_BANDS = np.array([80, 125, 200, 315, 500, 800, 1250, 2000, 3150, 5000, 7000, 9500], np.float32)
LEVEL = -20.0           # active speech level of an ordinary line, dBFS


def tone(x, sr):
    """Long-term spectrum of the speech in dB per band (level removed), or None for clips that are too short."""
    n = sr // 25
    if len(x) < 12 * n:
        return None
    f = np.lib.stride_tricks.sliding_window_view(x, 2 * n)[::n] * np.hanning(2 * n).astype(np.float32)
    P = np.abs(np.fft.rfft(f, axis=1)) ** 2
    e = P.sum(1)
    P = P[e > e.max() * 10 ** -3.0].mean(0)
    fr = np.fft.rfftfreq(2 * n, 1.0 / sr)
    edge = np.concatenate([[_BANDS[0] * .8], np.sqrt(_BANDS[1:] * _BANDS[:-1]), [min(11500, sr / 2 * .96)]])
    b = np.array([10 * np.log10(P[(fr >= a) & (fr < c)].mean() + 1e-12) for a, c in zip(edge[:-1], edge[1:])])
    return b - b[3:8].mean()


def active_level(x, sr):
    k = sr // 50
    r = np.sqrt((x[: len(x) // k * k].reshape(-1, k) ** 2).mean(1)) + 1e-9
    return float(10 * np.log10((r[r > r.max() * 10 ** (-30 / 20.0)] ** 2).mean()))


def master(x, sr, target=None, usual=LEVEL, keep=.6, strength=.6, limit_db=4.0):
    """Cut rumble, pull the tone colour towards `target` (from tone(); at most limit_db), even out the loudness, limit
    peaks to -1.5 dBFS without clipping. A shout stays louder and a whisper quieter than an ordinary line, by `keep` of
    what the model made of it. `usual`: the model's own level for ordinary lines. float32 in, float32 out."""
    if len(x) < sr // 5:
        return x
    level = LEVEL + float(np.clip(keep * (active_level(x, sr) - usual), -5.0, 3.5))
    g = np.zeros(len(_BANDS))
    t = tone(x, sr) if target is not None else None
    if t is not None:
        g = np.clip((np.asarray(target) - t) * strength, -limit_db, limit_db)
        g[_BANDS < 250] = 0                         # down there it is the pitch of the line, not the microphone
        g = np.convolve(np.pad(g, 1, mode="edge"), [.25, .5, .25], "valid")
    n = 1 << int(np.ceil(np.log2(len(x) + sr // 5)))
    fr = np.fft.rfftfreq(n, 1.0 / sr)
    H = 10 ** (np.interp(np.log2(np.maximum(fr, 20)), np.log2(_BANDS), g) / 20)
    H *= 1.0 / np.sqrt(1 + (55.0 / np.maximum(fr, 1)) ** 6)
    y = np.fft.irfft(np.fft.rfft(x, n) * H, n)[: len(x)]
    y = y * 10 ** (np.clip(level - active_level(y, sr), -16, 16) / 20)
    top = 10 ** (-1.5 / 20)
    if np.abs(y).max() > top:                       # look-ahead limiter: 4 ms attack, 60 ms release
        b = sr // 1000
        m = int(np.ceil(len(y) / b))
        pk = np.abs(np.pad(y, (0, m * b - len(y)))).reshape(m, b).max(1)
        need = np.minimum(1.0, top / np.maximum(pk, 1e-9))
        for i in range(m - 2, -1, -1):
            need[i] = min(need[i], need[i + 1] + (1 - need[i + 1]) * .25 if need[i + 1] < need[i] else need[i])
        c = 1.0
        for i in range(m):
            c = need[i] if need[i] < c else c + (need[i] - c) * .016
            need[i] = c
        gain = np.interp(np.arange(len(y)), np.arange(m) * b, np.minimum(need, np.append(need[1:], need[-1])))
        y = np.clip(y * gain, -.98, .98)
    return y.astype(np.float32)


class LiveMaster:
    """master() for a line that is still being made: the same loudness rule, learned while the line goes on, and a limiter.
    No tone correction (that needs the whole line). feed(int16) -> int16."""

    def __init__(self, sr, usual=LEVEL, keep=.6):
        self.sr, self.usual, self.keep = sr, usual, keep
        self.e, self.n, self.g = 10 ** (usual / 10) * 12, 12.0, 1.0      # starts as if 0.24 s were known

    def feed(self, x):
        x = np.asarray(x, dtype=np.float32) / 32768.0
        k = self.sr // 50
        out = np.empty_like(x)
        for i in range(0, len(x), k):
            y = x[i: i + k]
            p = float((y ** 2).mean())
            if p > 1e-5 and p > .003 * self.e / self.n:
                self.e, self.n = self.e + p, self.n + 1
            level = 10 * np.log10(self.e / self.n)
            want = 10 ** (np.clip((1 - self.keep) * (self.usual - level), -8, 8) / 20)
            top = .84 / (float(np.abs(y).max()) + 1e-9)
            g = min(self.g + (want - self.g) * .15, top)
            out[i: i + k] = y * np.linspace(min(self.g, top), g, len(y), dtype=np.float32)
            self.g = g
        return np.round(np.clip(out, -.98, .98) * 32767.0).astype(np.int16)


def take_problem(x, sr, text):
    """Why a finished take should not be used ("" = fine): speech models sometimes stop early, ramble or stall."""
    n = sr // 50
    k = len(x) // n
    if k < 5:
        return "empty"
    db = 20 * np.log10(np.sqrt(np.mean(x[: k * n].reshape(k, n) ** 2, axis=1)) + 1e-9)
    voiced = int((db > -45).sum()) * 0.02
    syl = max(1, len(re.findall(r"[aeiouy]+", text.lower())))
    if voiced < syl * 0.075:
        return "cut short (%.1f s for %d syllables)" % (voiced, syl)
    if voiced > 1.6 + syl * 0.42:
        return "rambling (%.1f s for %d syllables)" % (voiced, syl)
    if (db > -45).mean() < 0.35 and k > 100:
        return "mostly silence"
    return ""


class _Job:
    def __init__(self, hinstance=None):
        """A Windows job that kills the worker when this process ends in any way."""
        k = self.k = ctypes.WinDLL("kernel32", use_last_error=True)
        k.CreateJobObjectW.restype = ctypes.c_void_p
        k.SetInformationJobObject.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_void_p, ctypes.c_uint32]
        k.AssignProcessToJobObject.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
        k.TerminateJobObject.argtypes, k.CloseHandle.argtypes = [ctypes.c_void_p, ctypes.c_uint32], [ctypes.c_void_p]
        self.h = k.CreateJobObjectW(None, None)
        info = (ctypes.c_byte * 144)()                                  # JOBOBJECT_EXTENDED_LIMIT_INFORMATION (x64)
        ctypes.cast(ctypes.byref(info, 16), ctypes.POINTER(ctypes.c_uint32))[0] = 0x2000      # KILL_ON_JOB_CLOSE
        k.SetInformationJobObject(self.h, 9, info, 144)

    def add(self, proc):
        if not self.k.AssignProcessToJobObject(self.h, int(proc._handle)):
            log.warning("process not in job object (%d)", ctypes.get_last_error())

    def end(self):
        """Ends everything in it, also programs that were started by the first one."""
        h, self.h = self.h, None
        if h:
            self.k.TerminateJobObject(h, 1)
            self.k.CloseHandle(h)


class NeuralEngine:
    """Thread-safe. Lines are spoken one after another by the worker; a second synth_stream() may be opened while the
    first is still running (it then waits for its turn), e.g. to prepare the next sentence."""
    sample_rate = SAMPLE_RATE
    START_TIMEOUT = 60.0

    streams = True          # synth_stream(..., how) hands out sound while it is being made, evened out in loudness

    def __init__(self, tiers="auto", make_sapi=None, autostart=1.5):
        self.dir = voice_dir()
        if not self.dir:
            raise RuntimeError("voice engine not installed (see Status in the launcher)")
        self.tiers = TIERS.get(tiers, tiers).split(",")
        self.tiers_asked = list(self.tiers)
        self._tones = {}
        self._make_sapi = make_sapi
        self._sapi = None
        self._lock = threading.RLock()
        self._wlock = threading.Lock()
        self._proc = None
        self._streams = {}
        self._next = 0
        self._crashes = 0
        self._skipped = []
        self._closed = False
        self._job = None
        self._settled = threading.Event()      # ready, or given up
        self._state, self._error, self._info = "idle", "", {}
        self.last = {}                         # timing of the last finished line
        if autostart is not None:
            # not at once: a CONFIG that selects another engine usually follows within the first second
            t = threading.Timer(autostart, self.warmup)
            t.daemon = True
            t.start()

    # -- description
    @property
    def name(self):
        if self._state == "failed":
            return "sapi" if self._make_sapi else "none"
        return self._info.get("engine", {"kokoro": "kokoro", "breeze": "breeze"}.get(self.tiers[0], "qwen3"))

    def voices(self):
        return list(VOICES)

    def find_voice(self, wanted):
        w = str(wanted or "").replace("_", " ").strip().lower()
        return w if w in VOICES else None

    NOTES = {"breeze": "The acting voices are running on the graphics card.",
             "gpu": "Realistic voices are running on the graphics card, but the plainer second choice: the acting voices "
                    "could not start.",
             "gpu-small": "Realistic voices are running on the graphics card in the smaller version: there was not enough "
                          "free video memory for the full one.",
             "cpu": "Realistic voices are running on the processor in the smaller version, because the graphics card "
                    "could not be used.",
             "kokoro": "FALLBACK VOICES: the realistic voice engine could not start, so simpler voices without emotions "
                       "are used."}

    def notice(self):
        """One sentence for the player about which voices are used, and why when it is not the best one."""
        if self._state in ("idle", "loading"):
            return "Voices are loading."
        if self._state == "failed":
            return ("FALLBACK VOICES: old robotic Windows voices are used, because the voice engine could not run. " if
                    self._make_sapi else "NO VOICES: the voice engine could not run. ") + self._error
        why = "; ".join(self._info.get("skipped") or [])
        return self.NOTES.get(self._info.get("tier"), "") + (" (" + why + ")" if why else "")

    def status(self):
        """{"state": idle|loading|ready|failed|closed, "engine", "tier", "device": gpu|cpu, "vram_mb", "error",
        "degraded": True when these are not the realistic voices, "notice": sentence for the player, ...}"""
        s = {"state": self._state, "engine": self.name, "tier": self._info.get("tier", ""),
             "degraded": self._state == "failed" or self._info.get("tier", "breeze") != "breeze" and self.tiers_asked[0] == "breeze", "notice": self.notice(),
             "device": self._info.get("device", ""), "vram_mb": self._info.get("vram_mb") or 0, "error": self._error,
             "sample_rate": self.sample_rate, "restarts": self._crashes, "last": dict(self.last)}
        return s

    # -- process
    def warmup(self, wait=0):
        """Start loading in the background (about 2-4 s). wait > 0 blocks until ready or that many seconds passed.
        Returns True when the neural engine is ready."""
        with self._lock:
            if self._state == "idle" and not self._closed:
                self._spawn()
        if wait:
            self._settled.wait(wait)
        return self._state == "ready"

    def _spawn(self):
        self._state, self._error, self._info = "loading", "", {}
        self._settled.clear()
        logs = os.path.join(self.dir, "tmp")
        os.makedirs(logs, exist_ok=True)
        py = os.path.join(self.dir, "venv", "Scripts", "python.exe")
        env = dict(os.environ)
        for k in ("PYTHONHOME", "PYTHONPATH", "VIRTUAL_ENV", "__PYVENV_LAUNCHER__"):
            env.pop(k, None)
        env.update(PYTHONUTF8="1", TEMP=logs, TMP=logs)
        cmd = [py, "-u", os.path.join(self.dir, "voice_worker.py"), "--parent", str(os.getpid()),
               "--log", self._log_path(logs), "--tiers", ",".join(self.tiers)]
        try:
            p = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                 cwd=self.dir, env=env, creationflags=0x08000000)        # CREATE_NO_WINDOW
        except OSError as e:
            self._give_up("cannot start the voice worker: %s" % e)
            return
        self._proc = p
        try:
            self._job = self._job or _Job()
            self._job.add(p)
        except Exception as e:
            log.warning("job object: %s", e)
        threading.Thread(target=self._read, args=(p,), name="voice-reader", daemon=True).start()

    @staticmethod
    def _log_path(logs):
        """worker.log, or worker-<pid>.log while another sidecar's worker is writing that one."""
        path = os.path.join(logs, "worker.log")
        try:
            if os.path.exists(path):
                os.replace(path, os.path.join(logs, "worker-old.log"))     # fails while it is open
        except OSError:
            path = os.path.join(logs, "worker-%d.log" % os.getpid())
        return path

    def _give_up(self, why):
        self._state, self._error = "failed", why
        log.warning("neural voice unavailable: %s", why)
        self._settled.set()

    def _send(self, obj):
        p = self._proc
        with self._wlock:
            p.stdin.write(json.dumps(obj).encode("utf-8") + b"\n")
            p.stdin.flush()

    def _read(self, p):
        try:
            for line in iter(p.stdout.readline, b""):
                m = json.loads(line)
                k = m.get("t")
                if k == "audio":
                    data = p.stdout.read(m["n"])
                    if len(data) != m["n"]:
                        break
                    s = self._streams.get(m["id"])
                    if s:
                        s.put(np.frombuffer(data, "<i2"))
                elif k in ("done", "error"):
                    s = self._streams.pop(m["id"], None)
                    if k == "done":
                        self.last = {x: m[x] for x in ("ms", "first_ms", "samples")}
                    if s:
                        s.put(None if k == "done" else RuntimeError(m["error"]))
                elif k == "ready":
                    m["skipped"] = list(dict.fromkeys(self._skipped + (m.get("skipped") or [])))
                    self._info, self._state = m, "ready"
                    log.info("voice ready: %s (%s, %s MB video memory)%s", m["engine"], m["device"], m.get("vram_mb"),
                             "; skipped " + "; ".join(m["skipped"]) if m.get("skipped") else "")
                    self._settled.set()
                elif k == "failed":
                    self._give_up("; ".join(self._skipped + [m["error"]]))
                elif k == "skip":
                    self._skipped.append("%s: %s" % (m["tier"], m["error"]))
                    left = self.tiers[self.tiers.index(m["tier"]) + 1:]
                    with self._lock:
                        self._proc = None
                        if self._closed:
                            pass
                        elif left:
                            self.tiers = left
                            self._spawn()
                        else:
                            self._give_up(self._skipped[-1])
        except Exception as e:
            log.warning("voice worker pipe: %s", e)
        self._died(p)

    def _died(self, p):
        try:
            p.kill()
        except OSError:
            pass
        with self._lock:
            if self._proc is not p:
                return
            self._proc = None
            waiting = list(self._streams.values())
            self._streams.clear()
            if not self._closed and self._state != "failed":
                self._crashes += 1
                tier = self._info.get("tier")
                log.warning("voice worker died (%s, crash %d)", self._state, self._crashes)
                if self._crashes == 1:
                    self._spawn()
                else:
                    # a second crash: do not try that tier again
                    left = self.tiers[self.tiers.index(tier) + 1:] if tier in self.tiers else self.tiers[1:]
                    if left and self._crashes <= 4:
                        self.tiers = left
                        self._spawn()
                    else:
                        self._give_up("the voice worker keeps crashing (see voice/tmp/worker.log)")
        for s in waiting:
            s.put(ConnectionError("voice worker died"))

    # -- speech
    def synth_stream(self, text, speaker, mood="neutral", strength=1, cfg=None, cancel=None, how=""):
        """Generator of int16 mono chunks at self.sample_rate, the first one as early as possible. Leading silence is
        already cut, so sample 0 is the start of the voice. `how` is a free direction in English ("laughs", "whispers",
        "shouting, voice breaking"); it wins over mood and strength where the model can follow it. Yields nothing when the line holds nothing speakable.
        Ends promptly (without error) when `cancel` is set. Raises only if every engine fails.

        With tts.checkTakes (default on: the game plays whole files anyway) the line is finished first, a take that is
        obviously broken is spoken again, and only then it is yielded; the "first chunk" then takes as long as the whole
        line (about 0.5-1.2 s). Set it to false for live playback through StreamPlayer: first chunk after about 0.1 s,
        loudness evened out on the way, but no second take."""
        if (cfg or {}).get("tts", {}).get("checkTakes", False):
            x = self._checked(text, speaker, mood, strength, cfg, cancel, how)
            for k in range(0, len(x), 4800):
                if cancel and cancel.is_set():
                    return
                yield x[k: k + 4800]
            return
        live = LiveMaster(self.sample_rate)
        for x in self._live(text, speaker, mood, strength, cfg, cancel, how):
            yield live.feed(x)

    def _live(self, text, speaker, mood, strength, cfg, cancel, how=""):
        t = normalize_speech(text)
        if not t or (cancel and cancel.is_set()):
            return
        self.warmup()
        t0 = time.monotonic()
        while not self._settled.wait(0.02):
            if cancel and cancel.is_set():
                return
            if time.monotonic() - t0 > self.START_TIMEOUT:
                break
        got = False
        for attempt in range(2):
            if self._state != "ready":
                break
            try:
                for c in self._stream(t, speaker, mood, strength, cfg, cancel, how, normalize_speech(text, events=True)):
                    got = True
                    yield c
                return
            except (ConnectionError, OSError, RuntimeError) as e:
                log.warning("neural voice failed on a line: %s", e)
                if got:                      # part of the line was heard: do not repeat it in another voice
                    return
                self._settled.wait(15)
        yield from self._sapi_stream(t, speaker, mood, strength, cfg, cancel)

    def _stream(self, t, speaker, mood, strength, cfg, cancel, how="", tagged=""):
        q = queue.Queue()
        if isinstance(mood, int):
            mood = MOODS[mood] if 0 <= mood < len(MOODS) else "neutral"
        mood = str(mood or "neutral").lower()
        voice = pick_voice(cfg, speaker) if cfg else DEFAULT_VOICE.get(speaker, "marlowe")
        rate = int((cfg or {}).get("tts", {}).get("rate", 0) or 0)
        with self._lock:
            self._next += 1
            i = self._next
            self._streams[i] = q
        try:
            self._send({"op": "say", "id": i, "text": t, "tagged": tagged or t, "how": str(how or "")[:200], "voice": voice, "kokoro": VOICES[voice]["kokoro"],
                        "clauses": split_clauses(t), "mood": mood if mood in MOODS else "neutral",
                        "strength": max(0, min(3, int(strength))), "speed": 2.0 ** (rate / 14.0)})
            t0 = time.monotonic()
            while True:
                try:
                    x = q.get(timeout=0.02)
                except queue.Empty:
                    if cancel and cancel.is_set():
                        return
                    if self._proc is None or time.monotonic() - t0 > 40:
                        raise ConnectionError("voice worker does not answer")
                    continue
                t0 = time.monotonic()
                if cancel and cancel.is_set():
                    return
                if x is None:
                    return
                if isinstance(x, Exception):
                    raise x
                yield x
        finally:
            # also reached when the caller drops the generator early
            if self._streams.pop(i, None) is not None:
                try:
                    self._send({"op": "cancel", "id": i})
                except Exception:
                    pass

    def _sapi_stream(self, t, speaker, mood, strength, cfg, cancel):
        with self._lock:
            if self._sapi is None and self._make_sapi:
                self._sapi = self._make_sapi()
        if self._sapi is None:
            raise RuntimeError(self._error or "no voice engine")
        src = self._sapi.sample_rate
        a = [c for c in self._sapi.synth_stream(t, speaker, mood, strength, cfg, cancel)]
        if a:
            x = np.concatenate(a).astype(np.float32)
            x = np.clip(resample(x, src, self.sample_rate), -32768, 32767)
            for k in range(0, len(x), 4800):
                yield x[k: k + 4800].astype("<i2")

    def synth_line(self, text, speaker, mood="neutral", strength=1, cfg=None, cancel=None, rate=None, how=""):
        """The whole line as int16 mono at `rate` Hz (default: self.sample_rate). A take that is obviously broken (cut
        short, rambling, mostly silence) is spoken again, at most twice. Empty array when cancelled or unspeakable."""
        x = self._checked(text, speaker, mood, strength, cfg, cancel, how)
        if not rate or rate == self.sample_rate or not len(x):
            return x
        return np.clip(np.round(resample(x, self.sample_rate, rate)), -32768, 32767).astype(np.int16)

    def _checked(self, text, speaker, mood, strength, cfg, cancel, how=""):
        said = normalize_speech(text)
        best, best_err = np.zeros(0, np.int16), None
        for attempt in range(3):
            a = list(self._live(text, speaker, mood, strength, cfg, cancel, how))
            if cancel and cancel.is_set():
                return np.zeros(0, np.int16)
            if not a:
                break
            x = np.concatenate(a)
            err = take_problem(x.astype(np.float32) / 32768.0, self.sample_rate, said)
            if best_err is None or not err or (best_err.startswith("cut") and len(x) > len(best)):
                best, best_err = x, err
            if not err:
                break
            log.info("take %d of %r: %s", attempt + 1, said[:60], err)
        if self._state == "ready" and len(best):
            y = master(best.astype(np.float32) / 32768.0, self.sample_rate, self._tone(pick_voice(cfg, speaker) if cfg else DEFAULT_VOICE.get(speaker)))
            best = np.round(y * 32767.0).astype(np.int16)
        return best

    def _tone(self, voice):
        """Tone colour of the voice's reference clip."""
        if voice not in self._tones:
            t = None
            try:
                with wave.open(os.path.join(self.dir, "voices", "%s.wav" % voice), "rb") as w:
                    t = tone(np.frombuffer(w.readframes(w.getnframes()), "<i2").astype(np.float32) / 32768.0, w.getframerate())
            except (OSError, wave.Error, EOFError):
                pass
            self._tones[voice] = t
        return self._tones[voice]

    def synth(self, text, speaker, cfg, out_path, mood="neutral", strength=1, cancel=None, rate=None, how=""):
        """Whole line into a 16-bit mono WAV; returns the duration in ms. rate: samples per second of the file, default
        tts.wavRate (22050, what the game engine plays). tts.volume is applied, as SAPI does."""
        rate = int(rate or cfg["tts"].get("wavRate") or 22050)
        x = self.synth_line(text, speaker, mood, strength, cfg, cancel, rate, how)
        if not len(x):
            x = np.zeros(rate // 10, np.int16)
        vol = max(0, min(100, int(cfg["tts"].get("volume", 100)))) / 100.0
        if vol != 1.0:
            x = (x * vol).astype(np.int16)
        with wave.open(out_path, "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(rate)
            w.writeframes(x.astype("<i2").tobytes())
        return int(round(len(x) * 1000.0 / rate))

    def close(self):
        with self._lock:
            self._closed = True
            p, self._proc = self._proc, None
            self._state = "closed"
            waiting = list(self._streams.values())
            self._streams.clear()
            self._settled.set()
        for s in waiting:
            s.put(None)
        if p:
            try:
                p.stdin.close()
                p.wait(0.5)
            except Exception:
                pass
            try:
                p.kill()
            except OSError:
                pass
        if self._sapi:
            self._sapi.close()
