"""The live scene (remaster_spec §3-5): an actor with one event queue.

    game -> SCENE / EV / CUE / ACTED lines -> handle()  ┐
    brain worker  -> parser events, results             ├─> one queue -> _on_*() -> _step() -> lines to the game
    voice worker  -> clip ready / failed                │
    timers                                              ┘

Everything that changes state runs on the "scene" thread; workers only post. A Turn is one brain call; its lines become
Utts (one voice clip each). A turn is *committed* when its lines may go to the game: replies at once, prepared turns when
the previous one has been heard and the pause is over. Anything the guest does can throw a prepared turn away.
"""
import heapq
import itertools
import json
import logging
import os
import queue
import random
import re
import threading
import time

from . import book as bookmod, brain as brainmod, cast as castmod, choices as choicemod, config as cfgmod, context as contextmod, drama as dramamod, lean as leanmod, local as localmod, page, resume as resumemod, slots as slotmod, stage as stagemod, story as storymod, tts_neural
from .protocol import clean_text

log = logging.getLogger("facade-llm")

FILLERS = {
    "grace": ["Say that again? I was somewhere else.", "Hold on. I lost my thread.", "Sorry. Long week.", "What was I going to say.",
              "Is it warm in here, or is it me?"],
    "trip": ["Wait, sorry, what?", "Hang on. I had something for that.", "Okay, okay. Give me a second.", "Where did I put my glass?",
             "No, go on. I'm listening."]}
LEAD = 2.4      # the cloud writer starts on the next silent turn this long before it is due
ALONE = 60       # turns in a row without a sign of life (about 20 minutes): then services that cost money are left alone
SIGNS = {"begin", "knock", "entered", "typing", "say", "gesture", "posture", "object"}      # what only the guest can do
NO_HOST = ("distress", "insult", "slur", "kys", "melon", "kickme")      # after such a line nobody goes for drinks, even when there is one in it
GESTURE = {"hug": "hugs %s", "comfort": "puts a hand on %s to comfort them", "kiss": "kisses %s", "throw_drink": "throws a drink at %s"}
WHOM = {"grace": "Grace", "trip": "Trip"}


# ------------------------------------------------------------------------------------------------------------- clocks
class RealClock:
    now = staticmethod(time.monotonic)

    def wait(self, q, timeout, busy):
        try:
            return q.get(timeout=max(0.0, min(timeout, 1.0)))
        except queue.Empty:
            return None


class VirtualClock:
    """For the simulator: real time while the model or the voice is working, a jump to the next timer when nobody is."""

    def __init__(self):
        self.t = 1000.0

    def now(self):
        return self.t

    def wait(self, q, timeout, busy):
        try:
            return q.get_nowait()
        except queue.Empty:
            pass
        if not busy:
            self.t += max(0.0, min(timeout, 5.0))
            return None
        t0 = time.monotonic()
        try:
            return q.get(timeout=max(0.001, min(timeout, 0.05)))
        except queue.Empty:
            return None
        finally:
            self.t += time.monotonic() - t0


def turn_said(turn, line):
    return any(x.line is line for x in getattr(turn, "utts", ()))


# a caller of whom only the story card knows more
STRANGER = ["Hello? Is this... no. Who is this?", "I would rather talk to one of them. Just say that I called.", "Good night."]


class Utt:
    __slots__ = ("cue", "turn", "line", "who", "to", "mood", "strength", "do", "text", "gap", "state", "dur", "env", "slot", "t_start", "cancel",
                 "last", "tts_ms", "obj", "look", "from_kitchen", "pcm", "rate", "how", "live", "true_ms", "pours")

    def __init__(self, turn, line, text, do, last):
        self.turn, self.line, self.text, self.do, self.last = turn, line, text, do, last
        self.who, self.to, self.mood, self.strength = line.who, line.to, line.mood, line.strength
        self.obj, self.look, self.from_kitchen = None, None, False
        self.pours = False          # Grace says that there will be drinks: Trip goes and makes them
        self.how = getattr(line, "how", "") if not turn_said(turn, line) else ""      # said once, at the start of the line
        self.live, self.true_ms = None, 0   # still being made (slots.LiveLine); its real length
        self.pcm, self.rate = None, 0       # the voice itself, played when the mouth starts to move
        self.cue, self.gap, self.dur, self.env, self.slot, self.t_start = 0, 0, 0, None, None, None
        self.state = "voice"        # voice -> ready -> sent -> playing -> done | cut | fail
        self.cancel = threading.Event()

    @property
    def over(self):
        return self.state in ("done", "cut", "fail")


class Turn:
    def __init__(self, tid, kind):
        self.id, self.kind, self.note = tid, kind, ""
        self.job = None
        self.utts = []
        self.lines = {}             # line index -> [dispatched texts]
        self.res = None
        self.gen_done = self.committed = self.finished = self.dead = False
        self.answers = False        # the guest said or did something
        self.welcome = kind == "enter"      # says why the guest was asked to come
        self.other = False          # something else had to happen in it than the idea of the drama manager
        self.rude = False           # the last thing the guest did before it was an insult, and not the first one
        self.end = None             # ending kind this turn performs
        self.ends = []              # endings the strong writer may choose
        self.pend, self.pend_line, self.line_sent = "", None, False
        self.undo = None
        self.sent = None            # what the writer was told, for context.py
        self.t_say = None
        self.t_voice = None

    def ready(self):
        return bool(self.utts) and self.utts[0].state != "voice" or (self.gen_done and all(u.over for u in self.utts))


class SceneEngine:
    def __init__(self, base, send, get_cfg, speech, log_dir=None, clock=None, brain=None, pool=None, library=None):
        self.base, self._send, self.get_cfg, self.speech, self.log_dir = base, send, get_cfg, speech, log_dir
        self.clock = clock or RealClock()
        self.q = queue.Queue()
        self.timers = []
        self.seq = itertools.count(1)
        self.cues = itertools.count(1)
        self.acts = itertools.count(1)
        self.brain, self._own_brain = brain, brain is None
        self.pool = pool
        self.library = library
        self.boot_id = 0
        self.closed = False
        self.voice_q = queue.Queue()
        self.phone_player = None    # the voice on the phone, beside the voices in the room
        self.player = None          # set by the server when a real game listens; simulations stay silent
        self.voice_busy = 0
        self.booting = False
        self.host_busy = lambda: False
        self.use_voice = None       # set by the server: use_voice(engine) changes the voices, use_voice("") goes back to the settings
        self.voice_note, self.other_voice = "", False
        self.alone, self.waiting = 0, False         # turns since the guest did anything; the couple waits for a sign of life
        self.stats = []             # one dict per answered line (latencies)
        self.on_said = None         # simulator hook
        self.choices = choicemod.Choices(self)
        self.drama_backend = None   # the drama manager's own model, when it is not the writer's
        self.context = contextmod.Context(log_dir)      # what the models were told last, for the player to see
        self.book = bookmod.Book(base)      # tonight's texts and options
        speech.trouble = lambda model, why, hard, who=None: self.q.put(("call", lambda: self.choices.voice(model, why, who)))
        self._reset()
        self.thread = threading.Thread(target=self._loop, name="scene", daemon=True)
        self.voice_thread = threading.Thread(target=self._voice_loop, name="scene-voice", daemon=True)
        self.thread.start()
        self.voice_thread.start()

    # ------------------------------------------------------------------------------------------------- public (any thread)
    def handle(self, op, rid, payload):
        self.q.put(("in", op, rid, payload))

    def call(self, fn):
        self.q.put(("call", fn))

    def close(self):
        self.closed = True
        self.q.put(("call", lambda: None))
        self.voice_q.put(None)
        if self.player:
            self.player.stop()
        if self.brain and self._own_brain:
            self.brain.close()
        self._close_drama()
        try:
            self._save_transcript()
        except Exception:
            log.exception("transcript")
        self.context.close()

    # ------------------------------------------------------------------------------------------------- loop and timers
    def later(self, seconds, fn):
        t = [self.clock.now() + seconds, next(self.seq), fn, True]
        heapq.heappush(self.timers, t)
        return t

    @staticmethod
    def stop_timer(t):
        if t:
            t[3] = False

    def _busy(self):
        return bool(self.booting or self.voice_busy or self.choices.looking or (self.brain and self.brain.busy()) or self.host_busy())

    def _loop(self):
        while not self.closed:
            try:
                now = self.clock.now()
                while self.timers and self.timers[0][0] <= now:
                    t = heapq.heappop(self.timers)
                    if t[3]:
                        t[2]()
                wait = self.timers[0][0] - self.clock.now() if self.timers else 5.0
                item = self.clock.wait(self.q, wait, self._busy())
                n = 0
                while item is not None:
                    self._dispatch(item)
                    n += 1
                    try:
                        item = self.q.get_nowait() if n < 200 else None
                    except queue.Empty:
                        item = None
                self._step()
            except Exception:
                log.exception("scene loop")
                time.sleep(0.05)

    def _dispatch(self, item):
        k = item[0]
        if k == "in":
            getattr(self, "_in_" + item[1].lower())(item[2], item[3])
        elif k == "brain":
            self._on_brain(*item[1:])
        elif k == "voice":
            self._on_voice(*item[1:])
        elif k == "call":
            item[1]()

    def send(self, line):
        self._send(line)

    # ------------------------------------------------------------------------------------------------- state
    drama_spec = "same"

    def _reset(self):
        self.phase = "off"          # off loading door greet main final over
        self.stage = stagemod.Stage(self.clock.now)
        self.phone_timer = None
        self.ring_plan = None            # the phone call of this evening: {"at": progress, "who": ..., "what": ..., "act": ...}
        self.call_planned = False
        self.answerer = ""          # who is about to go to the phone
        self.caller = None          # who is on the phone: {"woman": bool, "lines": [...], "sound": {line: (pcm, rate)}}
        self.on_call = False        # the guest is talking to them
        self.call_timer = None
        self.pour_tries = 0         # the game could not start the drinks: try once more
        self.took_back = False      # the guest has just given up a wish for a drink
        self.offered = False        # Trip has offered a round by himself
        self.pouring = None         # the turn in which he does
        self.resume = None
        self.brief = None           # what the writer is told: lean.Brief, or local.LocalBrief for a small model
        self.drama = None           # the director beside it: drama.Director or local.CardDirector
        self.moment = ""            # something that has to be played in the next turn (a glass is being offered)
        self.epilogue, self.end_since = None, 0.0
        self.end_text = None
        self.guest_words = ""       # what the guest said lately, for the period filter
        self.story = None
        self.system = ""
        self.cur = None             # committed turn being spoken
        self.next = None            # prepared turn
        self.by_cue = {}
        self.queue = []             # sent and not over, in play order
        self.head_since = 0.0
        self.cues_seen = False
        self.booted = self.begun = self.ready_sent = False
        self.knocked = self.entered = self.left = False
        self.typing = False         # the guest is typing: nothing new is begun
        self.typing_timer = None
        self.held = False           # the game keeps the lines it has back (HOLD), for a few seconds at most
        self.held_timer, self.held_at = None, 0.0
        self.thinking = False
        self.next_at = 0.0
        self.t_enter = None
        self.last_say = 0.0
        self.pos = {"zone": "outside", "near": "none", "looking": "away"}
        self.cool = {}
        self.silent_since, self.owing = None, None      # an online writer owes an answer since then; the turn and the job
        self.patient = False        # the player has decided to wait for a slow one
        self.fails = self.down = 0  # turns without a line; real errors of the writer in a row
        self.stuck, self.stuck_at, self.owed = False, 0.0, None     # the writer is out: since when, and the turn he owes the guest
        self.choices.clear()
        self.choices.done.clear()
        self.choices.out.clear()
        self.retry_at = 0.0
        self.last_state = ""
        self.script = []            # transcript blocks
        self.page_line = None
        self.saved = False
        self.final_timer = None
        self.final_replies = 0
        self.door_timer = None
        self.open_at = None         # when Trip opens by himself; None = only when somebody knocks
        self.doors = 0              # how many pieces of the quarrel behind the door have been written
        self.reviving = False
        self.doorway = False
        self.follows, self.last_len = False, 0      # the guest's line goes on from the one just before
        self.asked = False          # the last turn put a question to the guest
        self.welcomed = False       # they have said why the guest was asked to come tonight
        self.meanwhile = []         # what the guest did during a line that goes on: it belongs behind that line
        self.turn_ids = getattr(self, "turn_ids", None) or itertools.count(1)
        self.opts = {}
        self.t_begin = None

    def cfg(self):
        return cfgmod.scene(self.get_cfg())

    # ------------------------------------------------------------------------------------------------- SCENE
    def _in_scene(self, rid, p):
        op = str(p.get("op", ""))
        if op == "start":
            self._start(p)
        elif op == "player":
            self._player(p)
        elif op == "stop":
            self._abort_all(400)
            self._save_transcript()
            if self.drama:
                self.drama.close()
            resumemod.forget(self.base)
            self._reset()
        else:
            self.send("ERR %d bad-request unknown scene op %s" % (rid, clean_text(op, 30)))

    def _player(self, p):
        name = re.sub(r"[^\w' .-]", "", clean_text(p.get("player", ""), 40)).strip()
        self.opts.update(player=name or self.opts.get("player", ""), gender=p.get("gender") or self.opts.get("gender", ""))
        self.stage.name, self.stage.gender = self.opts["player"], self.opts["gender"]
        if self.story:
            new = self.story.name != self.opts["player"]
            self.story.name, self.story.gender = self.opts["player"], self.opts["gender"]
            if new and self.phase == "door" and not self.begun and self.next and self.next.kind == "door":
                self._drop(self.next)       # they were arguing about somebody without a name: write it again
                self._prepare_door()

    def _start(self, p):
        if self.phase != "off":
            self._abort_all(200)
            self._save_transcript()
        if self.drama:                  # nothing it still thinks about belongs to the new evening
            self.drama.close()
        self._reset()
        self.opts = dict(p)
        self.resume = resumemod.load(self.base) if p.get("resume") else None
        if not p.get("resume"):         # only a crash may bring an evening back
            resumemod.forget(self.base)
        if self.resume:                 # the helper was restarted in the middle of an evening
            self.opts.update(story=self.resume["story"], seed=self.resume["seed"], length=self.resume["length"])
        self._player(p)
        self.phase = "loading"
        self.booting = True
        self.boot_id += 1
        self.send("SCENE 0 loading preparing the evening")
        threading.Thread(target=self._boot, args=(self.boot_id, dict(self.opts)), name="scene-boot", daemon=True).start()

    def _boot(self, bid, o):
        """Everything slow: slots, model, card, first prompt. Runs once per start on its own thread."""
        def progress(s):
            if bid == self.boot_id:
                self.send("SCENE 0 loading %s" % clean_text(s, 120))
                self.send("LOG info %s" % clean_text(s, 200))
        try:
            t0 = time.monotonic()
            c = self.cfg()
            notes = []
            book = bookmod.Book(self.base, c["script"], c["opts"], str(o.get("content") or "mature") == "tv")
            if book.trouble:
                notes.append(book.trouble)
            if self.pool is None:
                path = c["slotsFile"] or os.path.join(self.base, "data", "slots.json")
                if not os.path.isfile(path):
                    raise brainmod.BrainError("data/slots.json is missing (see Status in the launcher)")
                self.pool = slotmod.SlotPool.load(path, self.clock.now)
            if self.player:
                slotmod.silence_all(self.pool)
                self.pool.cleanup()
            self.pool.release_all()
            if self.library is None:
                self.library = storymod.Library(self.base)
            if self.brain is None or self.brain.backend is None:
                # the voices first: they only take the graphics card when enough of it is free, the model takes the rest
                brainmod.unload_ollama_models(c["url"])
                if c["standIn"] == "auto":
                    self._pick_voice(c, progress)
            early = self._early_drama(c)
            seed = int(o.get("seed") or random.randrange(1 << 30))
            name = str(o.get("story") or "random")

            def writer():
                if self.brain is None:
                    self.brain = brainmod.Brain(c, self.log_dir, lambda job, kind, data: self.q.put(("brain", job, kind, data)), progress)
                if self.brain.backend is None or not self.brain.backend.alive():
                    self.brain.cfg = c
                    self.brain.progress = progress
                    self.brain.start()
            if name == "fresh" and c["backend"] in ("claude", "deepseek"):      # an online writer invents the story while the voices load
                writer()
                pen = threading.Thread(target=lambda: out.append(self.write_card(seed, o.get("idea"), book, progress)), name="scene-card", daemon=True)
                out = []
                pen.start()
                self.speech.warm(lambda s: None)
                pen.join()
                name = out[0] if out and out[0] else ""
            else:
                self.speech.warm(progress)
                writer()
                if name == "fresh":
                    name = self.write_card(seed, o.get("idea"), book, progress)
            if not name:
                name = "random"
                notes.append("The new story did not work out, so tonight's story is drawn from the others.")
            evening = self.library.compose(name, seed, book.slug if book.people() else "", self.resume.get("last") if self.resume else 0)
            st = storymod.Story(evening, str(o.get("length") or "normal"), str(o.get("content") or "mature"))
            st.book = book
            st.name, st.gender = self.opts.get("player", ""), self.opts.get("gender", "")
            brief = (localmod.LocalBrief if getattr(self.brain.backend, "small", False) else leanmod.Brief)(self.base, st, self.stage)
            system = brief.system()
            progress("setting the scene")
            self.brain.warm([{"role": "system", "content": system}])
            page.begin(self.base)
            log.info("scene: booted in %.1f s: card %s seed %d length %s content %s, system prompt %d chars, voice %s",
                     time.monotonic() - t0, evening.card["id"], seed, st.length, st.content, len(system), self.speech.name())
            if book.own or name == "fresh" or c["opts"] != bookmod.options({}):
                log.info("scene: script %s (%s), options %s", book.slug or "-", " ".join(book.own), {k: v for k, v in c["opts"].items() if v != bookmod.options({})[k]})
            self.context.start(evening.title)
            drama, own, why = self._director(c["drama"], st, brief, progress=progress, early=early)
            drama.start_plan(dramamod.load_mix(self.base))
            self.q.put(("call", lambda: self._booted(bid, st, system, brief, drama, own, why, notes)))
        except Exception as e:
            log.exception("scene boot")
            msg = brainmod.friendly(e, brainmod.nice(*brainmod.writes(self.cfg())) if isinstance(e, brainmod.BrainError) else "the AI helper")
            self.q.put(("call", lambda: self._boot_failed(bid, msg)))

    def _boot_failed(self, bid, msg):
        if bid == self.boot_id:
            self.booting = False
            self.phase = "off"
            self.send("LOG error %s" % clean_text(msg, 300))
            self.send("SCENE 0 error %s" % clean_text(msg, 200))

    # -- who runs the drama
    def _early_drama(self, c):
        """An online drama manager of its own says hello while the voices and the writer load. -> function that waits for it"""
        own = brainmod.split_spec(c["drama"])
        if own[0] not in ("claude", "deepseek") or own == brainmod.writes(c) or not c["director"]:
            return None
        out = {}

        def run():
            try:
                out["got"] = brainmod.open_backend(brainmod.cfg_for(c, *own), self.log_dir)[0]
            except Exception as e:
                out["why"] = e
        th = threading.Thread(target=run, name="drama-start", daemon=True)
        th.start()

        def wait():
            th.join()
            if "why" in out:
                raise out["why"]
            return out["got"]
        return wait

    def _director(self, spec, st, brief, writer=None, progress=lambda s: None, early=None):
        """(drama manager, its own backend or None, None or what is wrong with it). Blocking. writer: (backend, settings) when it is
        about to change. Without the chosen model tonight's card gives the steps, and the player is told (standIn ask) or the
        writer's model takes over (auto)."""
        bk, wc = writer or (self.brain.backend, self.brain.cfg)
        c = self.cfg()
        own, backend, mine, why = None, bk, None, None
        if not c["director"]:
            spec = "cards"
        if spec not in ("same", "cards") and brainmod.split_spec(spec) != brainmod.writes(wc):
            own = brainmod.split_spec(spec)
            try:
                have = self.drama_backend
                if have is not None and getattr(have, "who", None) == own and have.alive():
                    backend = mine = have
                else:
                    progress("waking the drama manager")
                    backend = mine = early() if early else brainmod.open_backend(dict(brainmod.cfg_for(c, *own), logName="facade-drama.log", partly=True), self.log_dir, progress)[0]
                    mine.who = own
            except Exception as e:
                log.warning("drama manager %s: %s", spec, e)
                why, backend = brainmod.friendly(e), bk
                if c["standIn"] == "auto":
                    self.voice_note = self.voice_note or "%s cannot run the drama (%s), so the writer does it." % (brainmod.nice(*own), why)
                    own, spec, why = None, "same", None
        small = getattr(backend, "small", False)
        cards = spec == "cards" or why or not hasattr(backend, "side")
        full = not cards and (not small or bool(own) and brainmod.directs(own[1]))
        cls = localmod.CardDirector if not full else localmod.Coach if brief.small else dramamod.Director
        d = cls(backend, brief, st, st.length, self._seen_endings(st), lambda f: self.q.put(("call", f)))
        name = brainmod.nice(*(own or brainmod.writes(wc)))
        if cards:
            self.context.nobody("Tonight's story card", "No model runs the drama. Tonight's story card gives the steps, one after the other, and counts what the guest does to choose the ending.")
        else:
            d.sent = lambda d, system, message, schema: self.context.told("drama", name, backend, system, message, {"schema": schema})
        if cards:
            d.quiet = True
        d.own = own
        if full or own:
            who = own or brainmod.writes(wc)
            d.failed = lambda why, hard: self._drama_failed(d, who, why, hard)
        log.info("scene: %s runs the drama: %s", "nobody" if cards else brainmod.nice(*(own or brainmod.writes(wc))), cls.__name__)
        return d, mine, why and (own, why)

    def _seen_endings(self, st):
        return self.library.recent_endings() if st.book.opts["newEndings"] else []

    def _drama_failed(self, d, who, why, hard):
        if d is not self.drama or self.stuck or self.cfg()["standIn"] != "ask":
            return
        if d.own is None and hard:
            return                  # the writer has the same problem and will say so
        self.choices.drama(who, why)

    def _take_drama(self, d, mine):
        """The new drama manager knows what the last one knew."""
        old, self.drama = self.drama, d
        if old:
            if not isinstance(d, localmod.CardDirector) or isinstance(d, localmod.Coach):
                d.plan = old.plan if (old.plan or {}).get("beats") else d.plan
                d.view = old.view if (old.view or {}).get("guest") else d.view
            d.seen_at = max(0, self.story.turns - 1)
            old.close()
        self._close_drama(mine)
        self.drama_backend = mine

    def _close_drama(self, but=None):
        b, self.drama_backend = self.drama_backend, None
        if b is not None and b is not but:
            b.close()

    def direct_on(self, spec):
        """The player has decided who runs the drama from now on."""
        st, brief = self.story, self.brief

        def then(x):
            d, mine, why = x
            if brief is not self.brief:         # the writer has changed meanwhile and brought his own
                d.close()
                return
            self.drama_spec = spec
            self._take_drama(d, mine)
            if why:
                self.choices.drama(*why)
        self.choices._later("drama", lambda: self._director(spec, st, brief), then)

    # -- who writes
    def _writer_stopped(self, t, why, spoken):
        """standIn ask: the writer cannot go on. The evening waits, and the guest's last words with it."""
        if not self.ready_sent:
            self._abort_all(100)
            self._boot_failed(self.boot_id, brainmod.friendly(why, brainmod.nice(*brainmod.writes(self.brain.cfg))))
            return
        log.warning("scene: the evening waits for a writer: %s", why)
        self.stuck, self.stuck_at, self.silent_since = True, self.clock.now(), None
        if t is self.next:
            self._drop(t)
        elif t and t is self.cur and not spoken:
            t.dead = t.finished = True
            self.owed = t if t.answers or t.end else None
        self._think(False)
        self.choices.writer(why)

    def write_on(self, kind, model):
        """The player has decided who writes from now on."""
        if self.brain.backend is not None and self.brain.backend.alive() and brainmod.writes(self.brain.cfg) == (kind, model):
            self.patient = True         # "try again": the same short wait would only end in the same question
            self._go_on()
            return
        c, st = brainmod.cfg_for(self.cfg(), kind, model), self.story
        self.send("NOTICE 0 %s" % clean_text("%s is getting ready. This can take a moment." % self.choices.label(kind, model), 200))

        def work():
            b = None
            try:
                b, cfg = brainmod.open_backend(c, self.log_dir)
                brief = (localmod.LocalBrief if getattr(b, "small", False) else leanmod.Brief)(self.base, st, self.stage)
                brainmod.warm_up(b, [{"role": "system", "content": brief.system()}])
                return b, cfg, brief, self._director(self.drama_spec, st, brief, (b, cfg))
            except Exception as e:
                log.warning("scene: %s cannot write: %s", model, e)
                if b:
                    b.close()           # or it keeps the graphics card's memory
                return brainmod.friendly(e, self.choices.label(kind, model)) or type(e).__name__

        def then(x):
            if isinstance(x, str):
                self.choices.failed(kind, model, x)
                return
            b, cfg, self.brief, (d, mine, why) = x
            old, self.brain.backend, self.brain.cfg, self.patient = self.brain.backend, b, cfg, False
            self.system = self.brief.system()
            if self.next:
                self._drop(self.next)
            self._take_drama(d, mine)
            if old:
                old.close()
            log.info("scene: %s writes on", brainmod.nice(kind, model))
            if why:
                self.choices.drama(*why)
            self._go_on()
        self.choices._later("writer", work, then)

    def _go_on(self):
        """The writer is back: the time that was spent waiting never happened, and the guest gets the answer."""
        now, self.stuck = self.clock.now(), False
        if self.t_enter is not None:
            self.t_enter += now - self.stuck_at
            self.stage.t_enter = self.t_enter
        self.fails, self.down, self.retry_at = 0, 0, 0.0
        if self.next and self.next.dead:
            self.next = None
        o, self.owed = self.owed, None
        if o:
            t = self._new_turn(o.kind, commit=True, end=o.end)
            t.answers = o.answers
            self.cur = t
            self._think(True, self.story.guest.target)
        else:
            self.next_at = min(self.next_at, now + 0.5) if self.phase == "main" else self.next_at

    def _pick_voice(self, c, progress):
        """One graphics card for the voices and the model, and the voices load first: a large model gets the smaller voices beside it."""
        self.voice_note = ""
        get = getattr(self.speech, "get_engine", None)
        asked = get().acting() if get and hasattr(get(), "acting") else self.get_cfg()["tts"]["engine"] in ("auto", "breeze")
        if c["backend"] not in ("auto", "direct", "ollama") or not asked or not self.use_voice or not get or not hasattr(get(), "warmup"):
            return
        st = get().status() or {}
        if st.get("state") == "loading":        # it has begun by itself: only when it is there is its size known
            self.speech.warm(progress)
            st = get().status() or {}
        try:
            v = brainmod.voice_beside(c, int(st.get("vram_mb") or 0) if st.get("device") == "gpu" else 0, tts_neural.here() or ["breeze"])
        except brainmod.TooBig:
            raise
        except brainmod.BrainError:             # not installed: Brain.start looks for another one
            return
        log.info("scene: %s speaks beside %s", v, c["model"])
        if v != "breeze":
            self.voice_note = "The %s speak tonight: %s and the acting voices do not fit on the graphics card together." % ("Kokoro voices" if v == "kokoro" else "plainer realistic voices", c["model"])
            self.use_voice(v)
            self.other_voice = True
        elif self.other_voice:
            self.use_voice("")
            self.other_voice = False

    def write_card(self, seed, idea="", book=None, progress=lambda s: None):
        """A new story by the writer's model, around the player's idea when there is one; its id, or None when it fails twice. Blocking."""
        book, backend = book or self.book, self.brain.backend
        idea = storymod.clean_idea(idea)
        progress("writing a new story%s" % (" from your idea" if idea else ""))
        for i in range(2):
            t0 = time.monotonic()
            try:
                card = storymod.write_card(backend, self.base, book, self.library.cards, seed + i, idea)
                bad = storymod.validate_card(card)
                log.info("scene: wrote card %s in %.1f s%s", card["id"], time.monotonic() - t0, (": " + "; ".join(bad)) if bad else "")
                if not bad:
                    self.library.save_written(card)
                    return card["id"]
            except Exception as e:
                log.warning("scene: writing a card failed after %.1f s: %s", time.monotonic() - t0, e)
                if getattr(e, "hard", False):
                    break
            progress("trying the new story once more")
        return None

    def _booted(self, bid, st, system, brief, drama, own=None, why=None, notes=()):
        if bid != self.boot_id or self.phase != "loading":
            drama.close()
            if own:
                own.close()
            return
        self._close_drama(own)
        self.drama_backend, self.drama_spec = own, self.cfg()["drama"]
        if why:
            self.choices.drama(*why)
        self.booting = False
        self.booted = True
        self.speech.tell = lambda s: self.send("NOTICE 0 %s" % clean_text(s, 200))
        if getattr(self.speech, "notice", ""):
            self.send("NOTICE 0 %s" % clean_text(self.speech.notice, 200))
        for x in ([self.voice_note] if self.voice_note else []) + list(notes):
            self.send("NOTICE 0 %s" % clean_text(x, 200))
        if getattr(self.brain, "notice", ""):
            self.send("NOTICE 0 %s" % clean_text(self.brain.notice, 200))
        self.story, self.system, self.book = st, system, st.book
        st.stage = self.stage
        self.brief = brief
        if self.drama:
            self.drama.close()
        self.drama = drama
        self.stage.rng = st.rng
        st.name, st.gender = self.opts.get("player", ""), self.opts.get("gender", "")
        if self.resume:
            resumemod.apply(self, self.resume)
            self.phase, self.begun, self.knocked, self.welcomed = "main", True, True, True
            self.choices.begin()
            self.cur = Turn(next(self.turn_ids), "idle")
            self.cur.finished = self.cur.dead = self.cur.committed = True
            self.t_begin = self.last_say = self.clock.now()
            self.moment = "There was a short silence; the evening simply goes on."
            self._state()
            self.send("SCENE 0 ready")
            self.ready_sent = True
            return
        self.phase = "door"
        self._state()
        self._prepare_door()

    def _prepare_door(self):
        self.doors += 1
        self.next = self._new_turn("door")

    def _more_behind_the_door(self, now):
        """Trip will not open for a while: the quarrel goes on, up to three pieces of it."""
        return not self.knocked and self.doors < 3 and (self.open_at is None or self.open_at - now > 22)

    # ------------------------------------------------------------------------------------------------- EV
    def _in_ev(self, rid, p):
        t = str(p.get("t", ""))
        if self.phase in ("off", "over") or (not self.booted and t not in ("begin", "pos")):
            return
        if t != "pos" and not self.begun:
            self._begin()
        if t in SIGNS or t == "pos" and self.pos["zone"] != str(p.get("zone", self.pos["zone"])):
            self.alone, self.waiting = 0, False
        f = getattr(self, "_ev_" + t, None)
        if f:
            f(p)
        else:
            log.info("scene: unknown event %r", t)

    def _begin(self):
        """The game is live: the couple can be heard behind the door from now on."""
        self.begun = True
        self.choices.begin()
        self.t_begin = self.clock.now()
        wait = self.cfg()["openAfterMs"] / 1000.0
        if wait > 0:
            self.open_at = self.t_begin + wait
            self.door_timer = self.later(wait, self._open_door)

    def _ev_begin(self, p):
        pass

    def _ev_knock(self, p):
        if self.phase != "door" or self.knocked:
            return
        self.knocked = True
        self._write("(%s knocks on the front door.)" % self._name())
        self._open_door()

    def _open_door(self):
        """A knock, or enough waiting: whoever is talking stops, Trip opens."""
        self.stop_timer(self.door_timer)
        if self.phase != "door":
            return
        self.phase = "greet"
        if self.cur and not self.cur.finished:
            self._stop_cur()
        self.send("ACT %d 1 open_door" % next(self.acts))
        self._write("(Trip opens the front door.)")
        self.next_at = self.clock.now() + (0.9 if self.knocked else 0.3)
        self._wake_at(self.next_at)
        if self.next and self.next.kind != "greet":
            self._drop(self.next)
        if self.next is None:
            self.next = self._new_turn("greet")

    def _ev_entered(self, p):
        if self.entered:
            return
        self.entered = True
        self.t_enter = self.stage.t_enter = self.clock.now()
        if self.resume:
            self.t_enter = self.stage.t_enter = self.clock.now() - 60.0 * self.resume["elapsed"]
            self.stage.zone = "living"
            self.next_at = self.clock.now() + 2.0
            self._wake_at(self.next_at)
            return
        self.stage.zone = "living"
        self.story.act = 1
        self.last_say = self.last_say or self.clock.now()
        if self.phase == "door":        # walked in without knocking
            self._open_door()
        self._write("(%s comes in.)" % self._name())
        self.library.played(self.story.ev)
        self._state()

    def _ev_left(self, p):
        if self.left or self.phase in ("final", "over") and self.story.ending == "throw_out":
            return
        self.left = True
        self._write("(%s leaves.)" % self._name())
        if not self.entered:
            self._abort_all(200)
            self._finish("player_leaves", "The guest never came in.")
            return
        self.story.ending = "player_leaves"
        self._abort_all(250)
        if self.stuck:              # nobody can write the last lines
            self._finish("player_leaves")
            return
        self.phase = "final"
        self.cur = self._new_turn("final", commit=True, end="player_leaves")

    def _ev_typing(self, p):
        on = bool(p.get("on"))
        self.stop_timer(self.typing_timer)
        if on:
            if not self.held and self._lets_type():
                self.held, self.held_at = True, self.clock.now()
                self.send("HOLD 0 1")
                self.held_timer = self.later(self.cfg()["lineHoldMs"] / 1000.0, self._release)
            self.typing = True
            pre = getattr(self.brain.backend, "prefetch", None) if self.brain else None
            if pre:                         # a cloud model: have a fresh connection open when the line arrives
                pre()
            self.typing_timer = self.later(self.cfg()["typingHoldMs"] / 1000.0, self._typing_over)
        elif self.typing:
            # the game reports "off" just before the line itself arrives
            self.typing_timer = self.later(1.2, self._typing_over)

    def _lets_type(self):
        """Do finished lines wait for what the guest is typing? Not while they throw the guest out, and not when it is too late for an answer:
        then they talk over it."""
        return not (self.phase == "final" and (self.left or self.story.ending == "throw_out" or self.final_replies >= 2))

    def _release(self):
        """The game goes on with the lines it has, whether or not the guest is still typing."""
        self.stop_timer(self.held_timer)
        if self.held:
            self.held = False
            self.send("HOLD 0 0")
            if self.queue and self.queue[0].state == "sent":
                log.info("scene: a line that was ready has waited up to %.1f s for the guest's typing", self.clock.now() - self.held_at)
            self.head_since = self.clock.now()

    def _typed(self):
        """The guest's line has arrived, or none will: whatever becomes of it, nobody waits for it any more."""
        self.stop_timer(self.typing_timer)
        self.typing = False
        self._release()

    def _typing_over(self):
        if self.typing:
            self.next_at = max(self.next_at, self.clock.now() + 0.6)
        self._typed()

    def _ev_say(self, p):
        text = clean_text(p.get("text", ""), 400)
        if not text or self.left:
            self._typed()
            return
        now = self.clock.now()
        if self.choices.answer(text):       # not a line of the play
            self._typed()
            return
        if self.on_call and self.phase == "main":
            self._typed()
            self._said_on_phone(text)
            return
        if self.phase == "final" and self.final_replies >= 2:       # too late: the last lines run
            self._write_line(self._name().upper(), text)
            self._typed()
            return
        self._interrupt()
        self._typed()               # after the cut, so that no old line starts in between
        # the game cuts a typed line at about 36 characters, so a thought often comes in two: join them when nobody spoke in between
        me = self._name().upper() + "\n"
        joined = bool(self.script and self.script[-1].startswith(me) and now - self.last_say < 9.0)
        if joined:
            self.script[-1] += " " + text
        else:
            self._write_line(self._name().upper(), text)
        follows = bool(not joined and self.last_say and now - self.last_say < 7.0 and self.last_len >= 28)
        self.follows, self.last_len = follows, len(text)
        self.last_say = now
        self.guest_words = (self.guest_words + " " + text)[-500:]
        self.story.addressed = self.pos["looking"] if self.pos["looking"] in WHOM else None
        self.story.guest_said(text)
        if joined:                  # judged by the whole sentence
            self.story.guest.text = self.script[-1].split("\n", 1)[1]
        self.took_back = self.took_back and joined          # "never mind": the first half of the sentence does not count any more
        whole = text if self.took_back else self.story.guest.text
        if self.story.guest.kind not in NO_HOST and (self.story.guest.kind == "drink" or self.stage.wants_drink(whole)) and not self.stage.withdraws(text):
            self.stage.asked(again=joined and self.stage.wishing())
        elif self.stage.withdraws(text):
            log.info("scene: the guest does not want a drink any more")
            self.stage.withdrawn()
            self.took_back = self.offered = True
        else:
            self.stage.said(whole if self.story.guest.kind not in NO_HOST else "")
        self.story.idle_streak = 0
        self.retry_at = 0.0
        if self.phase == "door" and not self.knocked:       # talking through the closed door counts as a knock
            self.knocked = True
            self._open_door()
            self._drop(self.next)
        t = self._reply()
        t.t_say = now
        self._think(True, self.story.guest.target)

    def _reply(self):
        """The brain call that answers the guest."""
        st = self.story
        if self.phase == "greet" and self.entered:
            self.phase = "main"
        end = st.ending if self.phase == "final" else None
        if self.brief.must_out() and self.phase in ("main", "final"):
            end = "throw_out"
        if end:
            st.ending, self.phase = end, "final"
            self.final_replies += 1
        t = self._new_turn("final" if end else "reply", commit=True, end=end)
        if t.end and self.phase != "final":
            self.phase = "final"
            self.final_replies += 1
        t.answers = True
        self.cur = t
        return t

    def _ev_gesture(self, p):
        g, to = str(p.get("g", "")), str(p.get("to", ""))
        if g not in GESTURE or to not in WHOM or self.left:
            return
        st, now = self.story, self.clock.now()
        what = GESTURE[g] % WHOM[to]
        block = "(%s %s.)" % (self._name(), what)
        key = g + to
        ignored = now < self.cool.get(key, 0) or self.phase not in ("greet", "main", "final") or not self.entered or self.final_replies >= 2
        if not ignored:
            self._interrupt()           # first: what was cut off was said before
        if any(u.state == "playing" for u in self.queue):
            self.meanwhile.append(block)
        else:
            self._write(block)
        if g in ("hug", "comfort"):
            if to == "grace":
                st.grace = min(5, st.grace + 0.6)
            else:
                st.trip = min(5, st.trip + 0.6)
            st.guest.side[to] += 0.3
        elif g == "kiss":
            st.guest.side[to] += 0.5
        st.gesture(g, to)
        st.remember(what)
        if ignored:
            return
        self.cool[key] = now + (3 if g in ("kiss", "throw_drink") else 10)
        if self.phase == "greet":
            self.phase = "main"
        end = "throw_out" if self.brief.must_out() else st.ending if self.phase == "final" else None       # an evening that is ending goes on ending
        if end:
            st.ending, self.phase = end, "final"
            self.final_replies += 1
        self.cur = self._new_turn("event", commit=True, end=end)
        self.cur.answers = True
        self.cur.t_say = now
        self._think(True, to)

    def _ev_object(self, p):
        a, o = str(p.get("a", "")), str(p.get("o", ""))
        if o in ("elevatorButton", "frontDoor", "grace", "trip", "player"):
            return
        name = storymod.object_name(o)
        verb = {"pickup": "picks up", "putdown": "puts down", "use": "uses"}.get(a)
        if not verb:
            return
        if o == "eightball" and a == "use":
            verb = "shakes"
        elif a == "use" and o in ("playerDrink", "graceDrink", "tripDrink"):
            verb = "drinks from"
        if a != "putdown" or self.stage.held_key == o or o not in ("graceDrink", "tripDrink", "playerDrink") or o == "playerDrink" and self.stage.glass["guest"]:
            self._write("(%s %s %s.)" % (self._name(), verb, name))         # the game does not always say that a glass was taken: then nobody put it down either
        st, now = self.story, self.clock.now()
        if a == "putdown":
            self.stage.held = self.stage.held_key = None
            if o == "phone" and self.on_call:
                self._hung_up(by_guest=True)
            return
        if a == "pickup":
            self.stage.held, self.stage.held_key, self.stage.held_at = name, o, self.clock.now()
        if o == "phone" and self.stage.phone and self.stage.phone[0] == "ringing":
            self._phone_over("guest")
            st.remember("picked up the phone while it was ringing")
            self._answer_phone()
            return
        st.guest_touched(o)
        loaded = o in st.ev.card["room"] or any(o in s["objects"] for i, s in st.ev.secrets.items() if i not in st.revealed)
        cooled = now >= self.cool.get("object", 0) and now >= self.cool.get(o, 0)
        if cooled and (loaded or o in ("phone", "answeringMachine") or st.rng.random() < 0.5):
            self.cool["object"] = now + 35
            self.cool[o] = now + 150
            self._rethink()

    def _ev_drinks(self, p):
        """What became of the drinks. The game could not make them (somebody held his arm, the door was in the way): once more, a little later.
        When it does not work at all, he leaves the bar and both of them know that there is nothing to drink."""
        sg = self.stage
        if p.get("ok"):
            sg.fill()
            self.pour_tries = 0
            if p.get("bar"):
                sg.on_bar = True
                self._write("(Trip puts %s's new glass on the bar.)" % self._name())
                self.moment = "Trip has put the new glass on the bar, because %s did not take it. He says in a few words where it stands." % self._name()
                self._rethink()
                return
            if not sg.told:
                self._write(("(Trip fills %s's glass again.)" if sg.had and sg.glass["guest"] else "(Trip gives %s a drink.)") % self._name())
            sg.told = True
            self._rethink()
            return
        log.info("scene: no drinks: %s", clean_text(str(p.get("why", "")), 80))
        sg.undo("trip", "make_drinks")
        if self.phase != "main":
            return
        if self.pour_tries < 3:
            self.pour_tries += 1
            self.later(4.0, self._pour_again)
        else:
            self._no_drink()

    def _pour_again(self):
        if self.phase == "main" and not self._pour(quiet=True) and not self.stage.is_mixing():
            self._no_drink()

    def _no_drink(self):
        sg, self.pour_tries = self.stage, 0
        sg.refused()                # no fourth walk to the bar for this wish
        self.send("ACT %d 1 come_back" % next(self.acts))
        sg.did("trip", "come_back")
        self._write("(Trip comes back from the bar without a drink.)")
        self.moment = "Trip has come back from the bar with nothing: he could not make the drink, and %s has not got one. He admits it in a few words and promises no other one now." % self._name()
        self._rethink()

    def _pour(self, quiet=False):
        """Trip goes to the bar, mixes and serves: the game's own behaviour, with real glasses. True when he goes."""
        verb = self.stage.pour_verb()
        if self.phase != "main" or not verb:
            return False
        self.send("ACT %d 1 %s" % (next(self.acts), verb))
        self.stage.did("trip", verb)
        if not quiet:
            self._write("(Trip goes to the bar %s.)" % ("to make drinks" if verb == "make_drinks" else "for another round"))
        return True

    def _serve(self, t):
        """After a turn: a drink that was asked for, and not refused, is made, whatever the writer forgot. One wish, one drink."""
        sg = self.stage
        if t is self.pouring:
            self.pouring = None
            self._pour()
        elif t.kind == "reply" and not t.end and (sg.wishing() or sg.hinting()) and self.story.guest.kind not in NO_HOST:
            said = [(u.who, u.text, u.to) for u in t.utts if u.text]
            v = stagemod.verdict(said, sg.asks)
            if not sg.wishing():        # a line with a drink in it: only their yes makes a wish of it
                v = -1 if v == -1 else 1 if v == 1 and any(sg.pours(w, x) for w, x, _ in said) else None
            if v is not None and v < 0:
                sg.refused()
                self.offered = True             # and a minute later he does not offer one by himself
            elif v == 0 and sg.asks <= 1 and stagemod.doubtful(said):
                sg.doubt = True
            elif v or v == 0 and not sg.doubt:
                self._pour()

    def _ev_offer(self, p):
        """Trip stands in front of the guest with the drink he has made."""
        self.stage.offer()
        self.moment = "Trip is standing in front of %s and holds out the drink he has made; he says so in one short line." % self._name()
        if self.phase == "main":
            self._rethink()

    def _ev_posture(self, p):
        self._write("(%s %s.)" % (self._name(), "sits down on the couch" if p.get("sit") else "gets up from the couch"))

    def _ev_pos(self, p):
        old = dict(self.pos)
        self.stage.position(p.get("zone"), p.get("near"), p.get("grace"), p.get("trip"))
        self.pos.update({k: str(p[k]) for k in ("zone", "near", "looking") if k in p})
        now = self.clock.now()
        if self.phase != "main" or not self.entered:
            return
        z = self.pos["zone"]
        if z != old["zone"]:
            cd = {"kitchen": 150, "door": 70, "outside": 40}.get(z, 0)
            if cd and now - (self.t_enter or now) > 25 and now >= self.cool.get(z, 0):
                self.cool[z] = now + cd
                self._rethink()

    def _ev_glasses(self, p):
        """Who holds a glass, as the game sees it: the only truth about drinks."""
        got = self.stage.glasses(p.get("guest"), p.get("trip"), p.get("grace"))
        if "guest" in got and self.stage.given:         # else: their own glass, which stood somewhere (_ev_object writes that)
            if not self.stage.told:
                self._write("(Trip gives %s a drink.)" % self._name())
            self.stage.told = True
            if self.phase == "main":
                self._rethink()

    def _ring(self, patience=9.0):
        """It really rings, and both of them look at it. After so many seconds the machine takes the call."""
        if self.stage.phone and self.stage.phone[0] == "ringing":
            return
        self.stage.phone, self.stage.phone_by = ("ringing", self.clock.now()), ""
        self.send("ACT %d -1 phone_ring" % next(self.acts))
        self._write("(The phone rings.)")
        for who in ("grace", "trip"):
            if not self.stage.in_kitchen(who):
                self.send("ACT %d %d look_at phone" % (next(self.acts), brainmod.WHO[who]))
        self.phone_timer = self.later(patience, lambda: self._phone_over("machine"))

    def _plan_call(self):
        """Most evenings the phone rings once: the call that the story card has in store, or one of the usual people."""
        self.call_planned, st = True, self.story
        for act, at in ((2, 0.40), (3, 0.68)):
            w = st.ev.twists.get(act) or ""
            if re.search(r"\b(?:phone|answering machine|the machine|calls)\b", w, re.I):
                who = "" if re.search(r"\bmachine\b", w, re.I) else "grace" if w.startswith("Grace") else "trip"
                self.ring_plan = {"at": at, "who": who, "what": w, "act": act,
                                  "woman": bool(re.search(r"\b(?:mother|sister|daughter|woman|aunt|she|her)\b", re.sub(r"^\w+(?:'s)?", "", w), re.I))}
                return
        calls = self.library.mix.get("calls") or []
        if calls and st.rng.random() < 0.8:
            who, what, sex, lines = st.rng.choice(calls)
            self.ring_plan = {"at": st.rng.uniform(0.28, 0.6), "who": who, "what": what, "woman": sex == "f", "lines": lines, "act": None, "ask": st.rng.random() < 0.5}

    def _call_due(self, now):
        """It rings between two turns. Not while somebody types, mixes drinks or has just said something terrible."""
        c, g, t = self.ring_plan, self.story.guest, self.cur
        if self.phase != "main" or not self.entered or self.left or self.stuck or self.typing or self.on_call or self.stage.held_key == "phone" or (t and not t.finished):
            return False
        late = self.story.progress - c["at"]
        return late >= 0 and not (self.asked and late < 0.12) and now - self.last_say > 2.0 and not self.stage.is_mixing() \
            and not g.distress and g.kind not in ("slur", "kys", "melon", "kickme")

    def _take_call(self, now):
        c, self.ring_plan = self.ring_plan, None
        if self.story.progress > 0.85:      # too late: nobody wants a new subject now
            return
        if c["act"]:
            self.story.used_twists.add(c["act"])
        who = c["who"]
        ask = who if c.get("ask") else ""       # does not want to go, and asks the guest
        self._ring(16.0 if ask else 14.0 if who else 9.0)
        log.info("scene: the phone rings: %s (%s)", c["what"], "%s asks the guest" % ask if ask else who or "nobody goes")
        self.caller = {"woman": c.get("woman", False), "lines": list(c.get("lines") or STRANGER), "sound": {}}
        threading.Thread(target=self._caller_voice, args=(self.caller,), name="caller", daemon=True).start()       # spoken in advance: whoever picks up hears it at once
        self._write("(%s)" % c["what"])
        self.answerer = "" if ask else who
        if ask:
            self.moment = "The phone is ringing, right now, in the middle of the sentence. %s does not want to answer it and asks %s to pick it up, in a few words. Every line is about the ringing phone. Nobody knows yet who is calling." % (
                WHOM[ask], self._name())
        elif who:
            self.moment = "The phone is ringing, right now. %s %s goes to the phone and answers it. In these lines %s talks into the phone, short; everybody hears only this side of it." % (c["what"], WHOM[who], WHOM[who])
        else:
            self.moment = "The phone is ringing, right now. %s Nobody picks it up, and one of them says in a few words why not." % c["what"]
        if who and self.brief.small:
            self.brief.lead = who
        self._drop(self.next)
        self.next_at = now + 1.6
        self._wake_at(self.next_at)

    # -- the guest picks up the phone
    def _caller_voice(self, c):
        for t in c["lines"]:
            if self.closed or c is not self.caller:
                return
            try:
                got = self.speech.caller(t, c["woman"]) if self.player and hasattr(self.speech, "caller") else None
            except Exception as e:
                log.warning("caller: %s", e)
                got = None
            if got:
                c["sound"][t] = got

    def _answer_phone(self):
        """The guest has the receiver: everybody else stops, and the caller speaks."""
        if not self.caller or self.phase != "main":
            return
        self._interrupt()
        self.silent_since = None        # nobody waits for the writer now
        self.on_call, self.answerer, self.moment = True, "", ""
        self.caller["left"] = list(self.caller["lines"])
        self.next_at = self.clock.now() + 600
        self.call_timer = self.later(0.7, self._caller_speaks)

    def _caller_speaks(self):
        self.stop_timer(self.call_timer)
        c = self.caller
        if not self.on_call or not c:
            return
        if not c["left"]:
            self._hung_up()
            return
        t = c["left"].pop(0)
        self._write('(On the phone, only %s can hear it: "%s")' % (self._name(), t))
        got, ms = c["sound"].get(t), slotmod.estimate_ms(t)
        if got:
            ms = 1000.0 * len(got[0]) / got[1]
            try:
                self.phone_player = self.phone_player or slotmod.LinePlayer(self.get_cfg)
                self.phone_player.play(got[0], got[1])
            except Exception as e:
                log.warning("caller: %s", e)
        self.send("NOTICE %d On the phone: %s" % (ms + 1800, clean_text(t, 200)))
        # time for an answer; whoever says nothing hears the next sentence all the same
        self.call_timer = self.later(ms / 1000.0 + (6.5 if c["left"] else 1.2), self._caller_speaks)

    def _said_on_phone(self, text):
        """What the guest types while holding the receiver is meant for the caller."""
        self._write("(%s says into the phone: \"%s\")" % (self._name(), text))
        self.last_say = self.clock.now()
        self.stop_timer(self.call_timer)
        self.call_timer = self.later(0.6, self._caller_speaks)

    def _hung_up(self, by_guest=False):
        self.stop_timer(self.call_timer)
        self.on_call, self.caller = False, None
        n = self._name()
        if by_guest and self.phone_player:
            self.phone_player.stop()
        if not by_guest:
            self.send("NOTICE 2500 %s" % clean_text("They have hung up.", 60))
        self._write("(%s)" % ("%s hangs up." % n if by_guest else "The caller hangs up."))
        self.moment = "%s has just been on the phone in front of them and has hung up. Grace and Trip only heard what %s said. They ask who it was, and one of them already has a suspicion." % (n, n)
        self.next_at = self.clock.now() + 0.8
        self._wake_at(self.next_at)

    def _phone_over(self, how):
        self.stop_timer(self.phone_timer)
        if self.stage.phone and self.stage.phone[0] == "ringing":
            self.stage.phone = (how, self.clock.now())
            self.answerer = ""
            self.send("ACT %d -1 phone_stop" % next(self.acts))

    def _rethink(self):
        """Something worth noticing happened: the prepared turn is about the past now."""
        if self.next and self.next.kind == "idle" and self.phase == "main":
            self._drop(self.next)
            self.next_at = min(self.next_at, self.clock.now() + 1.2)

    # ------------------------------------------------------------------------------------------------- CUE / ACTED
    def _in_cue(self, cue, p):
        st = str(p.get("st", ""))
        u = self.by_cue.get(cue)
        self.cues_seen = True
        if u is None:
            return
        now = self.clock.now()
        if st == "start":
            if u.state == "sent":
                u.state, u.t_start = "playing", now
                self._sound(u, p)
                self.stage.heard(u.to, u.text)
                if u.do == "go_phone":
                    self.stage.phone_by = u.who
                    self.later(1.8, lambda: self._phone_over("answered"))       # it rings until somebody is there
                if u.turn.gen_done and u.do not in stagemod.POURS:
                    self._serve(u.turn)         # all of the answer is known, and nobody said no: he goes while they talk
                if u.do == "make_drinks":
                    self._write("(Trip goes to the bar to make drinks.)")
                elif u.do == "refill":
                    self._write("(Trip goes to the bar for another round.)")
                elif u.do in ("go_kitchen", "storm_kitchen"):
                    self._write("(%s goes to the kitchen.)" % WHOM[u.who])
                elif u.do == "come_back" and u.from_kitchen:
                    self._write("(%s comes back from the kitchen.)" % WHOM[u.who])
                elif u.pours or u.who == "grace" and self.stage.thirsty() and stagemod.ORDER.search(u.text) and not re.search(r"\b(?:before|don't|stop|never|without)\b", u.text, re.I):
                    if not u.turn.gen_done or stagemod.verdict([(x.who, x.text, x.to) for x in u.turn.utts if x.text]) != -1:
                        self._pour()     # she promises a drink, or sends him to the bar, and he does not say no
                elif u.obj:
                    self.send("ACT %d %d look_at %s" % (next(self.acts), brainmod.WHO[u.who], u.obj))
        elif st in ("done", "cut", "fail"):
            if st != "done" and self.player and u.state == "playing":
                self.player.stop()
            self.by_cue.pop(cue, None)
            self.pool.release(u.slot)
            u.slot = None
            if not u.over:
                if st == "done":
                    self._heard(u, "done")
                elif st == "cut":       # the game cut it by itself
                    self._heard(u, "cut")
                else:
                    log.warning("scene: the game could not play cue %d (%s)", cue, u.text[:40])
                    self._heard(u, "done" if u.t_start else "fail")

    def _sound(self, u, p):
        """The mouth starts to move: the voice starts now, from where the character stands."""
        if not self.player or (u.pcm is None and u.live is None):
            return
        pcm, live = u.pcm, u.live
        u.pcm = u.live = None
        try:
            if pcm is None:
                self.player.play_live(live, 1.0 if live.evened else self.speech.gain.get(u.who, 2.0), float(p.get("pan", 0) or 0), float(p.get("dist", 0) or 0),
                                      1500 if p.get("shut") and u.turn.kind == "door" else 2200 if self.stage.apart(u.who) else 0)
                return
            if p.get("shut") and u.turn.kind == "door":      # the guest stands outside the closed front door; words stay understandable
                pcm = slotmod.muffle(pcm, u.rate, 1500)
            elif self.stage.apart(u.who):
                pcm = slotmod.muffle(pcm, u.rate, 2200, 0.9)
            self.player.play(pcm, u.rate, float(p.get("pan", 0) or 0), float(p.get("dist", 0) or 0))
        except Exception as e:
            log.warning("scene: the line could not be played: %s", e)
            self.send("LOG warn no sound: %s" % clean_text(str(e), 160))

    def _in_acted(self, rid, p):
        pass

    def _heard(self, u, how):
        """A line is over for us: write it down, remember it."""
        self._write_down(u, how)
        self.script += self.meanwhile
        self.meanwhile = []

    def _write_down(self, u, how):
        text, full = u.text, True
        if u.t_start is None and how != "done":
            self.stage.undo(u.who, u.do)
        if how == "cut":
            text, full = self._heard_part(u)
        u.state = "cut" if how == "cut" else ("fail" if how == "fail" else "done")
        if u in self.queue:
            self.queue.remove(u)
        self.head_since = self.clock.now()
        if how == "fail" or not text:
            u.text = ""
            return
        u.text = text
        self._write_line(u.who.upper(), text if full else text.rstrip("—") + " -- (interrupted)")
        self.story.spoke(u.who, text)
        if self.on_said:
            self.on_said(u.who, u.to, text, full)

    def _heard_part(self, u):
        if u.t_start is None:
            return "", False
        f = (self.clock.now() - u.t_start) * 1000.0 / max(1, u.dur)
        if f >= 0.9:
            return u.text, True
        words = u.text.split(" ")
        n = int(round(len(words) * f))
        if n < 1:
            return "", False
        return " ".join(words[:n]).rstrip(" ,;:.—") + "—", False

    # ------------------------------------------------------------------------------------------------- interrupting
    def _cut(self, fade=200):
        """Stop the line being spoken at the next word gap and drop what is queued."""
        play = next((u for u in self.queue if u.state == "playing"), None)
        if self.queue:
            if play:
                el = (self.clock.now() - play.t_start) * 1000.0
                left = play.dur - el
                fade = min(250, max(40, min(slotmod.word_gap_ms(play.env, el) + 30, left)))
            if self.player:
                self.player.stop()
            self.send("CUT 0 %d" % fade)
        for u in list(self.queue):
            self.pool.quarantine(u.slot, 12)        # until the game confirms
            self._heard(u, "cut")
        self.queue = []

    def _interrupt(self):
        """The guest takes the floor: stop talking, forget what was not heard."""
        self.brain.cancel()
        if self.next:
            self._drop(self.next)
        self._stop_cur()
        self.stop_timer(self.final_timer)
        self.final_timer = None

    def _stop_cur(self):
        """End the turn being spoken, wherever its lines are: being written, synthesized, queued or played."""
        t = self.cur
        if t and t.job and not t.gen_done:
            with self.brain.lock:
                running = self.brain.current is t.job
            if running:
                self.brain.cancel()
        self._cut()
        if t and not t.finished:
            for u in t.utts:
                if not u.over:
                    u.cancel.set()
                    if u.state == "ready":
                        self.pool.release(u.slot)
                        u.slot = None
                    self.stage.undo(u.who, u.do)
                    u.state, u.text = "cut", ""
            if t.welcome and t.kind != "enter" and any(u.state == "done" for u in t.utts):      # the reason comes in its first line
                self.welcomed = True
            if t.undo and sum(1 for u in t.utts if u.text) * 2 < max(1, len(t.utts)):      # most of it was never said: neither were its consequences
                t.undo()
            t.undo = None
            t.finished = t.dead = True

    def _abort_all(self, fade):
        if self.brain:
            self.brain.cancel()
        if self.next:
            self._drop(self.next)
        if self.pool:
            self._cut(fade)
        if self.cur:
            for u in self.cur.utts:
                u.cancel.set()
            self.cur.finished = self.cur.dead = True
        self.stop_timer(self.final_timer)
        self._typed()
        self._think(False)

    def _drop(self, t):
        """Throw a prepared turn away; nothing of it was heard."""
        if t is None:
            return
        t.dead = True
        if t.job:
            with self.brain.lock:
                running = self.brain.current is t.job
            if running:
                self.brain.cancel()
        for u in t.utts:
            u.cancel.set()
            if u.state == "ready":
                self.pool.release(u.slot)
                u.slot = None
            u.state = "cut"
        if t is self.next:
            self.next = None

    # ------------------------------------------------------------------------------------------------- brain
    def _new_turn(self, kind, commit=False, end=None):
        t = Turn(next(self.turn_ids), kind)
        t.end, t.committed = end, commit
        if self.stuck:              # nobody writes: remember what is owed
            t.dead = t.finished = True
            if commit:
                self.owed = t
            return t
        self._submit(t)
        return t

    def _submit(self, t):
        """The evening as a script, what just happened, facts, at most one idea of the director (lean.py, local.py)."""
        c, st, b, n = self.cfg(), self.story, self.brief, self.brief.name()
        offer, ends, forced = "", [t.end] if t.end else [], None
        t.rude = 0 < st.guest.rude == st.guest.said and st.guest.rudes >= {"patient": 4, "strict": 1}.get(b.book.opts["patience"], 2)
        urgent = bool(self.moment) and not self.moment.startswith("There was a short silence") and t.kind in ("idle", "reply", "event")      # a ringing phone, a glass held out
        if not t.end and t.kind in ("reply", "event", "idle", "enter"):
            offer, ends, forced = self.drama.brief(t.kind, st.elapsed, st.guest)
            w = b.warning(t.kind)
            if w:
                offer = w + " " + offer
            off = st.guest.sent_off and not forced and not b.small and not urgent
            if off:                         # nothing else happens until it is clear whether they have thrown the guest out
                offer, ends, t.other = w or "", [], True
                self.drama.wait()
            if not forced and self.entered and not b.small and (off or t.kind in ("reply", "event") and st.guest.struck and b.strikes()) and "throw_out" not in ends:     # not for a line long after it
                ends = list(ends) + ["throw_out"]
                offer += " If %s has now gone too far for good, they can throw %s out in these lines (end: \"throw_out\"); a warning is not that." % (n, n)
            if not b.small and b.enacted():
                offer += " They have said enough about scripts, lines and rehearsing: none of that in these lines."
            if urgent and not forced:       # one thing at a time: the next step of the story waits for the turn after this one
                offer, ends = w or "", []
                self.drama.wait()
                t.other = True
        if forced:
            t.end = st.ending = forced
        me = self._name().upper() + "\n"
        said = any(x.startswith(me.replace("\n", ": ")) for x in self._play()[-1:])      # also counts what is written, but not spoken yet
        now = b.now(t.kind, said, several=len(self.script) > 1 and self.script[-2].startswith(me), follows=self.follows, knocked=self.knocked, entered=self.entered,
                    asked=self.asked, end=t.end, forced=bool(forced), how=self._how_it_ends(t.end) if t.end else "")
        if self.moment and t.kind in ("idle", "reply", "event") and not t.end:
            now, self.moment = self.moment if urgent and t.kind == "idle" else self.moment + " " + now, ""
        t.ends = ends
        spec = {"lean": True, "schema": b.schema(t.kind, [i for i in st.ev.secrets if i not in st.revealed], ends, read=getattr(self.brain.backend, "wants_read", True))}
        t.note = b.message(self._play(), now, "Nobody has a drink yet." if t.kind == "enter" else b.facts() if t.kind != "door" else "", offer, t.kind)
        self.system = b.system()        # the guest's name may have come late
        msgs = [{"role": "system", "content": self.system}, {"role": "user", "content": t.note}]
        t.sent = (brainmod.nice(*brainmod.writes(self.brain.cfg)), self.brain.backend, b.system_blocks(), list(b.sent), spec)
        t.job = brainmod.Job("turn", msgs, spec, {} if b.small else {"temperature": 1.0 * c["heat"]}, tag=t)
        log.info("scene: turn %d %s <- %s", t.id, t.kind, t.note[max(0, len(t.note) - 700):].replace("\n", " | "))
        self.brain.submit(t.job)
        job = t.job
        self._wait_for(t, job, c)

    def _wait_for(self, t, job, c):
        """The first sentence of this turn has to be there in time. A slow online writer is announced first."""
        wait = c["firstSentenceTimeoutMs"] / 1000.0
        if getattr(self.brain.backend, "online", False):
            wait = max(wait, c["onlineAnswerTimeoutMs" if self.begun and not self.patient else "onlineFirstSentenceTimeoutMs"] / 1000.0)
            if t.committed or t.kind in ("greet", "enter") or self.patient or not self.begun:       # somebody waits for it
                self.owing = t, job
                if self.silent_since is None:
                    now = self.silent_since = self.clock.now()
                    self.later(max(c["slowNoticeMs"], c["firstSentenceTimeoutMs"] / 1.5) / 1000.0, lambda: self._slow(now))
                    if self.begun:                  # whoever gets no answer types again: that does not start the wait anew
                        self.later(wait, lambda: self.silent_since == now and self._job_timeout(*self.owing))
        self.later(wait, lambda: self._job_timeout(t, job))

    def _slow(self, since):
        if self.silent_since != since or self.stuck or self.phase in ("off", "over"):
            return
        who = brainmod.nice(*brainmod.writes(self.brain.cfg))
        self.send("NOTICE 0 %s is slow to answer right now. Still waiting..." % who if self.ready_sent else "SCENE 0 loading waiting for %s" % who)

    def _how_it_ends(self, kind):
        v = self.drama.view
        return v["how"] if v and v["ending"] == kind and v["how"] else dramamod.KINDS.get(kind, kind)

    def _play(self):
        """The evening as plain lines, including what is written but not spoken yet."""
        out = [storymod.MASK.sub("[a slur]", x.replace("\n", ": ", 1)) for x in self.script]
        t, line = self.cur, None
        if t and not t.finished:
            for u in t.utts:
                if not u.over and u.text:
                    if u.line is line or (self.page_line is u.line and out):
                        out[-1] += " " + u.text
                    else:
                        out.append("%s: %s" % (u.who.upper(), u.text))
                    line = u.line
        return out + self.meanwhile

    def _job_timeout(self, t, job):
        if t.dead or t.gen_done or t.job is not job or t.utts:
            return
        log.warning("scene: turn %d: no sentence within the limit", t.id)
        if getattr(self.brain.backend, "online", False):
            self.down += 1          # asking again would only join the end of the queue: the player decides
        self.silent_since = None
        self.brain.cancel()
        self._brain_failed(t, "timeout")

    def _on_brain(self, job, kind, data):
        if job.cancelled.is_set():
            return
        t = job.tag
        if t is None or t.dead or t.job is not job:
            return
        if self.silent_since is not None:
            if kind != "error" and self.clock.now() - self.silent_since < self.cfg()["onlineAnswerTimeoutMs"] / 1000.0:
                self.patient = False
            self.silent_since = None
        if kind == "ev":
            if data[0] == "sentence":
                self._sentence(t, data[1], data[2], data[3])
        elif kind == "done":
            t.res = data
            t.gen_done = True
            self.fails = 0 if t.utts else self.fails
            self.down = 0
            log.info("scene: turn %d %s raw: %s", t.id, t.kind, job.text)
            if t.sent:
                self.context.told("writer", *t.sent)
            t.t_gen = (job.t_first, job.t_sentence, job.t_done, job.t0)
            if not t.utts:          # every line was a repeat
                self._brain_failed(t, "nothing new to say")
                return
            if t.committed:
                self._accept(t)
        elif kind == "error":
            self._brain_failed(t, data, getattr(job, "hard", False))

    def _accept(self, t):
        """A committed turn is complete: numbers, secrets, endings."""
        st, r = self.story, t.res
        before, known, struck, push, off = (st.tension, st.grace, st.trip, st.bond), list(st.revealed), st.guest.struck, st.push, st.guest.sent_off
        d, kept, own, gain = self.drama, self.drama.keep(), [], 0.0

        def undo():
            """Only what this turn has changed: the drama manager may have marked another secret in the meantime."""
            st.tension, st.grace, st.trip, st.bond = before
            st.revealed, st.push, st.guest.struck, st.guest.sent_off = [i for i in st.revealed if i not in own], st.push - gain, struck, off
            d.back(kept)
        t.undo = undo
        if t.kind in ("door", "greet"):
            return
        self.brief.feel(t.kind, r)
        st.apply(r, t.answers)
        self.drama.took("" if t.other else t.kind, [u.text for u in t.utts])
        own, gain = [i for i in st.revealed if i not in known], st.push - push
        if t.answers:
            st.guest.struck = False
        if self.drama.fails >= 4:       # the director is gone for good: tonight's card gives the steps, also while the player is asked who else could (choices.py)
            self.drama.close()
            self.drama = localmod.CardDirector(None, self.brief, st, st.length, self._seen_endings(st))
            self.drama.quiet = True
        if self.phase == "main" and not t.end and self.drama.due(st.turns + 1):
            self.drama.look(self._play(), st.turns + 1, st.elapsed)
        if any(leanmod.WARNED.search(u.text) for u in t.utts if u.to == "guest"):
            st.guest.warned_at = st.elapsed
        if sum(st.guest.kisses.values()) and any(u.to == "guest" and leanmod.CLEAR_NO.search(u.text) for u in t.utts) and (t.kind == "event" or any("kiss" in u.text.lower() for u in t.utts)):
            st.guest.refused = True
        doubt = False
        if not t.end and ("throw_out" in t.ends or not self.brief.small and t.kind in ("reply", "event", "idle")):
            doubt = self._thrown_out(r, [(u.to, u.text) for u in t.utts], off, t)
        if r["end"] in t.ends and r["end"] and not t.end:
            if r["end"] in dramamod.LEAVING and not leanmod.says_it(r["end"], [(u.who, u.text) for u in t.utts]):
                log.info("scene: ending %s not taken, nobody says it", r["end"])
                r["end"] = ""
            else:
                log.info("scene: the writer ends the evening: %s", r["end"])
                t.end = st.ending = r["end"]
                self.phase = "final"
                self.final_replies += 1
        st.turns += 1
        self._clock_story()
        self._state()
        if r["read"] and t.answers:
            self.send("NOTE 0 %s" % clean_text(r["read"], 120))
        resumemod.save(self)
        if doubt and not t.end:     # ask at once, and begin nothing else in the meantime: no drinks, no phone
            self._drop(self.next)
            self.stage.refused()
            self.offered = True     # and Trip does not play the host any more
            if self.ring_plan:
                self.ring_plan["at"] = max(self.ring_plan["at"], st.progress + 0.06)
            self.next = self._new_turn("idle")

    def _thrown_out(self, r, lines, off, t):
        """Do they throw the guest out in this turn? Nobody can list all the words for it, so an ending that is not plain waits for the writer's next turn
        (off): when that one ends the evening too, or says it plainly, it was meant. The other way round, too: after an insult they say it plainly, and the
        writer has not ended the evening. True: the next turn decides."""
        g, out = self.story.guest, leanmod.throws_out(lines)
        if "throw_out" in t.ends:
            if not self.fails:      # a turn that broke off decides nothing
                g.sent_off = False
            if off and out:
                r["end"] = "throw_out"
            if r["end"] == "throw_out":
                if out or off and not leanmod.warns(lines):
                    return False
                r["end"] = ""
                log.info("scene: ending throw_out not taken, %s", "it is only a warning or a question" if out is False else "the next turn decides")
                g.sent_off = out is None
                return g.sent_off
        if (out or out is None and r["end"] == "throw_out") and t.rude and not self.brief.small and not self.fails:
            log.info("scene: they ask the guest to go, the next turn decides")
            g.sent_off = True
            return True
        return False

    def _clock_story(self):
        if self.t_enter is not None:
            self.story.tick((self.clock.now() - self.t_enter) / 60.0)

    def _sentence(self, t, line, text, last):
        """A sentence is complete. The first one of an answer goes to the voice at once; later ones wait for their line."""
        if line.index >= 4:
            return
        if t.pend_line is not line:
            t.pend, t.pend_line, t.line_sent = "", line, False
        t.pend = (t.pend + " " + text).strip()
        rush = not t.utts and t.committed and len(t.pend.split()) >= 16     # one line = one clip, unless it is a very long one
        if not (last or rush):
            return
        text, t.pend = t.pend, ""
        text = self._dress(text, t, line)
        if not text:
            if t is self.cur and t.answers and not t.utts and self.brief.small and self.fails < 2:     # its first words were old: do not wait for the rest
                self.brain.cancel()
                self._brain_failed(t, "an old line")
            return
        if self.entered and not t.end and t.kind in ("reply", "event", "idle"):
            x = self.stage.honest(line.who, text, self.story.name, line.to)
            if x != text:
                log.info("scene: that drink does not exist: %s -> %s", text, x)
                text = x
        for part in slotmod.split_long(text):       # the longest slot is 7.7 s
            u = Utt(t, line, part, "-", last)
            if not t.line_sent:
                if t.kind in ("door", "greet") or (not self.entered and t.kind != "enter"):
                    u.do = line.do if line.who == "grace" and line.do in ("open_arms", "shrug", "cross_arms", "clear_throat", "hands_on_hips") and t.kind != "door" else "-"
                else:
                    u.from_kitchen = self.stage.in_kitchen(line.who)
                    line.do = self.brief.act(line.who, text, line.do)
                    u.pours = line.who == "grace" and not t.end and bool(self.stage.pours("grace", text, line.do))
                    u.do, u.obj = self.stage.body(line, part, line.do, self.story.tension)
                    if self.answerer == line.who and self.stage.phone and self.stage.phone[0] == "ringing" and not self.stage.in_kitchen(line.who):
                        u.do, u.obj, self.answerer = "go_phone", None, ""
                u.look = self.stage.look(line, u.do)
                line.do = u.do              # the history shows what the body really did
                if t.committed:
                    self._acted(u)
            elif line.who == "trip" and line.do == "-" and self.stage.on_the_way(part):
                u.do = self.stage.pour_verb()       # the promise came in the second half of the line
                if t.committed:
                    self._acted(u)
            t.line_sent = True
            u.gap = self._gap(t, u)
            t.utts.append(u)
            self.voice_busy += 1
            self.voice_q.put(u)

    def _acted(self, u):
        """The action is certain to be played: the stage knows about it from now on."""
        self.stage.did(u.who, u.do)

    def _dress(self, text, t, line):
        """Small mechanical repairs the model cannot be trusted with."""
        said = self.story.recent_lines
        text = self.brief.tidy(text, line.text) or (text if self.fails > 1 and not t.utts else "")
        if not text:
            return ""
        if self.book.period():
            text = stagemod.fix_period(text, self.guest_words, self.story.rng)
        if self.stage.gender == "female":
            text = stagemod.no_buddy(text, self.story.name)
        me, other = WHOM[line.who], WHOM["trip" if line.who == "grace" else "grace"]
        if re.search(r"(?:^|[,.!?\u2014] ?)%s[,.!?\u2014]" % me, text) and not re.search(r"\b(?:I'm|I am|my name|'|\")\s*%s" % me, text):
            log.info("scene: %s talks to %s: %s", me, me, text)         # the writer lost track of who speaks
            if t.utts:
                return ""
            text = re.sub(r"\b%s\b" % me, other, text)
        if t.utts and self.brief.small and self.stage.false_claim(text):
            log.info("scene: dropped a line about a drink nobody has: %s", text)
            return ""
        m = re.match(r"^(?:oh,? (?:my )?god|god|oh,? jesus|jesus(?: christ)?|christ)\b[,.!—… ]+(?=\S)", text, re.I)
        if m and len(text) - m.end() > 8 and any(re.match(r"(?:oh,? )?(?:my )?(?:god|jesus|christ)\b", x, re.I) for _, x in said[-60:]):
            text = text[m.end():]
            text = text[0].upper() + text[1:]
        name = self.story.name
        if name and len(name) > 1 and t.kind not in ("greet", "final"):
            hits = sum(1 for _, x in said[-14:] if re.search(r"\b%s\b" % re.escape(name), x))
            if hits >= 2:
                x = re.sub(r"^%s,\s*(\w)" % re.escape(name), lambda k: k.group(1).upper(), text)
                text = re.sub(r",\s*%s(?=[.?!,—]|$)" % re.escape(name), "", x) if len(x) > 12 else text
        if (t.utts or self.fails < 2) and self.brief.stale(text, [u.text for x in (self.cur, t) if x for u in x.utts]):      # the third try passes
            log.info("scene: dropped a stale line: %s", text)
            return ""
        key = re.sub(r"\W+", " ", text.lower()).strip()
        if len(key.split()) >= 3 and any(re.sub(r"\W+", " ", x.lower()).strip() == key for _, x in said[-90:]):
            log.info("scene: dropped a repeated line: %s", text)
            return "" if t.utts or t.kind == "idle" else text
        return text

    def _gap(self, t, u):
        """Pause before this clip, ms after the previous one ended."""
        prev = t.utts[-1] if t.utts else None
        if prev is None:
            return 0
        if prev.line is u.line:
            return 90
        if prev.text.endswith("—") and prev.who != u.who:
            return 0
        g = 170 + self.story.rng.randrange(230)
        if u.strength >= 2 and u.mood == "hurt":
            g += 350
        if u.strength >= 2 and u.mood in ("angry", "impatient"):
            g -= 120
        if self.story.guest.distress >= 3:
            g += 300
        return max(0, g)

    def _brain_failed(self, t, why, hard=False):
        """Fallback: a short in-character filler for an answer; a prepared turn is simply tried again later. An online writer who
        cannot go on, or does not answer twice in a row, is a question for the player instead (standIn ask)."""
        log.warning("scene: turn %d (%s) failed: %s", t.id, t.kind, why)
        self.fails += 1
        if why not in ("nothing new to say", "an old line"):
            self.down += 1
            if (hard or self.down >= 2) and getattr(self.brain.backend, "online", False) and self.cfg()["standIn"] == "ask" and not (t.utts and t is self.cur):
                self._writer_stopped(t, why, False)
                return
        if not self.ready_sent and (self.fails >= 3 or self.down >= 2 and getattr(self.brain.backend, "online", False)):       # not one line so far: there is no evening
            self._writer_stopped(t, why, False)
            return
        now = self.clock.now()
        self.retry_at = now + min(12.0, 1.5 * self.fails)
        spoken = bool(t.utts)
        tries = 2 if why != "timeout" or not getattr(self.brain.backend, "online", False) else 1 if t.end else 0       # after a long wait a word is better than another wait
        if t is self.cur and (t.answers or t.end) and not spoken and self.fails <= tries:
            log.info("scene: asking again for turn %d", t.id)      # the guest's line must not be lost
            t.dead = t.finished = True
            self.retry_at = 0.0
            again = self._new_turn(t.kind, commit=True, end=t.end)
            again.answers, again.t_say = t.answers, t.t_say
            self.cur = again
            return
        if t is self.next:
            self._drop(t)
        elif t is self.cur:
            t.res = t.res or {"read": "", "reveal": "", "fact": "", "tension": 0, "grace": 0, "trip": 0, "bond": 0, "end": t.end or ""}
            if not spoken and self.fails <= 3:
                who = self.story.guest.target or "trip"
                ln = brainmod.Line(0, who, "guest", "anxious", 1, "think")
                self.story.fill = getattr(self.story, "fill", 0) + 1
                f = FILLERS[who]
                self._emit_plain(t, ln, f[self.story.fill % len(f)])
            t.gen_done = True
            if spoken:
                self._accept(t)
        if self.fails >= 3 and not self.reviving:
            self.send("LOG error the story engine lost its model: %s" % clean_text(str(why), 200))
            self.send("SCENE 0 error the AI stopped answering, restarting it")
            self.reviving = True
            threading.Thread(target=self._revive, name="scene-revive", daemon=True).start()

    def _revive(self):
        ask = self.cfg()["standIn"] == "ask"
        for i in range(2 if ask else 8):
            if self.closed:
                return
            ok = self.brain.revive()
            if ok and self.system:
                try:
                    self.brain.warm([{"role": "system", "content": self.system}])
                except Exception as e:
                    log.warning("revive: %s", e)
                    ok = False
                    self.brain.backend.close()
            if ok:
                break
            time.sleep(min(20, 3 * (i + 1)))

        def back():
            self.reviving = False
            if ok:
                self.fails = 0
                self.retry_at = 0.0
                self.send("SCENE 0 ready")
            elif ask and not self.stuck:
                self._writer_stopped(self.cur, "%s does not start again" % brainmod.nice(*brainmod.writes(self.brain.cfg)), bool(self.cur and self.cur.utts))
        self.q.put(("call", back))

    def _emit_plain(self, t, line, text):
        line.text = text
        u = Utt(t, line, text, line.do, True)
        t.utts.append(u)
        self.voice_busy += 1
        self.voice_q.put(u)

    # ------------------------------------------------------------------------------------------------- voice
    def _voice_loop(self):
        while True:
            u = self.voice_q.get()
            if u is None:
                return
            ok, info = False, None
            try:
                if not u.cancel.is_set():
                    ok, info = self._speak(u)
            except Exception as e:
                info = str(e)
                log.warning("scene: voice for %r: %s", u.text[:40], e)
            self.q.put(("voice", u, ok, info))

    def _speak(self, u):
        t0 = time.monotonic()
        live = self.speech.live(u.text, u.who, u.mood, u.strength, u.cancel, u.how) if self.player and hasattr(self.speech, "live") else None
        if live is not None and live.wait(0.3, u.cancel) and not live.error:
            return self._speak_live(u, live, t0)
        if u.cancel.is_set():
            return False, None
        got = self.speech.pcm(u.text, u.who, u.mood, u.strength, u.cancel, u.how)
        if got is None or u.cancel.is_set():
            return False, None
        pcm, rate = got
        u.pcm, u.rate = slotmod.level(slotmod.trim(pcm, rate), rate), rate
        pcm = slotmod.resample(u.pcm, rate)
        ms = int(len(pcm) * 1000 / slotmod.RATE)
        slot = self._slot(u, ms)
        if slot is None:
            return False, None if u.cancel.is_set() else "no free voice slot"
        return True, (slot, ms, slotmod.envelope(pcm), int((time.monotonic() - t0) * 1000))

    def _speak_live(self, u, live, t0):
        """The first sound is there: the game can begin the line, its true length follows with DUR."""
        def known():
            x = slotmod.trim(live.all(), live.rate)
            ms = int(len(x) * 1000 / live.rate)
            if live.error or ms < 80:
                return
            self.speech.learn(u.text, u.who, ms, slotmod.loudness(x, live.rate))
            y = x if live.evened else slotmod.level(x, live.rate)
            env = slotmod.envelope(slotmod.resample(y, live.rate))
            self.q.put(("call", lambda: self._length_known(u, ms, env, y, live.rate)))
        u.live = live
        slot = self._slot(u, self.speech.expect_ms(u.text, u.who))
        if slot is None:
            return False, None if u.cancel.is_set() else "no free voice slot"
        live.when_done(known)
        return True, (slot, self.speech.expect_ms(u.text, u.who), None, int((time.monotonic() - t0) * 1000))

    def _length_known(self, u, ms, env, pcm, rate):
        u.env, u.true_ms = env, ms
        if u.over:
            return
        if u.state in ("voice", "ready"):       # nothing of it has been played: play the finished sound
            u.dur, u.pcm, u.rate, u.live = ms, pcm, rate, None
        elif abs(ms - u.dur) > 40:
            u.dur = ms
            self.send("DUR %d %d" % (u.cue, ms))

    def _slot(self, u, ms):
        slot = self.pool.acquire(u.who, ms)
        for _ in range(200):            # every slot queued: wait for one to come free
            if slot or u.cancel.is_set():
                break
            time.sleep(0.05)
            slot = self.pool.acquire(u.who, ms)
        if slot is not None and u.cancel.is_set():
            self.pool.release(slot)
            return None
        return slot

    def _on_voice(self, u, ok, info):
        self.voice_busy -= 1
        if u.cancel.is_set() or u.over or u.turn.dead:
            if ok:
                self.pool.release(info[0])
            return
        if not ok:
            log.warning("scene: no voice for a line (%s)", info)
            self.send("LOG warn a line could not be spoken: %s" % clean_text(str(info), 160))
            u.state = "fail"
            u.text = ""
            return
        u.slot, u.dur, u.tts_ms = info[0], u.true_ms or info[1], info[3]
        u.env = info[2] if info[2] is not None else u.env
        u.state = "ready"

    # ------------------------------------------------------------------------------------------------- the step
    def _step(self):
        if self.phase in ("off", "over", "loading"):
            return
        now = self.clock.now()
        if self.held and not self._lets_type():         # the last lines have begun while the guest is typing
            self._release()
        self._watchdog(now)
        self._flush()
        t = self.cur
        if t and not t.finished and t.gen_done and all(u.over for u in t.utts):
            self._turn_over(t, now)
        if self.next and not self.ready_sent and self.next.ready():
            self.ready_sent = True
            self.send("SCENE 0 ready")
        if self.phase == "main" and self.story:
            if not self.call_planned:
                self._plan_call()
            if self.ring_plan and self._call_due(now):
                self._take_call(now)
        self._use_brain(now)
        self._maybe_commit(now)

    def _flush(self):
        """Send every clip of the current turn that is ready, in order."""
        t = self.cur
        if not t or not t.committed or t.dead or not self.begun:
            return
        for u in t.utts:
            if u.state == "voice":
                return
            if u.state != "ready":
                continue
            u.cue = next(self.cues)
            u.state = "sent"
            self.by_cue[u.cue] = u
            if not self.queue:
                self.head_since = self.clock.now()
            self.queue.append(u)
            look = u.look or {"guest": "player", "grace": "grace", "trip": "trip"}.get(u.to, "away")
            self._think(False)
            self.send("VOICE %d %d %d %d %d %d %s %s %d %s" % (
                u.cue, brainmod.WHO[u.who], u.slot.script, u.dur, brainmod.MOODS[u.mood], u.strength, look, u.do, u.gap, clean_text(u.text, 300)))
            if t.t_voice is None:
                t.t_voice = self.clock.now()
                if t.t_say is not None:
                    j = t.job
                    s = {"kind": t.kind, "total_ms": int(1000 * (t.t_voice - t.t_say)), "tts_ms": getattr(u, "tts_ms", 0), "words": len(u.text.split()),
                         "first_token_ms": int(1000 * (j.t_first - j.t0)) if j.t_first else None,
                         "sentence_ms": int(1000 * (j.t_sentence - j.t0)) if j.t_sentence else None}
                    self.stats.append(s)
                    log.info("scene: answered in %s", s)

    def _watchdog(self, now):
        """The game never answers? The scene goes on as if the line had been played."""
        if self.held or not self.queue:
            return
        u = self.queue[0]
        limit = (u.gap + u.dur) / 1000.0 + (9.0 if self.cues_seen else 1.5)
        if now - self.head_since > limit:
            log.log(logging.WARNING if self.cues_seen else logging.INFO, "scene: no answer for cue %d, going on", u.cue)
            self.by_cue.pop(u.cue, None)
            self.pool.quarantine(u.slot, 30)
            u.slot = None
            self._heard(u, "done")

    def _turn_over(self, t, now):
        """Everything of the turn has been heard: how long is the silence before the next one?"""
        t.finished = True
        t.undo = None
        self.welcomed = self.welcomed or t.welcome
        st = self.story
        if t.kind == "door":
            self.next_at = now + 99999      # the knock or the door timer decides
            if self._more_behind_the_door(now):
                self.next_at = now + 3.0 + st.rng.uniform(0, 3.0)
                self._wake_at(self.next_at)
            return
        if t.kind == "greet":
            self._wake_at(now + 25.0)
            self.next_at = now + (0.4 if self.entered else 25.0)
            return
        if t.end:
            self._epilogue(t.end)
            self.final_timer = self.later(1.6 if t.end != "throw_out" else 0.4, lambda: self._finish(t.end))
            return
        self._serve(t)
        if t.answers:
            st.idle_streak = 0
            self.stage.hint = None      # their answer is over: what they say next is about something else
        self.asked = any(u.text and u.to == "guest" and "?" in u.text for u in t.utts)
        # a real person needs time to read, think and type
        gap = 1.2 if self.drama.hurry() and not self.asked else 8.0 if self.asked else 5.0 if t.answers else min(6.5, 3.2 + 0.7 * st.idle_streak)
        if st.guest.distress >= 3:
            gap += 2.0
        gap *= {"slow": 1.8, "lively": 0.55}.get(self.book.opts["quiet"], 1.0)
        self.next_at = now + (25.0 if self.phase == "greet" else gap + st.rng.uniform(0, 0.8))
        self._wake_at(self.next_at - self.lead())
        self._wake_at(self.next_at)

    def lead(self):
        return LEAD + 4.0 if self.book.opts["think"] else LEAD

    def _wake_at(self, t):
        """Make sure _step() runs at time t."""
        self.later(max(0.0, t - self.clock.now()) + 0.005, lambda: None)

    def _use_brain(self, now):
        """Nobody writes: keep the next turn ready."""
        if self.stuck or self._nobody_there():
            return
        if self.brain.busy() or self.reviving or now < self.retry_at or self.left or not self.booted:
            if now < self.retry_at:
                self._wake_at(self.retry_at)
            return
        t = self.cur
        if t and not t.gen_done and not t.dead:
            return
        if self.phase == "door":
            if self.next is None and (t is None or t.dead):         # the first lines did not come: without them the game would load for ever
                self._prepare_door()
            elif self.next is None and t.kind == "door":
                if self._more_behind_the_door(now):
                    if t.finished and now >= self.next_at:
                        self._prepare_door()
                    return
                self.next = self._new_turn("greet")
            return
        if self.phase == "final" or self.next is not None:
            return
        if self.phase == "greet":
            if t is None or t.kind == "door":
                self.next = self._new_turn("greet")
            elif not self.doorway:
                self.next = self._new_turn("enter")
            else:
                self.doorway = False
                self.next = self._new_turn("idle")
            return
        self._clock_story()
        if not t or not t.finished or self.typing or now < self.next_at - self.lead():
            return                  # wait: the guest may say something; what is written too early is thrown away
        self._prepare_idle()

    def _nobody_there(self):
        """After ALONE turns without a sign of life nothing is asked of a service that costs money: a game that was left running over night would go on
        for hours. The evening goes on with the next word, step or gesture."""
        if self.alone < ALONE:
            return False
        cfg = self.get_cfg()
        if not (getattr(self.brain.backend, "online", False) or any(castmod.spec(cfg, w)[0] == "elevenlabs" for w in castmod.WHO)):
            return False
        if not self.waiting:
            self.waiting = True
            log.info("scene: no sign of the guest for %d turns: waiting", self.alone)
            self.send("NOTICE 0 Grace and Trip are waiting for you. Say or do something, and the evening goes on.")
        return True

    def _prepare_idle(self):
        st = self.story
        if self.pouring and self.pouring.dead:          # the guest spoke first
            self.pouring, self.offered = None, False
        if not self.moment and not self.answerer and st.guest.distress == 0 and not self._reason_heard():
            self.moment = "Nobody has said yet why they asked %s to come tonight: one of them says it now, in plain words." % self.brief.name()
            self.next = self._new_turn("idle")
            self.next.welcome = True
            return
        if not self.offered and not self.stage.served and self.stage.dry() and st.progress > 0.12 and st.guest.distress == 0 and not self.answerer and not self.moment:
            self.offered = True             # nobody has asked: he is a host after all
            self.moment = "Nobody has a drink yet. Trip offers a round and goes to the bar to make it."
            self.next = self.pouring = self._new_turn("idle")
            return
        self.next = self._new_turn("idle")

    def _reason_heard(self):
        """Has the guest heard why they were asked to come? The prepared welcome is thrown away when they speak or act first."""
        if not self.welcomed:
            why = storymod.stems(self.story.ev.card["occasion"])
            self.welcomed = len(why & storymod.stems(" ".join(t for _, t in self.story.recent_lines))) >= min(3, len(why))
        return self.welcomed

    def _maybe_commit(self, now):
        n = self.next
        ringing = self.stage.phone and self.stage.phone[0] == "ringing"         # that cannot wait until the guest has typed everything
        if n is None or not n.ready() or not self.begun or self.typing and (self.held or not ringing):
            return
        if self.cur and not self.cur.finished:
            return
        if n.kind == "door":
            pass
        elif n.kind == "greet":
            if self.phase != "greet" or now < self.next_at:
                return
        elif n.kind == "enter":
            if not self.entered:
                if now >= self.next_at:     # the guest will not come in: say something about it
                    self._drop(n)
                    self.doorway = True
                return
        elif now < self.next_at:
            return
        self.next = None
        self.cur = n
        n.committed = True
        for u in n.utts:
            if u.do in stagemod.POURS:          # written a while ago: he may be on it by now, or done
                u.do = self.stage.pour_verb() if self.stage.thirsty() and self.stage.pour_verb() else "-"
            self._acted(u)
        if n.kind == "enter":
            self.phase = "main"
            self.last_say = self.last_say or now
        elif n.kind == "greet":
            if self.entered:
                self.later(0.1, lambda: None)
        elif n.kind == "idle":
            if self.entered:
                self._write(leanmod.HIDDEN % self.brief.name())
            self.story.idle_streak += 1
            self.alone += 1
            if self.phase == "greet" and self.entered:
                self.phase = "main"
        if n.end:                   # nothing more is written after these lines
            self.phase = "final"
        if n.gen_done:
            self._accept(n)
        self._flush()

    # ------------------------------------------------------------------------------------------------- small outputs
    def _think(self, on, who=None):
        if on:
            self.thinking = True
            self.send("THINK 0 %d 1" % brainmod.WHO.get(who, -1))
        elif self.thinking:
            self.thinking = False
            self.send("THINK 0 -1 0")

    def _state(self):
        s = self.story.state_line()
        if s != self.last_state:
            self.last_state = s
            self.send("STATE 0 " + s)

    def _epilogue(self, kind):
        """Ask for the two sentences on the dark screen; the last lines are still being spoken."""
        if self.drama and self.epilogue is None and self.entered:
            self.epilogue = ""

            def got(s):
                self.epilogue = s
            self.drama.busy = False         # a look at an evening that is over is no longer needed
            self.drama.epilogue(self._play(), kind, got)
            self.end_since = self.clock.now()

    def _finish(self, kind, text=None):
        if self.phase == "over":
            return
        resumemod.forget(self.base)
        self.choices.clear()
        self._epilogue(kind)
        if self.epilogue == "" and self.drama and self.drama.busy and self.clock.now() - self.end_since < 7.0:      # it is being written
            self.final_timer = self.later(0.3, lambda: self._finish(kind, text))
            return
        text = self.epilogue or text
        self.phase = "over"
        self._think(False)
        st = self.story
        text = text or self.end_text or (st.ev.card["endings"].get(kind)) or {"throw_out": "The guest was thrown out.", "player_leaves": "The guest left.",
                                                          "fade": "Nobody said it."}.get(kind, "")
        self.send("ENDING 0 %s %s" % (kind, clean_text(text, 200)))
        kinds = dramamod.KINDS.get(kind, "the evening is over")
        self._write("(%s)" % ({"reconcile": "They stay together.", "grace_leaves": "Grace leaves.", "trip_leaves": "Trip leaves.", "separate": "They separate.",
                              "truth": "Everything has been said.", "throw_out": "%s is thrown out." % self._name(), "player_leaves": "The door closes.",
                              "fade": "The evening is over."}.get(kind) or kinds[0].upper() + kinds[1:] + "."))
        if self.epilogue:
            self._write("EPILOGUE\n" + self.epilogue)
        if self.library and self.entered:
            self.library.remember_ending(kind)
        if self.drama:
            self.drama.close()
        log.info("scene: ending %s after %.1f min, %d turns, revealed %s", kind, st.elapsed, st.turns, st.revealed)
        self._save_transcript()

    # ------------------------------------------------------------------------------------------------- transcript
    def _name(self):
        return (self.story.name if self.story else "") or "Guest"

    def _write(self, block):
        self.script.append(block)

    def _write_line(self, who, text, line=None):
        """Clips of one written line become one speech on the page."""
        if line is not None and self.page_line is line and self.script and self.script[-1].startswith(who + "\n"):
            self.script[-1] += " " + text
        else:
            self.script.append("%s\n%s" % (who, text))
        self.page_line = line

    def _save_transcript(self):
        c = self.cfg()
        if self.saved or not c["transcripts"] or not self.story or not self.entered or len(self.script) < 4:
            return
        self.saved = True
        d = c["transcriptDir"]
        if not d:
            root = self.base
            for _ in range(5):
                if os.path.isdir(os.path.join(root, "stageplays")):
                    break
                root = os.path.dirname(root)
            d = os.path.join(root, "stageplays") if os.path.isdir(os.path.join(root, "stageplays")) else os.path.join(self.base, "tmp")
        stamp = time.strftime("%a %b %d %H %M %S %Y")
        path = os.path.join(d, "Facade Remastered %s.txt" % stamp)
        try:
            os.makedirs(d, exist_ok=True)
            with open(path, "w", encoding="utf-8", newline="\r\n") as f:
                f.write("\nFACADE REMASTERED\n%s\n\"%s\"\n\n%s\n" % (stamp, self.story.ev.title, "\n\n".join(x for x in self.script if x != leanmod.HIDDEN % self.brief.name())))
            log.info("scene: transcript %s", path)
            page.start(path, self.base)           # the game's own end menu opens the full script too
        except OSError as e:
            log.warning("transcript: %s", e)
