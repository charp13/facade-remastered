"""ElevenLabs voices (https://elevenlabs.io/docs). The key is encrypted by Windows for this user, like DeepSeek's, and never logged."""
import http.client
import json
import os
import re
import ssl
import threading
import time

import numpy as np

HOST = "api.elevenlabs.io"


def key_file():
    return os.path.join(os.environ.get("LOCALAPPDATA") or os.path.expanduser("~"), "FacadeRemastered", "elevenlabs.key")


def load_key():
    k = (os.environ.get("ELEVENLABS_API_KEY") or "").strip()
    if k:
        return k
    try:
        import win32crypt
        with open(key_file(), "rb") as f:
            return win32crypt.CryptUnprotectData(f.read(), None, None, None, 0)[1].decode("utf-8").strip()
    except Exception:
        return ""


def save_key(key):
    import win32crypt
    p = key_file()
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "wb") as f:
        f.write(win32crypt.CryptProtectData(key.strip().encode("utf-8"), "Facade Remastered", None, None, None, 0))


def connect(timeout=15):
    return http.client.HTTPSConnection(HOST, 443, timeout=timeout, context=ssl.create_default_context())


def call(method, path, body=None, key=None, conn=None):
    """(status, bytes)"""
    c = conn or connect(60)
    h = {"xi-api-key": key or load_key(), "Accept": "*/*"}
    if body is not None:
        h["Content-Type"] = "application/json"
        body = json.dumps(body).encode("utf-8")
    c.request(method, path, body, h)
    r = c.getresponse()
    d = r.read()
    if conn is None:
        c.close()
    return r.status, d


# ---------------------------------------------------------------------------------------------------- live voices
class ElevenError(Exception):
    """status 0 = network. `over` = no more speech from ElevenLabs tonight (credits, key); `voice` = only this voice cannot speak."""

    def __init__(self, msg, status=0, over=False, voice=False):
        self.voice = voice
        super().__init__(msg)
        self.status, self.over = status, over


# id -> who it is offered for, name, description. The launcher reads this table with a regular expression: one voice per line, this order.
# Voices of the ElevenLabs Voice Library. The older default voices (Laura, Eric, Sarah ...) end on 2026-12-31; these are the successors ElevenLabs names.
# Free accounts may not use library voices through the API: then the game says so and asks (paid_plan_required).
VOICES = {
    "WQP7cQUF5aAS6Axh5yaa": {"who": "grace", "name": "Elara", "about": "crisp and clear"},
    "OZ0L6eISlOejga3XjDFt": {"who": "grace", "name": "Talia", "about": "warm and soft"},
    "g7LVvkPWALzPxOQbF6OE": {"who": "grace", "name": "Jade", "about": "upbeat and natural"},
    "QtY3JBOUKEB5xzrRfOKc": {"who": "grace", "name": "Maisie", "about": "friendly and casual"},
    "l7kNoIfnJKPg7779LI2t": {"who": "trip", "name": "Eddie", "about": "natural and helpful"},
    "AaOhDHYJ1XLZk74lXhdE": {"who": "trip", "name": "Caleb", "about": "calm and trustworthy"},
    "7QN34D2r3hCNwbOYIeK0": {"who": "trip", "name": "Warren", "about": "effortless and cool"},
    "ktkP7Nsj67dw2zcplQYt": {"who": "trip", "name": "Lawrence", "about": "bright and informative"},
    "gOupLcAkjEnguROwi4oS": {"who": "trip", "name": "Darian", "about": "warm and grounded"},
}
DEFAULT = {"grace": "WQP7cQUF5aAS6Axh5yaa", "trip": "l7kNoIfnJKPg7779LI2t"}      # Elara, Eddie
HOW = {"happy": ("", "warmly", "cheerful", "laughing"), "angry": ("", "annoyed", "angry", "shouting"), "anxious": ("", "nervous", "nervous, fast", "panicking"),
       "hurt": ("", "quietly", "hurt", "voice breaking"), "rejected": ("", "quietly", "hurt", "voice breaking"), "impatient": ("", "impatient", "exasperated", "snapping")}


class ElevenVoices:
    """One line -> int16 mono at 24 kHz. Requests run one after the other (the free plan allows two at a time)."""
    name = "elevenlabs"
    sample_rate = 24000

    def __init__(self):
        self.key, self.conn, self.used_at, self.chars, self.lock = load_key(), None, 0.0, 0, threading.Lock()
        self.over = "" if self.key else "no ElevenLabs key is stored"
        self.mute = {}              # voice id -> why this one cannot speak (unknown, needs a paid plan)

    def direction(self, mood, strength, how):
        if how:
            return how
        return HOW.get(mood, ("",) * 4)[max(0, min(3, int(strength)))]

    def speak(self, text, who, mood, strength, how, cfg, cancel=None):
        if self.over:
            raise ElevenError(self.over, over=True)
        t = cfg.get("tts", {})
        voice = str(t.get("eleven" + who.capitalize()) or DEFAULT[who])
        if voice in self.mute:
            raise ElevenError(self.mute[voice], over=True, voice=True)
        d = self.direction(mood, strength, how)
        body = json.dumps({"text": "[%s] %s" % (d, text) if d else text, "model_id": t.get("elevenModel") or "eleven_v4_turbo"}).encode("utf-8")
        with self.lock:
            for attempt in range(3):
                if cancel and cancel.is_set():
                    return None
                fresh = self.conn is None or time.monotonic() - self.used_at > 50
                try:
                    if fresh:
                        self._drop()
                        self.conn = connect(12)
                    self.conn.request("POST", "/v1/text-to-speech/%s/stream?output_format=pcm_24000" % voice, body,
                                      {"xi-api-key": self.key, "Content-Type": "application/json", "Accept": "*/*"})
                    r = self.conn.getresponse()
                    data = r.read()
                    self.used_at = time.monotonic()
                except (OSError, http.client.HTTPException) as e:
                    self._drop()
                    if attempt == 2 or fresh and attempt:
                        raise ElevenError("ElevenLabs could not be reached (%s)" % type(e).__name__)
                    continue
                if r.status == 200:
                    self.chars += len(text)
                    return np.frombuffer(data[:len(data) // 2 * 2], dtype="<i2")
                try:
                    det = json.loads(data).get("detail") or {}
                except ValueError:
                    det = {}
                code = str(det.get("code") or det.get("status") or "") if isinstance(det, dict) else ""
                if r.status == 429 and "concurrent" in code or r.status >= 500:
                    time.sleep(0.4 * (attempt + 1))
                    continue
                over = r.status in (401, 402, 403, 404) or "quota" in code
                why = {"quota_exceeded": "the ElevenLabs credits for this month are used up", "paid_plan_required": "this ElevenLabs voice needs a paid plan",
                       "missing_permissions": "ElevenLabs does not let this key speak", "voice_not_found": "ElevenLabs does not know this voice"}.get(
                    code, "ElevenLabs does not accept the key" if r.status == 401 else "ElevenLabs refused (%d %s)" % (r.status, code))
                one = code in ("voice_not_found", "paid_plan_required") or r.status == 404
                if one:
                    self.mute[voice] = why
                elif over:
                    self.over = why
                raise ElevenError(why, r.status, over, one)
        raise ElevenError("ElevenLabs is busy", 429)

    def live(self, text, who, mood, strength, how, cfg, cancel=None):
        """The same as speak(), but the sound can be played while the rest of it is still on its way (slots.LiveLine)."""
        from .slots import LiveLine
        t = cfg.get("tts", {})
        if self.over or str(t.get("eleven" + who.capitalize()) or DEFAULT[who]) in self.mute:
            return None
        d = self.direction(mood, strength, how)
        body = json.dumps({"text": "[%s] %s" % (d, text) if d else text, "model_id": t.get("elevenModel") or "eleven_v4_turbo"}).encode("utf-8")
        line = LiveLine(self.sample_rate)

        def run():
            with self.lock:
                try:
                    for attempt in range(2):
                        if cancel and cancel.is_set():
                            return line.end()
                        fresh = self.conn is None or time.monotonic() - self.used_at > 50
                        if fresh:
                            self._drop()
                            self.conn = connect(8)
                        try:
                            self.conn.request("POST", "/v1/text-to-speech/%s/stream?output_format=pcm_24000" % (t.get("eleven" + who.capitalize()) or DEFAULT[who]), body,
                                              {"xi-api-key": self.key, "Content-Type": "application/json", "Accept": "*/*"})
                            r = self.conn.getresponse()
                            break
                        except (OSError, http.client.HTTPException):
                            self._drop()
                            if fresh or attempt:
                                raise
                    if r.status != 200:
                        r.read()
                        self.used_at = time.monotonic()
                        return line.end("ElevenLabs refused (%d)" % r.status)      # speak() finds out why
                    odd = b""
                    while True:
                        x = r.read1(16384)
                        if not x:
                            break
                        x = odd + x
                        n = len(x) // 2 * 2
                        odd = x[n:]
                        line.feed(np.frombuffer(x[:n], dtype="<i2"))
                    self.used_at = time.monotonic()
                    self.chars += len(text)
                    line.end()
                except Exception as e:
                    self._drop()
                    line.end("ElevenLabs: %s" % type(e).__name__)
        threading.Thread(target=run, name="eleven-live", daemon=True).start()
        return line

    def _drop(self):
        if self.conn:
            try:
                self.conn.close()
            except Exception:
                pass
            self.conn = None


class ElevenEngine(ElevenVoices):
    """The same voices behind the interface of the other engines (tts.py)."""
    streams = False
    reason = ""

    def voices(self):
        return list(VOICES)

    def find_voice(self, wanted):
        w = str(wanted or "").strip()
        return w if re.fullmatch(r"[A-Za-z0-9]{15,40}", w) else None

    def warmup(self, wait=0):
        return True

    def status(self):
        return {"state": "failed" if self.over else "ready", "engine": self.name, "tier": self.name, "device": "", "vram_mb": 0, "error": self.over, "sample_rate": self.sample_rate, "degraded": False, "notice": ""}

    def synth_stream(self, text, speaker, mood="neutral", strength=1, cfg=None, cancel=None, how=""):
        x = self.speak(text, speaker, mood, strength, how, cfg or {}, cancel)
        if x is not None:
            yield x

    def synth(self, text, speaker, cfg, out_path, mood="neutral", strength=1, cancel=None, rate=None, how=""):
        from .slots import RATE, level, resample, write_wav
        x = self.speak(text, speaker, mood, strength, how, cfg, cancel)
        x = np.zeros(RATE // 10, np.int16) if x is None or not len(x) else level(x, self.sample_rate)
        x = resample(x, self.sample_rate) if len(x) > RATE // 10 else x
        write_wav(out_path, (x * (max(0, min(100, int(cfg["tts"].get("volume", 100)))) / 100.0)).astype(np.int16))
        return int(len(x) * 1000 / RATE)

    def close(self):
        self._drop()
