"""Who speaks: Grace and Trip each have a voice model and a voice of their own (notes/choices.md).

    tts.cast = {"grace": "breeze:marlowe", "trip": "elevenlabs:<voice id>"}        empty: worked out from the older settings

Cast looks like one engine to the older modes (synth, synth_stream, status) and hands out the engine of one speaker to the live
scene (of). One engine per voice model: shared when both use the same, side by side when they differ. With scene.standIn = "ask"
an engine that cannot run says so (status, TtsError) and nothing speaks in its place; with "auto" the older chain takes over.
"""
import logging
import re
import threading

import numpy as np

from . import eleven, tts
from .tts_neural import DEFAULT_VOICE, VOICES, NeuralEngine, here, installed

log = logging.getLogger("facade-llm")

MODELS = ("breeze", "qwen3", "qwen3-cpu", "kokoro", "elevenlabs", "windows", "none", "auto")
LOCAL = ("breeze", "qwen3", "qwen3-cpu", "kokoro")
NAMES = {"breeze": "the acting voices", "qwen3": "the Qwen3 voices", "qwen3-cpu": "the Qwen3 voices on the processor", "kokoro": "the Kokoro voices", "elevenlabs": "ElevenLabs",
         "windows": "the Windows voices", "none": "subtitles only", "auto": "the voices of this PC"}
TIERS = {"breeze": "breeze", "qwen3": "gpu,gpu-small", "qwen3-cpu": "cpu", "kokoro": "kokoro"}      # nothing else behind them
WHO = ("grace", "trip")


def asks(cfg):
    return cfg.get("scene", {}).get("standIn", "ask") != "auto"


def parse(text):
    """'breeze:marlowe' -> ('breeze', 'marlowe'), or None."""
    m = re.match(r"\s*([a-z0-9-]+)\s*:?\s*(.*?)\s*$", str(text or ""))
    return (m.group(1), m.group(2)) if m and m.group(1) in MODELS else None


def local_spec(cfg, who):
    """The voice of this PC from the older settings; the launcher keeps the last one that was chosen there."""
    t = cfg["tts"]
    e, v = str(t.get("engine") or "auto"), str(t.get(who) or "")
    if e == "sapi":
        return "windows", v
    if e == "none":
        return "none", ""
    v = v.lower() if v.lower() in VOICES else DEFAULT_VOICE[who]
    return ("breeze" if e == "auto" and asks(cfg) else e), v


def spec(cfg, who):
    """(voice model, voice) of one speaker."""
    t = cfg["tts"]
    s = parse((t.get("cast") or {}).get(who))
    if s:
        m, v = s
        if m in LOCAL or m == "auto":
            v = v.lower() if v.lower() in VOICES else DEFAULT_VOICE[who]
        return m, v or (eleven.DEFAULT[who] if m == "elevenlabs" else "")
    if t.get("online") == "elevenlabs":
        return "elevenlabs", str(t.get("eleven" + who.capitalize()) or eleven.DEFAULT[who])
    return local_spec(cfg, who)


def voice_name(model, voice):
    if model == "elevenlabs":
        return eleven.VOICES.get(voice, {}).get("name", "")
    return voice.capitalize() if model in LOCAL + ("auto",) else ""


def plain(why):
    """A sentence for the player without a full stop."""
    t = str(why or "")
    m = re.search(r"only (\d+) MB of video memory free, (\d+) needed", t)
    if m:
        return "they need %.1f GB of graphics memory and only %.1f GB are free" % (int(m.group(2)) / 1024.0, int(m.group(1)) / 1024.0)
    if re.search(r"not installed|build_voice", t):
        return "they are not installed"
    if "no NVIDIA" in t:
        return "they need an NVIDIA graphics card"
    return re.sub(r"^\w[\w-]*: ", "", t.split(";")[0])[:110].rstrip(". ")


class Missing(tts.NullEngine):
    """A voice model that cannot run on this PC."""

    def status(self):
        return dict(tts.NullEngine.status(self), notice="")


class Cast:
    streams = False

    def __init__(self, cfg, probe_dir=None):
        self.cfg, self.probe_dir, self.lock = cfg, probe_dir, threading.RLock()
        self.engines, self.swaps, self.smaller = {}, {}, ""       # swaps: {who: (what the settings said, what was chosen during the evening)}
        self.closed = False
        self.update(cfg)

    # -- who has which engine
    def spec(self, who, cfg=None):
        cfg = cfg or self.cfg
        s = spec(cfg, who)
        if who in self.swaps:
            was, now = self.swaps[who]
            if was == s:
                s = now
            else:                       # the settings have changed since: they count again
                del self.swaps[who]
        return (self.smaller, s[1]) if self.smaller and s[0] in ("auto", "breeze") else s

    def _key(self, model):
        """With stand-ins the engine carries its own chain, so the same model is another engine."""
        return model if asks(self.cfg) else model + "+"

    def _wanted(self):
        w = {self.spec(x)[0] for x in WHO}
        if "elevenlabs" in w and not asks(self.cfg):
            w |= {local_spec(self.cfg, x)[0] for x in WHO}         # ready to step in
        return w

    def update(self, cfg):
        """The settings (or the choices of this evening) have changed: starts what is new and closes what nobody uses."""
        with self.lock:
            self.cfg = cfg
            want = {self._key(m): m for m in self._wanted()}
            for k in [k for k in self.engines if k not in want]:
                self.engines.pop(k).close()
            for k, m in want.items():
                if k not in self.engines and not self.closed:
                    self.engines[k] = self._make(m)
            log.info("voices: %s", ", ".join("%s %s" % (w, ":".join(self.spec(w))) for w in WHO))

    def _make(self, m):
        if m == "elevenlabs":
            return eleven.ElevenEngine()
        if m == "windows":
            return tts._make_sapi(self.cfg, self.probe_dir)
        if m == "none":
            return tts.NullEngine("disabled")
        if not asks(self.cfg) or m == "auto":
            return tts.make_engine({"tts": dict(self.cfg["tts"], engine=m)}, self.probe_dir)
        if not installed():
            return Missing("not installed")
        try:
            return NeuralEngine(TIERS[m])
        except Exception as e:
            return Missing(str(e))

    def swap(self, chosen):
        """{who: (voice model, voice)} for the rest of this evening."""
        for who, s in chosen.items():
            self.swaps[who] = (spec(self.cfg, who), tuple(s))
        self.update(self.cfg)

    def use(self, engine):
        """standIn auto: smaller voices beside a large model on the same graphics card; "" = as chosen."""
        self.smaller = engine
        self.update(self.cfg)

    def of(self, who, cfg=None, local=False):
        """(engine, settings for it, voice model). local: the voice of this PC that steps in (standIn auto)."""
        cfg = cfg or self.cfg
        m, v = local_spec(cfg, who) if local else self.spec(who)
        if local and self.smaller and m in ("auto", "breeze"):
            m = self.smaller
        t = dict(cfg["tts"], **({"eleven" + who.capitalize(): v} if m == "elevenlabs" else {who: v}))
        with self.lock:
            return self.engines.get(self._key(m)), dict(cfg, tts=t), m

    def retry(self, model):
        """Start this voice model again (it had failed)."""
        with self.lock:
            e = self.engines.pop(self._key(model), None)
        if e:
            e.close()
        self.update(self.cfg)

    def acting(self):
        """Does somebody want the voices that need the most room on the graphics card?"""
        return bool(self._wanted() & {"auto", "breeze"})

    def used(self):
        """Every engine that somebody speaks with: [(voice model, engine, [who])]"""
        with self.lock:
            out = {}
            for w in WHO:
                m = self.spec(w)[0]
                out.setdefault(m, (m, self.engines.get(self._key(m)), []))[2].append(w)
            return [x for x in out.values() if x[1]]

    # -- looks like one engine
    @property
    def name(self):
        n = []
        for _, e, _ in self.used():
            if e and e.name not in n:
                n.append(e.name)
        real = [x for x in n if x != "none"]
        return "+".join(real) or "none"

    @property
    def chosen_silence(self):
        """Subtitles only, for both: that is a choice, not a fault."""
        return all(self.spec(w)[0] == "none" for w in WHO)

    @property
    def reason(self):
        return next((e.reason for _, e, _ in self.used() if getattr(e, "reason", "")), "disabled")

    @property
    def sample_rate(self):
        return self.used()[0][1].sample_rate

    def voices(self):
        out = []
        for _, e, _ in self.used():
            out += [v for v in e.voices() if v not in out]
        return out

    def find_voice(self, wanted):
        return next((v for v in (e.find_voice(wanted) for _, e, _ in self.used()) if v), None)

    def warmup(self, wait=0):
        return all([e.warmup(wait) for _, e, _ in self.used() if e.name != "none" or e.status()["error"] != "disabled"])

    def status(self):
        """Of the engine on the graphics card if there is one: that is what the memory question is about."""
        st = [e.status() for _, e, _ in self.used()]
        st.sort(key=lambda s: (s.get("state") == "ready" and s.get("device") == "gpu", s.get("state") == "loading"), reverse=True)
        return dict(st[0], vram_mb=sum(int(s.get("vram_mb") or 0) for s in st), engine=self.name)

    def synth_stream(self, text, speaker, mood="neutral", strength=1, cfg=None, cancel=None, how=""):
        e, c, _ = self.of(speaker, cfg)
        yield from e.synth_stream(text, speaker, mood, strength, c, cancel, how)

    def synth(self, text, speaker, cfg, out_path, mood="neutral", strength=1, cancel=None, rate=None, how=""):
        e, c, m = self.of(speaker, cfg)
        if m == "none" or e is None or e.name == "none":
            return tts.write_silence(text, out_path, int(cfg["tts"].get("wavRate") or 22050)) if m == "none" else self._no(e)
        try:
            return e.synth(text, speaker, c, out_path, mood, strength, cancel, rate, how)
        except eleven.ElevenError as ex:
            if asks(cfg):
                raise tts.TtsError(str(ex))
            log.warning("elevenlabs: %s", ex)
            e, c, _ = self.of(speaker, cfg, local=True)
            return e.synth(text, speaker, c, out_path, mood, strength, cancel, rate, how)

    @staticmethod
    def _no(e):
        raise tts.TtsError("no voice: %s" % getattr(e, "reason", "none"))

    def close(self):
        with self.lock:
            self.closed = True
            for e in self.engines.values():
                e.close()
            self.engines = {}


def fits(model, free_mb):
    """Can this voice model run now, beside what is on the graphics card? free_mb None = no NVIDIA card."""
    from .brain import VOICE_MB
    if model not in LOCAL or not installed() or model.replace("-cpu", "") not in here():
        return False
    need = VOICE_MB.get(model, 0)
    return not need or (free_mb is not None and free_mb >= need + 500)
