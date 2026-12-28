"""When the writer, the drama manager or a voice cannot go on: one question on the picture, answered by typing its number
(notes/choices.md). Nothing is replaced without that answer while scene.standIn is "ask".

    writer   the evening waits; the guest's last words are answered afterwards
    voice    the lines go on with subtitles
    drama    the evening goes on, tonight's card gives the steps

Everything here runs on the scene's thread, except what takes time (looking what could work, starting a model): _later().
"""
import logging
import re
import threading

from . import brain as brainmod, cast as castmod
from .protocol import clean_text

log = logging.getLogger("facade-llm")

NUMBER = re.compile(r"^\W*(?:([1-3])|(one|two|three))\W*$", re.I)
ORDER = ("writer", "voice", "drama")


def number(text):
    m = NUMBER.match(text or "")
    return 0 if not m else int(m.group(1)) if m.group(1) else ("one", "two", "three").index(m.group(2).lower()) + 1


def sentence(s):
    s = " ".join(str(s or "").split()).rstrip(". ")
    return s[:1].upper() + s[1:] + "." if s else ""


class Choices:
    def __init__(self, engine):
        self.e = engine
        self.open = None            # (about, statement, [(label, function)])
        self.waiting = {}           # about -> the same, for later
        self.looking = set()
        self.out = set()            # writers that did not start
        self.done = set()           # voice models the player has already decided about

    # -- the card
    def ask(self, about, statement, options):
        if self.e.phase in ("off", "over") or self.e.phase == "final" and about != "writer":
            return
        q = (about, statement, [o for o in options if o][:3])
        if not self.e.begun or self.open and self.open[0] != about and (about != "writer" or self.open[0] == "writer"):
            self.waiting[about] = q     # nobody can type yet, or another question is on the picture
            return
        if self.open and self.open[0] != about:
            self.waiting[self.open[0]] = self.open      # the writer comes first: without him nothing goes on
        self.open = q
        text = "|".join([statement.replace("|", "/")] + ["%d %s" % (i + 1, l) for i, (l, _) in enumerate(q[2])])
        log.info("choices: asking: %s", text)
        self.e.send("ASK 0 " + clean_text(text, 500))

    def begin(self):
        """The guest can type from now on."""
        for a in ORDER:
            if a in self.waiting and not self.open:
                self.ask(*self.waiting.pop(a))

    def answer(self, text):
        """True when this typed line was the answer to the open question; it is not part of the play then."""
        n = number(text) if self.open else 0
        if not n or n > len(self.open[2]):
            return False
        about, _, options = self.open
        label, fn = options[n - 1]
        log.info("choices: %s: the player chose %d (%s)", about, n, label)
        self._close()
        fn()
        self.begin()
        return True

    def _close(self):
        if self.open:
            self.open = None
            self.e.send("ASK 0")

    def drop(self, about):
        """Not a question any more."""
        self.waiting.pop(about, None)
        if self.open and self.open[0] == about:
            self._close()
            self.begin()

    def clear(self):
        self.waiting = {}
        self._close()

    def _later(self, about, work, then):
        """work() on a thread of its own, then(result) on the scene's; one at a time for each subject, and only for this evening."""
        if about in self.looking:
            return
        self.looking.add(about)
        boot = self.e.boot_id

        def run():
            r = None
            try:
                r = work()
            except Exception:
                log.exception("choices")

            def back():
                self.looking.discard(about)
                if r is not None and boot == self.e.boot_id and self.e.phase not in ("off", "over"):
                    then(r)
            self.e.call(back)
        threading.Thread(target=run, name="choices", daemon=True).start()

    # -- who could take over
    def _models(self, but):
        """[(kind, model)] that could really work now, without `but`."""
        from . import claude_cli, cloud
        c, out = self.e.cfg(), []
        was = brainmod.writes(c)
        for kind, model in dict.fromkeys([was, ("deepseek", c["cloudModel"]), ("claude", c["claudeModel"]), ("local", c["model"])]):
            if (kind, model) == but or (kind, model) in self.out or kind == but[0] != "local":
                continue
            if kind == "deepseek" and not cloud.load_key() or kind == "claude" and not claude_cli.signed_in() or kind == "local" and not self._room(c, model):
                continue
            out.append((kind, model))
        return out

    @staticmethod
    def _room(c, model):
        """Is it installed, and does it fit beside what is on the graphics card now?"""
        try:
            need, g = brainmod.least_mb(brainmod.resolve_model(model), c), brainmod.gpu_memory()
            return g is not None and g[1] - g[0] >= need
        except Exception:
            return False

    @staticmethod
    def label(kind, model):
        return brainmod.nice(kind, model) + (" on this PC" if kind == "local" else "")

    @staticmethod
    def reason(who, why):
        """The first sentence of the card: what is wrong, in words that say something to a player."""
        t = str(why or "")
        if re.match(r"(?:the limit of|your |there is no|no |Claude Code|the DeepSeek|DeepSeek|the ElevenLabs|ElevenLabs|this ElevenLabs|.*could not be reached|.*not enough free memory|.*graphics memory|.*not installed)", t):
            return sentence(brainmod.friendly(t, who))
        return "%s does not answer." % (who[:1].upper() + who[1:])

    # -- the three subjects
    def writer(self, why, who=None):
        now = brainmod.writes(self.e.brain.cfg)

        def show(models):
            ops = [("Try %s again" % self.label(*now), lambda: self.e.write_on(*now))] + [
                ("%s writes on" % self.label(*m), lambda m=m: self.e.write_on(*m)) for m in models]
            self.ask("writer", "%s The evening waits for you." % self.reason(self.label(*(who or now)), why), ops)
        self._later("writer", lambda: self._models(now), show)

    def failed(self, kind, model, why):
        """The one the player chose cannot write either."""
        self.out.add((kind, model))
        self.writer(why, (kind, model))

    def voice(self, model, why, one=None):
        """one: only this character's voice cannot speak, the other one goes on."""
        cast = self.e.speech.get_engine()
        key = (model, one) if one else model
        if key in self.done or model in self.done or not hasattr(cast, "swap"):
            return
        who = [w for w in castmod.WHO if cast.spec(w)[0] == model and one in (None, w)]
        if not who:
            return
        self.done.add(key)
        names = " and ".join(w.capitalize() for w in who)
        why = castmod.plain(why) if model != "elevenlabs" else why

        def look():
            g = brainmod.gpu_memory()
            free = g and g[1] - g[0]
            last = [castmod.local_spec(cast.cfg, w) for w in who]
            for m in [last[0][0]] + [x for x in ("breeze", "qwen3", "kokoro")]:
                if m != model and castmod.fits(m, free):
                    return [(m, v) for _, v in last] if last[0][0] in castmod.LOCAL + ("auto",) else [(m, castmod.DEFAULT_VOICE[w]) for w in who]
            return []

        def show(other):
            ops = [("Try %s again" % castmod.NAMES[model], lambda: self._voice_again(model, key))]
            if other:
                ops.append(("%s, %s" % (" and ".join(castmod.voice_name(*s) for s in other), castmod.NAMES[other[0][0]] if other[0][0] != "breeze" else "the voices of this PC"),
                            lambda: cast.swap(dict(zip(who, other)))))
            ops.append(("Subtitles only", lambda: cast.swap({w: ("none", "") for w in who})))
            head = self.reason("ElevenLabs", why) if model == "elevenlabs" else sentence("%s cannot speak: %s" % (castmod.NAMES[model], why))
            self.ask("voice", "%s %s %s on with subtitles." % (head, names, "goes" if len(who) == 1 else "go"), ops)
        self._later("voice %s" % (key,), look, show)

    def _voice_again(self, model, key):
        self.done.discard(key)
        self.e.speech.bad.pop(model, None)
        self.e.speech.get_engine().retry(model)

    def drama(self, own, why):
        """own: (kind, model) of the drama manager that does not work."""
        writer = brainmod.writes(self.e.brain.cfg)

        def show(models):
            ops = [("Try %s again" % self.label(*own), lambda: self.e.direct_on("%s:%s" % own))]
            if writer != own:
                ops.append(("%s runs the drama too" % self.label(*writer), lambda: self.e.direct_on("same")))
            else:
                ops += [("%s runs the drama" % self.label(*m), lambda m=m: self.e.direct_on("%s:%s" % m)) for m in models[:1]]
            ops.append(("Tonight's story card, no AI", lambda: self.e.direct_on("cards")))
            self.ask("drama", "The drama manager is out: %s The evening goes on." % self.reason(self.label(*own), why), ops)
        self._later("drama", lambda: self._models(own) if writer == own else [], show)
