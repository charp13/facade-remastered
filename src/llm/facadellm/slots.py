"""Voice slots: which 2005 dialogue script plays the next generated line, and writing its WAV (remaster_spec §2).

slots.json: {"soundsDir": abs, "grace": [{"script","file","ms"}, ...], "trip": [...]}. `ms` = how long the mouth moves, so
the free slot whose `ms` is closest to the clip wins. A slot that is queued or playing is never written. WAVs are 22050 Hz
mono 16-bit PCM (the extra key "silence" is Java's own), written to a temp name in the same folder and moved into place with os.replace.
"""
import json
import logging
import os
import re
import threading
import time
import wave

import numpy as np

log = logging.getLogger("facade-llm")

RATE = 22050
CHARS = ("grace", "trip")
# In the place of these scripts the engine plays the recording of 2005 in which the guest's name is said, whoever pushes them (notes/native_api.md 2.1).
# They have no recording of their own, so util/build_slots.py takes three of Trip's.
SAY_THE_NAME = {"grace": range(198, 206), "trip": range(303, 311)}


class Slot:
    __slots__ = ("char", "script", "path", "ms", "busy", "used", "since")

    def __init__(self, char, script, path, ms):
        self.char, self.script, self.path, self.ms = char, int(script), path, int(ms)
        self.busy = False       # reserved, queued or playing
        self.used = 0           # how often it was used (ties go to the least used)
        self.since = 0.0        # when it was reserved


class SlotPool:
    """Thread-safe. acquire(char, ms) -> Slot or None; release(slot); quarantine(slot, until): a slot whose fate is unknown
    (Java never answered) stays reserved until then."""

    def __init__(self, data, now=time.monotonic):
        self.now = now
        self.lock = threading.Lock()
        self.freed = threading.Condition(self.lock)
        root = data.get("soundsDir") or ""
        self.slots = {c: [Slot(c, s["script"], os.path.join(root, *str(s["file"]).split("/")), s.get("ms", 2500))
                          for s in data.get(c, []) if int(s["script"]) not in SAY_THE_NAME[c]] for c in CHARS}
        self._quarantine = []   # (until, slot)

    @classmethod
    def load(cls, path, now=time.monotonic):
        with open(path, encoding="utf-8") as f:
            return cls(json.load(f), now)

    def _sweep(self):
        t = self.now()
        keep = []
        for until, s in self._quarantine:
            if t >= until:
                s.busy = False
            else:
                keep.append((until, s))
        self._quarantine = keep

    def free_count(self, char):
        with self.lock:
            self._sweep()
            return sum(1 for s in self.slots[char] if not s.busy)

    def acquire(self, char, ms):
        with self.lock:
            self._sweep()
            free = [s for s in self.slots[char] if not s.busy]
            if not free:
                return None
            # a mouth that stops a little early looks worse than one that closes a little late
            best = min(free, key=lambda s: (round(abs(s.ms - ms) * (1.3 if s.ms < ms else 1.0) / 120.0), s.used))
            best.busy = True
            best.used += 1
            best.since = self.now()
            return best

    def release(self, slot):
        if slot is None:
            return
        with self.freed:
            slot.busy = False
            self._quarantine = [(u, s) for u, s in self._quarantine if s is not slot]
            self.freed.notify_all()

    def quarantine(self, slot, seconds):
        if slot is None:
            return
        with self.lock:
            self._quarantine.append((self.now() + seconds, slot))

    def release_all(self):
        with self.freed:
            for c in CHARS:
                for s in self.slots[c]:
                    s.busy = False
            self._quarantine = []
            self.freed.notify_all()

    def cleanup(self):
        """Remove temp files a killed sidecar may have left next to the slots."""
        for d in {os.path.dirname(s.path) for c in CHARS for s in self.slots[c]}:
            try:
                for f in os.listdir(d):
                    if f.startswith("_live_") and f.endswith(".tmp"):
                        os.remove(os.path.join(d, f))
            except OSError:
                pass


# ------------------------------------------------------------------------------------------------------------- audio
def resample(pcm, src, dst=RATE):
    """int16 mono -> int16 mono at dst Hz (windowed-sinc through FFT; clips are short)."""
    pcm = np.asarray(pcm)
    if src == dst or not len(pcm):
        return pcm.astype(np.int16)
    x = pcm.astype(np.float64)
    pad = int(src * 0.05)
    x = np.concatenate([np.zeros(pad), x, np.zeros(pad)])
    n = len(x)
    m = int(round(n * dst / float(src)))
    X = np.fft.rfft(x)
    k = min(n, m) // 2 + 1
    Y = np.zeros(m // 2 + 1, dtype=complex)
    Y[:k] = X[:k]
    edge = max(1, int(k * 0.04))        # soft edge below the new Nyquist
    if dst < src:
        Y[k - edge:k] *= 0.5 * (1 + np.cos(np.linspace(0, np.pi, edge)))
    y = np.fft.irfft(Y, m) * (m / float(n))
    a = int(round(pad * dst / float(src)))
    y = y[a:a + int(round(len(pcm) * dst / float(src)))]
    return np.clip(np.round(y), -32768, 32767).astype(np.int16)


def trim(pcm, rate, gate_db=-46.0, keep_ms=60, tail_ms=90):
    """Cut leading and trailing silence, then fade the edges so a slot never clicks."""
    a = np.asarray(pcm, dtype=np.float32) / 32768.0
    n = max(1, int(rate * 0.01))
    frames = len(a) // n
    if frames < 3:
        return np.asarray(pcm, dtype=np.int16)
    rms = np.sqrt(np.mean(a[:frames * n].reshape(frames, n) ** 2, axis=1))
    loud = np.nonzero(20.0 * np.log10(rms + 1e-9) > gate_db)[0]
    if not loud.size:
        return np.asarray(pcm, dtype=np.int16)
    s = max(0, int(loud[0]) - keep_ms // 10) * n
    e = min(len(a), (int(loud[-1]) + 1 + tail_ms // 10) * n)
    out = a[s:e].copy()
    f = min(len(out) // 4, int(rate * 0.008))
    if f > 1:
        ramp = np.linspace(0.0, 1.0, f, dtype=np.float32)
        out[:f] *= ramp
        out[-f:] *= ramp[::-1]
    return np.clip(out * 32768.0, -32768, 32767).astype(np.int16)


def write_wav(path, pcm, rate=RATE):
    """Atomic: temp file in the same folder, then os.replace (retried: the engine may still hold the old file)."""
    d, b = os.path.split(path)
    tmp = os.path.join(d, "_live_%d_%s.tmp" % (threading.get_ident(), b))
    with wave.open(tmp, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(np.asarray(pcm, dtype="<i2").tobytes())
    for i in range(6):
        try:
            os.replace(tmp, path)
            return int(round(len(pcm) * 1000.0 / rate))
        except PermissionError:
            time.sleep(0.03 * (i + 1))
    try:
        os.remove(tmp)
    except OSError:
        pass
    raise PermissionError("slot file is locked: %s" % b)


def word_gap_ms(env, at_ms, span=250):
    """ms from `at_ms` to the quietest 10 ms frame within `span` ms: where a cut hurts least. env = RMS per 10 ms."""
    if env is None or not len(env):
        return min(120, span)
    i = int(max(0, at_ms) // 10)
    w = env[i:i + max(1, span // 10)]
    if not len(w):
        return 40
    return int(np.argmin(w) * 10)


def envelope(pcm, rate=RATE):
    n = int(rate * 0.01)
    f = len(pcm) // n
    if not f:
        return np.zeros(1, dtype=np.float32)
    a = np.asarray(pcm[:f * n], dtype=np.float32).reshape(f, n)
    return np.sqrt(np.mean(a * a, axis=1))


def estimate_ms(text):
    """Rough speaking time: used for silent fallback clips, the simulator and watchdogs."""
    words = len(re.findall(r"[\w']+", text))
    pauses = len(re.findall(r"[,;:—–-]\s|[.!?…]", text))
    return int(280 + words * 265 + pauses * 130 + max(0, len(text) - words * 5) * 12)


def split_long(text, limit_ms=7000):
    """Cut a line that would outlast the longest slot, at the clause boundary nearest its middle."""
    if estimate_ms(text) <= limit_ms:
        return [text]
    mid = len(text) / 2.0
    ends = [m.end() for m in re.finditer(r"[.!?\u2026]+[\"'\u201d\u2019]?\s+(?=\S)", text) if len(text) * 0.22 < m.end() < len(text) * 0.8]
    if ends:                # between two sentences whenever there is a usable one
        c = min(ends, key=lambda i: abs(i - mid))
        return split_long(text[:c].strip(), limit_ms) + split_long(text[c:].strip(), limit_ms)
    cuts = [m.end() for m in re.finditer(r"[.!?;:,\u2026\u2014]+[\"'\u201d\u2019]?\s*", text) if 12 < m.end() < len(text) - 12]
    cuts = cuts or [m.end() for m in re.finditer(r"\s", text) if 12 < m.end() < len(text) - 12]
    if not cuts:
        return [text]
    c = min(cuts, key=lambda i: abs(i - mid))
    return split_long(text[:c].strip(), limit_ms) + split_long(text[c:].strip(), limit_ms)


# ------------------------------------------------------------------------------------------------------------ speech
VOICE_MOODS = {"hurt": "rejected"}      # our word for the model -> ModMood's name, which the voice engines use


def silence_all(pool):
    """The engine keeps the first sound it ever plays from a file, so a slot that is used twice would repeat its old line.
    It therefore only moves the mouth, to a silent file; the helper plays the voice itself (LinePlayer).
    A slot whose file cannot be made silent is not used tonight: whatever is still in it must not be heard."""
    quiet = np.zeros(RATE // 10, np.int16)
    size, n = 44 + quiet.nbytes, 0
    for c in CHARS:
        for s in list(pool.slots[c]):
            try:
                if os.path.exists(s.path) and os.path.getsize(s.path) == size:
                    continue
                write_wav(s.path, quiet)
                n += 1
            except OSError as e:
                if os.path.exists(s.path):
                    pool.slots[c].remove(s)
                log.warning("slot %s: %s", s.path, e)
    if n:
        log.info("voice slots: %d files silenced", n)


class LiveLine:
    """Speech that is still being made. feed()/end() from the engine's thread; wait(), chunks() and on_end from others."""

    def __init__(self, rate):
        self.rate, self.parts, self.n = rate, [], 0
        self.evened = False
        self.done, self.error, self.on_end = False, None, None
        self.cond = threading.Condition()

    def feed(self, x):
        if len(x):
            with self.cond:
                self.parts.append(x)
                self.n += len(x)
                self.cond.notify_all()

    def end(self, error=None):
        with self.cond:
            if self.done:
                return
            self.done, self.error = True, error
            f = self.on_end
            self.cond.notify_all()
        if f:
            f()

    def when_done(self, f):
        with self.cond:
            if not self.done:
                self.on_end = f
                return
        f()

    def wait(self, seconds, cancel=None, limit=8.0):
        """True when this much sound is there, or all of it."""
        end = time.monotonic() + limit
        with self.cond:
            while not self.done and self.n < seconds * self.rate:
                if (cancel and cancel.is_set()) or time.monotonic() > end:
                    return False
                self.cond.wait(0.05)
            return self.n > 0

    def all(self):
        with self.cond:
            return np.concatenate(self.parts) if self.parts else np.zeros(0, np.int16)

    def chunks(self):
        i = 0
        while True:
            with self.cond:
                while i >= len(self.parts) and not self.done:
                    self.cond.wait(0.1)
                if i >= len(self.parts):
                    return
                x = self.parts[i]
            i += 1
            yield x


def loudness(pcm, rate):
    """RMS of the spoken parts, 0..1."""
    x = np.asarray(pcm, np.float32) / 32768.0
    n = max(1, rate // 20)
    k = len(x) // n
    if k < 2:
        return 0.0
    r = np.sqrt((x[:k * n].reshape(k, n) ** 2).mean(1))
    return float(np.sqrt((r[r > max(0.004, 0.25 * r.max())] ** 2).mean())) if r.max() > 0.004 else 0.0


def gain_for(loud):
    return min(5.0, (0.13 / loud) ** 0.75) if loud > 0 else 1.0


def limited(x):
    """float -1..1 -> int16, soft above 0.7, never clips."""
    over = np.abs(x) > 0.7
    x[over] = np.sign(x[over]) * (0.7 + 0.28 * np.tanh((np.abs(x[over]) - 0.7) / 0.28))
    return (x * 32767).astype(np.int16)


def level(pcm, rate):
    """Lines come out of a voice engine at very different levels. Evens most of that out, but a whisper stays quieter than a shout."""
    loud = loudness(pcm, rate)
    return limited(pcm.astype(np.float32) / 32768.0 * gain_for(loud)) if loud > 0 else pcm


def muffle(pcm, rate, hz, gain=1.0, leak=0.16):
    """What is left of a voice behind a door (700 Hz) or in the next room (1800 Hz)."""
    h = lowpass(rate, hz)
    x = pcm.astype(np.float32)
    y = (np.convolve(x, h, "same") + leak * x) * gain        # a little of the clear voice comes through the gap: words stay understandable
    return np.clip(y, -32768, 32767).astype(np.int16)


def telephone(pcm, rate):
    """Only what a telephone lets through (about 350 to 3000 Hz), a little too loud for it, and even in volume."""
    x = pcm.astype(np.float32)
    y = np.convolve(x, lowpass(rate, 3000), "same")
    y -= np.convolve(y, lowpass(rate, 350), "same")
    loud = float(np.sqrt(np.mean(y[np.abs(y) > 200] ** 2))) if np.any(np.abs(y) > 200) else 0.0
    if loud > 0:
        y *= 5200.0 / loud
    return (np.tanh(y / 14000.0) * 14000.0).astype(np.int16)


def voices_of(model):
    """{voice: {"who": ...}} of a voice model."""
    if model == "elevenlabs":
        from .eleven import VOICES
        return VOICES
    if model in ("windows", "none"):
        return {}
    from .tts_neural import VOICES
    return VOICES


def lowpass(rate, hz):
    n = int(rate / 100) | 1
    t = np.arange(n) - n // 2
    h = np.sinc(2.0 * hz / rate * t) * np.hanning(n)
    return (h / h.sum()).astype(np.float32)


class LinePlayer:
    """Plays one line at a time on the PC's speakers, from the moment the game starts to move the mouth."""

    def __init__(self, get_cfg):
        self.get_cfg, self.cur = get_cfg, None

    def _new(self, rate, pan, dist, prebuffer=0):
        from .tts_stream import StreamPlayer
        self.stop()
        t = self.get_cfg().get("tts", {})
        far = min(1.0, max(0.0, (dist - 120.0) / 500.0))        # units of the game; a room is about 400 across
        p = StreamPlayer(rate, volume=max(0, min(100, int(t.get("volume", 100)))) * (1.0 - 0.45 * far), pan=max(-0.65, min(0.65, pan)), room=0.1 + 0.15 * far, prebuffer_ms=prebuffer)
        p.start()
        self.cur = p
        return p

    def play(self, pcm, rate, pan=0.0, dist=0.0):
        p = self._new(rate, pan, dist)
        p.write(pcm)
        p.finish()

    def play_live(self, line, gain, pan=0.0, dist=0.0, muffled=0):
        """Starts at once with what is there; the rest follows while it is being made."""
        p = self._new(line.rate, pan, dist, 120)

        def feed():
            h = lowpass(line.rate, muffled) if muffled else None
            tail, begun = np.zeros(len(h) - 1, np.float32) if h is not None else None, False
            for x in line.chunks():
                if p.ended.is_set():
                    return
                if not begun:                   # no silence before the first word
                    loud = np.nonzero(np.abs(x) > 250)[0]
                    if not len(loud):
                        continue
                    x, begun = x[max(0, int(loud[0]) - line.rate // 40):], True
                y = x.astype(np.float32) / 32768.0 * gain
                if h is not None:
                    z = np.concatenate([tail, y])
                    y, tail = np.convolve(z, h, "valid"), z[-(len(h) - 1):]
                p.write(limited(y))
            p.finish()
        threading.Thread(target=feed, name="line-feed", daemon=True).start()

    def stop(self):
        p, self.cur = self.cur, None
        if p:
            p.stop()


class Speech:
    """Adapter over the voices (cast.Cast, or one TTS engine). pcm(text, char, mood, strength, cancelled) -> (int16 mono, rate) or
    None when cancelled. A voice that cannot speak leaves silence of the right length, so subtitles, mouth and story still run, and
    trouble(voice model, why, hard, who) tells the scene (who None = everybody with this voice model); with scene.standIn = "auto" the voices of this PC speak instead."""
    SOFT = 3                    # so many lines in a row have to fail before a network problem is one

    def __init__(self, get_engine, get_cfg, tmp_dir):
        self.get_engine, self.get_cfg, self.tmp_dir = get_engine, get_cfg, tmp_dir
        self.lock = threading.Lock()
        self.warned = False
        self.notice = ""
        self.pace, self.gain, self.bad = {}, {}, {}
        self.tell = lambda s: None  # a sentence for the player while the evening runs
        self.trouble = lambda model, why, hard, who=None: None

    def name(self):
        e = self.get_engine()
        return getattr(e, "name", "none") if e else "none"

    def _of(self, char):
        """(engine, settings, voice model) of one speaker."""
        e, cfg = self.get_engine(), self.get_cfg()
        return e.of(char, cfg) if hasattr(e, "of") else (e, cfg, getattr(e, "name", "none") if e else "none")

    def _parts(self):
        e = self.get_engine()
        return e.used() if hasattr(e, "used") else [(getattr(e, "name", "none"), e, list(CHARS))] if e else []

    def _asks(self):
        return self.get_cfg().get("scene", {}).get("standIn", "ask") != "auto"

    def warm(self, progress=lambda s: None, limit=75):
        """Wait for the voices to load, so that the first line of the evening is not a stand-in voice."""
        for model, e, _ in self._parts():
            if not hasattr(e, "warmup"):
                continue
            t0 = time.monotonic()
            try:
                if not e.warmup():
                    st = e.status() or {}
                    if st.get("state") not in ("failed", "error"):
                        progress("loading the voices")
                    while time.monotonic() - t0 < limit and st.get("state") not in ("failed", "error"):
                        if e.warmup(1) or not any(x is e for _, x, _ in self._parts()):
                            break
                        st = e.status() or {}
                st = e.status() or {}
                if st.get("state") in ("failed", "error") and st.get("error") != "disabled" and self._asks():
                    self.trouble(model, st.get("error"), True)
                elif st.get("degraded") and st.get("notice") and st.get("error") != "disabled":
                    self.notice = str(st["notice"])     # shown to the player: never a silent stand-in voice
                log.info("voices: %s after %.1f s", {k: st.get(k) for k in ("state", "engine", "device", "error")}, time.monotonic() - t0)
            except Exception as ex:
                log.warning("voice warm-up: %s", ex)

    def live(self, text, char, mood="neutral", strength=1, cancel=None, how=""):
        """A LiveLine when this voice can stream, else None."""
        e, cfg, model = self._of(char)
        if hasattr(e, "live"):
            return e.live(text, char, mood, strength, how, cfg, cancel)
        if not getattr(e, "streams", False):
            return None
        line = LiveLine(int(e.sample_rate))
        line.evened = True              # this engine evens the loudness itself
        c = dict(cfg, tts=dict(cfg.get("tts", {}), checkTakes=False))

        def run():
            try:
                for x in e.synth_stream(text, char, VOICE_MOODS.get(mood, mood), strength, c, cancel, how):
                    line.feed(np.asarray(x, np.int16).reshape(-1))
                line.end()
            except Exception as ex:
                line.end(str(ex)[:160] or type(ex).__name__)
        threading.Thread(target=run, name="voice-live", daemon=True).start()
        return line

    def expect_ms(self, text, char):
        return int(estimate_ms(text) * self.pace.get(char, 0.9))

    def learn(self, text, char, ms, loud):
        """How fast and how loud this voice really is: the next estimate is better."""
        self.bad.pop(self._of(char)[2], None)
        self.pace[char] = 0.7 * self.pace.get(char, 0.9) + 0.3 * max(0.5, min(1.6, ms / float(estimate_ms(text))))
        if loud > 0:
            self.gain[char] = 0.6 * self.gain.get(char, gain_for(loud)) + 0.4 * gain_for(loud)

    def pcm(self, text, char, mood="neutral", strength=1, cancel=None, how=""):
        cancel = cancel or threading.Event()
        e, cfg, model = self._of(char)
        if e is None or getattr(e, "name", "none") == "none":
            why = getattr(e, "reason", "") or ((e.status() or {}).get("error") if hasattr(e, "status") else "") or "none"
            if model != "none" and why != "disabled":
                self.trouble(model, why, True)
            return self._silence(text)
        try:
            got = self._speak(e, cfg, text, char, mood, strength, cancel, how)
            self.bad.pop(model, None)
            return got
        except Exception as ex:
            if cancel.is_set():
                return None
            hard = bool(getattr(ex, "over", False)) or (e.status() or {}).get("state") == "failed" if hasattr(e, "status") else False
            n = self.bad[model] = self.bad.get(model, 0) + 1
            if n == 1:
                log.warning("voice %s: %s", model, ex)
            if self._asks():
                if hard or n >= self.SOFT:
                    self.trouble(model, str(ex), hard, char if getattr(ex, "voice", False) else None)
                return self._silence(text)
            if model != "elevenlabs" or not hasattr(self.get_engine(), "of"):
                raise
            if hard and not self.warned:
                self.warned = True
                self.tell("%s. The voices of this PC speak on." % (str(ex)[:1].upper() + str(ex)[1:]))
            e, cfg, _ = self.get_engine().of(char, cfg, local=True)
            if e is None or getattr(e, "name", "none") == "none":
                return self._silence(text)
            return self._speak(e, cfg, text, char, mood, strength, cancel, how)

    def caller(self, text, woman, cancel=None):
        """Somebody on the phone: a voice that neither Grace nor Trip has tonight, as it sounds through a telephone. None = no voice."""
        who, other = ("grace", "trip") if woman else ("trip", "grace")
        for char in (who, other):           # the other one has another kind of voice, when this one is silent
            e, cfg, model = self._of(char)
            if e is None or getattr(e, "name", "none") == "none":
                continue
            t, table = dict(cfg.get("tts", {})), voices_of(model)
            taken = {str(t.get(k) or "") for k in ("grace", "trip", "elevenGrace", "elevenTrip")}
            free = sorted(v for v, x in table.items() if x["who"] == char and v not in taken)
            if free:
                t["eleven" + char.capitalize() if model == "elevenlabs" else char] = free[0]
            try:
                got = self._speak(e, dict(cfg, tts=t), text, char, "neutral", 1, cancel or threading.Event(), "")
            except Exception as ex:
                log.warning("the caller has no voice (%s): %s", model, ex)
                continue
            if got:
                return telephone(*got), got[1]
        return None

    @staticmethod
    def _silence(text):
        return np.zeros(int(RATE * estimate_ms(text) / 1000.0), dtype=np.int16), RATE

    def _speak(self, e, cfg, text, char, mood, strength, cancel, how):
        if getattr(e, "name", "") != "elevenlabs":
            mood = VOICE_MOODS.get(mood, mood)
        if hasattr(e, "synth_stream"):
            parts = []
            for chunk in (e.synth_stream(text, char, mood, strength, cfg, cancel, how) if getattr(e, "streams", False) or hasattr(e, "live") else e.synth_stream(text, char, mood, strength, cfg, cancel)):
                if cancel.is_set():
                    return None
                if chunk is not None and len(chunk):
                    parts.append(np.asarray(chunk, dtype=np.int16).reshape(-1))
            if cancel.is_set():
                return None
            if not parts:
                raise RuntimeError("the voice engine returned no audio")
            return np.concatenate(parts), int(getattr(e, "sample_rate", 24000))
        path = os.path.join(self.tmp_dir, "scene-%d.wav" % threading.get_ident())
        with self.lock:
            try:
                e.synth(text, char, cfg, path)
                if cancel.is_set():
                    return None
                with wave.open(path, "rb") as w:
                    a = np.frombuffer(w.readframes(w.getnframes()), dtype="<i2")
                    if w.getnchannels() > 1:
                        a = a.reshape(-1, w.getnchannels()).mean(axis=1).astype(np.int16)
                    return a, w.getframerate()
            finally:
                try:
                    os.remove(path)
                except OSError:
                    pass
