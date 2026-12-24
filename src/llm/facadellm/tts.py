"""Text-to-speech, mouth envelope and audio playback for generated answers.

Engine interface (NeuralEngine in tts_neural.py, SapiEngine, NullEngine; notes/voice.md):

    class Engine:
        name: str                                  # token reported in READY/STATUS (tts=<name>)
        sample_rate: int                           # of synth_stream chunks
        def voices(self) -> list[str]              # voice names that CONFIG tts.grace / tts.trip may hold
        def find_voice(self, wanted) -> str|None
        def synth(self, text, speaker, cfg, out_path, mood="neutral", strength=1, cancel=None, rate=None, how="") -> int
                                                   # writes a 16-bit mono PCM WAV, returns its duration in ms
        def synth_stream(self, text, speaker, mood, strength, cfg, cancel, how)   # generator of int16 mono chunks
                                                   # how: free direction, "whispers"; wins over mood and strength
        def warmup(self, wait=0) -> bool           # start loading; True when ready
        def status(self) -> dict                   # state, engine, device, vram_mb, error, degraded, notice
        def close(self)

`make_engine(cfg)` picks the engine from CONFIG tts.engine:
    auto      acting voices (Breeze TTS 2), else Qwen3-TTS (graphics card, processor), else Kokoro, else SAPI;
              status() says which
    breeze | qwen3 | qwen3-cpu | kokoro   only that engine (SAPI if it cannot run)      sapi | none
Playback while a line is still being made: StreamPlayer and MouthTracker (tts_stream.py), re-exported here.
"""
import logging
import os
import queue
import threading
import time
import wave
from xml.sax.saxutils import escape

import numpy as np

from .tts_neural import MOODS, VOICES as NEURAL_VOICES, NeuralEngine, installed as neural_installed  # noqa: F401
from .tts_stream import MouthTracker, Room, StreamPlayer, resample  # noqa: F401
from .tts_text import normalize_speech  # noqa: F401

log = logging.getLogger("facade-llm")

SAPI_VOICE = {"grace": "Microsoft Zira Desktop", "trip": "Microsoft David Desktop"}
NEURAL_ENGINES = ("auto", "breeze", "qwen3", "qwen3-cpu", "kokoro")


class TtsError(Exception):
    pass


# ------------------------------------------------------------------------------------------------------------- SAPI
class SapiEngine:
    """Windows SAPI 5 via pywin32 (SAPI.SpVoice -> SAPI.SpFileStream). All COM work runs on one thread."""
    name = "sapi"
    sample_rate = 22050
    SAFT22kHz16BitMono = 22
    SSFMCreateForWrite = 3
    SVSFIsXML = 8

    def __init__(self):
        self._q = queue.Queue()
        self._voices = []
        self._ready = threading.Event()
        self._error = None
        self._t = threading.Thread(target=self._run, name="sapi", daemon=True)
        self._t.start()
        self._ready.wait(10)
        if self._error:
            raise TtsError(self._error)

    def _run(self):
        try:
            import pythoncom
            import win32com.client
            pythoncom.CoInitialize()
            self._wc = win32com.client
            self._voice = win32com.client.Dispatch("SAPI.SpVoice")
            toks = self._voice.GetVoices()
            self._tokens = {}
            for i in range(toks.Count):
                t = toks.Item(i)
                try:
                    name = t.GetAttribute("Name")
                except Exception:
                    name = t.GetDescription().split(" - ")[0]
                self._tokens[name] = t
                self._voices.append(name)
        except Exception as e:
            self._error = "SAPI init failed: %s" % e
            self._ready.set()
            return
        self._ready.set()
        while True:
            job = self._q.get()
            if job is None:
                break
            fn, done = job
            try:
                done["result"] = fn()
            except Exception as e:
                done["error"] = e
            done["event"].set()

    def _call(self, fn, timeout=20):
        done = {"event": threading.Event()}
        self._q.put((fn, done))
        if not done["event"].wait(timeout):
            raise TtsError("SAPI timeout")
        if "error" in done:
            raise TtsError("SAPI: %s" % done["error"])
        return done.get("result")

    def voices(self):
        return list(self._voices)

    def warmup(self, wait=0):
        return True

    def status(self):
        return {"state": "ready", "engine": "sapi", "tier": "sapi", "device": "cpu", "vram_mb": 0, "error": "",
                "sample_rate": self.sample_rate, "degraded": True,
                "notice": "FALLBACK VOICES: old robotic Windows voices are used" + (self.why or ".")}

    why = ""            # set by make_engine when SAPI was not what the settings asked for

    def find_voice(self, wanted):
        w = (wanted or "").replace("_", " ").strip().lower()
        if w in NEURAL_VOICES:                      # a neural voice name: use the Windows voice of that character
            w = SAPI_VOICE[NEURAL_VOICES[w]["who"]].lower()
        for n in self._voices:
            if n.lower() == w:
                return n
        for n in self._voices:
            if w and (n.lower().startswith(w) or w in n.lower()):
                return n
        return None

    def synth_stream(self, text, speaker, mood="neutral", strength=1, cfg=None, cancel=None, how=""):
        """SAPI cannot stream or act: speaks the whole line, then yields it."""
        import tempfile
        from . import config
        if not normalize_speech(text):
            return
        cfg = cfg or config.DEFAULTS
        fd, path = tempfile.mkstemp(suffix=".wav", prefix="sapi-")
        os.close(fd)
        try:
            self.synth(text, speaker, {"tts": dict(cfg["tts"], volume=100)}, path)
            trim_silence(path)
            a, _ = read_wav_mono(path)
        finally:
            try:
                os.remove(path)
            except OSError:
                pass
        for i in range(0, len(a), 4410):
            if cancel and cancel.is_set():
                return
            yield (a[i:i + 4410] * 32767).astype(np.int16)

    def synth(self, text, speaker, cfg, out_path, mood="neutral", strength=1, cancel=None, rate=None, how=""):
        text = normalize_speech(text) or "."
        t = cfg["tts"]
        vname = self.find_voice(t.get(speaker))
        pitch = int((t.get("pitch") or {}).get(speaker, 0))
        rate, volume = int(t.get("rate", 0)), int(t.get("volume", 100))

        def job():
            wc = self._wc
            stream = wc.Dispatch("SAPI.SpFileStream")
            fmt = wc.Dispatch("SAPI.SpAudioFormat")
            fmt.Type = self.SAFT22kHz16BitMono
            stream.Format = fmt
            stream.Open(out_path, self.SSFMCreateForWrite, False)
            try:
                v = self._voice
                if vname:
                    v.Voice = self._tokens[vname]
                v.Rate = rate
                v.Volume = volume
                v.AudioOutputStream = stream
                xml = '<pitch absmiddle="%d">%s</pitch>' % (max(-10, min(10, pitch)), escape(text))
                v.Speak(xml, self.SVSFIsXML)
            finally:
                stream.Close()
                try:
                    self._voice.AudioOutputStream = None
                except Exception:
                    pass
            return vname

        used = self._call(job)
        if not used:
            log.warning("voice %r not installed; used the default SAPI voice", t.get(speaker))
        return wav_duration_ms(out_path)

    def close(self):
        self._q.put(None)


class NullEngine:
    name = "none"
    sample_rate = 22050

    def __init__(self, reason="disabled"):
        self.reason = reason

    def find_voice(self, wanted):
        return None

    def voices(self):
        return []

    def synth(self, text, speaker, cfg, out_path, mood="neutral", strength=1, cancel=None, rate=None, how=""):
        raise TtsError("tts disabled")

    def synth_stream(self, text, speaker, mood="neutral", strength=1, cfg=None, cancel=None, how=""):
        raise TtsError("tts disabled")

    def warmup(self, wait=0):
        return False

    def status(self):
        return {"state": "failed", "engine": "none", "tier": "", "device": "", "vram_mb": 0, "error": self.reason,
                "sample_rate": self.sample_rate, "degraded": True,
                "notice": "Voices are switched off." if self.reason == "disabled" else
                          "NO VOICES: no speech engine could be started (%s)." % self.reason}

    def close(self):
        pass


def integrity_level():
    """'low' | 'medium' | 'high' | 'system' | '?' for this process (Windows mandatory integrity level)."""
    try:
        import ctypes
        from ctypes import wintypes
        adv = ctypes.WinDLL("advapi32", use_last_error=True)
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.GetCurrentProcess.restype = wintypes.HANDLE
        k32.CloseHandle.argtypes = [wintypes.HANDLE]
        adv.OpenProcessToken.argtypes = [wintypes.HANDLE, wintypes.DWORD, ctypes.POINTER(wintypes.HANDLE)]
        adv.GetTokenInformation.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD,
                                            ctypes.POINTER(wintypes.DWORD)]
        adv.GetSidSubAuthorityCount.argtypes = [ctypes.c_void_p]
        adv.GetSidSubAuthorityCount.restype = ctypes.POINTER(ctypes.c_ubyte)
        adv.GetSidSubAuthority.argtypes = [ctypes.c_void_p, wintypes.DWORD]
        adv.GetSidSubAuthority.restype = ctypes.POINTER(wintypes.DWORD)
        tok = wintypes.HANDLE()
        if not adv.OpenProcessToken(k32.GetCurrentProcess(), 0x0008, ctypes.byref(tok)):  # TOKEN_QUERY
            return "?"
        size = wintypes.DWORD()
        adv.GetTokenInformation(tok, 25, None, 0, ctypes.byref(size))  # TokenIntegrityLevel
        buf = ctypes.create_string_buffer(size.value)
        if not adv.GetTokenInformation(tok, 25, buf, size, ctypes.byref(size)):
            k32.CloseHandle(tok)
            return "?"
        psid = ctypes.cast(buf, ctypes.POINTER(ctypes.c_void_p))[0]
        n = adv.GetSidSubAuthorityCount(psid)[0]
        rid = adv.GetSidSubAuthority(psid, n - 1)[0]
        k32.CloseHandle(tok)
        if rid < 0x2000:
            return "low"
        if rid < 0x3000:
            return "medium"
        if rid < 0x4000:
            return "high"
        return "system"
    except Exception:
        return "?"


def make_engine(cfg, probe_dir=None):
    """Create the configured engine. Neural engines start loading by themselves in the background (warmup() starts it at
    once); make_engine does not wait for them. SAPI is probed when probe_dir is given: Windows speech fails at Low
    integrity (it needs write access to HKCU/AppData speech data), and then a NullEngine with a reason is returned."""
    eng = str(cfg["tts"].get("engine", "auto")).lower()
    if eng == "none":
        return NullEngine("disabled")
    why = ""
    if eng in NEURAL_ENGINES:
        try:
            if not neural_installed():
                raise TtsError("the voice engine is not installed (see Status in the launcher)")

            def sapi():
                e = _make_sapi(cfg, probe_dir)
                return e if e.name == "sapi" else None
            return NeuralEngine(eng, make_sapi=sapi)
        except Exception as ex:
            why = ": %s." % str(ex).rstrip(".")
            log.warning("neural voices unavailable, falling back to SAPI%s", why)
    e = _make_sapi(cfg, probe_dir)
    if e.name == "sapi":
        e.why = why
    return e


def _make_sapi(cfg, probe_dir):
    try:
        e = SapiEngine()
    except Exception as ex:
        log.warning("SAPI unavailable: %s", ex)
        return NullEngine("sapi-init")
    if probe_dir:
        path = os.path.join(probe_dir, "probe.wav")
        t0 = time.monotonic()
        try:
            e.synth("ok", "grace", cfg, path)
            log.info("tts probe ok (%d ms)", (time.monotonic() - t0) * 1000)
        except Exception as ex:
            il = integrity_level()
            reason = "tts-low-integrity" if il == "low" else "tts-failed"
            log.warning("tts probe failed at %s integrity: %s", il, ex)
            e.close()
            return NullEngine(reason)
        finally:
            try:
                os.remove(path)
            except OSError:
                pass
    return e


# --------------------------------------------------------------------------------------------------------- analysis
def wav_duration_ms(path):
    with wave.open(path, "rb") as w:
        return int(round(w.getnframes() * 1000.0 / w.getframerate()))


def read_wav_mono(path):
    with wave.open(path, "rb") as w:
        sr, ch, sw, n = w.getframerate(), w.getnchannels(), w.getsampwidth(), w.getnframes()
        raw = w.readframes(n)
    if sw != 2:
        raise TtsError("only 16-bit PCM supported (got %d bytes/sample)" % sw)
    a = np.frombuffer(raw, dtype="<i2").astype(np.float32) / 32768.0
    if ch > 1:
        a = a.reshape(-1, ch).mean(axis=1)
    return a, sr


def write_silence(text, path, rate=22050):
    """Subtitles only: a silent file as long as the line would take. Returns its duration in ms."""
    from .slots import estimate_ms
    ms = estimate_ms(text)
    with wave.open(path, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(bytes(2 * int(rate * ms / 1000)))
    return ms


def trim_silence(path, gate_db=-45.0, keep_ms=80):
    """Cut leading/trailing silence (SAPI pads lines) so durMs matches the audible speech. Rewrites the file as
    16-bit mono at the same rate. Returns the new duration in ms."""
    a, sr = read_wav_mono(path)
    if not len(a):
        return 0
    n = max(1, int(sr * 0.01))
    frames = len(a) // n
    if frames < 3:
        return wav_duration_ms(path)
    rms = np.sqrt(np.mean(a[: frames * n].reshape(frames, n) ** 2, axis=1))
    loud = np.nonzero(20.0 * np.log10(rms + 1e-9) > gate_db)[0]
    if not loud.size:
        return wav_duration_ms(path)
    keep = int(keep_ms / 10)
    s = max(0, (int(loud[0]) - keep) * n)
    e = min(len(a), (int(loud[-1]) + 1 + keep) * n)
    pcm = np.clip(a[s:e] * 32768.0, -32768, 32767).astype("<i2").tobytes()
    with wave.open(path, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes(pcm)
    return int(round((e - s) * 1000.0 / sr))


def mouth_levels(path, frame_ms=50, gate_db=-42.0):
    """Mouth-open level 0-9 per frame_ms frame: RMS -> dB, noise gate, normalise to the line's loud frames, smooth
    (fast attack, slower release), last frame closed."""
    a, sr = read_wav_mono(path)
    n = max(1, int(sr * frame_ms / 1000))
    frames = int(np.ceil(len(a) / n)) if len(a) else 0
    if frames == 0:
        return []
    pad = np.zeros(frames * n, dtype=np.float32)
    pad[: len(a)] = a
    rms = np.sqrt(np.mean(pad.reshape(frames, n) ** 2, axis=1))
    db = 20.0 * np.log10(rms + 1e-9)
    voiced = db[db > gate_db]
    ref = float(np.percentile(voiced, 90)) if voiced.size else gate_db + 30.0
    ref = max(ref, gate_db + 12.0)
    x = np.clip((db - gate_db) / (ref - gate_db), 0.0, 1.0)
    x[db <= gate_db] = 0.0
    out = []
    prev = 0.0
    for v in x:
        v = float(v)
        prev = 0.7 * v + 0.3 * prev if v >= prev else 0.5 * v + 0.5 * prev
        out.append(int(round(min(1.0, prev) * 9)))
    out[-1] = 0
    return out


# --------------------------------------------------------------------------------------------------------- playback
class AudioPlayer:
    """One sound at a time (winsound, asynchronous). on_done(id) fires when the clip's duration has elapsed or it was
    stopped."""

    def __init__(self):
        import winsound
        self._ws = winsound
        self._lock = threading.Lock()
        self._current = None   # (id, Event)

    def play(self, rid, path, dur_ms, on_done):
        ws = self._ws
        with self._lock:
            self._stop_locked()
            ev = threading.Event()
            self._current = (rid, ev)
            ws.PlaySound(path, ws.SND_FILENAME | ws.SND_ASYNC | ws.SND_NODEFAULT)
        t0 = time.monotonic()

        def wait():
            stopped = ev.wait(dur_ms / 1000.0 + 0.05)
            with self._lock:
                if self._current and self._current[0] == rid:
                    self._current = None
            on_done(rid, stopped, int((time.monotonic() - t0) * 1000))

        threading.Thread(target=wait, name="play-%d" % rid, daemon=True).start()

    def _stop_locked(self):
        if self._current:
            self._ws.PlaySound(None, 0)  # stops any sound this process is playing
            self._current[1].set()
            self._current = None

    def stop(self, rid=None):
        with self._lock:
            if self._current and (rid is None or self._current[0] == rid):
                self._stop_locked()
                return True
        return False
