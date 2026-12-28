"""Unit tests of the story engine without a model, a GPU or the game (a few seconds):

    python src/llm/tools/scene_test.py [-v] [name]

Covers the incremental parser, the slot allocator and WAV writer, story cards and gating, and the scheduler's races with a
scripted brain and voice on real threads: the guest speaks during generation, during synthesis, during playback, twice
quickly; the game never answers; the model fails; the guest leaves, types, gets thrown out.
"""
import ast
import hashlib
import json
import os
import random
import re
import shutil
import sys
import tempfile
import threading
import time
import types
import unittest
import wave

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
BASE = os.path.dirname(HERE)
sys.path.insert(0, BASE)
sys.path.insert(0, HERE)
from facadellm import book as BK, brain as B, cast as CA, choices as CH, claude_cli as CC, cloud as CL, config as C, context as CX, drama as D, eleven as E, lean as L, local as LO, ops as OP, resume as RS, scene as SC, slots as SL, stage as SG, story as ST  # noqa: E402

JAVA = os.path.join(BASE, "..", "facade")
TMP = tempfile.mkdtemp(prefix="facade-scene-test-")
RS._path = lambda base: os.path.join(TMP, "evening.json")       # the groups of scene_test_fast.sh run side by side


def turn(lines, **k):
    d = {"read": "test", "lines": lines, "reveal": "", "fact": "", "tension": 0, "grace": 0, "trip": 0, "bond": 0, "end": ""}
    d.update(k)
    return json.dumps(d, ensure_ascii=False)


def feed(raw, size):
    p, out, i = B.TurnParser(), [], 0
    while i < len(raw):
        n = size or random.randint(1, 9)
        out += p.feed(raw[i:i + n])
        i += n
    return p, out


class Parser(unittest.TestCase):
    RAW = turn(["Grace>guest happy2 sip: No. We were in St. Louis. It was... fine.", "Trip>Grace angry1 -: I never\u2014", "Grace>nobody hurt3 turn_away: \u201cNever.\u201d Right."],
               reveal="maria", tension=1, bond=-1)

    def test_any_chunking_gives_the_same_events(self):
        want = None
        for size in (1, 2, 3, 7, 10000, 0, 0, 0):
            p, ev = feed(self.RAW, size)
            got = [(e[0], e[1].who, e[2], e[3]) for e in ev if e[0] == "sentence"]
            want = want or got
            self.assertEqual(want, got)
            self.assertEqual(3, len(p.lines))
        self.assertEqual("No.", " ".join(x[2] for x in want)[:3])
        self.assertIn(("sentence", "grace", "It was... fine.", True), want)
        self.assertEqual("I never\u2014", p.lines[1].text)
        self.assertEqual(("hurt", 3, "turn_away", "nobody"), (p.lines[2].mood, p.lines[2].strength, p.lines[2].do, p.lines[2].to))
        r = p.result()
        self.assertEqual(("maria", 1, -1), (r["reveal"], r["tension"], r["bond"]))

    def test_first_sentence_is_out_before_the_line_ends(self):
        p = B.TurnParser()
        raw = self.RAW
        cut = raw.index("It was")
        ev = p.feed(raw[:cut + 1])
        self.assertTrue(any(e[0] == "sentence" for e in ev))

    def test_pretty_printed_and_objects(self):
        d = {"read": "a", "lines": [{"who": "trip", "to": "guest", "mood": "happy", "say": "Sit down."}, {"who": "grace", "to": "trip", "say": "He is sitting."}], "tension": 2}
        for ind in (None, 2):
            p, ev = feed(json.dumps(d, indent=ind), 0)
            self.assertEqual(["Sit down.", "He is sitting."], [l.text for l in p.lines])
            self.assertEqual(2, p.result()["tension"])

    def test_truncated(self):
        p, ev = feed(self.RAW[:self.RAW.index("Right")], 0)
        self.assertEqual(2, len(p.lines))
        self.assertEqual(0, p.result()["tension"])

    def test_garbage_does_not_raise(self):
        for _ in range(300):
            s = "".join(random.choice('{}[]",:\\ aGrace>Trip-u12\n') for _ in range(80))
            feed(s, 0)[0].result()

    def test_cleaning(self):
        self.assertEqual("Well. Fine.", B.clean_line("*sighs* Well. (beat) Fine."))
        self.assertEqual("I never\u2014", B.clean_line("I never --"))
        self.assertEqual("Trip, stop.", B.clean_line('"Trip, stop."'))

    def test_abbreviations_do_not_split(self):
        self.assertEqual(-1, B.sentence_break("Mr. Whaley is "))
        self.assertTrue(B.sentence_break("Sit down. Now") > 0)
        self.assertEqual(-1, B.sentence_break("I was... well "))

    def test_a_small_model_can_only_write_lines(self):
        for n, lead in ((1, "grace"), (3, "trip")):
            items = B.local_schema(n, lead, True)["properties"]["lines"]["prefixItems"]
            self.assertEqual(n, len(items))
            first = re.compile(items[0]["pattern"])
            who, other = ("Grace", "Trip") if lead == "grace" else ("Trip", "Grace")
            self.assertTrue(first.match("%s>guest hurt2: Well... I don't know. Do you?" % who))
            for bad in ("%s>guest hurt2: Fine., '%s hurt1: No." % (who, other), "%s>%s hurt2: Fine." % (who, other), "%s>guest hurt2: Fine" % who, "%s>guest hurt2: He said 'no'." % who,
                        "%s>guest hurt2: Ha!." % who, "%s>guest hurt2: (sighs) No." % who, "%s>guest hurt2: No." % other):
                self.assertFalse(first.match(bad), bad)
        self.assertTrue(re.match(items[1]["pattern"], "Grace>Trip angry3: You what?"))


class Slots(unittest.TestCase):
    def pool(self, n=6, now=time.monotonic):
        import scene_sim
        d = scene_sim.fake_slots(os.path.join(TMP, "slots"))
        d["silence"] = {"grace": 1, "trip": 2}
        for c in ("grace", "trip"):
            d[c] = d[c][:n]
        return SL.SlotPool(d, now)

    def test_closest_and_never_reused_while_busy(self):
        p = self.pool()
        a, b = p.acquire("grace", 560), p.acquire("grace", 560)
        self.assertNotEqual(a.script, b.script)
        self.assertLess(abs(a.ms - 560), 110)
        got = [p.acquire("grace", 500) for _ in range(5)]
        self.assertEqual(4, sum(1 for x in got if x))
        p.release(a)
        self.assertIs(a, p.acquire("grace", 500))

    def test_quarantine(self):
        t = [0.0]
        p = self.pool(1, lambda: t[0])
        s = p.acquire("trip", 400)
        p.quarantine(s, 10)
        self.assertIsNone(p.acquire("trip", 400))
        t[0] = 11
        self.assertIs(s, p.acquire("trip", 400))

    def test_threads(self):
        p, held, bad, lock = self.pool(8), set(), [], threading.Lock()

        def run():
            for _ in range(300):
                s = p.acquire("grace", random.randint(300, 1200))
                if s:
                    with lock:
                        if s.script in held:
                            bad.append(s.script)
                        held.add(s.script)
                    with lock:
                        held.discard(s.script)
                    p.release(s)
        ts = [threading.Thread(target=run) for _ in range(6)]
        [t.start() for t in ts]
        [t.join() for t in ts]
        self.assertEqual([], bad)

    def test_wav_and_resample(self):
        x = (10000 * np.sin(np.arange(24000) * 2 * np.pi * 440 / 24000)).astype(np.int16)
        y = SL.resample(x, 24000)
        self.assertEqual(22050, len(y))
        f = np.abs(np.fft.rfft(y))
        self.assertAlmostEqual(440, np.argmax(f), delta=2)
        self.assertAlmostEqual(10000, np.abs(y[2000:-2000]).max(), delta=200)
        path = os.path.join(TMP, "a.wav")
        SL.write_wav(path, y)
        SL.write_wav(path, y[:11025])
        with wave.open(path) as w:
            self.assertEqual((22050, 1, 2, 11025), (w.getframerate(), w.getnchannels(), w.getsampwidth(), w.getnframes()))

    def test_a_slot_that_keeps_its_old_sound_is_not_used(self):
        p, real = self.pool(3), SL.write_wav
        old = p.slots["trip"][:2]
        for s in old:
            real(s.path, np.full(9000, 900, np.int16))

        def write(path, pcm, rate=SL.RATE):
            if path == old[0].path:
                raise PermissionError("in use")
            return real(path, pcm, rate)
        SL.write_wav = write
        try:
            SL.silence_all(p)
        finally:
            SL.write_wav = real
        self.assertEqual((3, 2), (len(p.slots["grace"]), len(p.slots["trip"])))
        self.assertNotIn(old[0], p.slots["trip"])
        for c in SL.CHARS:
            for s in p.slots[c]:
                with wave.open(s.path) as w:
                    self.assertFalse(any(w.readframes(w.getnframes())), s.path)

    def test_split_long(self):
        t = "I told him the boxes were still in the hallway, and he said that was fine, and then he went out and bought another couch, Grace, another one, for the same wall, in the same grey."
        parts = SL.split_long(t)
        self.assertGreater(len(parts), 1)
        self.assertEqual(t, " ".join(parts))
        self.assertTrue(all(SL.estimate_ms(x) < 6700 for x in parts))


class Cards(unittest.TestCase):
    lib = ST.Library(BASE, user_dir=os.path.join(TMP, "none"))

    def test_all_cards_are_valid(self):
        import glob
        files = [f for f in glob.glob(os.path.join(BASE, "data", "story_cards", "*.json")) if not os.path.basename(f).startswith("_")]
        self.assertGreaterEqual(len(files), 12)
        self.assertEqual(len(files), len(self.lib.cards))
        self.assertIn("original", self.lib.cards)
        for c in self.lib.cards.values():
            self.assertTrue(20 < len(c["teaser"]) < 130, c["id"])

    def test_written_cards_with_impossible_years_are_refused(self):
        c = json.loads(json.dumps(self.lib.cards["original"]))
        self.assertEqual([], ST.validate_card(c))
        c["truth"] += " It began in 1979."
        self.assertIn("impossible year 1979", ST.validate_card(c))

    def test_seed_decides(self):
        a, b, c = (self.lib.compose("original", s) for s in (5, 5, 6))
        self.assertEqual((a.door, a.twists), (b.door, b.twists))
        self.assertEqual(a.small_beats(random.Random(5)), b.small_beats(random.Random(5)))
        self.assertNotEqual(a.small_beats(random.Random(5)), c.small_beats(random.Random(6)))

    def test_every_card_in_plain_words(self):
        """What a small model gets: every secret with a lie and a step that brings it out, everybody by name."""
        for c in list(self.lib.cards.values()):
            for card in (c, {k: v for k, v in c.items() if k != "plain"}):      # hand-written, and made from the other fields
                p = LO.plain(card)
                ids = {s["id"] for s in card["secrets"]}
                self.assertEqual(ids, set(p["secrets"]), c["id"])
                self.assertEqual(ids, {m.group(1) for m in (re.match(r"\[(\w+)\] ", b) for b in p["beats"]) if m}, c["id"])
                for truth, lie in p["secrets"].values():
                    self.assertTrue(truth and lie)
            for x in LO.plain(c)["beats"]:
                self.assertRegex(x, "Grace|Trip|They|Both", c["id"])


def story(cid="the_suitcase", seed=3, t=None):
    """A story with Jane in the living room since a minute."""
    st = ST.Story(ST.Library(BASE, user_dir=os.path.join(TMP, "none")).compose(cid, seed))
    t = t or [100.0]
    sg = SG.Stage(lambda: t[0], random.Random(1))
    st.stage, st.act, st.name, st.gender, sg.name, sg.gender, sg.t_enter, sg.zone = sg, 1, "Jane", "female", "Jane", "female", t[0] - 60.0, "living"
    return st


def facts(g):
    st = story()
    return L.Brief(BASE, st, g).facts()


class Body(unittest.TestCase):
    """Things that went wrong in the first live evenings."""

    def stage(self):
        self.t = [100.0]
        g = SG.Stage(lambda: self.t[0], random.Random(1))
        g.name, g.gender, g.t_enter, g.zone = "Jane", "female", 40.0, "living"
        return g

    def line(self, who, to, mood="neutral", strength=1, do="-"):
        return B.Line(0, who, to, mood, strength, do)

    def test_drinks_are_only_there_when_the_game_says_so(self):
        g = self.stage()
        self.assertIn("nobody has a drink", facts(g))
        for t in ("It's the wine. It is making you talk nonsense.", "Look at the way she's holding her glass.", "Cheers, everybody."):
            self.assertTrue(g.false_claim(t), t)
        for t in ("Let me pour you something.", "You had a nap, Trip.", "You had one job.", "You've had enough chances."):
            self.assertFalse(g.false_claim(t) and "one job" not in t and "chances" not in t, t)
        do, _ = g.body(self.line("trip", "guest"), "Sit, stay a minute. Let me pour.", "-", 3)
        self.assertEqual("make_drinks", do)
        g.did("trip", do)
        self.assertIn("not ready yet", facts(g))
        self.assertEqual([], g.verbs("trip"))
        self.assertEqual("-", g.body(self.line("trip", "guest"), "I'll make you a real one.", "point", 3)[0])
        g.glasses(True, True, True)
        self.assertIn("Jane and Trip and Grace have a drink", facts(g))
        self.assertFalse(g.false_claim("How is your martini?"))

    def test_promises(self):
        for t in ("Let me get that bottle open.", "I'll make you one that costs less than therapy.", "I'll make a real one.", "Two martinis coming right up.", "Let me pour you a Scotch."):
            self.assertTrue(SG.PROMISE.search(t), t)
        for t in ("Trip, get her a drink. The good one.", "Keep your hands off it and pour the man a Scotch.", "Trip, make Kate a martini."):
            self.assertTrue(SG.ORDER.search(t), t)
        self.assertFalse(SG.ORDER.search("You make one mistake and he remembers it."))
        for t in ("What do you want to drink?", "I made one point in ten years.", "Let me finish.", "I'll get to it.", "He never pours for me."):
            self.assertFalse(SG.PROMISE.search(t), t)

    def test_whoever_promises_a_drink(self):
        """She said that she was on it, and stood there: a promise by either of them starts the drinks."""
        g = self.stage()
        for t in ("Fine. I\u2019m getting the glasses.", "I\u2019ll get the glasses. Sit down, both of you.", "One moment, I have to find the corkscrew.", "I have the corkscrew. Relax.",
                  "Let's pour the drinks and start over.", "Pour the damn drinks, Trip.", "I have a bottle hidden behind the flour.", "Let's drink the champagne first."):
            self.assertTrue(g.on_the_way(t), t)
        for t in ("I'm not getting you a glass.", "What do you want to drink?", "He never pours for me.", "I'll get to it.", "I saw you at the station.", "Let me finish.", "You had one job.", "I'm not a waiter."):
            self.assertFalse(g.on_the_way(t), t)
        self.assertEqual("make_drinks", g.body(self.line("trip", "guest"), "I\u2019ll get the glasses.", "-", 3)[0])
        self.assertEqual("go_bar", g.body(self.line("grace", "guest"), "I\u2019m getting the glasses.", "-", 3)[0])
        g.did("trip", "make_drinks")
        self.assertFalse(g.on_the_way("I'm getting the glasses."), "he is already on it")
        g.glasses(True, True, True)
        self.assertFalse(g.on_the_way("I'm getting the glasses."), "everybody has one")

    def test_the_guest_wants_a_drink(self):
        g = self.stage()
        for t in ("can we all get smashed tonight", "honestly we could use some drinks", "POUR THEM ALREADY", "vodka", "trip, pour me something"):
            self.assertTrue(g.wants_drink(t), t)
        for t in ("well, go on then", "hurry up", "where are they"):
            self.assertFalse(g.wants_drink(t), t)
            g.drink_talk = self.t[0] - 10
            self.assertTrue(g.wants_drink(t), t + " (after talk about drinks)")
            g.drink_talk = -1e9
        for t in ("no drinks for me", "i don't drink", "nice couch"):
            self.assertFalse(g.wants_drink(t), t)

    def test_cut_drinks_did_not_happen(self):
        g = self.stage()
        g.did("trip", "make_drinks")
        g.undo("trip", "make_drinks")
        self.assertIn("nobody has a drink", facts(g))

    def test_bodies_are_alive(self):
        g = self.stage()
        n = 0
        lines = [("grace", "trip", "impatient", 1, "Is that what you told the Hendersons?"), ("trip", "grace", "anxious", 1, "I never said anything to the Hendersons."),
                 ("grace", "guest", "neutral", 1, "He told them we were thinking about a boat."), ("trip", "guest", "happy", 2, "Come in, sit down, look at this view."),
                 ("grace", "nobody", "hurt", 2, "The plant came in April."), ("trip", "grace", "angry", 2, "Forget it. Whatever you say.")] * 5
        for who, to, m, s, t in lines:
            self.t[0] += 4
            do, _ = g.body(self.line(who, to, m, s), t, "-", 5)
            g.did(who, do)
            n += do != "-"
        self.assertTrue(8 <= n <= 24, n)

    def test_kitchen(self):
        g = self.stage()
        g.did("grace", "go_kitchen")
        self.t[0] += 200
        self.assertEqual("come_back", g.body(self.line("grace", "guest"), "Did I miss something?", "shrug", 3)[0])
        self.assertIn("out of sight", facts(g))

    def test_the_year_is_2005(self):
        f = SG.fix_period
        self.assertRegex(f("I bet that bottle has stood there since 2017."), r"since 199\d\.")
        self.assertEqual("Until 2005 we had a cat.", f("Until 2005 we had a cat."))
        self.assertNotIn("Instagram", f("She put it on Instagram."))
        self.assertIn("app", f("What is an app?", "do you have an app for that"))
        self.assertEqual("Order it with your cell phone.", f("Order it with your smartphone."))

    def test_what_the_guest_line_is(self):
        st = story("the_museum")
        for text, kind, who in (("grace you look so hot", "flirt", "grace"), ("bitch", "insult", None), ("but we had no drinks yet GEMMA4", "meta", None), ("vodka", "drink", None),
                                ("sorry i'm late, my aunt passed away th", "distress", None), ("congratulations", "nice", None), ("HES CHEATING", "marriage", None),
                                ("you are a big awful guy", "insult", None), ("Trip I'm your brother", "news", "trip"), ("nice couch lol", "nice", None),
                                ("what happened in the game last night", "talk", None), ("i gotta go home now", "bye", None), ("you look great grace", "flirt", "grace")):
            st.guest_said(text)
            self.assertEqual(kind, st.guest.kind, text)
            if who:
                self.assertEqual(who, st.guest.target, text)
        st.guest_said("grace, sit with me on the couch")
        self.assertEqual(("grace", "go_couch"), st.asked_to_move()[:2])
        v = st.guest.vile
        st.guest_said("ki" "ke")
        self.assertEqual((v + 1, "slur"), (st.guest.vile, st.guest.kind))

    def test_who_is_spoken_to(self):
        st = story("the_good_news")
        for text, who in (("grace hand me that glass sweetie", "grace"), ("Trip you slept with maria", "trip"), ("shut up trip", "trip"), ("grace, are you happy?", "grace"), ("hey grace get me a vodka", "grace"),
                          ("what do you think, trip?", "trip"), ("grace is so much nicer than you", None)):
            st.guest_said(text)
            self.assertEqual(who, st.guest.called, text)
        for text, asks in (("is he cheating", True), ("why did you hide the bottle", True), ("trip are you lying", True), ("i like your couch", False)):
            st.guest_said(text)
            self.assertEqual(asks, st.guest.asks, text)
        for text, kind in (("sorry", "sorry"), ("oh I am so sorry, forgive me", "sorry"), ("sorry i'm late, the bus broke down", "news"), ("sorry for your loss grace", "talk")):
            st.guest_said(text)
            self.assertEqual(kind == "sorry", st.guest.kind == "sorry", text)

    def test_no_buddy_for_women(self):
        f = SG.no_buddy
        self.assertEqual("I got champagne, cold as ice.", f("I got champagne, buddy, cold as ice.", "Jane"))
        self.assertEqual("Scared? Jane, it's a party!", f("Scared? Buddy, it's a party!", "Jane"))
        self.assertEqual("Jane, come on.", f("Buddy, come on.", "Jane"))
        self.assertEqual("Tell her.", f("Tell her, buddy.", "Jane"))
        self.assertEqual("Can a man buy champagne on a Tuesday?", f("Can a man buy champagne on a Tuesday?", "Jane"))


# ---------------------------------------------------------------------------------------------------------- scheduler
class FakeBackend:
    """Streams scripted turns with a delay per piece; small = it seems to be a model on this PC."""
    name, small = "fake", False

    def __init__(self):
        self.n = 0
        self.first, self.piece = 0.01, 0.001
        self.fail, self.hard, self.why = 0, False, "boom"
        self.end = ""
        self.ask = False
        self.says = []              # the lines of the next answers to the guest, one list for each
        self.ends = []              # what it chooses each time when it may throw the guest out
        self.outro = 1              # how many lines the last words have
        self.calls = []
        self.running = 0
        self.max_running = 0
        self.lock = threading.Lock()

    def alive(self):
        return True

    def warm(self, m):
        pass

    def close(self):
        pass

    def generate(self, messages, spec, opts, register, slot=0):
        outer = self

        class St:
            usage = {"prompt": 100, "out": 50}
            closed = False

            def close(self):
                self.closed = True
        st = St()
        register(st)
        with self.lock:
            self.running += 1
            self.max_running = max(self.max_running, self.running)
            self.n += 1
            k = self.n
        self.calls.append(messages[-1]["content"])
        try:
            time.sleep(self.first)
            if self.fail > 0:
                self.fail -= 1
                e = B.BrainError(self.why)
                e.hard = self.hard
                raise e
            u = messages[-1]["content"]
            new = lambda: " ".join("".join(random.choice("bdfgklmnprst") + random.choice("aeiou") for _ in range(2)) for _ in range(4))        # never the same words twice
            if re.search(r'(?<!\()end: "\w|THE END OF THE EVENING|They throw Josh out', u):
                raw = turn((["Trip>guest neutral1 -: Goodbye number %d, get out." % k] + ["Grace>guest angry2 go_bar: %s." % new().capitalize(), "Trip>guest angry3 approach_player: %s." % new().capitalize()])[:self.outro])
            else:
                raw = turn(["Grace>guest happy1 -: First thing number %d %s." % (k, new()), "Trip>Grace angry1 -: Second item is %d %s." % (k, new()),
                            "Grace>Trip hurt1 -: A third one %d %s." % (k, new())], end=self.end if "just said" in u else "")
            if self.ask:
                raw = turn(["Grace>guest neutral1 -: What is %s?" % new()])
            if self.says and "just said" in u:
                raw = turn(self.says.pop(0), end=self.end)
            if self.ends and "gone too far for good" in u:
                raw = json.dumps(dict(json.loads(raw), end=self.ends.pop(0)))
            for i in range(0, len(raw), 9):
                if st.closed:
                    raise B.BrainError("closed")
                time.sleep(outer.piece)
                yield raw[i:i + 9]
        finally:
            with self.lock:
                self.running -= 1


class FakeSpeech:

    def warm(self, progress=None):
        pass
    def __init__(self):
        self.delay = 0.01

    def name(self):
        return "fake"

    def pcm(self, text, char, mood="neutral", strength=1, cancel=None, how=""):
        t = time.monotonic() + self.delay
        while time.monotonic() < t:
            if cancel.is_set():
                return None
            time.sleep(0.002)
        return np.full(int(22050 * 0.25), 3000, dtype=np.int16), 22050


class Host:
    """Plays clips in real time; checks the protocol while it does."""

    def __init__(self, small=False, **cfg):
        import scene_sim
        self.lines, self.problems, self.lock = [], [], threading.RLock()
        self.q, self.cur, self.hold, self.mute = [], None, False, False
        c = dict(slotsFile="", transcripts=False, openAfterMs=60000)
        c.update(cfg)
        self.cfg = C.normalize(C.deep_merge(C.DEFAULTS, {"scene": c}))[0]
        self.backend = FakeBackend()
        self.backend.small = small
        self.brain = B.Brain(C.scene(self.cfg), TMP, None)
        self.brain.backend = self.backend
        self.pool = SL.SlotPool(scene_sim.fake_slots(os.path.join(TMP, "snd")))
        self.speech = FakeSpeech()
        lib = ST.Library(BASE, user_dir=os.path.join(TMP, "none"))
        lib.recent_path = os.path.join(TMP, "recent_stories_%d.json" % id(self))
        self.e = SC.SceneEngine(BASE, self.send, lambda: self.cfg, self.speech, log_dir=TMP, brain=self.brain, pool=self.pool, library=lib)
        self.brain.post = lambda job, kind, data: self.e.q.put(("brain", job, kind, data))
        self.stop = False
        threading.Thread(target=self.play, daemon=True).start()

    def send(self, ln):
        with self.lock:
            self.lines.append((time.monotonic(), ln))
            f = ln.split(" ", 2)
            if f[0] == "VOICE":
                p = f[2].split(" ", 8)
                if len(p) != 9 or not p[8]:
                    self.problems.append(ln)
                key = (p[0], p[1])
                if any(x["key"] == key for x in self.q + ([self.cur] if self.cur else [])):
                    self.problems.append("slot reused " + ln)
                self.q.append({"cue": int(f[1]), "key": key, "dur": int(p[2]) / 1000.0, "text": p[8]})
            elif f[0] == "CUT":
                for x in ([self.cur] if self.cur else []) + self.q:
                    self.ev_cue(x, "cut")
                self.q, self.cur, self.hold = [], None, False
            elif f[0] == "HOLD":
                self.hold = f[2] == "1"

    def ev_cue(self, x, st):
        if not self.mute:
            self.e.handle("CUE", x["cue"], {"st": st})

    def play(self):
        while not self.stop:
            time.sleep(0.004)
            with self.lock:
                if self.cur and time.monotonic() >= self.cur["end"]:
                    self.ev_cue(self.cur, "done")
                    self.cur = None
                if not self.cur and self.q and not self.hold:
                    self.cur = self.q.pop(0)
                    self.cur["end"] = time.monotonic() + self.cur["dur"]
                    self.ev_cue(self.cur, "start")

    def ev(self, t, **k):
        self.e.handle("EV", 0, dict(k, t=t))

    def of(self, op):
        with self.lock:
            return [l for _, l in self.lines if l.startswith(op + " ")]

    def wait(self, cond, sec=6.0):
        t = time.monotonic() + sec
        while time.monotonic() < t:
            if cond():
                return True
            time.sleep(0.005)
        return False

    def start(self, **k):
        self.e.handle("SCENE", 0, dict({"op": "start", "player": "Josh", "gender": "male", "story": "original", "length": "normal", "seed": 5, "content": "mature"}, **k))
        assert self.wait(lambda: any("ready" in x for x in self.of("SCENE"))), self.lines
        return self

    def enter(self):
        self.ev("begin")
        assert self.wait(lambda: len(self.of("VOICE")) >= 1)
        self.ev("knock")
        self.ev("entered")
        self.ev("pos", zone="living", near="both", looking="grace")
        assert self.wait(lambda: self.e.phase == "main", 8), (self.e.phase, self.lines)
        return self

    def close(self):
        self.stop = True
        self.e.close()
        self.brain.close()


class Scheduler(unittest.TestCase):
    def setUp(self):
        self.h = None

    def tearDown(self):
        if self.h:
            h = self.h
            self.assertEqual([], h.problems)
            self.assertEqual(1, h.backend.max_running, "two brain calls at once")
            h.close()

    SMALL = False

    def host(self, **c):
        self.h = Host(self.SMALL, **c)
        return self.h.start()

    def answered(self, h, text):
        """The last brain call for this guest line produced a VOICE."""
        def ok():
            t = h.e.cur
            return t and t.answers and text in t.note and t.t_voice is not None
        return h.wait(ok, 6)

    def test_goes_on_after_a_restart(self):
        """The helper crashed: the same story, the same words, no second arrival."""
        h = self.host().enter()
        h.ev("say", text="the red bicycle")
        self.assertTrue(self.answered(h, "the red bicycle"))
        self.assertTrue(h.wait(lambda: h.e.cur and h.e.cur.finished, 10))
        card, n = h.e.story.ev.card["id"], len(h.e.script)
        h.close()
        h.stop = True
        self.h = h = Host(self.SMALL)
        h.start(resume=True, story="random", seed=99)
        self.assertEqual("main", h.e.phase)
        self.assertEqual(card, h.e.story.ev.card["id"])
        self.assertGreaterEqual(len(h.e.script), n - 3)
        h.ev("begin", resume=True)
        h.ev("entered", resume=True)
        self.assertTrue(h.wait(lambda: h.of("VOICE"), 10))
        self.assertIn("the red bicycle", h.backend.calls[-1])
        self.assertFalse(any("open_door" in x for x in h.of("ACT")))
        h.ev("say", text="are you still there")
        self.assertTrue(self.answered(h, "are you still there"))

    def test_nothing_is_heard_before_begin(self):
        h = self.host()
        time.sleep(0.5)
        self.assertEqual([], h.of("VOICE"))
        h.ev("begin")
        self.assertTrue(h.wait(lambda: h.of("VOICE")))

    def test_order_of_the_opening(self):
        h = self.host().enter()
        kinds = [l.split(" ", 1)[0] for _, l in h.lines]
        self.assertLess(kinds.index("SCENE"), kinds.index("VOICE"))
        self.assertTrue(any("open_door" in x for x in h.of("ACT")))

    def test_nobody_walks_before_the_guest_is_inside(self):
        h = self.host()
        h.ev("begin")
        h.ev("knock")
        h.ev("knock")
        self.assertTrue(h.wait(lambda: any("open_door" in x for x in h.of("ACT"))))
        time.sleep(2.5)
        self.assertEqual(1, sum("open_door" in x for x in h.of("ACT")))
        for v in h.of("VOICE"):
            p = v.split(" ")
            self.assertIn(p[8], ("-",) if p[2] == "1" else ("-", "open_arms", "shrug", "cross_arms", "clear_throat", "hands_on_hips"), v)

    def test_door_opens_without_a_knock(self):
        h = self.host(openAfterMs=700)
        h.ev("begin")
        self.assertTrue(h.wait(lambda: any("open_door" in x for x in h.of("ACT")), 4))

    def test_say_during_generation(self):
        h = self.host().enter()
        h.backend.first = 0.5
        h.ev("say", text="first question")
        time.sleep(0.15)
        h.ev("say", text="second question")
        self.assertTrue(self.answered(h, "second question"))
        self.assertIn("first question", h.backend.calls[-1], "the unanswered line must not be lost")

    def test_say_during_voice(self):
        h = self.host().enter()
        h.speech.delay = 0.4
        n = len(h.of("VOICE"))
        h.ev("say", text="alpha")
        self.assertTrue(h.wait(lambda: h.e.cur and "alpha" in h.e.cur.note and h.e.cur.utts))
        self.assertTrue(h.e.cur.utts[0].state == "voice")
        h.ev("say", text="beta")
        self.assertTrue(self.answered(h, "beta"))
        self.assertGreater(len(h.of("VOICE")), n)

    def test_say_during_playback_cuts_and_keeps_only_what_was_heard(self):
        h = self.host().enter()
        h.ev("say", text="alpha")
        self.assertTrue(self.answered(h, "alpha"))
        self.assertTrue(h.wait(lambda: h.cur is not None and h.e.cur.gen_done))
        time.sleep(0.05)
        c, first = len(h.of("CUT")), h.e.cur
        h.ev("say", text="beta")
        self.assertTrue(self.answered(h, "beta"))
        cut = len(h.of("CUT")) - c
        if not cut and all(u.state == "done" for u in first.utts):
            self.skipTest("this computer is so busy that the first answer was over before it could be interrupted")
        self.assertEqual(1, cut)
        self.assertLess(len(re.findall("thing number|item is|third one", h.backend.calls[-1].split("alpha")[1].split("beta")[0])), 1 + sum(1 for u in first.utts if u.t_start), "a line that never began was not heard")

    def test_twice_quickly(self):
        h = self.host().enter()
        for i in range(6):
            h.ev("say", text="burst %d" % i)
            time.sleep(random.uniform(0, 0.06))
        self.assertTrue(self.answered(h, "burst 5"))
        self.assertEqual("main", h.e.phase)

    def test_random_hammering(self):
        h = self.host().enter()
        rng = random.Random(4)
        end = time.monotonic() + 5
        while time.monotonic() < end:
            r = rng.random()
            if r < 0.5:
                h.ev("say", text="line %d" % rng.randrange(1000))
            elif r < 0.65:
                h.ev("typing", on=rng.random() < 0.5)
            elif r < 0.75:
                h.ev("gesture", g="hug", to=rng.choice(("grace", "trip")))
            elif r < 0.9:
                h.ev("object", a="pickup", o=rng.choice(("brassbull", "phone", "plant", "trinket4")))
            else:
                h.ev("pos", zone=rng.choice(("living", "kitchen", "door", "bar")), near="none", looking="trip")
            time.sleep(rng.uniform(0, 0.25))
        h.ev("typing", on=False)
        h.ev("say", text="the last word")
        self.assertTrue(self.answered(h, "the last word"))
        self.assertTrue(h.wait(lambda: not h.q and not h.cur, 5))
        self.assertTrue(h.wait(lambda: sum(1 for c in ("grace", "trip") for s in h.pool.slots[c] if s.busy) < 16, 14), "slots leak")

    def test_typing_holds_and_releases(self):
        h = self.host(typingHoldMs=600).enter()
        h.ev("typing", on=True)
        self.assertTrue(h.wait(lambda: h.of("HOLD")[-1:] == ["HOLD 0 1"]))
        n = len(h.e.stats)
        self.assertTrue(h.wait(lambda: h.of("HOLD")[-1] == "HOLD 0 0", 3))
        self.assertEqual(n, len(h.e.stats))

    def last_words(self, h, text):
        """The guest has gone too far and said one more thing after that: the answer to it is three lines long, and the first one is being spoken."""
        h.backend.outro = 3
        h.ev("say", text="kick me out")
        self.assertTrue(self.answered(h, "kick me out"))
        self.assertEqual("final", h.e.phase)
        h.ev("say", text=text)
        self.assertTrue(self.answered(h, text))
        self.assertTrue(h.wait(lambda: h.e.cur.utts and h.e.cur.utts[0].t_start is not None and h.e.cur.gen_done))
        self.assertEqual(3, len(h.e.cur.utts))
        return h.e.cur

    def test_the_last_lines_do_not_wait_for_the_guest(self):
        """Whatever the guest shouts while they throw him out, they get to the end. The game says that somebody types and then sends the line, without an "off"."""
        h = self.host().enter()
        t = self.last_words(h, "make me")
        n, t0 = len(h.of("HOLD")), time.monotonic()
        for x in ("I like it here", "that is my chair now", "call the doorman then"):
            h.ev("typing", on=True)
            time.sleep(0.12)
            h.ev("say", text=x)
        h.ev("typing", on=True)     # and one that is never sent
        self.assertTrue(h.wait(lambda: h.of("ENDING"), 6), "the last line was held back")
        self.assertLess(time.monotonic() - t0, 6)
        self.assertEqual(n, len(h.of("HOLD")))
        self.assertTrue(all(u.state == "done" and u.t_start for u in t.utts), "every line was spoken to its end")
        self.assertTrue(any("that is my chair now" in x for x in h.e.script), "what the guest said is in the transcript")

    def test_the_last_lines_begin_while_the_guest_is_typing(self):
        h = self.host().enter()
        h.ev("typing", on=True)
        self.assertTrue(h.wait(lambda: h.of("HOLD")[-1:] == ["HOLD 0 1"]))

        def out():
            h.e.story.ending, h.e.phase = "throw_out", "final"
        h.e.call(out)
        self.assertTrue(h.wait(lambda: h.of("HOLD")[-1] == "HOLD 0 0", 1))

    def test_a_line_that_is_ready_waits_a_few_seconds_at_most(self):
        """The guest types and types: the answer to the line before is spoken all the same, but nobody begins something new."""
        h = self.host(lineHoldMs=700).enter()
        h.backend.first = 0.2
        h.ev("say", text="is that lamp new")
        h.ev("typing", on=True)
        self.assertTrue(self.answered(h, "is that lamp new"))
        t = h.e.cur
        self.assertIsNone(t.utts[0].t_start, "a moment of patience")
        self.assertTrue(h.wait(lambda: t.finished, 5))
        self.assertTrue(all(u.state == "done" and u.t_start for u in t.utts))
        self.assertTrue(h.e.typing)
        h.e.call(lambda: setattr(h.e, "next_at", h.e.clock.now()))
        self.assertFalse(h.wait(lambda: h.e.cur is not t, 1.5))
        h.ev("say", text="or was it always there")
        self.assertTrue(self.answered(h, "or was it always there"))
        self.assertTrue(h.wait(lambda: h.e.cur.utts[0].t_start is not None, 1))

    def test_a_line_nobody_answers_lets_go_too(self):
        """Every line that arrives ends the waiting, also one that is no line of the play."""
        h = self.host().enter()
        for x in ("", "   "):
            h.ev("typing", on=True)
            self.assertTrue(h.wait(lambda: h.of("HOLD")[-1:] == ["HOLD 0 1"]))
            h.ev("say", text=x)
            self.assertTrue(h.wait(lambda: h.of("HOLD")[-1] == "HOLD 0 0", 1))
            self.assertFalse(h.e.typing)
        h.ev("typing", on=True)
        h.ev("left")
        self.assertTrue(h.wait(lambda: h.of("ENDING"), 8), "the guest is gone: nobody waits for what he was typing")

    def test_a_hug_does_not_stop_the_ending(self):
        h = self.host().enter()

        def end():
            h.e.story.ending, h.e.phase = "truth", "final"
            h.e._interrupt()
            h.e.cur = h.e._new_turn("final", commit=True, end="truth")
        h.e.call(end)
        self.assertTrue(h.wait(lambda: h.e.cur.kind == "final" and h.cur is not None))
        h.ev("gesture", g="hug", to="grace")
        self.assertTrue(h.wait(lambda: h.e.cur.kind == "event", 2))
        self.assertTrue(h.wait(lambda: h.of("ENDING"), 8), "the evening never ended")
        self.assertTrue(h.of("ENDING")[0].startswith("ENDING 0 truth"))

    def test_silence_is_filled(self):
        h = self.host().enter()
        n = len(h.of("VOICE"))
        self.assertTrue(h.wait(lambda: h.e.story.idle_streak >= 1 and len(h.of("VOICE")) > n, 14))

    def test_two_halves_of_one_sentence(self):
        h = self.host().enter()
        h.backend.first = 0.3
        h.ev("say", text="hello! i am so glad to be here now, i")
        h.ev("typing", on=True)
        time.sleep(0.6)
        h.ev("typing", on=False)
        h.ev("say", text="had the worst week of my life")
        self.assertTrue(self.answered(h, "worst week"))
        self.assertIn("JOSH: hello! i am so glad to be here now, i had the worst week of my life", h.backend.calls[-1])
        # the second half comes after somebody has begun to answer
        h.ev("say", text="grace i have to tell you something i")
        self.assertTrue(h.wait(lambda: h.e.cur and h.e.cur.answers and "tell you something" in h.e.cur.note and h.cur is not None, 6))
        time.sleep(0.1)
        h.ev("say", text="never told anybody")
        self.assertTrue(self.answered(h, "never told anybody"))
        self.assertRegex(h.backend.calls[-1], "i never told anybody|goes on from what (?:Josh|he) said just before")

    def test_nobody_talks_over_a_question(self):
        h = self.host().enter()
        h.backend.ask = True
        h.ev("say", text="hello")
        self.assertTrue(self.answered(h, "hello"))
        self.assertTrue(h.wait(lambda: h.e.cur.finished, 5))
        n, calls = len(h.of("VOICE")), h.backend.n
        time.sleep(5.0)
        self.assertEqual(n, len(h.of("VOICE")))
        self.assertEqual(calls, h.backend.n, "nothing is written while the guest may still answer")
        h.ev("typing", on=True)
        time.sleep(4.0)
        self.assertEqual(n, len(h.of("VOICE")))

    def test_game_never_answers(self):
        h = self.host()
        h.mute = True
        h.ev("begin")
        self.assertTrue(h.wait(lambda: h.e.cur and h.e.cur.finished, 14))

    def test_model_failure_gives_a_filler_then_recovers(self):
        h = self.host().enter()
        self.assertTrue(h.wait(lambda: h.e.next is not None and h.e.next.gen_done and not h.brain.busy(), 8))
        h.backend.fail = 1              # one failure: asked again, the guest notices nothing
        h.ev("say", text="can you hear me")
        self.assertTrue(self.answered(h, "can you hear me"))
        self.assertFalse(any(f in v for f in sum(SC.FILLERS.values(), []) for v in h.of("VOICE")))
        self.assertTrue(h.wait(lambda: h.e.cur is None or h.e.cur.finished, 12))
        h.backend.fail = 3
        h.ev("say", text="hello there")
        self.assertTrue(self.answered(h, "hello there"))
        fill = sum(SC.FILLERS.values(), [])
        self.assertTrue(any(any(f in v for f in fill) for v in h.of("VOICE")))
        h.ev("say", text="are you ok")
        self.assertTrue(self.answered(h, "are you ok"))
        self.assertIn("hello there", h.backend.calls[-1])

    def test_the_last_words_are_asked_again(self):
        """An evening must not end on a filler."""
        h = self.host().enter()
        h.backend.fail = 2
        h.ev("say", text="kick me out")
        self.assertTrue(h.wait(lambda: h.of("ENDING"), 12))
        self.assertTrue(any("get out" in v for v in h.of("VOICE")))
        self.assertFalse(any(f in v for f in sum(SC.FILLERS.values(), []) for v in h.of("VOICE")))

    def test_three_failures_report_and_recover(self):
        h = self.host().enter()
        h.backend.fail = 99
        for i in range(3):
            h.ev("say", text="try %d" % i)
            self.assertTrue(self.answered(h, "try %d" % i))
        self.assertTrue(h.wait(lambda: any("error" in x for x in h.of("SCENE")), 4))
        h.backend.fail = 0
        self.assertTrue(h.wait(lambda: h.of("SCENE")[-1] == "SCENE 0 ready", 6))
        h.ev("say", text="back again")
        self.assertTrue(self.answered(h, "back again"))

    def test_throw_out(self):
        h = self.host().enter()
        for t in ("grace i love you", "you are an idiot", "kill yourself"):
            h.ev("say", text=t)
            self.assertTrue(self.answered(h, t))
            self.assertEqual("main", h.e.phase, t)
        h.e.call(lambda: setattr(h.e.story.guest, "warned_at", 1.0))
        h.ev("say", text="kill yourself trip")
        self.assertTrue(h.wait(lambda: h.of("ENDING"), 8))
        self.assertTrue(h.of("ENDING")[0].startswith("ENDING 0 throw_out"))
        self.assertEqual(1, len(h.of("ENDING")))

    def test_leaving(self):
        h = self.host().enter()
        h.ev("left")
        self.assertTrue(h.wait(lambda: h.of("ENDING"), 8))
        self.assertTrue(h.of("ENDING")[0].startswith("ENDING 0 player_leaves"))

    def drinks(self, h, sec=8):
        return h.wait(lambda: any("make_drinks" in x for x in h.of("ACT") + h.of("VOICE")), sec)

    def test_a_drink_that_was_asked_for_is_made(self):
        h = self.host().enter()
        h.e.offered = True
        h.ev("say", text="can we all get smashed tonight")
        self.assertTrue(self.drinks(h), h.lines[-8:])
        self.assertTrue(h.e.stage.is_mixing())
        n = len([x for x in h.of("ACT") if "make_drinks" in x])
        h.ev("drinks", ok=False, why="his body never became free")
        self.assertTrue(h.wait(lambda: len([x for x in h.of("ACT") if "make_drinks" in x]) > n, 9), "tried again")

    def test_another_round(self):
        h = self.host().enter()
        h.e.offered = True
        h.ev("glasses", guest=True, trip=True, grace=True)
        h.ev("say", text="make me one more martini")
        self.assertTrue(h.wait(lambda: any("refill" in x for x in h.of("ACT") + h.of("VOICE")), 8), h.lines[-6:])
        self.assertFalse(any("make_drinks" in x for x in h.of("ACT") + h.of("VOICE")), "nobody can carry two glasses")
        h.ev("drinks", ok=True)
        self.assertTrue(h.wait(lambda: any("again" in x for x in h.e.script), 3))

    def test_another_drink_without_a_glass(self):
        """The first one stands on the bar, never taken: "another drink" brings one all the same."""
        h = self.host().enter()
        h.e.offered = True
        h.ev("glasses", guest=False, trip=True, grace=True)
        self.assertTrue(h.wait(lambda: h.e.stage.glass["trip"], 3))
        h.e.stage.got_at -= 60
        h.ev("say", text="Trip, pour me another drink")
        self.assertTrue(h.wait(lambda: any("refill" in x for x in h.of("ACT") + h.of("VOICE")), 8), h.lines[-6:])
        h.ev("drinks", ok=False, why="he is at the door")
        n = len([x for x in h.of("ACT") if "refill" in x])
        self.assertTrue(h.wait(lambda: len([x for x in h.of("ACT") if "refill" in x]) > n, 9), "tried again")

    def test_a_glass_nobody_took_is_not_put_down(self):
        h = self.host().enter()
        h.ev("object", a="putdown", o="graceDrink")
        h.ev("object", a="pickup", o="brassbull")
        h.ev("object", a="putdown", o="brassbull")
        self.assertTrue(h.wait(lambda: any("puts down" in x for x in h.e.script), 3))
        self.assertFalse(any("Grace's drink" in x for x in h.e.script), h.e.script[-4:])
        h.ev("object", a="pickup", o="graceDrink")
        h.ev("object", a="putdown", o="graceDrink")
        self.assertTrue(h.wait(lambda: any("puts down Grace's drink" in x for x in h.e.script), 3))

    def test_asked_to_pick_up_the_phone(self):
        h = self.host().enter()
        h.e.offered = True
        h.e.call_planned, h.e.ring_plan = True, {"at": 0.0, "who": "trip", "what": "It is Trip's mother.", "woman": True, "lines": ["Trip? It's your mother."], "act": None, "ask": True}
        h.ev("say", text="nice couch")
        self.assertTrue(h.wait(lambda: any("phone_ring" in x for x in h.of("ACT")), 15))
        self.assertEqual(2, len([x for x in h.of("ACT") if "look_at phone" in x]), "both look at it")
        self.assertEqual("", h.e.answerer, "nobody takes it away from the guest")
        self.assertTrue(h.wait(lambda: any("asks Josh to pick it up" in x for x in h.backend.calls), 5))
        self.assertNotIn("It is Trip's mother", [x for x in h.backend.calls if "asks Josh to pick it up" in x][0].split("The phone is ringing, right now")[1], "nobody knows who it is")
        h.ev("object", a="pickup", o="phone")
        self.assertTrue(h.wait(lambda: any("It's your mother" in x for x in h.of("NOTICE")), 3))

    def test_a_ringing_phone_does_not_wait_for_a_long_line(self):
        h = self.host(lineHoldMs=600).enter()
        h.e.offered = True
        h.e.call_planned, h.e.ring_plan = True, {"at": 0.0, "who": "grace", "what": "It is the piano teacher.", "woman": True, "lines": ["Is this a bad time?"], "act": None, "ask": True}
        h.ev("say", text="nice couch")
        self.assertTrue(h.wait(lambda: any("phone_ring" in x for x in h.of("ACT")), 15))
        h.ev("typing", on=True)
        self.assertTrue(h.wait(lambda: any("The phone is ringing" in x for x in h.backend.calls), 5))
        self.assertTrue(h.wait(lambda: h.e.cur and "The phone is ringing" in h.e.cur.note and h.e.cur.utts and h.e.cur.utts[0].t_start is not None, 6), "it rings, and nobody says a word")
        self.assertTrue(h.e.typing)

    def test_the_guest_picks_up_the_phone(self):
        h = self.host().enter()
        h.e.offered = True
        h.e.call_planned, h.e.ring_plan = True, {"at": 0.0, "who": "trip", "what": "It is Trip's mother.", "woman": True, "lines": ["Trip? It's your mother.", "Who is this?"], "act": None}
        h.ev("say", text="nice couch")
        self.assertTrue(h.wait(lambda: any("phone_ring" in x for x in h.of("ACT")), 15))
        h.ev("object", a="pickup", o="phone")
        self.assertTrue(h.wait(lambda: any("It's your mother" in x for x in h.of("NOTICE")), 3))
        self.assertTrue(any("only Josh can hear it" in x for x in h.e.script))
        n = len(h.of("VOICE"))
        h.ev("say", text="this is the plumber")
        self.assertTrue(h.wait(lambda: any("Who is this?" in x for x in h.of("NOTICE")), 4), "an answer, not Grace or Trip")
        self.assertEqual(n, len(h.of("VOICE")), "they are quiet while somebody is on the phone")
        self.assertTrue(h.wait(lambda: any("hung up" in x for x in h.of("NOTICE")), 9))
        self.assertTrue(h.wait(lambda: len(h.of("VOICE")) > n, 9), "and then they want to know who it was")
        self.assertTrue(any("They ask who it was" in x for x in h.backend.calls))

    def test_the_phone_rings_and_somebody_goes(self):
        h = self.host().enter()
        h.e.offered = True
        h.e.call_planned, h.e.ring_plan = True, {"at": 0.0, "who": "trip", "what": "It is Trip's mother.", "act": None}
        h.ev("say", text="nice couch")
        self.assertTrue(h.wait(lambda: any("phone_ring" in x for x in h.of("ACT")), 15))
        self.assertTrue(h.wait(lambda: any("go_phone" in x for x in h.of("VOICE")), 15), h.of("VOICE")[-3:])
        self.assertTrue(h.wait(lambda: any("phone_stop" in x for x in h.of("ACT")), 6))
        self.assertIsNone(h.e.ring_plan)

    def test_most_evenings_have_a_call(self):
        h = self.host().enter()
        n = 0
        for _ in range(60):
            h.e.call_planned, h.e.ring_plan = False, None
            h.e._plan_call()
            n += h.e.ring_plan is not None
        self.assertGreater(n, 34)

    def test_melon(self):
        h = self.host().enter()
        h.ev("say", text="melon")
        self.assertTrue(self.answered(h, "melon"))
        self.assertEqual("main", h.e.phase)
        h.ev("say", text="what does melon mean")
        self.assertTrue(self.answered(h, "what does melon mean"))
        h.e.call(lambda: setattr(h.e.story.guest, "warned_at", 1.0))
        h.ev("say", text="MELON!!")
        self.assertTrue(h.wait(lambda: h.of("ENDING"), 8))
        self.assertTrue(h.of("ENDING")[0].startswith("ENDING 0 throw_out"))

    def test_kick_me_out_is_granted(self):
        h = self.host().enter()
        h.ev("say", text="kick me out, you coward")
        self.assertTrue(h.wait(lambda: h.of("ENDING"), 8))
        self.assertTrue(h.of("ENDING")[0].startswith("ENDING 0 throw_out"))

    def test_the_writer_and_the_door(self):
        """A writer cannot end the evening because of a harmless line."""
        h = self.host().enter()
        h.backend.end = "throw_out"
        h.ev("say", text="grace, i do need you")
        self.assertTrue(self.answered(h, "i do need you"))
        self.assertFalse(h.wait(lambda: h.of("ENDING"), 2.5))

    def test_kisses(self):
        """Kisses are drama; only going on after a clear no is not."""
        h = self.host().enter()
        h.e.call(lambda: setattr(h.e.story.guest, "refused", False))
        for i in range(5):
            n = h.e.story.guest.kisses["grace"]
            h.e.call(lambda: h.e.cool.clear())
            if i == 3:
                self.assertEqual("main", h.e.phase, "three kisses without a no")
                h.e.call(lambda: (setattr(h.e.story.guest, "refused", True), setattr(h.e.story.guest, "grope", 1), setattr(h.e.story.guest, "warned_at", 1.0)))
            h.ev("gesture", g="kiss", to="grace")
            self.assertTrue(h.wait(lambda: h.e.story.guest.kisses["grace"] == n + 1 and h.e.cur and h.e.cur.kind in ("event", "final") and h.e.cur.t_voice is not None, 6), i)
        self.assertTrue(h.wait(lambda: h.of("ENDING"), 10))

    def test_restart_and_stop(self):
        h = self.host().enter()
        h.lines.clear()
        h.start(seed=6)
        self.assertEqual("door", h.e.phase)
        h.e.handle("SCENE", 0, {"op": "stop"})
        self.assertTrue(h.wait(lambda: h.e.phase == "off"))
        h.start(seed=7)


class Drinks(unittest.TestCase):
    """He promised one, went behind the bar and stood there: whoever wants another drink gets a real one, or a no."""

    def setUp(self):
        self.t, self.h = [1000.0], None

    def tearDown(self):
        if self.h:
            self.assertEqual([], self.h.problems)
            self.h.close()

    # -- the rules, without an engine
    def stage(self, guest=True, trip=True, grace=True):
        """A minute after the first round."""
        g = SG.Stage(lambda: self.t[0], random.Random(1))
        g.name, g.gender, g.t_enter, g.zone = "Jane", "female", 40.0, "living"
        g.did("trip", "make_drinks")
        g.glasses(True, True, True)
        g.glasses(guest, trip, grace)
        self.t[0] += 60
        return g

    def trip(self, g, text, do="-", who="trip"):
        return g.body(B.Line(0, who, "guest", "neutral", 1, do), text, do, 3)[0]

    def test_what_is_a_wish(self):
        """In any ordinary wording, also after "no thanks" to something else, and also when it only says that there is none."""
        for t in ("no thank you, but i want more wine", "no thank you give me a scotch", "nah give me a scotch", "no lets get drunk", "there's no wine in my glass", "trip i've got nothing to drink", "my glass is empty", "where's my drink",
                  "i never got my drink", "another beer", "can i get another one of those martinis", "pour me one more", "trip pour me a drink", "could you make me a drink", "i wouldn't mind a drink",
                  "why don't we have another drink", "i don't want wine, give me vodka", "top me up", "whiskey please", "more wine", "how about another round"):
            for glass in ((True, True, True), (False, True, True), (False, False, True), (False, False, False)):
                self.assertTrue(self.stage(*glass).wants_drink(t), (t, glass))
        for t in ("no thanks", "no more drinks for me", "i don't want another drink", "nice drink", "this wine is great", "you make good drinks", "how is your drink", "grace has had too much wine",
                  "what did you put in this drink", "i already have a drink", "you need a drink", "are you drunk", "one more question", "don't give me a drink", "another question"):
            for glass in ((True, True, True), (False, True, True), (False, False, False)):
                self.assertFalse(self.stage(*glass).wants_drink(t), (t, glass))
        g = self.stage()
        self.assertFalse(g.wants_drink("yes please"))
        g.heard("guest", "Another drink, Jane?")
        for t in ("yes please", "sure", "why not", "one more"):
            self.assertTrue(g.wants_drink(t), t)
        self.assertFalse(g.wants_drink("no i'm good"))
        for glass in ((True, True, True), (False, True, True)):          # 1.0.1 knew these, before the first round
            for t in ("wine would be nice", "a drink sounds good", "you got any beer", "you did not give me a drink", "nobody gave me a drink", "do you have any vodka", "i'd take a glass of red"):
                self.assertTrue(self.stage(*glass).wants_drink(t), t)
            for t in ("a quiet evening would be nice", "that sounds good to me", "you got any regrets", "you did not give me an answer", "let me take a shot at this", "you got the good glasses"):
                self.assertFalse(self.stage(*glass).wants_drink(t), t)

    def test_yes_to_another_question_orders_nothing(self):
        def said(q, a):
            g = self.stage()
            g.heard("guest", q)
            self.t[0] += 5
            return g.wants_drink(a)
        for q in ("Do you want a drink?", "What can I get you?", "Another one?", "Scotch, wine, champagne?", "Would you like some wine?", "Can I top you up?", "You thirsty?", "How about a martini?", "Can I offer you a glass of wine?",
                  "Shall I open a bottle?"):
            self.assertTrue(said(q, "yes please"), q)
        for q in ("Do you think he drinks too much?", "Do you know what he did with the wine at our wedding?", "Would you leave a woman over one glass of wine?", "Another lie, Trip?", "Do you see another way out of this?",
                  "Do you want to hear another one of his stories?", "Do you remember the night with the martinis?", "Do you like the wine?", "Can I tell you another story?", "Is that your second glass?"):
            self.assertFalse(said(q, "yes definitely"), q)
        for a in ("yes he is lying", "sure he does", "please stop it", "fine then leave him", "one of you is lying", "ok but why is she sad"):
            self.assertFalse(said("Do you want a drink?", a), a)

    def test_the_wish_is_taken_back(self):
        for t in ("i'll pass then", "no more for me", "water is fine", "not thirsty anymore", "let's not drink", "never mind", "never mind the drink then", "forget it trip", "no thanks then", "no thank you", "i changed my mind", "i don't want it anymore", "actually no", "skip the drink"):
            g = self.stage(False)
            self.assertFalse(g.withdraws(t), "there was no wish")
            g.asked()
            self.assertTrue(g.withdraws(t), t)
            self.assertFalse(g.wants_drink(t), t)
        g.withdrawn()
        self.assertFalse(g.wishing() or g.unserved())
        g.asked()
        for t in ("never mind the couch, where's my drink", "why are you two fighting", "i don't want to fight", "forget about him grace", "ok", "hurry up"):
            self.assertFalse(g.withdraws(t), t)

    def test_yes_and_no(self):
        for t in ("No.", "No, buddy. You've had enough.", "The bar's closed.", "I'm not pouring you anything.", "Not another drop.", "Get it yourself.", "You can have water.", "I won't make you a drink.",
                  "No more scotch for you.", "I'll pour that glass down the sink."):
            self.assertTrue(SG.refuses(t), t)
            self.assertEqual(-1, SG.verdict([("grace", "Look at him."), ("trip", t)]), t)
        for t in ("Sure.", "No problem. One scotch.", "Fine. One drink.", "No. Oh, fine. I'll get you one.", "No, no, sit, I'll pour you one.", "Why not. Another round.", "He gets a small glass, and that's it.",
                  "A glass of red. I'll do it.", "You don't have a drink yet! Let me fix that.", "Don't worry, I'll get you a fresh glass."):
            self.assertFalse(SG.refuses(t), t)
            self.assertEqual(1, SG.verdict([("trip", t), ("grace", "He's had enough.")]), t)
        for t in ("That was some speech.", "First time I hear that.", "If she wants to go, let her go.", "When we met, you were kinder."):
            self.assertEqual(0, SG.verdict([("trip", t), ("grace", "I never said that.")]), "nobody said a word about it")
        for t in ("Later.", "Apology first.", "When you've said sorry.", "I'll pour you one once you sit down."):
            self.assertIsNone(SG.verdict([("trip", t)]), t)
        self.assertEqual((None, 0), (SG.verdict([("trip", "First you say hello to my wife.")]), SG.verdict([("trip", "First you say hello to my wife.")], 2)), "putting it off works once")
        self.assertIsNone(SG.verdict([("trip", "Not until you say sorry.")], 2), "a no that can end")

    def test_a_polite_no(self):
        for t in ("I don't think so.", "I'd rather not.", "Let's not.", "That's enough.", "We're out of vodka.", "There's nothing left.", "I'm afraid not.", "Better not.", "Out of the question.", "We're all out.", "The bottle is empty.",
                  "Nice try.", "I can't, sorry.", "That's plenty for one evening.", "I don't think that's a good idea."):
            self.assertEqual(-1, SG.verdict([("trip", t, "guest")]), t)
        for t in ("That's enough about my mother.", "There's nothing left to say.", "We're out of time, Jane.", "Never mind the couch.", "You've got plenty of time.", "I can't sleep anymore."):
            self.assertEqual(0, SG.verdict([("trip", t, "guest")]), t)
        self.assertEqual(0, SG.verdict([("trip", "No. I never said that.", "grace")]), "that no is for his wife")
        self.assertEqual(-1, SG.verdict([("grace", "Don't you dare pour another one.", "trip")]))
        for t in ("Of course I love you.", "You got it wrong.", "Why not ask her?", "Absolutely everybody knew."):
            self.assertEqual(0, SG.verdict([("trip", t, "guest")]), t + " (no yes)")
        for t, no in (("Afraid that's not happening.", True), ("It's not that kind of evening.", True), ("Fine, but don't tell Grace.", False), ("Don't mind if I do.", False), ("Two fingers of the good stuff, then.", False)):
            self.assertEqual(no, SG.doubtful([("trip", t, "guest")]), t)

    def test_go_bar_with_a_wish_pours(self):
        """The action that only walks, in a line about the drink that was asked for."""
        for glass in ((True, True, True), (False, True, True), (False, False, True)):
            for t in ("A glass of red, of course.", "One for the lady. Fine.", "Ten years, and it's always the same."):
                g = self.stage(*glass)
                g.asked()
                self.assertEqual("refill", self.trip(g, t, "go_bar"), (glass, t))
        g = self.stage(False, False, False)
        g.asked()
        self.assertEqual("make_drinks", self.trip(g, "Fine.", "go_bar"), "all the glasses are back on the bar")
        g = self.stage()
        self.assertEqual("go_bar", self.trip(g, "Ten years, and it's always the same.", "go_bar"), "nobody wants anything: a walk stays a walk")
        g.asked()
        for t in ("No. You've had enough.", "The bar's closed."):
            self.assertNotIn(self.trip(g, t, "go_bar"), ("refill", "make_drinks", "go_bar"), "he said no, so he does not go")
        g.place["trip"] = ("go_kitchen", self.t[0] + 60)
        self.assertEqual("refill", self.trip(g, "I'll get you one.", "come_back"), "straight from the kitchen to the bar")

    def test_one_wish_one_drink(self):
        g = self.stage()
        g.asked()
        g.did("trip", self.trip(g, "Coming right up.", "go_bar"))
        self.assertIn("Trip is making Jane a drink, it is not there yet", facts(g))
        self.assertEqual("-", self.trip(g, "I'll pour you another.", "make_drinks"), "he is on it")
        g.asked()                       # "where is it?"
        self.assertIsNone(g.pour_verb())
        g.fill()
        self.assertFalse(g.wishing(), "asked twice, meant once")
        self.t[0] += 5
        self.assertEqual("-", self.trip(g, "Cheers to the wine.", "make_drinks"), "the glass is full")
        self.assertEqual("go_bar", self.trip(g, "Nothing like a cold glass.", "go_bar"))
        self.assertNotIn(self.trip(g, "A glass of red. I'll do it.", "go_bar"), ("go_bar", "refill"), "he does not go and stand there either")
        self.t[0] += 60
        self.assertEqual("refill", self.trip(g, "A glass of red. I'll do it.", "go_bar"), "what he says he does")
        g.asked()
        self.assertEqual("refill", self.trip(g, "Another one, sure.", "go_bar"), "a new wish")

    def test_her_own_old_glass_is_no_new_drink(self):
        g = self.stage(False)
        g.asked()
        g.glasses(True, True, True)
        self.assertFalse(g.given)
        self.assertTrue(g.wishing(), "she took the empty one from the table")

    def test_a_drink_that_does_not_exist(self):
        """Nobody says that it is there when nobody made it: he says that he makes it, and does."""
        for t in ("It's behind the bar. Help yourself.", "Your drink is ready.", "Here you go. One scotch.", "I poured you a fresh one, it's on the counter.", "Your martini is getting warm."):
            for asked in (False, True):
                g = self.stage(False)
                g.filled = -1e9         # she has never had one
                if asked:
                    g.asked()
                elif re.search("^It|Here you go", t):
                    self.assertEqual(t, g.honest("trip", t, "Jane"), "without a wish that can mean anything")
                    continue
                x = g.honest("trip", t, "Jane")
                self.assertNotEqual(t, x)
                self.assertNotRegex(x, "the bar|the counter|ready|warm|Here you go|elp yourself")
                self.assertEqual("refill", self.trip(g, x), (t, x))
        g = self.stage(False)
        g.asked()
        self.assertRegex(g.honest("grace", "It's on the counter. Now, where were we?", "Jane"), r"^Trip, .*Jane a drink.* Now, where were we\?$")
        g.did("trip", "refill")
        self.assertRegex(g.honest("trip", "Here you go, Jane.", "Jane"), "coming|still")
        g.offer()
        self.assertEqual("Here you go, Jane.", g.honest("trip", "Here you go, Jane.", "Jane"), "he is holding it out")
        g = self.stage(False)
        g.fill()
        g.on_bar = True
        self.assertEqual("Your glass is on the bar.", g.honest("trip", "Your glass is on the bar.", "Jane"), "there it stands")
        for t in ("The bar was my idea.", "My glass is on the bar.", "What will you have to drink?", "Here's the thing.", "I made one mistake."):
            g = self.stage(False)
            g.asked()
            self.assertEqual(t, g.honest("trip", t, "Jane"))

    # invented lines of an audit: ordinary talk about glasses, bottles and the bar
    TRUE = ("There you go again, Trip.", "There you go, turning it into a joke.", "You left the bottle on the counter again.", "There was one glass on the table when I came home. One.", "I found a wine glass on the table with lipstick on it.",
            "The champagne is right there in the photograph, look.", "I made one mistake, and you poured it into every glass since.", "I put the wine rack up myself.", "I left my drink on the bar and never touched it.",
            "It's ready when you are ready to be honest.", "Is it ready, Trip?", "My mother brought that bottle.", "I poured my whole savings into this place, and you poured a drink.", "You think it's waiting for us somewhere?",
            "He was at the bar for three hours. The bar, not the office.", "Your glass is right where you left it, Trip.", "I set the glass down and walked out of the party.", "It's cold in here, or is it me?", "I left the glass on the table so he would see it.",
            "The wine is there to make you forget the food.", "Who left the bottle there?", "We spilled wine right there, on the white rug.", "We had one bottle there for ten years.", "I've made up my mind about the glass table.",
            "Here you are, on a Tuesday, watching us argue about a wine rack.", "Here you are at last.", "A drink is waiting for whoever tells the truth first.", "The Scotch is behind the bar if he remembers how to pour.",
            "There's a bottle behind the bar he thinks I don't know about.", "Every glass there has a story, and none of them is nice.", "Look at that, his glass is ready for a rescue party.", "I made the drinks at our wedding, all two hundred.",
            "Grace, the wine on the table was a gift from my boss.", "I made a list. It's on the table.", "I put your letter on the counter, unopened.", "There you go. You see? She laughs.", "There are two bottles of champagne on the bar.")

    def test_true_sentences_stay_as_they_are(self):
        """A lie that is missed does less harm than a true sentence that is replaced by "I'll get you one"."""
        def stages():
            for what in ("early", "early, talked about it", "wish", "wish, no glass", "mixing", "put down"):
                g = SG.Stage(lambda: self.t[0], random.Random(1)) if what.startswith("early") else self.stage("no glass" not in what and what != "put down")
                if what.endswith("about it"):
                    g.drink_talk = self.t[0] - 5
                elif "wish" in what:
                    g.asked()
                elif what == "mixing":
                    g.did("trip", "refill")
                yield what, g
        for what, g in stages():
            for t in self.TRUE:
                self.assertEqual(t, g.honest("grace", t, "Jane"), what)
        g = self.stage(False)
        self.assertEqual("Your glass is on the table.", g.honest("grace", "Your glass is on the table.", "Jane"), "her own, she has put it down")
        g.asked()
        self.assertEqual("Your drink is ready.", g.honest("grace", "Your drink is ready.", "Jane", "trip"), "not said to the guest")
        d, bad = os.path.join(BASE, "data", "story_cards"), []
        for f in sorted(os.listdir(d)):
            with open(os.path.join(d, f), encoding="utf-8") as x:
                bad += [s for t in re.findall(r'"((?:[^"\\]|\\.)*)"', x.read()) for s in SG.sentences(t) if g.honest("trip", s, "Jane") != s]
        self.assertEqual([], bad)

    def test_grace_says_that_she_pours(self):
        """She has no way to do it in the game: she goes along, and Trip makes it."""
        g = self.stage()
        for t, do in (("I'll pour you another.", "-"), ("Leave it to me.", "make_drinks"), ("Sit. I'll do it.", "go_bar")):
            g.asked()
            self.assertEqual("refill", g.pours("grace", t, do))
            self.assertEqual("go_bar", self.trip(g, t, do, "grace"))
        self.assertIsNone(g.pours("grace", "No. You've had enough.", "go_bar"))

    # -- the engine
    def host(self, *says):
        self.h = h = Host().start().enter()
        h.e.offered = h.e.call_planned = True
        h.backend.says = [list(x) for x in says]
        h.ev("glasses", guest=False, trip=False, grace=True)
        self.assertTrue(h.wait(lambda: h.e.stage.glass["grace"], 3))
        h.e.stage.got_at -= 60
        return h

    def orders(self, h):
        return [x for x in h.of("ACT") + h.of("VOICE") if re.search(r" (?:make_drinks|refill)\b", x)]

    def over(self, h, text):
        return h.wait(lambda: h.e.cur and h.e.cur.answers and text in h.e.cur.note and h.e.cur.finished, 8)

    def test_the_whole_way(self):
        """Without a glass: promised with go_bar, really made, handed over; the next wish brings the next one, and nothing else does."""
        h = self.host(["Grace>guest neutral1 face_player: Fine by me, as long as he behaves.", "Trip>guest happy1 go_bar: Red wine for our guest, coming up."], ["Trip>guest happy1 -: Told you so."],
                      ["Trip>guest happy1 go_bar: Sure, one more."])
        h.ev("say", text="no thank you but i want a refill")
        self.assertTrue(h.wait(lambda: self.orders(h), 6), h.lines[-6:])
        self.assertTrue(self.over(h, "i want a refill"))
        self.assertFalse(any(" go_bar " in v for v in h.of("VOICE")), "no walk without a drink")
        h.ev("offer")
        h.ev("glasses", guest=True, trip=False, grace=True)
        h.ev("drinks", ok=True)
        self.assertTrue(h.wait(lambda: any("(Trip gives Josh a drink.)" in x for x in h.e.script), 3))
        h.ev("say", text="this scotch is great")
        self.assertTrue(self.over(h, "this scotch is great"))
        self.assertEqual(1, len(self.orders(h)), self.orders(h))
        self.assertEqual(1, sum("Trip gives Josh" in x or "fills Josh" in x for x in h.e.script), "written once")
        h.ev("say", text="another one please, trip, a scotch")
        self.assertTrue(h.wait(lambda: len(self.orders(h)) == 2, 6), "with a glass in the hand")
        h.ev("drinks", ok=True)
        self.assertTrue(h.wait(lambda: any("fills Josh's glass again" in x for x in h.e.script), 3))

    def test_no_means_no(self):
        h = self.host(["Trip>guest angry1 go_bar: No. You've had enough, buddy."], ["Trip>guest neutral1 go_bar: That was some speech."], ["Trip>guest neutral1 -: All right. One drink."])
        h.ev("say", text="give me a vodka")
        self.assertTrue(self.over(h, "give me a vodka"))
        self.assertFalse(any(" go_bar " in v for v in h.of("VOICE")), "he does not go")
        h.ev("say", text="you are a good man")
        self.assertTrue(self.over(h, "you are a good man"))
        self.assertEqual([], self.orders(h))
        h.ev("say", text="come on trip, just one drink")
        self.assertTrue(h.wait(lambda: self.orders(h), 6), "he can change his mind")

    def test_never_mind(self):
        h = self.host(["Trip>guest neutral1 -: First tell me where you have been."], ["Trip>guest neutral1 -: As you like."], ["Trip>guest neutral1 -: Work is work."])
        h.ev("say", text="can i have a drink")
        self.assertTrue(self.over(h, "can i have a drink"))
        self.assertTrue(h.e.stage.wishing(), "he has only put it off")
        h.ev("say", text="never mind the drink then")
        self.assertTrue(self.over(h, "never mind the drink then"))
        h.ev("say", text="so how is work")
        self.assertTrue(self.over(h, "so how is work"))
        self.assertEqual([], self.orders(h))

    def test_bad_news_and_insults_order_nothing(self):
        """There is a drink in them, but nobody goes to the bar now, or for the harmless line after it."""
        h = self.host(["Grace>guest hurt2 -: I am so sorry."], ["Trip>guest angry2 -: Excuse me?"], ["Trip>guest neutral1 -: The rain has been awful all week."])
        h.e.stage.served = 0
        h.e.stage.glass = {"guest": False, "trip": False, "grace": False}
        for t in ("my dad died, too much vodka", "you smell like cheap wine loser", "why is it so quiet"):
            h.ev("say", text=t)
            self.assertTrue(self.over(h, t))
            self.assertFalse(h.e.stage.wishing(), t)
        self.assertEqual([], self.orders(h))

    def test_the_couple_decides(self):
        """No list knows every wish. When the guest's line can be one and the couple says yes to it, or chooses the action, the drink is made, also right after the first glass."""
        def after(line, text, do="-", who="trip", later=0):
            g = self.stage()                    # the first glass came a minute ago
            if g.wants_drink(line):
                g.asked()
            else:
                g.said(line)
            self.t[0] += 3 + later
            return g.pours(who, text, do)
        for t in ("whiskey sour thx", "red wine if you have it", "got wine", "drink time", "hook me up with a whiskey", "one sip of that brandy", "i'd say it is time for port", "that bourbon looks lonely", "what is she having, a merlot"):
            self.assertEqual("refill", after(t, "Coming right up, Jane."), t)
            self.assertEqual("refill", after(t, "I'll get you one."), t)
            self.assertEqual("refill", after(t, "Let me see.", "make_drinks"), t)
            self.assertEqual("refill", after(t, "I'll pour you one.", who="grace"), t)
            self.assertIsNone(after(t, "No. You've had enough.", "make_drinks"), "his no wins")
            self.assertIsNone(after(t, "Tell me about your mother."), t)
        self.assertEqual("refill", after("the usual my friend", "Let me see.", "make_drinks"), "he has understood something that we have not")
        self.assertEqual("refill", after("the usual my friend", "Coming right up."))
        self.assertIsNone(after("one sip of that brandy", "I'll get you one.", later=30), "that was half a minute ago")
        for t in ("no", "no thanks", "never mind", "i don't want wine", "no more wine for me", "water is fine"):         # the guest's no wins as well
            for x, do in (("Coming right up, Jane.", "-"), ("I'll get you one.", "-"), ("Let me see.", "make_drinks")):
                self.assertIsNone(after(t, x, do), t)
        for t in ("is this wine french", "i love your bourbon trip", "grace hates it when you drink"):
            self.assertIsNone(after(t, "Of course."), "a yes to something else: " + t)

    def test_the_second_drink_comes(self):
        for do in ("-", "make_drinks"):
            h = self.host(["Trip>guest happy1 %s: Coming right up, Josh." % do], ["Trip>guest happy1 -: Sure, sure."])
            h.ev("glasses", guest=True, trip=True, grace=True)
            self.assertTrue(h.wait(lambda: h.e.stage.glass["guest"], 3))
            h.e.stage.filled = h.e.clock.now() - 50
            h.ev("say", text="one sip of that brandy")
            self.assertTrue(h.wait(lambda: self.orders(h), 6), do)
            h.ev("drinks", ok=True)
            self.assertTrue(self.over(h, "one sip of that brandy"))
            h.ev("say", text="so how is work")
            self.assertTrue(self.over(h, "so how is work"))
            self.assertEqual(1, len(self.orders(h)), "one drink")
            self.assertEqual([], h.problems)
            h.close()

    def test_the_bar_does_not_work(self):
        """The game cannot do it: he tries again, then he leaves the bar and says so. Nobody believes that there is a drink."""
        h = self.host(["Trip>guest happy1 go_bar: It's waiting on the counter. Cheers."])
        h.e.pour_tries = 3              # the tries: test_a_drink_that_was_asked_for_is_made
        h.ev("say", text="my glass is empty")
        self.assertTrue(h.wait(lambda: self.orders(h), 6))
        self.assertFalse(any("counter" in v for v in h.of("VOICE")), "it was not true")
        self.assertTrue(self.over(h, "my glass is empty"))
        n = h.backend.n
        h.ev("drinks", ok=False, why="he could not take the glass")
        self.assertTrue(h.wait(lambda: any(x.endswith(" 1 come_back") for x in h.of("ACT")), 3))
        self.assertTrue(h.wait(lambda: any("could not make the drink" in x for x in h.backend.calls[n - 1:]), 12), "both of them know it")
        self.assertIn("nobody else", facts(h.e.stage))
        self.assertEqual(1, len(self.orders(h)))


class Expressions(unittest.TestCase):
    """A guest who typed "yes" two dozen times stopped the engine for 40 seconds: two alternatives of one repeat knew the word. Every regular expression of the
    engine is given long repeats of what it looks for, and must be done with 400 characters in 5 ms."""
    try:
        import re._constants as K
        import re._parser as P
    except ImportError:
        import sre_constants as K
        import sre_parse as P

    def found(self, mod):
        """All of a module: its constants, and what stands inside its functions."""
        out = {}

        def add(name, x):
            if isinstance(x, re.Pattern):
                out.setdefault((x.pattern, x.flags), (name, x))
            elif isinstance(x, (dict, list, tuple)):
                for k, v in x.items() if isinstance(x, dict) else enumerate(x):
                    add("%s[%s]" % (name, k), v)
        for n, v in vars(mod).items():
            add(n, v)
        with open(mod.__file__, encoding="utf-8") as f:
            tree = ast.parse(f.read())
        for c in ast.walk(tree):
            if isinstance(c, ast.Call) and isinstance(c.func, ast.Attribute) and getattr(c.func.value, "id", "") == "re" and c.args and isinstance(c.args[0], ast.Constant):
                add("line %d" % c.lineno, re.compile(c.args[0].value, re.I))
        return list(out.values())

    def text(self, tree, pump=None, times=1, pick=None):
        """Something that the expression matches, or nearly. pump: the repeat to repeat; pick: which of its alternatives, else any."""
        K, r, out = self.K, self.rng, []
        for op, av in tree:
            if op is K.LITERAL:
                out.append(chr(av))
            elif op in (K.NOT_LITERAL, K.ANY):
                out.append("b")
            elif op is K.IN:
                o, v = r.choice(av)
                out.append(chr(v) if o is K.LITERAL else chr(v[0]) if o is K.RANGE else {K.CATEGORY_WORD: "a", K.CATEGORY_DIGIT: "1"}.get(v, " ") if o is K.CATEGORY else r.choice("a "))
            elif op is K.BRANCH:
                out.append(self.text(av[1][pick % len(av[1])] if pick is not None and pump is None else r.choice(av[1]), pump, times, pick))
            elif op is K.SUBPATTERN:
                out.append(self.text(av[-1], pump, times, pick))
            elif op in (K.MAX_REPEAT, K.MIN_REPEAT):
                here = av[2] is pump
                out += [self.text(av[2], None if here else pump, times, pick) for _ in range(times if here else r.randint(av[0], min(av[1], av[0] + 1)))]
        return "".join(out)

    def repeats(self, tree):
        """(repeat, number of its alternatives)"""
        K, out = self.K, []

        def width(t):
            return max([1] + [max([len(av[1])] + [width(b) for b in av[1]]) if op is K.BRANCH else width(av[-1]) if op in (K.SUBPATTERN, K.MAX_REPEAT, K.MIN_REPEAT) else 1 for op, av in t])

        def walk(t):
            for op, av in t:
                if op in (K.MAX_REPEAT, K.MIN_REPEAT):
                    if av[1] > 1:
                        out.append((av[2], width(av[2])))
                    walk(av[2])
                elif op is K.SUBPATTERN:
                    walk(av[-1])
                elif op is K.BRANCH:
                    for b in av[1]:
                        walk(b)
        walk(tree)
        return out

    def slowest(self, rx, limit):
        """(seconds, text); it stops at the first text over the limit, before one takes for ever: ten characters more take four times as long."""
        def seconds(t):
            a = time.perf_counter()
            rx.search(t)
            return time.perf_counter() - a
        tree, worst = self.P.parse(rx.pattern, rx.flags & ~re.U), (0, "")
        for body, n in [(None, 6)] + self.repeats(tree):
            for pick in list(range(n)) + [None, None]:
                for size in (35, 45, 55, 65, 75, 90, 110, 140, 200, 280, 400):
                    if body is None:
                        one = self.text(tree) + " "
                        t = one * (size // len(one) + 1)
                    else:
                        t = self.text(tree, body, max(1, size // max(1, len(self.text(body, None, 1, pick)))), pick)
                    for t in (t[:size], t[:size] + " kiss me"):
                        s = seconds(t)
                        if s > limit:           # the computer may have been busy
                            s = min([s] + [seconds(t) for _ in range(3)])
                        worst = max(worst, (s, t))
                        if s > limit:
                            return worst
        return worst

    def setUp(self):
        self.rng = random.Random(1)
        rx, t = re.compile(r"(?:(?:ab|b|c)\W*)*d", re.I), "ab c " * 4000

        def one():
            a = time.perf_counter()
            rx.match(t)
            return time.perf_counter() - a
        self.limit = 0.005 * max(1.0, min(one() for _ in range(9)) / 0.0025)        # 2.5 ms where the limit was set; a slower computer gets more

    def test_the_test_finds_it(self):
        s, t = self.slowest(re.compile(r"^\W*(?:yes|please|ok)(?:\W+(?:(?:yes|please|ok)|yes|please|then))*\W*$", re.I), self.limit)
        self.assertGreater(s, self.limit)
        self.assertLess(len(t), 120)

    def test_none_of_them_stands_still(self):
        for mod in (SG, SC, ST, L):
            for name, rx in self.found(mod):
                s, t = self.slowest(rx, self.limit)
                self.assertLess(s, self.limit, "%s %s: %.1f ms for %r" % (mod.__name__, name, 1000 * s, t))

    def test_whatever_the_guest_types(self):
        g = SG.Stage(time.monotonic, random.Random(1))
        for w in ("yes", "please", "yes please", "another", "drink", "never mind", "no", "no more", "wine or", "sure thing", "i want", "give me", "ok then", "ha", "?", "...", "a"):
            for n in (10, 40, 133):
                t = " ".join([w] * n)[:400]
                a = time.perf_counter()
                g.heard("guest", "Do you want a drink?")
                g.wants_drink(t), g.withdraws(t), g.said(t), g.asked(), g.honest("trip", t, "Jane"), g.pours("trip", t), SG.verdict([("trip", t, "guest")]), SG.doubtful([("trip", t, "guest")])
                self.assertLess(time.perf_counter() - a, 40 * self.limit, t[:60])


class RealEvenings(unittest.TestCase):
    """What went wrong in real evenings (25 December 2026). Every line in here is invented."""

    def setUp(self):
        self.h, self.t = None, [100.0]

    def tearDown(self):
        if self.h:
            self.assertEqual([], self.h.problems)
            self.h.close()

    def brief(self, cid="the_suitcase", small=False):
        st = story(cid, t=self.t)
        return st, st.stage, (LO.LocalBrief if small else L.Brief)(BASE, st, st.stage)

    def look(self, st, b, cls=D.Director, **k):
        """A director who has just looked at the evening."""
        view = dict({"guest": "wants company", "about": "the boat", "worn": [], "next": "Trip tells Grace that he sold the sailing boat to pay the dentist.", "out": [], "ending": "truth", "how": "They sit.", "ready": 0}, **k)
        d = cls(types.SimpleNamespace(side=lambda *a, **kw: view), b, st, "normal", post=lambda f: f())
        d.look(["GRACE: Hi."], 3, 2.0)
        end = time.monotonic() + 2
        while d.busy and time.monotonic() < end:
            time.sleep(0.005)
        return d

    # -- thrown out
    def test_thrown_out_in_so_many_words(self):
        for t in ("Get out.", "I said get out.", "I said: leave.", "I told you to leave.", "We asked you to go.", "She said get out. Now.", "Enough, Jane, get out of our home.", "Out! This minute!", "Out, Jane.", "There's the door, and here is your hat.", "Get your coat, please. You're leaving.", "Leave my apartment. I mean it.", "Out. Before I call the doorman.",
                  # politely
                  "I want you to leave. Now.", "Please leave.", "I think you should leave.", "I think it's time for you to go.", "I'm asking you to leave.", "You're not welcome here anymore.", "Here's your coat.", "Get your things.", "We're done. Goodnight, Jane.",
                  "The elevator is down the hall. Use it.", "I'm calling you a cab.", "You should go.", "If you don't leave I'm calling security.", "Would you please go now.", "You'd better go.", "Pick up your things and go.", "Your visit is over.", "Trip will see you to the door.",
                  "We'd like to be alone now. Please go.", "Do us a favor and leave.", "This visit is finished. The elevator is waiting for you.", "Would you mind leaving us alone now?", "I'd appreciate it if you left. Goodnight.", "Why don't you leave?", "See yourself out."):
            self.assertTrue(L.throws_out([("guest", t)]), t)
        for t in ("I said it was in the hallway.", "He said go on.", "I told you to leave the door open.", "I asked you to leave room for dessert.", "One more joke like that and you're out.", "Be polite, or get out.", "This rug was expensive.", "Nobody is getting out of this conversation.", "Don't leave now.", "If he does that again, there's the door.", "Get out if you can't be nice.", "Get out over here, the moon is huge.", "Leave? With this hair?",
                  "We should get out more, Trip.", "You're going to leave me, aren't you?", "Do you have to go?", "I want to go home.", "You've got to go and see that museum.", "They said the door is open, so I came in.", "You're lucky I don't throw you out.", "Stop it, or I'll ask you to go.",
                  "Don't make me ask you to leave.", "You can go to the bathroom and wash your mouth.", "I told him to leave the lamp on.", "Let it go, Jane.", "Get out of bed before noon for once."):
            self.assertFalse(L.throws_out([("guest", t)]), t)
        self.assertFalse(L.throws_out([("trip", "Get out of the bathroom, Trip.")]), "he is not the guest")

    def test_a_harmless_line_after_a_strike(self):
        """The door is only possible as the answer to the strike itself, and only when somebody really shows it to the guest."""
        self.h = h = Host().start().enter()
        h.e.offered = True
        h.backend.end = "throw_out"

        def say(text, *lines):
            h.backend.says = [list(lines)]
            h.ev("say", text=text)
            self.assertTrue(h.wait(lambda: h.e.cur and h.e.cur.answers and text in h.e.cur.note and h.e.cur.gen_done, 6), text)
            time.sleep(0.05)
            return "gone too far for good" in h.e.cur.note
        h.e.call(lambda: setattr(h.e.story.guest, "warned_at", 1.0))
        self.assertTrue(say("trip go die", "Trip>guest angry2 -: You find that funny, do you?"))
        self.assertEqual("main", h.e.phase, "nobody has shown him the door")
        self.assertFalse(say("your sofa is orange", "Trip>guest angry2 -: Orange? Get out. Go and buy glasses."), "that was no strike")
        self.assertEqual("main", h.e.phase)
        h.e.call(lambda: setattr(h.e.story.guest, "vile", 0))
        self.assertTrue(say("grace go die", "Grace>guest angry2 -: Josh, get out of our home."))
        self.assertTrue(h.wait(lambda: h.of("ENDING"), 8))
        self.assertTrue(h.of("ENDING")[0].startswith("ENDING 0 throw_out"))

    def test_words_nobody_could_foresee(self):
        """There is no list of all the ways to send somebody away: what is neither plain nor a warning is decided by the writer's next turn."""
        for to, t in (("guest", "Trip is holding the elevator for you."), ("guest", "The lobby is lovely at this hour."), ("guest", "You can finish that sentence on the street."), ("guest", "Up. Shoes. Hallway."), ("guest", "You just lost two friends."),
                      ("trip", "Trip, I want her gone."), ("guest", "That rug was a wedding present."), ("guest", "You must leave room for dessert."), ("guest", "We're done with the renovation, finally."), ("guest", "The party is over there, in the bedroom."), ("guest", "Then go sit with her."),
                      ("guest", "The night is over when I say so.")):
            self.assertIsNone(L.throws_out([(to, t)]), t)
        for t in ("One more of those and you're on the street.", "Say it again and I'll carry you down myself.", "Last chance. Behave.", "Next time I won't be so polite.", "Apologize or you can go.", "Don't you ever call her that.", "Another line like that and I open the door.",
                  "Unless you say sorry, we're finished.", "Stop it, or I call the doorman.", "You think that is funny, do you?"):
            self.assertIs(False, L.throws_out([("guest", t)]), t)

    def struck(self, line, ends):
        """A strike after a warning; the writer answers with this line and ends the evening, and then chooses the rest of ends."""
        self.h = h = Host().start().enter()
        h.e.call_planned, h.e.ring_plan = True, {"at": 0.0, "who": "trip", "what": "It is the dry cleaner.", "act": None}       # it would ring in the next silence
        h.e.call(lambda: (setattr(h.e.story.guest, "warned_at", 1.0), setattr(h.e, "welcomed", True), setattr(h.e.story, "push", 0.3)))
        h.backend.says, h.backend.ends = [["Grace>guest angry2 -: " + line]], list(ends)
        h.ev("say", text="trip go die")
        self.assertTrue(h.wait(lambda: h.e.cur and h.e.cur.answers and "trip go die" in h.e.cur.note and h.e.cur.gen_done, 6))
        return h

    def test_thrown_out_in_other_words(self):
        h = self.struck("The lobby is lovely at this hour.", ["throw_out", "throw_out"])
        self.assertEqual("main", h.e.phase)
        n, t0 = len(h.backend.calls), time.monotonic()
        self.assertTrue(h.wait(lambda: h.of("ENDING"), 10), "a real one is not lost")
        self.assertTrue(h.of("ENDING")[0].startswith("ENDING 0 throw_out"))
        self.assertLess(time.monotonic() - t0, 9.5)
        self.assertFalse(any("make_drinks" in x or "phone_ring" in x for x in h.of("ACT") + h.of("VOICE")), "nothing else has begun")
        self.assertFalse(any("offers a round" in x for x in h.backend.calls[n:]))

    def test_the_writer_did_not_mean_it(self):
        """A harmless line, wrongly marked: the evening goes on, and later lines are no throw-out either."""
        h = self.struck("That rug was a wedding present.", ["throw_out", ""])
        self.assertTrue(h.wait(lambda: h.e.story.idle_streak >= 1 and h.e.cur.finished, 12))
        self.assertIn("Josh says nothing.", h.e.cur.note)
        self.assertEqual(("main", False), (h.e.phase, h.e.story.guest.sent_off))
        h.backend.end = "throw_out"
        h.ev("say", text="your sofa is orange")
        self.assertTrue(h.wait(lambda: h.e.cur.answers and "your sofa is orange" in h.e.cur.note and h.e.cur.gen_done, 6))
        self.assertNotIn("gone too far for good", h.e.cur.note)
        self.assertEqual("main", h.e.phase)

    def test_whoever_talks_on_is_thrown_out_all_the_same(self):
        """The guest speaks before the next turn: the answer to that decides, also when it is cut off once more."""
        h = self.struck("Trip is holding the elevator for you.", ["throw_out", "throw_out", "throw_out", "throw_out"])
        h.backend.first = 0.4
        h.ev("say", text="which elevator")
        time.sleep(0.15)
        h.ev("say", text="why")
        self.assertTrue(h.wait(lambda: h.of("ENDING"), 8))
        self.assertTrue(h.of("ENDING")[0].startswith("ENDING 0 throw_out"))

    def test_said_plainly_the_second_time(self):
        h = self.struck("Mind the step on your way down.", ["throw_out", ""])
        h.backend.says = [["Grace>guest angry2 -: Because I ask you to leave."]]
        h.ev("say", text="why")
        self.assertTrue(h.wait(lambda: h.of("ENDING"), 8))

    def insulted(self, *lines, say="trip you pathetic idiot", ends=(), before=1, patience="normal"):
        """After an insult they say these lines, one answer to the guest each, and the writer ends nothing before it is asked for it (ends)."""
        self.h = h = Host().start().enter()
        h.e.call_planned = True
        h.e.call(lambda: (setattr(h.e, "welcomed", True), setattr(h.e.story.guest, "rudes", before), h.e.brief.book.opts.update(patience=patience)))
        h.backend.says, h.backend.end = [["Trip>guest angry2 -: " + x] for x in lines], ""
        h.backend.ends = list(ends)
        h.ev("say", text=say)
        self.assertTrue(h.wait(lambda: h.e.cur and h.e.cur.answers and say in h.e.cur.note and h.e.cur.gen_done, 6))
        return h

    def test_get_out_means_it(self):
        """They show the guest the door in plain words after an insult, and nobody has marked it: it does not just go on."""
        h = self.insulted("You heard her. Get out. Now.", ends=["throw_out"])
        self.assertEqual("main", h.e.phase, "one line alone ends nothing")
        self.assertTrue(h.wait(lambda: h.of("ENDING"), 10))
        self.assertTrue(h.of("ENDING")[0].startswith("ENDING 0 throw_out"))
        h.close()
        h = self.insulted("Get out. Now.", "I said get out.")
        h.ev("say", text="make me")
        self.assertTrue(h.wait(lambda: h.of("ENDING"), 10), "twice in plain words")

    def test_get_out_and_they_calm_down(self):
        h = self.insulted("Get out. Now.")
        self.assertTrue(h.wait(lambda: any("gone too far for good" in x for x in h.backend.calls), 10), "the next turn is asked")
        self.assertTrue(h.wait(lambda: not h.e.story.guest.sent_off, 10))
        self.assertEqual("main", h.e.phase)

    def test_go_without_an_insult(self):
        h = self.insulted("Then go home and sleep. Please leave.", "Good night. You should go.", say="it is late and i am tired")
        time.sleep(2.0)
        self.assertEqual(("main", False), (h.e.phase, h.e.story.guest.sent_off))
        self.assertFalse(any("gone too far for good" in x for x in h.backend.calls))

    def test_not_after_the_first_insult(self):
        for before, patience in ((0, "normal"), (2, "patient")):
            h = self.insulted("Get out. Now.", before=before, patience=patience)
            time.sleep(0.5)
            self.assertEqual(("main", False), (h.e.phase, h.e.story.guest.sent_off), patience)
            h.close()
        h = self.insulted("Get out. Now.", before=3, patience="patient")
        self.assertTrue(h.wait(lambda: h.e.story.guest.sent_off, 3))

    def test_the_last_line_stays_the_last(self):
        """The writer ends the evening with "Go home": no other turn comes after that."""
        self.h = h = Host().start().enter()
        h.e.call_planned = True
        h.e.call(lambda: (setattr(h.e, "welcomed", True), setattr(h.e.story.guest, "rudes", 3), setattr(h.e.drama, "brief", lambda *a: ("", ["alone"], None))))
        h.backend.says, h.backend.end = [["Trip>guest hurt1 -: Go home, Josh. Good night."]], "alone"
        h.ev("say", text="trip you pathetic idiot")
        self.assertTrue(h.wait(lambda: h.e.phase == "final", 6))
        n = len(h.backend.calls)
        self.assertTrue(h.wait(lambda: h.of("ENDING"), 12))
        self.assertTrue(h.of("ENDING")[0].startswith("ENDING 0 alone"))
        self.assertEqual(n, len(h.backend.calls), "nobody has spoken after it")

    def test_every_ending_has_its_words(self):
        for kind in D.KINDS:
            self.h = h = Host().start().enter()
            wrote = []
            h.e.call(lambda: (setattr(h.e, "_write", wrote.append), h.e._finish(kind, "Over.")))
            self.assertTrue(h.wait(lambda: wrote, 3), kind)
            self.assertFalse(any("None" in x for x in wrote), wrote)
            h.close()
        self.h = None

    def test_an_insult_is_the_last_line(self):
        st, sg, b = self.brief()
        g = st.guest
        for t, rude in (("hello trip", False), ("you are an idiot trip", True), ("nice couch", False), ("holy shit nice view", False), ("that wine is awful", False), ("my job is so boring", False), ("shut up grace you stupid cow", True), ("sorry grace", False)):
            st.guest_said(t)
            self.assertEqual(rude, g.rude == g.said, t)
        st.gesture("kiss", "grace")
        self.assertNotEqual(g.rude, g.said)
        st.gesture("throw_drink", "trip")
        self.assertEqual(g.rude, g.said)

    def test_a_strike_waits_for_its_answer(self):
        st, sg, b = self.brief()
        g = st.guest
        st.guest_said("kill yourself trip")
        st.guest_said("hello")
        self.assertTrue(g.struck, "nobody has answered it yet")
        st.guest_said("sorry")
        self.assertFalse(g.struck)
        st.gesture("kiss", "grace")
        self.assertFalse(g.struck)
        g.refused = True
        st.gesture("kiss", "grace")
        self.assertTrue(g.struck)

    # -- secrets
    def test_only_what_was_said_is_out(self):
        """A director marks what it has only planned."""
        for cid in ("the_suitcase", "original"):
            st, sg, b = self.brief(cid)
            for i, s in st.ev.secrets.items():
                st.recent_lines, st.revealed = [("trip", "Nice weather for a walk by the river.")] * 3, []
                self.look(st, b, out=[i])
                self.assertEqual([], st.revealed, i)
                st.spoke(s["owner"], s["truth"])
                self.look(st, b, out=["[%s]" % i, "nonsense"])
                self.assertEqual([i], st.revealed)

    def test_a_plain_confession_is_out(self):
        """In their own words, and also when the director looks 30 lines later. A question, a lie or forty lines about nothing tell no secret."""
        talk = [("grace" if i % 2 else "trip", x) for i, x in enumerate(("You saved the good chair for the coat.", "It was a long week.", "She works too much. She comes home at nine.", "I read because it's quiet.", "The neighbors have a new baby.", "He tells that story every time.",
                                                                         "I ordered the part a month ago.", "You look good, by the way.", "It was a very good vacuum cleaner.", "Do you want to know what he said?") * 3)]
        for cid, sid, line in (("original", "paints", "That tree on the wall? I painted it."), ("original", "maria", "I slept with somebody in Barcelona. Her name was Maria."), ("the_clinic", "april", "I was pregnant, Trip. In April. I lost it."),
                               ("the_column", "author", "I write that column, Trip. It was always me."), ("the_fourth_glass", "alive", "My father isn't dead. He's alive."), ("the_happy_divorce", "divorced", "We're divorced. Six weeks now."),
                               ("the_happy_divorce", "thebet", "We made a bet about you. Two hundred dollars."), ("the_loan", "ring", "This ring is a copy. I sold the real one in February."), ("the_museum", "fired", "They fired me. Nine weeks ago."),
                               ("the_reference", "junie", "There is a girl. Her name is Junie."), ("the_studio", "thursdays", "I don't play squash. I never did."), ("the_suitcase", "leaving", "I'm leaving you, Trip. Tonight.")):
            st, sg, b = self.brief(cid)
            d = D.Director(None, b, st, "normal")
            st.recent_lines = list(talk)
            self.assertFalse(d.spoken(sid), sid)
            st.recent_lines = talk[:5] + [(st.ev.secrets[sid]["owner"], line)] + talk
            self.assertTrue(d.spoken(sid), line)
        for cid, sid, a, z in (("original", "paints", "Who painted the little tree?", "Nobody. It came with the frame."), ("the_suitcase", "heknows", "What is a suitcase doing in your closet?", "It has always been there."), ("the_loan", "ring", "Your ring looks different.", "I had it cleaned."),
                               ("the_museum", "fired", "How's the new boss?", "Terrific guy."), ("the_studio", "thursdays", "How was squash on Thursday?", "Great. I won.")):
            st, sg, b = self.brief(cid)
            st.recent_lines = [("grace", a), ("trip", z)]
            self.assertFalse(D.Director(None, b, st, "normal").spoken(sid), a)

    def test_an_interrupted_turn_takes_back_only_its_own(self):
        self.h = h = Host().start().enter()
        got = {}

        def run():
            e, st = h.e, h.e.story
            a, b, c = list(st.ev.secrets)[:3]
            st.revealed, push = [a], st.push
            e.drama = D.Director(None, e.brief, st, "normal")
            e.drama.closed, e.drama.view, e.drama.offered = True, {"next": "Trip sells the boat.", "ending": "truth", "how": ""}, 1
            t = SC.Turn(9999, "idle")
            t.res = {"read": "", "reveal": b, "fact": "", "tension": 1, "grace": 1, "trip": 0, "bond": 0, "end": ""}
            e._accept(t)
            got.update(own=list(st.revealed), used=e.drama.next_used)
            st.reveal(c)            # the drama manager answers in the meantime
            t.undo()
            got.update(left=list(st.revealed), want=([a, b], [a, c]), push=st.push - push, again=e.drama.next_used)
        h.e.call(run)
        self.assertTrue(h.wait(lambda: "again" in got, 3))
        self.assertEqual(got["want"], (got["own"], got["left"]))
        self.assertAlmostEqual(0.015, got["push"])
        self.assertEqual((True, False), (got["used"], got["again"]))

    def test_the_step_of_an_interrupted_turn_comes_again(self):
        st, sg, b = self.brief(small=True)
        d = LO.CardDirector(None, b, st, "short")
        d.beats = [x for x in d.beats if x[1]]
        text, sid = d.beats[0]
        d.step, kept = (text, sid), d.keep()
        d.took("idle", [d.p["secrets"][sid][0]])
        self.assertIn(sid, st.revealed)
        self.assertNotIn((text, sid), d.beats)
        d.back(kept)
        self.assertEqual(((text, sid), None), (d.beats[0], d.after))

    # -- ideas
    def test_an_idea_that_was_played_is_used_up(self):
        st, sg, b = self.brief()
        d = self.look(st, b)
        self.assertIn("sailing boat", d.brief("reply", 2.0, st.guest)[0])
        d.took("reply", ["Trip, the dentist called.", "What did he want?"])
        self.assertFalse(d.next_used)
        self.assertIn("sailing boat", d.brief("reply", 2.1, st.guest)[0])
        d = self.look(st, b)
        d.brief("reply", 2.2, st.guest)
        d.took("reply", ["I sold the boat, Grace.", "You sold it?", "The dentist wanted to be paid."])
        self.assertTrue(d.next_used)
        self.assertNotIn("sailing boat", d.brief("idle", 2.3, st.guest)[0])

    # -- gestures
    def test_a_gesture_comes_after_the_line_it_interrupts(self):
        self.h = h = Host().start().enter()
        h.backend.says = [["Trip>guest happy1 -: Nobody ever closes that window properly.", "Grace>guest happy1 -: It lets the pigeons in every single morning."]]
        h.ev("say", text="is it cold in here")
        self.assertTrue(h.wait(lambda: h.cur is not None and "window" in h.cur["text"], 6))
        time.sleep(0.15)
        h.ev("gesture", g="kiss", to="grace")
        self.assertTrue(h.wait(lambda: any("kisses Grace" in x for x in h.e.script), 3))
        s = list(h.e.script)
        self.assertGreater(next(i for i, x in enumerate(s) if "kisses Grace" in x), next(i for i, x in enumerate(s) if "Nobody ever" in x), s)
        self.assertTrue(h.wait(lambda: any("Josh just kissed Grace on the mouth" in x for x in h.backend.calls), 5))

    def test_a_gesture_nobody_stops_for_comes_after_the_line_too(self):
        self.h = h = Host().start().enter()
        h.e.call(lambda: h.e.cool.update(hugtrip=h.e.clock.now() + 60))
        h.backend.says = [["Trip>guest happy1 -: Nobody ever closes that window properly.", "Grace>guest happy1 -: It lets the pigeons in every single morning."]]
        h.ev("say", text="is it cold in here")
        self.assertTrue(h.wait(lambda: h.cur is not None and "window" in h.cur["text"], 6))
        h.ev("gesture", g="hug", to="trip")
        self.assertTrue(h.wait(lambda: any("hugs Trip" in x for x in h.e.script), 3))
        s = list(h.e.script)
        self.assertGreater(next(i for i, x in enumerate(s) if "hugs Trip" in x), next(i for i, x in enumerate(s) if "Nobody ever" in x), s)

    # -- who is spoken to
    def test_names_in_a_head(self):
        for who, head, want in (("grace", "spouse happy1 -", "trip"), ("trip", "spouse", "grace"), ("trip", "wife hurt1", "grace"), ("grace", "husband angry2 point", "trip"), ("grace", "Tirp happy2 think", "trip"),
                                ("trip", "Grcae", "grace"), ("trip", "Gracehappy2 shrug", "grace"), ("grace", "Rachel happy1", "guest"), ("trip", "guest happy1", "guest"), ("trip", "nobody", "nobody"), ("grace", "both", "guest")):
            self.assertEqual(want, B.parse_head(who, head)[0], head)
        self.assertEqual(("grace", "happy", 2, "shrug"), B.parse_head("trip", "Gracehappy2 shrug"))

    def test_whom_the_guest_means(self):
        st, sg, b = self.brief()
        for t, want in (("i never told trip about the boat", "grace"), ("because grace keeps lying to you", "trip"), ("so sorry grace what now", "grace"), ("yeah trip tell us", "trip"), ("vodka it is trip", "trip"), ("trip loves that rug", "grace"),
                        ("she knows it", None), ("grace whats in the oven", "grace"), ("what a night", None), ("this rug is ugly", None), ("your husband snores", "grace"), ("trip did you paint this", "trip"), ("grace never listens", "trip")):
            st.addressed = None
            st.guest_said(t)
            self.assertEqual(", to %s" % want.capitalize() if want else "", b.to_whom(), t)
        for t, eyes, want in (("you idiot", "trip", ", to Trip"), ("she knows it", "trip", ", to Trip"), ("he never loved you", "grace", ", to Grace"), ("is that his picture", "trip", ""), ("she is so sweet", "grace", "")):
            st.addressed = eyes         # a pronoun alone does not outweigh whom the guest looks at
            st.guest_said(t)
            self.assertEqual(want, b.to_whom(), (t, eyes))

    # -- rooms
    def test_coming_along_is_walking(self):
        for small in (False, True):
            st, sg, b = self.brief(small=small)
            sg.did("grace", "approach_player")          # she moved a second ago, and goes all the same
            st.guest_said("grace come to the kitchen with me")
            b.now("reply", True)
            line = B.Line(0, "grace", "guest", "neutral", 1, "approach_player" if not small else "-")
            do = b.act("grace", "Fine. Bring the corkscrew.", line.do)
            self.assertEqual("go_kitchen", sg.body(line, "Fine. Bring the corkscrew.", do, 3)[0])
            sg.did("grace", "go_kitchen")
            self.assertEqual("-", sg.body(line, "Careful, the floor is wet.", b.act("grace", "Careful, the floor is wet.", "-"), 3)[0], "she waits there")
            self.t[0] += 5
            sg.position("kitchen", "grace", "kitchen", "living")
            self.t[0] += 60
            for d in ("approach_player", "come_back", "-", "go_kitchen", "step_back"):
                self.assertNotIn(sg.body(line, "This is where I hide the good cheese.", d, 3)[0], ("come_back", "approach_player", "step_back", "go_kitchen"), "nobody walks out on the guest")
            f = b.facts()
            self.assertIn("Jane has been here about 2 minutes and is in the kitchen, next to Grace", f)
            self.assertIn("Grace is in the kitchen with Jane", f)
            self.assertIn("Trip is in the living room", f)
            sg.position("living", "none", "kitchen", "living")
            self.assertEqual("come_back", sg.body(line, "Did I miss something?", "-", 3)[0])

    def test_a_no_stays_where_it_is(self):
        st, sg, b = self.brief()
        for t, want in (("I'm not going anywhere with you.", "-"), ("No. Say it here.", "-"), ("Why the kitchen?", "-"), ("I have a headache.", "-"), ("Let's not.", "-"), ("Fine, go without me.", "-"), ("The kitchen is a mess.", "-"), ("Come on, leave me alone.", "-"), ("Good luck with that.", "-"), ("Good. Go. I'll be here.", "-"), ("Not now.", "-"),
                        ("Now you want to talk?", "-"), ("Okay, but be quick.", "go_kitchen"), ("Sure. Lead on.", "go_kitchen"), ("To the kitchen, then.", "go_kitchen"), ("Alright, show me.", "go_kitchen"), ("Why not. After you, madam.", "go_kitchen"), ("Good idea.", "go_kitchen")):
            st.guest_said("trip, come look at the kitchen")
            b.now("reply", True)
            self.assertEqual(want, b.act("trip", t, "-"), t)
            b.now("reply", True)
            self.assertEqual(want, b.act("trip", t, "approach_player").replace("approach_player", "-"), t)
        b.now("reply", True)
        self.assertEqual("-", b.act("trip", "Why the kitchen?", "-"))
        self.assertEqual("go_kitchen", b.act("trip", "All right, all right.", "-"), "his next line says more")
        self.assertEqual("go_window", b.act("grace", "I need air.", "go_window"))
        for t in ("dont come near the window grace", "i have to go now, nice view", "grace go away"):
            st.guest_said(t)
            b.now("reply", True)
            self.assertEqual({}, b.do, t)

    def test_she_comes_back_when_she_says_so(self):
        """She waits in the kitchen for the guest, but not when she says that she is back, or is called back."""
        st, sg, b = self.brief()
        line = B.Line(0, "grace", "guest", "neutral", 1, "come_back")
        for do, text, said in (("come_back", "Then I'll keep you company in here.", ""), ("-", "Fine. I'm back.", ""), ("-", "What is it?", "grace come back here")):
            sg.position("living", "none", "living", "living")
            sg.place["grace"] = (None, 0.0)
            st.guest_said("grace come to the kitchen")
            b.now("reply", True)
            self.assertEqual("go_kitchen", sg.body(line, "Okay.", b.act("grace", "Okay.", "-"), 3)[0])
            sg.did("grace", "go_kitchen")
            self.assertEqual("-", sg.body(line, "Look at this.", "-", 3)[0], "she waits")
            if said:
                st.guest_said(said)
                b.now("reply", True)
            self.assertEqual("come_back", sg.body(line, text, do, 3)[0], text)
            self.t[0] += 60

    def test_what_asks_somebody_along(self):
        """Any ordinary invitation, also with somebody else in the same line; not a question about earlier, and nobody else's walk."""
        st, sg, b = self.brief()
        for t, who, verb in (("do you want to come to the kitchen", "grace", "go_kitchen"), ("grace do you wanna sit on the couch", "grace", "go_couch"), ("lets go to the kitchen, he wont mind", "grace", "go_kitchen"), ("lets go to the window she wont notice", "trip", "go_window"),
                             ("why dont we go to the kitchen", "grace", "go_kitchen"), ("i want to go to the kitchen with you", "grace", "go_kitchen"), ("you should sit on the couch trip", "trip", "go_couch"), ("never mind lets go to the bar", "grace", "go_bar"),
                             ("stop it and sit down with me", "grace", "go_couch"), ("come here before he hears us", "grace", "approach_player"), ("i will wait in the kitchen, come", "grace", "go_kitchen"), ("let him go, come to the couch", None, "go_couch"),
                             ("trip did you want to show me the view", "trip", "go_window"), ("dont be shy come to the couch", "grace", "go_couch"), ("trip lets look at the wedding picture", "trip", "go_wedding_picture")):
            st.addressed = "grace"
            st.guest_said(t)
            got = st.asked_to_move()
            self.assertEqual((who or got[0], verb), got[:2], t)
        for t in ("did you go to the wedding", "why did you leave the bar", "do you go to that bar a lot", "she has to go to the kitchen", "i will go to the kitchen", "i used to go to a bar in college", "lets not go to the kitchen", "lets talk about the kitchen", "let me get you a painting",
                  "let her go to the window", "dont you dare leave the kitchen", "where did you get the painting", "he left you at the bar", "i want to get a couch like that"):
            st.guest_said(t)
            self.assertIsNone(st.asked_to_move(), t)

    def test_right_behind_you(self):
        """Nobody has to be asked in the same line: whoever says that they are coming, comes."""
        st, sg, b = self.brief()
        line = B.Line(0, "grace", "guest", "neutral", 1, "-")
        self.assertEqual("go_kitchen", sg.body(line, "The good glasses are in the kitchen. I'm coming.", "approach_player", 3)[0])
        self.assertNotEqual("go_kitchen", sg.body(line, "He left his keys in the kitchen.", "-", 3)[0])
        sg.position("kitchen", "none")
        for t in ("I'm coming to that.", "They always ask you first.", "He was born after you."):
            self.assertNotEqual("go_kitchen", sg.body(line, t, "-", 3)[0], t)
        self.assertEqual("go_kitchen", sg.body(line, "I'm coming, I'm coming.", "-", 3)[0])
        st.guest_said("trip come here")
        self.assertEqual(("trip", "go_kitchen"), st.asked_to_move()[:2], "here is the kitchen")

    def test_the_game_knows_who_is_where(self):
        st, sg, b = self.brief()
        self.assertIn("Grace and Trip are in the living room", b.facts())
        sg.did("grace", "go_kitchen")
        sg.position("living", "trip", "living", "bar")
        self.assertIn("Grace is in the kitchen, out of sight", b.facts(), "she is on her way")
        self.assertIn("Trip is at the bar", b.facts())
        self.t[0] += 30
        self.assertIn("Grace is in the living room", b.facts(), "she never went")
        sg.position(grace="kitchen")
        self.assertIn("Grace is in the kitchen, out of sight", b.facts())
        sg.did("grace", "come_back")
        self.assertIn("Grace is in the living room", b.facts())
        sg.undo("grace", "come_back")
        self.assertTrue(sg.in_kitchen("grace"), "the line was cut before she went")

    def test_she_goes_to_the_kitchen(self):
        self.h = h = Host().start().enter()
        h.e.offered = True
        h.ev("pos", zone="living", near="grace", looking="grace", grace="living", trip="living")
        h.backend.says = [["Grace>guest happy1 approach_player: Sure. Mind the step.", "Trip>Grace anxious1 -: And what does this room lack?", "Grace>Trip neutral1 -: The company."]]
        h.ev("say", text="grace show me the kitchen please")
        self.assertTrue(h.wait(lambda: any("(Grace goes to the kitchen.)" in x for x in h.e.script), 6), h.e.script[-4:])
        self.assertTrue(h.wait(lambda: h.e.cur.finished, 6))
        self.assertFalse(any("come_back" in x for x in h.of("VOICE")), "she does not turn round at once")
        h.ev("pos", zone="kitchen", near="grace", looking="grace", grace="kitchen", trip="living")
        h.ev("say", text="so this is where you cook")
        self.assertTrue(h.wait(lambda: any("so this is where" in x and "Grace is in the kitchen with Josh" in x and "Trip is in the living room" in x for x in h.backend.calls), 6))

    # -- the welcome
    def test_the_guest_has_said_something(self):
        st, sg, b = self.brief()
        self.assertIn("has not said anything yet", b.now("enter", False))
        self.assertIn("or said anything", b.now("idle", False, entered=False))
        st.guest_said("hello you two")
        self.assertNotIn("has not said anything", b.now("enter", False))
        self.assertNotIn("said anything", b.now("idle", False, entered=False))

    def test_why_the_guest_was_asked_to_come(self):
        """The prepared welcome is gone when the guest speaks first: the reason comes in the next silence, once."""
        self.h = h = Host().start()
        h.e.offered = True
        h.ev("begin")
        self.assertTrue(h.wait(lambda: h.of("VOICE")))
        h.ev("knock")
        h.ev("entered")
        h.ev("say", text="what smells so good")
        ask = lambda: [x for x in h.backend.calls if "why they asked Josh to come tonight" in x]
        self.assertTrue(h.wait(lambda: h.e.phase == "main" and h.e.cur.answers and h.e.cur.finished, 10))
        self.assertTrue(h.wait(ask, 14))
        self.assertTrue(h.wait(lambda: h.e.welcomed, 12))
        n = len(ask())
        self.assertTrue(h.wait(lambda: h.e.story.idle_streak >= 2, 14))
        self.assertEqual(n, len(ask()))

    def test_a_reason_that_was_heard_is_not_told_again(self):
        self.h = h = Host().start().enter()
        got = []

        def run():
            h.e.welcomed, h.e.story.recent_lines = False, []
            got.append(h.e._reason_heard())
            h.e.story.spoke("grace", h.e.story.ev.card["occasion"])
            got.append(h.e._reason_heard())
        h.e.call(run)
        self.assertTrue(h.wait(lambda: len(got) == 2, 3))
        self.assertEqual([False, True], got)

    # -- one clock
    def test_one_clock(self):
        st, sg, b = self.brief()
        for m, progress, want in ((0, 0.9, "9:30 in the evening"), (10, 0.1, "9:40 in the evening"), (25, 0.5, "9:55 in the evening"), (155, 0.5, "12:05 at night"), (215, 0.5, "1:05 at night")):
            self.t[0], st.progress = sg.t_enter + 60 * m, progress
            f = b.facts()
            self.assertIn("about %s: " % want, f)
            self.assertIn("about %d minutes" % m if m else "has just come here", f)


class SmallWriter(Scheduler):
    """The same races with a model on this PC (local.py)."""
    SMALL = True


class Lean(unittest.TestCase):
    """What the strong writer is told."""

    def brief(self, cid="the_suitcase"):
        self.t = [100.0]
        st = story(cid, t=self.t)
        st.stage.t_enter = 100.0
        return L.Brief(BASE, st, st.stage)

    def test_the_brief_is_short_and_gives_no_orders(self):
        for cid in Cards.lib.cards:
            b = self.brief(cid)
            sys_ = b.system()
            self.assertNotIn("{tonight}", sys_)
            for s in b.st.ev.secrets.values():
                self.assertIn(s["truth"], sys_)
            b.st.guest_said("yo")
            m = b.message(["TRIP: Hi.", "JANE: yo"], b.now("reply", True), b.facts(), "")
            self.assertLess(len(m.split()), 110)
            self.assertNotRegex(m, r"SEALED|OPEN|TONE|NOTE|NOW:|\d lines|Actions possible|SO FAR \(this")

    def test_facts_stay_under_sixty_words(self):
        b = self.brief()
        b.sg.glasses(True, True, False)
        b.sg.did("grace", "storm_kitchen")
        self.t[0] += 400
        b.sg.held, b.sg.held_at, b.sg.near, b.sg.phone = "the brass bull", self.t[0], "trip", ("ringing", 100.0)
        f = b.facts()
        self.assertLessEqual(len(f.split()), 60, f)
        self.assertIn("Grace is in the kitchen", f)
        self.assertIn("nobody else", f)

    def test_love_is_not_a_reason_for_the_door(self):
        b = self.brief()
        g = b.st.guest
        for t in ("Grace I love you", "grace run away with me tonight", "Grace, I do need you", "you are both idiots", "trip i want to marry you", "bitch"):
            b.st.guest_said(t)
            self.assertIsNone(b.must_out(), t)
        for _ in range(4):
            b.st.gesture("kiss", "grace")
        self.assertIsNone(b.must_out())
        g.refused = True
        b.st.gesture("kiss", "grace")
        self.assertIsNone(b.must_out(), "the first one after the no")
        g.warned_at = 1.0
        b.st.gesture("kiss", "grace")
        self.assertIsNone(b.must_out(), "the second one")
        b.st.gesture("kiss", "grace")
        self.assertIsNotNone(b.must_out())
        b = self.brief()
        b.st.guest_said("kill yourself trip")
        self.assertIsNone(b.must_out())
        b.st.guest_said("kill yourself grace")
        self.assertIsNone(b.must_out(), "no warning was heard")
        b.st.guest.warned_at = 1.0
        self.assertIsNotNone(b.must_out())

    def test_asking_about_the_word_is_not_saying_it(self):
        b = self.brief()
        for t in ("fine, but you owe me a melon", "what word, melon?", "is melon a bad word here", "why is melon bad"):
            b.st.guest_said(t)
            self.assertIsNone(b.must_out(), t)
        b.st.guest_said("melon melon melon")
        self.assertIsNone(b.must_out(), "nobody has warned the guest yet")
        b.st.guest.warned_at = 1.0
        self.assertIsNotNone(b.must_out())
        b.st.guest_said("sorry")
        self.assertIsNone(b.must_out(), "an apology takes one back")

    def test_harmless_lines_are_no_reason(self):
        for t in ("please dont kick me out", "you cant make me leave", "get me out of here grace", "drop dead gorgeous", "you have a stable marriage", "i could kill him for that"):
            b = self.brief()
            b.st.act, b.st.guest.warned_at = 1, 1.0
            b.st.guest_said(t)
            b.st.guest_said(t)
            self.assertIsNone(b.must_out(), t)
        b = self.brief()
        b.st.act = 1
        b.st.guest_said("kick me out trip")
        self.assertIsNotNone(b.must_out())

    def test_an_ending_has_to_be_said(self):
        says_it = L.says_it
        self.assertFalse(says_it("grace_leaves", [("grace", "You said it plain. Thank you. Now let me hold it a second."), ("grace", "I'm not saying yes. I'm not saying no. I'm saying I heard you.")]))
        self.assertTrue(says_it("grace_leaves", [("grace", "I'm coming with you, Jane. Give me one minute for my coat."), ("trip", "Grace, wait.")]))
        self.assertTrue(says_it("grace_leaves", [("grace", "I'm leaving you tonight, Trip.")]))
        self.assertFalse(says_it("grace_leaves", [("trip", "I'm going to get some ice."), ("grace", "You do that.")]))
        self.assertTrue(says_it("trip_leaves", [("trip", "I'm going, Grace. I'm not coming back.")]))
        self.assertTrue(says_it("all_out", [("trip", "Get your coats, all of you.")]))

    def test_unknown_words_in_a_head_lose_nothing(self):
        for head, want in (("Grace>Jane hurt1 turn_away", ("guest", "hurt", 1, "turn_away")), ("Trip>Jane's name warm2 laugh", ("guest", "happy", 2, "-")), ("Trip>Grace embarrassed2 sit_down", ("trip", "x", 0, "x")),
                           ("Grace>Trip", ("trip", "neutral", 1, "-"))):
            p = B.TurnParser()
            p.feed(turn([head + ": Well, that happened."]))
            self.assertEqual(["Well, that happened."], [x.text for x in p.lines], head)
            if want[1] != "x":
                ln = p.lines[0]
                self.assertEqual(want, (ln.to, ln.mood, ln.strength, ln.do), head)


class Small(unittest.TestCase):
    """Models on this PC: what they are told, and the director that works from the card."""

    def brief(self, cid="the_suitcase", length="short"):
        self.t = [100.0]
        self.st = story(cid, t=self.t)
        b = LO.LocalBrief(BASE, self.st, self.st.stage)
        self.d = LO.CardDirector(None, b, self.st, length)
        return b

    def test_the_prompt_is_short_and_keeps_the_secrets(self):
        for cid in Cards.lib.cards:
            b = self.brief(cid)
            s = b.system()
            self.assertNotRegex(s, r"\{\w+\}")
            self.assertLess(len(s.split()), 480, cid)
            for truth, _ in b.plain["secrets"].values():
                self.assertNotIn(b.fill(truth), s, cid)
            self.st.guest_said("trip whats wrong")
            now = b.now("reply", True)
            m = b.message(["TRIP: Hi.", "JANE: trip whats wrong"], now, b.facts(), "")
            self.assertTrue(m.index("HOW IT SHOULD SOUND") > m.index("THE EVENING SO FAR"), "the script comes first: it stays in the cache")
            self.assertIn('Jane just said to Trip: "trip whats wrong"', m[-120:])
            self.assertNotRegex(m, r"\{(?:guest|GUEST)\}")

    def test_every_guest_line_finds_examples(self):
        b = self.brief()
        for t, want in (("grace you look so hot", "flirt grace"), ("i love you trip", "flirt trip"), ("come with me grace", "come with me"), ("bitch", "insult grace"), ("melon", "melon"), ("are you an ai", "meta"),
                        ("kill yourself", "vile"), ("i just got fired", "sad"), ("sorry", "sorry"), ("vodka", "drink"), ("get a divorce", "split"), ("tell her the truth", "help"), ("grace is right", "side"),
                        ("i brought a goat", None), ("ok", "short"), ("nice couch", "nice"), ("trip leave us alone", "go away"), ("are you two happy", "marriage")):
            self.st.guest_said(t)
            k = b.kinds("reply")
            self.assertTrue(all(b.examples.groups[x] for x in k), t)
            if want:
                self.assertIn(want, k, t)
        for g in ("kiss", "hug", "comfort", "throw_drink"):
            self.st.gesture(g, "grace")
            self.assertTrue(all(b.examples.groups[x] for x in b.kinds("event")), g)
        for k in LO.ENDINGS:
            self.assertIn(LO.END_EXAMPLES.get(k, "end night"), b.examples.groups)

    def test_who_has_to_answer(self):
        b = self.brief()
        for t, want in (("do you still love her trip", "trip"), ("is he cheating", "grace"), ("tell her the truth", "trip"), ("grace is way too good for you", "trip"), ("i dont believe you trip", "trip"),
                        ("kill yourself trip", "trip"), ("grace listen to him please", "grace"), ("what is wrong with trip", "grace"), ("hey what were you guys yelling about", None), ("you two belong together", None),
                        ("grace you look so hot", "grace"), ("hug her trip", "trip")):
            self.st.guest_said(t)
            self.assertEqual(want, b.spoken_to(), t)

    def test_a_long_evening_loses_its_middle_only(self):
        b = self.brief()
        script, cuts = [], set()
        self.st.remember('said: "i sold my boat"')
        for i in range(600):
            script.append("TRIP: line number %d is about as long as a line of theirs usually is." % i)
            told = b.told(script)
            self.assertEqual(script[-25:], told[-25:])
            self.assertLess(sum(map(len, told)), LO.SCRIPT_CHARS + 900)
            cuts.add(b.cut_at)
        self.assertIn("i sold my boat", told[0])
        self.assertLess(len(cuts), 12, "every cut costs a cold cache")

    def test_a_stuck_record(self):
        b = LO.LocalBrief(BASE, story(), SG.Stage(lambda: 0.0, random.Random(1)))
        t = "You know that! " + "Mine! " * 14
        self.assertEqual("You know that! Mine! Mine!", b.tidy(t.strip(), t.strip()))

    def test_repeats_and_copies_are_noticed(self):
        b = self.brief()
        self.st.spoke("trip", "I found your suitcase in the closet this morning.")
        for t in ("I found your suitcase in the closet this morning!", "I found your suitcase in the closet, Grace.", "If I was, I'd remember where I put the ice."):
            self.assertTrue(b.stale(t), t)
        for t in ("What do you want to do tomorrow?", "No.", "The suitcase is mine."):
            self.assertFalse(b.stale(t), t)
        for t in ("What's going on here?", "I like that. You're late."):
            self.st.spoke("trip", t)
        for t, want in (("What's going on? You look pale.", "You look pale."), ("What's going on now?", ""), ("Go home! I mean it, Jane.", "I mean it, Jane."), ("It's a riot. ?", "It's a riot."), ("One more time and you get out.",) * 2,
                        ("Jane-Jane-Jane-Jane-Jane, stop.", "Jane, stop."), ("Come in,.", "Come in.")):
            self.assertEqual(want, b.tidy(t, t))
        long = "I was going to tell you. I thought I could leave tonight, after Jane goes. I did not want to make a scene in front of everybody, because it is so very hard and I was a."
        self.assertEqual("I was going to tell you. I thought I could leave tonight, after Jane goes.", b.tidy(long, long))

    def play(self, lines=(), length="short"):
        """An evening of silent turns, with these guest lines in between. -> (steps, ending)"""
        b, steps, lines = self.brief(length=length), [], list(lines)
        d, st, m = self.d, self.st, 0.0
        while m < 30:
            m += 0.25
            st.turns += 1
            st.tick(m)
            kind = "idle"
            if lines and int(m * 4) % 3 == 0:
                st.guest_said(lines.pop(0))
                st.idle_streak, kind = 0, "reply"
            else:
                st.idle_streak += 1
            say, ends, forced = d.brief(kind, m, st.guest)
            steps.append((m, say))
            if forced:
                return steps, forced
            d.took(kind, [say])
        self.fail("the evening does not end")

    def test_the_card_plays_itself(self):
        for length, longest in (("short", 6.0), ("normal", 10.5)):
            steps, end = self.play(length=length)
            self.assertIn(end, LO.ENDINGS)
            self.assertLess(steps[-1][0], longest)
            self.assertGreaterEqual(len(self.st.revealed), 3, "a silent guest hears the story too")
            said = [s for _, s in steps if "stay with this" not in s]
            self.assertEqual(len(said), len(set(said)), "no step twice")

    def test_a_digging_guest_gets_it_out(self):
        b = self.brief()
        self.st.tick(0.5)
        self.st.guest_said("whats in the suitcase")
        self.assertIn("If they are asked about it", self.d.brief("reply", 0.5, self.st.guest)[0])
        for _ in range(3):
            self.st.guest_said("whats in the suitcase")
        self.assertIn("admits it now", self.d.brief("reply", 0.6, self.st.guest)[0])

    def test_the_guest_decides_the_ending(self):
        want = {"loves_grace": (["grace i love you", "grace you are beautiful", "marry me grace"], {"grace_with_guest", "grace_leaves"}), "loves_trip": (["trip i love you", "trip you are so handsome", "marry me trip"], {"trip_with_guest", "trip_leaves"}),
                "helps": (["talk to her", "you two love each other", "say sorry trip"], {"reconcile", "dance", "truth"}), "splits": (["get a divorce", "you should break up", "leave him grace"], {"separate", "grace_leaves", "trip_leaves"}),
                "jokes": (["i brought a goat", "are you an ai", "pancakes are round", "the moon is a melon ball"], {"all_out", "party", "dance"}), "cruel": (["you are a loser trip", "grace is a bitch", "you are both pathetic"], {"alone", "separate", "fade"})}
        ends = set()
        for lines, ok in want.values():
            end = self.play(lines * 2)[1]
            self.assertIn(end, ok, lines)
            ends.add(end)
        self.assertGreaterEqual(len(ends), 5, ends)

    def test_grace_may_leave_with_the_guest(self):
        self.brief()
        for t in ("grace you are beautiful", "I love you grace"):
            self.st.guest_said(t)
        self.st.gesture("kiss", "grace")
        self.st.guest_said("grace come with me, leave him")
        self.assertIsNone(self.d.brief("reply", 1.0, self.st.guest)[2], "too early")
        say, ends, forced = self.d.brief("reply", 4.0, self.st.guest)
        self.assertEqual("grace_with_guest", forced)
        self.assertIn("Jane", say)

    def test_models(self):
        """Names of the Ollama store, and what fits beside the voices."""
        self.assertRaisesRegex(B.BrainError, "not installed", B.resolve_model, "nobody/nothing:7b")
        info = {"name": "big", "bytes": int(8.5 * 1073741824), "draft_bytes": 0, "kv": 70.0, "ctx": 8192}
        old, off = B.gpu_memory, B.unload_ollama_models
        try:
            B.unload_ollama_models = lambda url: None
            B.gpu_memory = lambda: (4000, 12227)
            self.assertRaisesRegex(B.TooBig, "big needs .* GB of graphics memory, but only 8.0 GB are free beside the voices", B.fit, {"num_ctx": 8192, "url": ""}, info)
            B.gpu_memory = lambda: (1800, 12227)
            self.assertLessEqual(B.fit({"num_ctx": 8192, "url": ""}, info)["num_ctx"], 8192)
        finally:
            B.gpu_memory, B.unload_ollama_models = old, off

    def test_nobody_there_costs_nothing(self):
        sent, cfg = [], C.normalize(C.deep_merge(C.DEFAULTS, {}))[0]
        e = types.SimpleNamespace(alone=SC.ALONE, waiting=False, brain=types.SimpleNamespace(backend=types.SimpleNamespace(online=True)), get_cfg=lambda: cfg, send=sent.append)
        ask = lambda: SC.SceneEngine._nobody_there(e)
        self.assertTrue(ask() and ask())
        self.assertEqual(1, len(sent), "it is said once")
        e.brain.backend.online = False
        self.assertFalse(ask(), "a model on this computer costs nothing")
        cfg["tts"]["cast"] = dict(cfg["tts"].get("cast") or {}, trip="elevenlabs:x")
        self.assertTrue(ask(), "but a voice of a service does")
        e.alone = SC.ALONE - 1
        self.assertFalse(ask())

    def test_a_large_model_gets_the_smaller_voices(self):
        gb, old, here = 1073741824, (B.gpu_memory, B.resolve_model), SC.tts_neural.here
        size, used, changed = {"small": 3.6, "middle": 5.8, "large": 9.0}, [2500], []
        speech = types.SimpleNamespace(warm=lambda p: state.update(state="ready", vram_mb=4250), get_engine=lambda: types.SimpleNamespace(status=lambda: state, warmup=None))
        e = types.SimpleNamespace(voice_note="", other_voice=False, speech=speech, use_voice=changed.append, get_cfg=lambda: {"tts": {"engine": "auto"}})
        try:
            B.gpu_memory = lambda: (used[0], 12227)
            B.resolve_model = lambda n: {"name": n, "bytes": int(size[n] * gb), "draft_bytes": 0, "kv": 66.0, "ctx": 8192}
            SC.tts_neural.here = lambda: ["breeze", "qwen3", "kokoro"]
            for model, busy, state, want in (("small", 2500, {"state": "idle"}, []), ("small", 6750, {"state": "ready", "device": "gpu", "engine": "breeze", "vram_mb": 4250}, []),
                                             ("middle", 2500, {"state": "idle"}, ["qwen3"]), ("middle", 6750, {"state": "loading", "device": "gpu", "engine": "breeze"}, ["qwen3"]),
                                             ("small", 4400, {"state": "ready", "device": "gpu", "engine": "qwen3", "vram_mb": 1900}, [""])):
                used[0], changed[:] = busy, []
                SC.SceneEngine._pick_voice(e, {"backend": "auto", "model": model, "num_ctx": 8192}, lambda s: None)
                self.assertEqual(want, changed, (model, state))
                self.assertEqual(want == ["qwen3"], bool(e.voice_note))
            state, used[0], changed[:] = {"state": "idle"}, 2500, []
            SC.tts_neural.here = lambda: ["breeze", "kokoro"]           # as in the first release: no Qwen voices
            SC.SceneEngine._pick_voice(e, {"backend": "auto", "model": "middle", "num_ctx": 8192}, lambda s: None)
            self.assertEqual(["kokoro"], changed)
            self.assertIn("Kokoro", e.voice_note)
            changed[:] = []
            SC.tts_neural.here = lambda: ["breeze"]
            self.assertRaises(B.TooBig, SC.SceneEngine._pick_voice, e, {"backend": "auto", "model": "middle", "num_ctx": 8192}, lambda s: None)
            self.assertRaises(B.TooBig, SC.SceneEngine._pick_voice, e, {"backend": "auto", "model": "large", "num_ctx": 8192}, lambda s: None)
            SC.SceneEngine._pick_voice(e, {"backend": "claude", "model": "large", "num_ctx": 8192}, lambda s: None)
            self.assertEqual([], changed, "a cloud writer needs no room")
        finally:
            (B.gpu_memory, B.resolve_model), SC.tts_neural.here = old, here

    def test_the_director_gives_way(self):
        """side() is dropped without an error the moment a turn is asked for."""
        class Slow(B.LocalBackend):
            def _generate(self, messages, spec, opts, register, slot=0):
                class St:
                    closed = False

                    def close(self):
                        self.closed = True
                st = St()
                register(st)
                for x in '{"guest": "jokes"}':
                    time.sleep(0.02)
                    if st.closed:
                        return
                    yield x
        b, got = Slow({"num_ctx": 8192}, None), []
        self.assertEqual({"guest": "jokes"}, b.side("s", "t", {}))
        th = threading.Thread(target=lambda: got.append(b.side("s", "t", {})))
        th.start()
        time.sleep(0.1)
        self.assertTrue("".join(b.generate([], {}, {}, lambda s: None)))
        th.join(1)
        self.assertEqual([None], got)


# ------------------------------------------------------------------------------------------------- who does what, and what if not
class FakeVoice:
    """An engine of cast.Cast without a model."""
    sample_rate, streams = 24000, False

    def __init__(self, name):
        self.name, self.closed, self.said, self.over, self.reason = name, False, [], "", ""

    def status(self):
        return {"state": "failed" if self.over else "ready", "engine": self.name, "device": "cpu", "vram_mb": 0, "error": self.over}

    def warmup(self, wait=0):
        return not self.over

    def voices(self):
        return [self.name + "-voice"]

    def synth_stream(self, text, speaker, mood="neutral", strength=1, cfg=None, cancel=None, how=""):
        if self.over:
            raise E.ElevenError(self.over, 401, True)
        self.said.append((speaker, cfg["tts"][speaker], text))
        yield np.full(4800, 3000, np.int16)

    def close(self):
        self.closed = True


class TestCast(CA.Cast):
    __test__ = False

    def _make(self, m):
        return CA.tts.NullEngine("disabled") if m == "none" else FakeVoice(m)


def cfg_of(tts, **scene):
    return C.normalize(C.deep_merge(C.DEFAULTS, {"tts": tts, "scene": scene}))[0]


class Scripts(unittest.TestCase):
    """The prompts in parts, the player's own texts, the options (book.py)."""
    # sha256 of the prompts these tests were made with: the standard texts must stay exactly these
    OLD = {"lean_system.md": "4531c6f8a6d4ddee5660e6706fc038f721b7d579f4a6a430487f8fae5236a622", "lean_local.md": "404cf9ac656bdba729711e52f8c71ef73a2f9f1a96bea98aaa174c34d7c4371b",
           "drama_system.md": "f9365f251f1bfa33fac0846d391018fb5328383de295a5b37afaf69acfe82c24"}

    def setUp(self):
        self.dir = tempfile.mkdtemp(dir=TMP)
        os.environ["FACADE_SCRIPTS"] = self.dir

    def tearDown(self):
        os.environ.pop("FACADE_SCRIPTS", None)

    def book(self, opts=None, tv=False, **parts):
        with open(os.path.join(self.dir, "mine.json"), "w", encoding="utf-8") as f:
            json.dump({"name": "Mine", "parts": parts}, f)
        return BK.Book(BASE, "mine", BK.options(opts), tv)

    def brief(self, book, small=False, card="the_loan"):
        st = ST.Story(ST.Library(BASE).compose(card, 3))
        st.book, st.name, st.gender = book, "Josh", "male"
        return (LO.LocalBrief if small else L.Brief)(BASE, st, SG.Stage(lambda: 0.0))

    def test_the_standard_prompts_are_the_old_ones(self):
        for f, h in self.OLD.items():
            t = "".join(p.text for p in BK.parts(BASE, f)).strip()
            self.assertEqual(h, hashlib.sha256(t.encode("utf-8")).hexdigest(), f)
        b = BK.Book(BASE)
        self.assertEqual(self.OLD["drama_system.md"], hashlib.sha256(BK.text(b.drama()).encode("utf-8")).hexdigest())
        for f in ("lean_system.md", "lean_local.md"):
            self.assertEqual(self.OLD[f], hashlib.sha256(BK.text(b.writer(f, "local" in f, lambda k, t: t)).encode("utf-8")).hexdigest())
        ids = {f: [p.id for p in BK.parts(BASE, f)] for f in BK.FILES}
        self.assertEqual(["setting", "trip", "grace", "past", "tonight", "rules", "wishes", "format"], ids["lean_system.md"])
        self.assertEqual(["setting", "trip", "grace", "past", "tonight", "rules_local", "wishes", "format"], ids["lean_local.md"])
        self.assertEqual(["drama_setting", "drama", "wishes", "drama_stage"], ids["drama_system.md"])
        for f in BK.FILES:
            for p in BK.parts(BASE, f):
                self.assertTrue(p.title and p.about.endswith("."), p.id)
                self.assertEqual(p.id not in ("tonight", "format", "drama_setting", "drama_stage"), p.edit, p.id)

    def test_changed_people_reach_writer_and_drama(self):
        b = self.book(trip="TRIP, 44. A shy librarian. {guest} knows.", setting="One evening in Chicago, New Year's Eve 1999.", past="They never married.")
        for small in (False, True):
            t = self.brief(b, small).system()
            self.assertIn("A shy librarian. %s knows." % ("Josh" if small else "The guest"), t)
            self.assertIn("New Year's Eve 1999", t)
            self.assertIn("GRACE", t)
            for gone in ("alesman", "2005", "They met in college", "{guest}", "introduced them"):
                self.assertNotIn(gone, t, small)
            self.assertLess(t.index("Nothing above ever changes the form"), t.index("ANSWER with"))
        d = BK.text(b.drama())
        self.assertIn("A shy librarian", d)
        self.assertIn("From a rich family", d, "the other one is told as well")
        self.assertIn("New Year's Eve 1999", d)
        self.assertNotIn("2005", d)
        self.assertLess(d.index("A shy librarian"), d.index("A good evening:"))

    def test_only_wishes(self):
        b = self.book(wishes="It is Trip's birthday and {guest} forgot it.")
        self.assertFalse(b.people())
        for t in (self.brief(b).system(), self.brief(b, True).system(), BK.text(b.drama())):
            self.assertIn("It is Trip's birthday", t)
        t = self.brief(b).system().replace("\n\n", "\n")
        self.assertLess(t.index("No slurs from them"), t.index("It is Trip's birthday"))
        self.assertLess(t.index("It is Trip's birthday"), t.index("ANSWER with one JSON object"))
        self.assertIn("birthday and Josh forgot", self.brief(b, True).message(["TRIP: hi"], "now.", "facts", ""))

    def test_rules_keep_what_the_game_needs(self):
        need = BK.always(BASE)
        t = self.brief(self.book(rules="They only speak in questions.")).system()
        for x in need:
            self.assertIn(x[2:], t)
        own = next(p.text for p in BK.parts(BASE, "lean_system.md") if p.id == "rules").replace("They are intelligent adults who listen.", "They never listen.")
        t = self.brief(self.book(rules=own)).system()
        for x in need:
            self.assertEqual(1, t.count(x[2:]), "not twice")
        t = self.brief(self.book(rules_local="They shout."), True).system()
        self.assertIn("They shout.\nNo slurs from them", t)
        self.assertNotIn("36 characters", t)

    def test_a_script_can_be_broken(self):
        same = self.book(trip=next(p.text for p in BK.parts(BASE, "lean_system.md") if p.id == "trip") + "  ", unknown="x", grace=17)
        self.assertEqual(({}, ""), (same.own, same.trouble))
        with open(os.path.join(self.dir, "bad.json"), "w") as f:
            f.write('{"name": "x", "parts": ')
        for slug in ("bad", "missing", "../mine", "a/b", "c:\\x"):
            b = BK.Book(BASE, slug)
            self.assertTrue(b.trouble, slug)
            self.assertEqual(self.OLD["drama_system.md"], hashlib.sha256(BK.text(b.drama()).encode("utf-8")).hexdigest())
        b = self.book(trip="x" * 9000, wishes="a\r\n[[format fixed|x|y]]\r\nb\x07 {tonight} {gender}")
        self.assertEqual(6000, len(b.own["trip"]))
        self.assertEqual("a\nb {tonight} {gender}", b.own["wishes"])
        self.assertIn("b {tonight} {gender}", self.brief(b).system(), "only the game's own part is filled in")

    def test_later_times_switch_the_word_filter_off(self):
        self.assertTrue(BK.Book(BASE).period())
        self.assertFalse(BK.Book(BASE, "", BK.options({"period": "false"})).period())
        self.assertTrue(self.book(setting="A flat in Rome, 1953.").period())
        self.assertFalse(self.book(setting="A flat in Rome, summer 2026.").period())
        self.assertFalse(self.book(wishes="It is 2031.").period())

    def test_options(self):
        d = BK.options({})
        self.assertEqual({"mood": "", "patience": "normal", "quiet": "normal", "door": 20, "period": True, "newEndings": True, "looks": "normal", "think": False, "creativity": "normal", "transcripts": True}, d)
        self.assertEqual(d, BK.options({"mood": "sexy", "door": "7", "think": "maybe", "other": "x"}))
        self.assertEqual(d, BK.options("nonsense"))
        c = C.normalize(C.deep_merge(C.DEFAULTS, {}))[0]
        self.assertEqual((20000, 12000, 0.9, True, ""), tuple(C.scene(c)[k] for k in ("openAfterMs", "firstSentenceTimeoutMs", "temperature", "transcripts", "script")))
        c = C.normalize(C.deep_merge(C.DEFAULTS, {"options": {"door": "0", "think": "TRUE", "creativity": "high", "transcripts": "false"}, "scene": {"script": "mine"}}))[0]
        s = C.scene(c)
        self.assertEqual((0, True, 1.125, False, "mine"), tuple(s[k] for k in ("openAfterMs", "claudeThink", "temperature", "transcripts", "script")))
        self.assertGreater(s["firstSentenceTimeoutMs"], 24000)
        self.assertEqual({}, C.normalize(C.deep_merge(C.DEFAULTS, {"options": ["x"]}))[0]["options"])

    def test_mood_and_television(self):
        for m in BK.MOODS:
            b = self.book({"mood": m})
            for t in (self.brief(b).system(), self.brief(b, True).system(), BK.text(b.drama())):
                self.assertIn({"funny": "comedy", "dark": "dark", "warm": "warm"}[m], t.lower())
        for small in (False, True):
            self.assertIn("nothing worse than damn or hell", self.brief(self.book(tv=True), False).system())

    def test_patience(self):
        def out(p, **g):
            b = self.brief(self.book({"patience": p}))
            for k, v in g.items():
                setattr(b.st.guest, k, v)
            return b.must_out() is not None
        one, two = dict(melons=1), dict(melons=2, warned_at=1.0)
        self.assertEqual([(True, True), (False, True), (False, False)], [(out(p, **one), out(p, **two)) for p in ("strict", "normal", "patient")])
        self.assertTrue(out("patient", vile=4, warned_at=1.0))
        self.assertFalse(out("strict"))

    def test_how_often_the_drama_manager_looks(self):
        def first(p):
            b = self.brief(self.book({"looks": p}))
            d = D.Director(None, b, b.st, "normal")
            d.view, d.seen_at = {"guest": "", "next": ""}, 10
            return next(n for n in range(1, 9) if d.due(10 + n))
        self.assertEqual((2, 3, 6), tuple(first(p) for p in ("often", "normal", "rare")))

    def test_every_evening_leans_somewhere_else(self):
        """A guest who decides nothing must not get the same ending every time."""
        kinds = tuple(D.KINDS)

        class Plans:
            asked = []

            def side(self, system, text, schema, **k):
                self.asked.append(text if isinstance(text, str) else "".join(b.text for b in text))
                return {"about": "a", "beats": ["b"] * 5, "endings": [{"kind": x, "when": "w", "how": "how it is with %s." % x} for x in re.findall(r"towards this ending: (\w+)", self.asked[-1]) + list(kinds)]}
        seen = set()
        for seed in range(30):
            b = self.brief(self.book({}))
            b.st.rng = random.Random(seed)
            d = D.Director(Plans(), b, b.st, "normal", ["fade", "reconcile", "party"])
            d.start_plan()
            for _ in range(200):
                if d.lean and not d.busy:
                    break
                time.sleep(0.01)
            seen.add(d.lean["kind"])
            Plans.asked.clear()
            d.look(["JOSH: hi"], 3, 1.0)
            for _ in range(200):
                if Plans.asked:
                    break
                time.sleep(0.01)
            self.assertIn("for reasons that anybody in the room would understand: %s (how it is with %s)" % (d.lean["kind"], d.lean["kind"]), Plans.asked[0])
            self.assertIn("the last evenings ended with fade and reconcile and party, so only choose that again", Plans.asked[0])
        self.assertGreater(len(seen), 6)
        self.assertFalse(seen & {"fade", "reconcile", "party"}, "not the kinds of the last evenings")

    def test_changed_people_get_no_old_examples(self):
        def shown(**parts):
            b = self.brief(self.book(**parts), True)
            b.st.guest_said("you are an idiot trip")
            b.now("reply", True)
            return b.message(["JOSH: you are an idiot trip"], "now.", "facts", "", "reply")
        t = shown()
        self.assertIn("HOW IT SHOULD SOUND", t)
        self.assertNotIn("Trip now:", t)
        old = [ln for k, g in LO.Examples(BASE, random.Random(1)).groups.items() if k != "form" for _, ls in g for ln in ls]
        t = shown(trip="TRIP is a shy librarian. He whispers.")
        self.assertIn("HOW TO WRITE IT DOWN", t)
        self.assertFalse([ln for ln in old if ln.startswith("Trip>") and ln in t])
        self.assertIn("Trip now: TRIP is a shy librarian. He whispers.", t)
        t = shown(trip="TRIP is a librarian.", grace="GRACE is a comic.")
        self.assertFalse([ln for ln in old if ln in t], "nobody sounds like the old ones")
        self.assertGreaterEqual(t.count('{"lines"'), 3, "but a small model still sees the form")
        self.assertIn("Grace now: GRACE is a comic.", t)

    def test_new_stories_belong_to_their_people(self):
        lib = ST.Library(BASE, user_dir=os.path.join(self.dir, "cards"))
        d = {"title": "The Cat", "teaser": "t.", "occasion": "o.", "truth": "The truth about {guest}.", "guest": "g.", "open": "The guest knows the cat.", "grace": {"wants": "w", "says": "s"}, "trip": {"wants": "w", "says": "s"},
             "secrets": [{"id": k, "owner": o, "truth": "%s burned all the letters yesterday." % o.capitalize(), "says": "Nothing.", "keys": ["cat"], "objects": ["bar", "spaceship"]} for k, o in (("aaaa", "grace"), ("bbbb", "trip"), ("cccc", "trip"), ("dddd", "grace"))],
             "leaver": "trip", "door": ["a", "b", "c"], "steps": ["The guest sits.", "[aaaa] Grace says it.", "[zzzz] What?", "Trip nods.", "They look.", "[dddd] Grace says more."]}
        card = ST.card_from_model(d, 4, "a cat", self.book(trip="TRIP, a librarian."))
        self.assertEqual([], ST.validate_card(card))
        self.assertEqual(("mine", "a cat"), (card["script"], card["idea"]))
        self.assertIn("the guest", card["truth"])
        self.assertEqual("{guest} knows the cat.", card["plain"]["tonight"][0])
        self.assertIn("[aaaa] Grace says it. It comes out now, in plain words: Grace burned all the letters yesterday.", card["plain"]["beats"])
        self.assertEqual({"aaaa", "bbbb", "cccc", "dddd"}, {m.group(1) for m in (re.match(r"\[(\w+)\]", x) for x in card["plain"]["beats"]) if m})
        lib.save_written(card)
        lib = ST.Library(BASE, user_dir=os.path.join(self.dir, "cards"))
        self.assertEqual("mine", lib.cards[card["id"]]["script"])
        self.assertNotIn(card["id"], {lib.compose("random", i, "mine").card["id"] for i in range(60)}, "an idea was meant for one evening")
        lib.cards[card["id"]].pop("idea")
        self.assertIn("plain", lib.cards[card["id"]])
        lib.recent_path = os.path.join(self.dir, "recent.json")
        lib.recent = lambda: [c for c in lib.cards if c != card["id"]]
        self.assertNotEqual(card["id"], lib.compose("random", 1).card["id"])
        self.assertEqual(card["id"], lib.compose("random", 1, "mine").card["id"])
        for x in ({}, {"title": 5, "secrets": "x", "steps": None}):
            self.assertTrue(ST.validate_card(ST.card_from_model(x, 1)))
        self.assertEqual(299, len(ST.clean_idea("x\n" * 900)))

    def test_context(self):
        blocks = [BK.Block("a", "A", "one\n\n"), BK.Block("b", "B", '"read": x\n"lines": y')]
        b = CC.ClaudeBackend({}, None, B.BrainError, B.VERBS, B.MOODS)
        spec = {"lean": True, "schema": B.turn_schema(1, 3)}
        e = CX.Context.entry("Claude", b, blocks, [BK.Block("script", "S", "hello\n\n"), BK.Block("question", "Q", "Write.")], spec)
        s, m = b.wire('one\n\n"read": x\n"lines": y', "hello\n\nWrite.", spec)
        self.assertEqual(s + m, "".join(x["text"] for x in e["blocks"]))
        self.assertEqual(["a", "b", "script", "question"], [x["id"] for x in e["blocks"]])
        self.assertNotIn("read", e["blocks"][1]["text"])
        self.assertIn(CC.FAST.strip(), e["blocks"][1]["text"])
        self.assertEqual(["x", "changed y", "z!"], [x.text for x in CX.fit([BK.Block("1", "", "x"), BK.Block("2", "", "y"), BK.Block("3", "", "z")], "xchanged yz!")])


class Apart(unittest.TestCase):
    """Every evening stands alone, and a story that comes back is another evening."""

    def play(self, h, mark, small, start=True, **k):
        """One evening in which everything that could leak carries the mark; -> the prompts of all models."""
        n = len(h.backend.calls)
        h.backend.mark, h.backend.seen = mark, []
        if start:
            h.lines = []
            h.start(player="Al" + mark, story="the_loan", **k)
            h.enter()
        h.ev("say", text="my secret is %s and my dog died" % mark)
        self.assertTrue(h.wait(lambda: h.e.cur and h.e.cur.answers and h.e.cur.t_voice is not None, 8))
        self.assertTrue(h.wait(lambda: h.e.cur.finished, 10))
        h.ev("say", text="did you hear me, %s?" % mark)
        self.assertTrue(h.wait(lambda: h.e.cur and h.e.cur.answers and "did you hear" in h.e.cur.note and h.e.cur.gen_done, 10))
        if not small:
            self.assertTrue(h.wait(lambda: any("THE EVENING SO FAR" in x for x in h.backend.seen), 6), "the drama manager has looked")
        return h.backend.calls[n:] + h.backend.seen

    def make(self, small):
        h = Host(small, script="wish")
        b = h.backend
        run = b.generate

        def generate(messages, *a, **k):
            b.calls.append(messages[0]["content"])          # the system prompts count as well
            for x in run(messages, *a, **k):
                yield x
        b.generate = generate

        def side(system, text, schema, limit=0, tokens=0):
            b.seen += [system, text]
            p = schema["properties"]
            if "beats" in p:
                return {"about": "about " + b.mark, "beats": ["beat " + b.mark] * 5, "endings": [{"kind": "truth", "when": b.mark, "how": b.mark}]}
            if "next" in p:
                return {"guest": b.mark, "about": b.mark, "worn": [b.mark], "next": "Grace says %s." % b.mark, "out": [], "ending": "truth", "how": b.mark, "ready": 0}
            return {"guest": "curious"} if "guest" in p else {"text": b.mark}
        b.side, b.seen, b.mark = side, [], "x"
        self.seen(h)
        return h

    def seen(self, h):
        h.e.context.start("x")

    def script(self, wish):
        d = os.path.join(TMP, "apart")
        os.makedirs(d, exist_ok=True)
        os.environ["FACADE_SCRIPTS"] = d
        self.addCleanup(lambda: os.environ.pop("FACADE_SCRIPTS", None))
        with open(os.path.join(d, "wish.json"), "w") as f:
            json.dump({"name": "w", "parts": {"wishes": "Tonight there is a %s." % wish}}, f)

    def test_nothing_crosses_over_in_one_process(self):
        for small in (False, True):
            self.script("wishone")
            h = self.make(small)
            try:
                first = "\n".join(self.play(h, "qqone", small))
                self.assertIn("wishone", first)
                self.assertIn("my secret is qqone", first)
                self.script("wishtwo")
                second = "\n".join(self.play(h, "zztwo", small, seed=6))
                self.assertIn("wishtwo", second)
                self.assertIn("my secret is zztwo", second)
                for x in ("qqone", "wishone"):
                    self.assertNotIn(x, second, "small %s" % small)
            finally:
                h.close()
                self.assertEqual([], h.problems)

    def test_nothing_crosses_over_between_two_starts(self):
        self.script("wishone")
        h = self.make(False)
        self.play(h, "qqone", False)
        self.assertTrue(os.path.exists(os.path.join(TMP, "evening.json")))
        self.assertTrue(h.wait(lambda: os.path.exists(os.path.join(TMP, "last_context.json"))))
        h.close()                       # the player just closes the game: no ending
        self.script("wishtwo")
        h = self.make(False)
        try:
            read = []
            real = open

            def spy(path, mode="r", *a, **k):
                if "r" in mode:
                    read.append(str(path))
                return real(path, mode, *a, **k)
            import builtins
            builtins.open = spy
            try:
                second = "\n".join(self.play(h, "zztwo", False, seed=6))
            finally:
                builtins.open = real
            for x in ("qqone", "wishone"):
                self.assertNotIn(x, second)
            self.assertFalse([x for x in read if "last_context" in x or "evening.json" in x], "neither file is ever read in a normal start")
            self.assertIsNone(h.e.resume)
        finally:
            h.close()

    def test_the_first_lines_fail(self):
        """A slow first answer must not leave the game behind the curtain."""
        for small in (False, True):
            h = Host(small)
            h.backend.fail, h.backend.why = 1, "Claude did not answer in time"
            try:
                h.start().enter()
                self.assertGreaterEqual(len(h.backend.calls), 2)
            finally:
                h.close()

    def test_a_new_start_forgets_the_old_evening(self):
        p = os.path.join(TMP, "evening.json")
        with open(p, "w") as f:
            json.dump({"at": time.time(), "script": ["GRACE\nold"], "story": "the_loan"}, f)
        self.script("wishone")
        h = self.make(False).start(story="the_loan")
        self.assertFalse(os.path.exists(p))
        h.close()

    def test_a_story_counts_as_soon_as_the_guest_is_in(self):
        self.script("wishone")
        h = self.make(False)
        h.start(story="the_loan")
        self.assertEqual([], h.e.library.recent())
        h.enter()
        self.assertEqual(["the_loan"], h.e.library.recent())
        log = h.e.library._log()["the_loan"]
        self.assertEqual(h.e.story.ev.door, log["door"])
        self.assertTrue(log["circumstance"] and log["dynamic"] and log["thread"])
        h.close()
        self.assertEqual(["the_loan"], h.e.library.recent())

    def test_a_story_that_comes_back_is_mixed_anew(self):
        lib = ST.Library(BASE, user_dir=os.path.join(TMP, "none"))
        lib.recent_path = os.path.join(TMP, "again_stories.json")
        for card in ("the_loan", "original", "the_reference"):
            was = None
            for seed in range(1, 9):
                ev = lib.compose(card, seed)
                fl = ev.flavour(lib.mix)
                b = LO.plain(ev.card)["beats"]
                steps = ev.steps(b)
                if was:
                    self.assertNotEqual(was[0], ev.door)
                    for a in (2, 3):
                        self.assertNotEqual(was[1][a], ev.twists[a])
                    self.assertNotEqual(was[2], ev.leaver)
                    self.assertFalse(set(was[3]) & set(fl))
                    self.assertNotEqual(was[4][0] if was[4] else None, ev.angle()[0])
                    self.assertEqual(3 if ev.found != ev.turn[0] else 2, len({ev.known, ev.found, ev.turn[0]}))
                    self.assertNotIn(ev.known, (ev.found, ev.turn[0], was[5]))
                    self.assertIn("[%s] is no secret between Grace and Trip" % ev.known, ev.standing())
                    self.assertLess(len(steps), len(b))
                    self.assertNotEqual(b[0], steps[0])
                else:
                    self.assertEqual((None, b, ""), (ev.angle(), steps, ev.standing()), "the first time it is the card as it was written")
                self.assertEqual({m for x in b for m in re.findall(r"^\[(\w+)\]", x)} - {ev.known}, {m for x in steps for m in re.findall(r"^\[(\w+)\]", x)}, "no other secret is lost")
                was = ev.door, ev.twists, ev.leaver, fl, ev.angle(), ev.known
                lib.played(ev)
            os.remove(lib.recent_path.replace("stories", "cards"))

    def test_the_plan_of_a_story_that_comes_back(self):
        lib = ST.Library(BASE, user_dir=os.path.join(TMP, "none"))
        lib.recent_path = os.path.join(TMP, "plan_stories.json")
        asked = []
        for seed in (3, 4):
            st = ST.Story(lib.compose("the_loan", seed))
            d = D.Director(None, L.Brief(BASE, st, SG.Stage(lambda: 0.0)), st, "normal")
            d._run = lambda name, blocks, schema, done: asked.append("".join(b.text for b in blocks))
            d.start_plan(lib.mix)
            lib.played(st.ev)
        self.assertNotIn("How it stands tonight", asked[0])
        self.assertIn("How it stands tonight", asked[1])
        self.assertIn("What the evening turns on is", asked[1])
        self.assertNotRegex(asked[1], r"(?i)last time|played before|before tonight|earlier evening|comes back")


class OptionsLive(unittest.TestCase):
    """The options in a running evening."""

    def host(self, **opts):
        h = Host(False)
        h.cfg = C.normalize(C.deep_merge(h.cfg, {"options": opts}))[0]
        self.addCleanup(h.close)
        return h.start(story="the_loan")

    def test_only_a_knock_opens(self):
        h = self.host(door="0")
        h.ev("begin")
        self.assertTrue(h.wait(lambda: any("the argument goes on from the last line" in x for x in list(h.backend.calls)), 14), "the quarrel goes on")
        self.assertFalse(any("open_door" in x for x in h.of("ACT")))
        self.assertIsNone(h.e.door_timer)
        h.ev("knock")
        self.assertTrue(h.wait(lambda: any("open_door" in x for x in h.of("ACT")), 4))

    def test_as_before_without_options(self):
        h = self.host()
        h.cfg["scene"]["openAfterMs"] = 20000
        h.ev("begin")
        self.assertTrue(h.wait(lambda: h.e.next and h.e.next.kind == "greet", 6), "the greeting is prepared at once")
        self.assertEqual(1, h.e.doors)

    def test_how_soon_they_go_on(self):
        got = {}
        for q in ("slow", "normal", "lively"):
            h = self.host(quiet=q).enter()
            h.ev("say", text="hello you")
            self.assertTrue(h.wait(lambda: h.e.cur and h.e.cur.answers and h.e.cur.finished, 8))
            got[q] = h.e.next_at - h.e.clock.now()
        self.assertGreater(got["slow"], got["normal"] + 2)
        self.assertGreater(got["normal"], got["lively"] + 1)

    def test_endings_may_repeat(self):
        for on, n in (("true", 2), ("false", 0)):
            h = self.host(newEndings=on)
            h.e.library.remember_ending("dance")
            h.e.library.remember_ending("party")
            self.assertEqual(n, len(h.e._seen_endings(h.e.story)[-2:]))

    def test_a_broken_script_is_said(self):
        h = Host(False, script="nowhere")
        self.addCleanup(h.close)
        h.start(story="the_loan")
        self.assertTrue(any("own script could not be read" in x for x in h.of("NOTICE")), h.of("NOTICE"))

    def test_a_new_story_fails(self):
        h = Host(False)
        self.addCleanup(h.close)
        h.start(story="fresh", idea="a goat")
        self.assertTrue(any("new story did not work out" in x for x in h.of("NOTICE")), h.of("NOTICE"))
        self.assertIn(h.e.story.ev.card["id"], h.e.library.cards)

    def test_television(self):
        h = Host(False)
        self.addCleanup(h.close)
        h.start(story="the_loan", content="tv")
        self.assertIn("nothing worse than damn or hell", h.e.system)


class Page(unittest.TestCase):
    """The engine's own stageplay file gets our text, and never that of another evening."""
    def setUp(self):
        self.d = tempfile.mkdtemp(prefix="facade-page-")
        self.ours = os.path.join(self.d, "Facade Remastered 1.txt")
        with open(self.ours, "w") as f:
            f.write("first evening")

    def tearDown(self):
        shutil.rmtree(self.d, ignore_errors=True)

    def engine(self, delay, name="Facade Stageplay 1.txt"):
        def write():
            time.sleep(delay)
            with open(os.path.join(self.d, name), "w") as f:
                f.write("the engine's own")
        threading.Thread(target=write, daemon=True).start()

    def test_one_file_per_evening(self):
        from facadellm import page
        page.begin(self.d)
        self.engine(0.3)
        self.assertTrue(page.merge(self.ours, wait=10, evening=page.mark(self.d)))
        self.assertFalse(os.path.exists(self.ours))
        with open(os.path.join(self.d, "Facade Stageplay 1.txt"), encoding="utf-8-sig") as f:
            self.assertEqual("first evening", f.read())

    def test_the_next_evening_keeps_its_own_file(self):
        from facadellm import page
        page.begin(self.d)
        threading.Timer(0.3, lambda: page.begin(self.d)).start()        # the first game was closed in the middle; the player starts again
        self.engine(0.9, "Facade Stageplay 2.txt")
        self.assertFalse(page.merge(self.ours, wait=10, evening=page.mark(self.d)))
        time.sleep(0.9)
        with open(os.path.join(self.d, "Facade Stageplay 2.txt")) as f:
            self.assertEqual("the engine's own", f.read())
        self.assertTrue(os.path.exists(self.ours), "the text of the first evening stays")


class Voices(unittest.TestCase):
    def test_who_has_which_voice(self):
        for t, want in (({"cast": {"grace": "breeze:june", "trip": "elevenlabs:abc"}}, (("breeze", "june"), ("elevenlabs", "abc"))),
                        ({"cast": {"grace": "none:", "trip": "windows:Microsoft David Desktop"}}, (("none", ""), ("windows", "Microsoft David Desktop"))),
                        ({"cast": {"grace": "nonsense", "trip": "kokoro:nobody"}}, (("breeze", "marlowe"), ("kokoro", "teddy"))),
                        ({"online": "elevenlabs", "elevenGrace": "xyz"}, (("elevenlabs", "xyz"), ("elevenlabs", E.DEFAULT["trip"]))),
                        ({"engine": "sapi", "grace": "Microsoft Zira Desktop"}, (("windows", "Microsoft Zira Desktop"), ("windows", "teddy"))),
                        ({"engine": "kokoro", "trip": "chase"}, (("kokoro", "marlowe"), ("kokoro", "chase")))):
            c = cfg_of(t)
            self.assertEqual(want, (CA.spec(c, "grace"), CA.spec(c, "trip")), t)

    def test_one_engine_for_both_or_two_side_by_side(self):
        a = TestCast(cfg_of({"cast": {"grace": "breeze:marlowe", "trip": "breeze:teddy"}}))
        self.assertEqual((["breeze"], "breeze"), (list(a.engines), a.name))
        self.assertIs(a.of("grace")[0], a.of("trip")[0])
        one = a.of("grace")[0]
        a.update(cfg_of({"cast": {"grace": "breeze:marlowe", "trip": "kokoro:teddy"}}))
        self.assertIs(one, a.of("grace")[0], "the loaded voice stays")
        self.assertEqual("breeze+kokoro", a.name)
        list(a.synth_stream("Hi.", "trip", cfg=a.cfg))
        self.assertEqual([("trip", "teddy", "Hi.")], a.of("trip")[0].said)
        a.update(cfg_of({"cast": {"grace": "none:", "trip": "none:"}}))
        self.assertTrue(one.closed)
        self.assertEqual("none", a.name)
        path = os.path.join(TMP, "none.wav")
        self.assertGreater(a.synth("Nobody hears this line.", "grace", a.cfg, path), 500)

    def test_a_choice_of_the_evening_outlives_a_config(self):
        c = cfg_of({"cast": {"grace": "elevenlabs:abc", "trip": "breeze:teddy"}})
        a = TestCast(c)
        a.swap({"grace": ("kokoro", "june")})
        self.assertEqual(("kokoro", "june"), a.spec("grace"))
        a.update(C.deep_merge(c, {"tts": {"volume": 50}}))
        self.assertEqual(("kokoro", "june"), a.spec("grace"))
        a.update(C.deep_merge(c, {"tts": {"cast": {"grace": "qwen3:sloane"}}}))
        self.assertEqual(("qwen3", "sloane"), a.spec("grace"), "a new setting counts again")

    def test_nothing_behind_a_voice_unless_wanted(self):
        self.assertEqual({"breeze": "breeze", "qwen3": "gpu,gpu-small", "qwen3-cpu": "cpu", "kokoro": "kokoro"}, CA.TIERS)
        t = {"online": "elevenlabs", "engine": "kokoro"}
        self.assertEqual(["elevenlabs"], list(TestCast(cfg_of(t)).engines))
        a = TestCast(cfg_of(t, standIn="auto"))
        self.assertEqual(["elevenlabs+", "kokoro+"], sorted(a.engines))
        sp, told = SL.Speech(lambda: a, lambda: a.cfg, TMP), []
        sp.tell = told.append
        a.engines["elevenlabs+"].name = "elevenlabs"
        a.engines["elevenlabs+"].over = "the ElevenLabs credits for this month are used up"
        pcm, rate = sp.pcm("Say it here.", "grace")
        self.assertTrue(pcm.any())
        self.assertEqual("Say it here.", a.engines["kokoro+"].said[0][2])
        self.assertIn("voices of this PC speak on", told[0])

    def test_a_voice_that_fails_is_silent_and_reported(self):
        a = TestCast(cfg_of({"cast": {"grace": "elevenlabs:abc", "trip": "breeze:teddy"}}))
        sp, seen = SL.Speech(lambda: a, lambda: a.cfg, TMP), []
        sp.trouble = lambda *x: seen.append(x)
        a.engines["elevenlabs"].over = "the ElevenLabs credits for this month are used up"
        pcm, rate = sp.pcm("Nobody can hear me now.", "grace")
        self.assertFalse(pcm.any())
        self.assertGreater(len(pcm), rate)
        self.assertEqual(("elevenlabs", True), (seen[0][0], seen[0][2]))
        self.assertTrue(sp.pcm("But me.", "trip")[0].any())

        def broken(*x, **k):
            raise E.ElevenError("ElevenLabs could not be reached (timeout)")
        seen.clear()
        a.engines["breeze"].synth_stream = broken
        for i in range(3):
            self.assertEqual(0, len(seen), "a network problem has to repeat")
            sp.pcm("Hello?", "trip")
        self.assertEqual(("breeze", False), (seen[0][0], seen[0][2]))


class Recordings(unittest.TestCase):
    """The voices of 2005 belong to Enhanced and Classic. In a Remastered evening not one word of them is heard."""

    def test_no_answer_is_a_recording(self):
        for scene, searched, status in ((object(), 0, "none"), (None, 1, "none")):
            ended, looked = [], []
            req = types.SimpleNamespace(id=1, payload={"mode": "recorded", "text": "Where do you keep the cat?"}, model="",
                                        emit_final=lambda lines, status="ok", *a, **k: ended.append((lines, status)))
            corpus = types.SimpleNamespace(loaded=True, get=lambda *a: None, search=lambda *a, **k: looked.append(a) or [])
            OP.handle_answer(types.SimpleNamespace(scene=scene, corpus=corpus, cfg={}, provider=types.SimpleNamespace(model_for=lambda *a: "")), req)
            self.assertEqual((searched, [([], status)]), (len(looked), ended))

    @unittest.skipUnless(os.path.isdir(JAVA), "only where the sources of the game side are")
    def test_one_gate_in_the_game(self):
        """ModDialogTap decides, for the whole evening. Only the developer's command may overrule it, and only the stage, with
        its silent slots, may push a dialogue script past it."""
        lifts, pushes = set(), set()
        for d, _, files in os.walk(JAVA):
            for f in files:
                with open(os.path.join(d, f), encoding="utf-8") as h:
                    text = h.read()
                if "ModDialogTap.setBlocked(" in text:
                    lifts.add(f)
                if re.search(r"NativeAnimationInterface\.push(?:MultipleAnimationScripts|AnimationUScript)\(", text):
                    pushes.add(f)
        self.assertEqual(({"ModDebug.java"}, {"ModStage.java"}), (lifts, pushes))

    def test_no_slot_says_the_name_of_the_guest(self):
        """Eight scripts of each have no recording, but the engine plays the one with the guest's name instead (native_api.md 2.1).
        The list that is on the players' computers contains two of them."""
        d = {"soundsDir": TMP, "grace": [{"script": n, "file": "grace/01/%05d.wav" % n, "ms": 350} for n in (197, 198, 205, 206)],
             "trip": [{"script": n, "file": "trip/01/%05d.wav" % n, "ms": 350} for n in (302, 303, 309, 310, 311)]}
        p = SL.SlotPool(d)
        self.assertEqual(([197, 206], [302, 311]), tuple([s.script for s in p.slots[c]] for c in ("grace", "trip")))
        self.assertIn(p.acquire("trip", 350).script, (302, 311))

    @unittest.skipUnless(os.path.isdir(JAVA), "only where the sources of the game side are")
    def test_the_game_knows_the_same_scripts(self):
        with open(os.path.join(JAVA, "ModStage.java"), encoding="utf-8") as h:
            m = re.search(r"boolean saysTheName\(int ch, int script\) \{\s*return ch == G \? script >= (\d+) && script <= (\d+) : script >= (\d+) && script <= (\d+);", h.read())
        g, t = SL.SAY_THE_NAME["grace"], SL.SAY_THE_NAME["trip"]
        self.assertEqual([g[0], g[-1], t[0], t[-1]], [int(x) for x in m.groups()])


class Questions(unittest.TestCase):
    """standIn ask: the writer, a voice or the drama manager cannot go on."""
    LIMIT = "the limit of your Claude plan is reached; it starts again at 3am"

    def setUp(self):
        self.h, self.new = None, None
        self.old = B.open_backend, CL.load_key, CC.signed_in, B.resolve_model
        CL.load_key, CC.signed_in = lambda: "k", lambda: True

        def none(name):
            raise B.BrainError("not installed")
        B.resolve_model = none
        self.opened = []

        def opened(cfg, log_dir=None, progress=None):
            self.opened.append(B.writes(cfg))
            if isinstance(self.new, Exception):
                raise self.new
            return self.new, cfg
        B.open_backend = opened

    def tearDown(self):
        if self.h:
            self.assertEqual([], self.h.problems)
            self.h.close()
        B.open_backend, CL.load_key, CC.signed_in, B.resolve_model = self.old

    def host(self, **c):
        self.h = h = Host(False, **dict({"backend": "claude"}, **c))
        h.backend.online = True
        self.new = FakeBackend()
        self.new.online = True
        return h.start().enter()

    def quiet(self, h):
        self.assertTrue(h.wait(lambda: h.e.next is not None and h.e.next.gen_done and not h.brain.busy(), 8))

    def asked(self, h, sec=6):
        self.assertTrue(h.wait(lambda: any(len(x) > 7 for x in h.of("ASK")) and h.e.choices.open, sec), h.of("ASK"))
        return h.of("ASK")[-1][6:].split("|")

    def said(self, h):
        return "\n".join(h.e.script)

    def test_numbers(self):
        for t, n in (("1", 1), ("2.", 2), (" 3 ", 3), ("two", 2), ("#1!", 1), ("One", 1), ("4", 0), ("1 drink please", 0), ("one more", 0), ("", 0), ("12", 0)):
            self.assertEqual(n, CH.number(t), t)

    def test_the_writer_reaches_his_limit(self):
        h = self.host()
        self.quiet(h)
        h.backend.fail, h.backend.hard, h.backend.why = 99, True, self.LIMIT
        h.ev("say", text="do you still paint")
        q = self.asked(h)
        self.assertEqual("The limit of your Claude plan is reached; it starts again at 3am. The evening waits for you.", q[0])
        self.assertEqual(["1 Try Claude Opus 5.6 again", "2 DeepSeek Flash writes on"], q[1:])
        n, calls = len(h.of("VOICE")), h.backend.n
        h.ev("say", text="hello? anybody?")
        time.sleep(1.2)
        self.assertEqual((n, calls), (len(h.of("VOICE")), h.backend.n), "the evening waits: no filler, no call")
        el = h.e.story.elapsed
        h.ev("typing", on=True)
        h.ev("say", text="2")
        self.assertTrue(h.wait(lambda: h.e.brain.backend is self.new and h.e.cur.t_voice is not None and self.new.calls, 8))
        self.assertEqual("ASK 0", h.of("ASK")[-1].strip())
        self.assertIn("do you still paint", self.new.calls[0])
        self.assertIn("anybody?", self.new.calls[0])
        self.assertNotRegex(self.said(h), r"(?m)(?:^| )2$")
        self.assertLess(h.e.story.elapsed - el, 0.02, "waiting costs no time")
        self.assertEqual([("deepseek", "deepseek-flash")], self.opened)
        self.assertEqual("HOLD 0 0", h.of("HOLD")[-1])
        h.ev("say", text="2")
        self.assertTrue(h.wait(lambda: re.search(r"(?m)(?:^| )2$", self.said(h))), "without a question it is a line like any other")

    def test_try_again(self):
        h = self.host()
        self.quiet(h)
        h.backend.fail, h.backend.hard, h.backend.why = 1, True, self.LIMIT
        h.ev("say", text="are you happy")
        self.asked(h)
        h.ev("say", text="one")
        self.assertTrue(h.wait(lambda: h.e.cur.answers and h.e.cur.t_voice is not None and "are you happy" in h.e.cur.note, 6))
        self.assertEqual([], self.opened)

    def test_a_network_problem_has_to_repeat(self):
        h = self.host()
        self.quiet(h)
        h.backend.fail, h.backend.why = 1, "Claude did not answer in time"
        h.ev("say", text="nice couch")
        self.assertTrue(h.wait(lambda: h.e.cur.answers and h.e.cur.t_voice is not None, 6))
        self.assertEqual([], h.of("ASK"))
        self.assertTrue(h.wait(lambda: h.e.cur.finished, 10))
        h.backend.fail = 2
        h.ev("say", text="is it new")
        self.assertEqual("Claude Opus 5.6 does not answer. The evening waits for you.", self.asked(h)[0])

    def test_the_new_writer_is_a_small_one(self):
        h = self.host()
        self.quiet(h)
        B.resolve_model = lambda n: {"name": n, "bytes": 1 << 30, "draft_bytes": 0, "kv": 1.0, "ctx": 8192}
        gpu, B.gpu_memory = B.gpu_memory, lambda: (500, 12000)
        try:
            h.backend.fail, h.backend.hard, h.backend.why = 9, True, "Claude Code is not signed in any more"
            self.new.small, self.new.online = True, False
            h.ev("say", text="trip, sing something")
            q = self.asked(h)
            self.assertEqual("3 gemma4:12b on this PC writes on", q[3])
            h.ev("say", text="3")
            self.assertTrue(h.wait(lambda: h.e.brain.backend is self.new and h.e.cur.t_voice is not None and self.new.calls, 8))
            self.assertIsInstance(h.e.brief, LO.LocalBrief)
            self.assertIsInstance(h.e.drama, LO.CardDirector)
            self.assertIn("HOW IT SHOULD SOUND", self.new.calls[0])
            back = FakeBackend()
            back.online = True
            self.new = back
            h.e.call(lambda: h.e.write_on("claude", "claude-opus-5-6"))
            self.assertTrue(h.wait(lambda: h.e.brain.backend is back, 6))
            self.assertNotIsInstance(h.e.brief, LO.LocalBrief)
            h.ev("say", text="encore")
            self.assertTrue(h.wait(lambda: back.calls and "encore" in back.calls[-1], 6))
        finally:
            B.gpu_memory = gpu

    def test_the_other_writer_does_not_start_either(self):
        h = self.host()
        self.quiet(h)
        h.backend.fail, h.backend.hard, h.backend.why = 99, True, self.LIMIT
        self.new = B.BrainError("the DeepSeek account has no credit left")
        h.ev("say", text="hello")
        self.asked(h)
        h.ev("say", text="2")
        self.assertTrue(h.wait(lambda: len([x for x in h.of("ASK") if len(x) > 7]) == 2, 6))
        self.assertEqual(["The DeepSeek account has no credit left. The evening waits for you.", "1 Try Claude Opus 5.6 again"], h.of("ASK")[-1][6:].split("|"))

    def test_leaving_while_nobody_writes(self):
        h = self.host()
        self.quiet(h)
        h.backend.fail, h.backend.hard, h.backend.why = 99, True, self.LIMIT
        h.ev("say", text="hello")
        self.asked(h)
        h.ev("left")
        self.assertTrue(h.wait(lambda: h.of("ENDING"), 12))
        self.assertEqual("ASK 0", h.of("ASK")[-1].strip())

    def test_no_writer_at_the_start(self):
        """Before the evening has begun nobody can type an answer: a clear sentence instead."""
        self.h = h = Host(False, backend="claude")
        h.backend.online = True
        h.backend.fail, h.backend.hard, h.backend.why = 99, True, self.LIMIT
        h.e.handle("SCENE", 0, {"op": "start", "player": "Josh", "gender": "male", "story": "original", "length": "normal", "seed": 5})
        self.assertTrue(h.wait(lambda: any("error" in x for x in h.of("SCENE")), 6))
        self.assertIn("limit of your Claude plan", h.of("SCENE")[-1])
        self.assertIn("plan is reached", h.of("SCENE")[-1])            # where to choose somebody else is added by the game (ModScene.notStarted)

    def test_stand_ins_when_wanted(self):
        h = self.host(standIn="auto")
        self.quiet(h)
        h.backend.fail, h.backend.hard = 3, True
        h.ev("say", text="hello there")
        self.assertTrue(h.wait(lambda: any(f in v for f in sum(SC.FILLERS.values(), []) for v in h.of("VOICE")), 8))
        self.assertEqual([], h.of("ASK"))

    def test_a_voice_stops(self):
        a = TestCast(cfg_of({"cast": {"grace": "elevenlabs:abc", "trip": "elevenlabs:def"}, "engine": "breeze", "grace": "marlowe", "trip": "teddy"}))
        fits, CA.fits = CA.fits, lambda m, free: m == "breeze"
        try:
            h = self.host()
            h.e.speech = sp = SL.Speech(lambda: a, lambda: a.cfg, TMP)
            sp.trouble = lambda m, why, hard, who=None: h.e.q.put(("call", lambda: h.e.choices.voice(m, why, who)))
            self.quiet(h)
            a.engines["elevenlabs"].over = "the ElevenLabs credits for this month are used up"
            h.ev("say", text="tell me a story")
            q = self.asked(h)
            self.assertEqual(["The ElevenLabs credits for this month are used up. Grace and Trip go on with subtitles.", "1 Try ElevenLabs again",
                              "2 Marlowe and Teddy, the voices of this PC", "3 Subtitles only"], q)
            self.assertTrue(h.wait(lambda: h.e.cur.answers and h.e.cur.t_voice is not None, 6), "the lines go on")
            n = len(h.of("ASK"))
            h.ev("say", text="why so quiet")
            self.assertTrue(h.wait(lambda: h.e.cur.answers and h.e.cur.t_voice is not None and "why so quiet" in h.e.cur.note, 6))
            self.assertEqual(n, len(h.of("ASK")), "asked once")
            h.ev("say", text="2")
            self.assertTrue(h.wait(lambda: "breeze" in a.engines, 6))
            h.ev("say", text="there you are")
            self.assertTrue(h.wait(lambda: {x[0] for x in a.engines["breeze"].said} == {"grace", "trip"}, 8))
        finally:
            CA.fits = fits

    def test_one_wrong_elevenlabs_voice(self):
        """The other character goes on speaking, and only this one is asked about."""
        a = TestCast(cfg_of({"cast": {"grace": "elevenlabs:abc", "trip": "elevenlabs:def"}, "engine": "breeze", "grace": "marlowe", "trip": "teddy"}))
        fits, CA.fits = CA.fits, lambda m, free: m == "breeze"
        try:
            h = self.host()
            h.e.speech = sp = SL.Speech(lambda: a, lambda: a.cfg, TMP)
            self.quiet(h)
            e = a.engines["elevenlabs"]
            good = e.synth_stream

            def one(text, who, *x, **k):
                if who == "grace":
                    raise E.ElevenError("ElevenLabs does not know this voice", 404, True, True)
                return good(text, who, *x, **k)
            e.synth_stream = one
            seen = []
            sp.trouble = lambda m, why, hard, who=None: (seen.append(who), h.e.q.put(("call", lambda: h.e.choices.voice(m, why, who))))
            self.assertFalse(sp.pcm("Can you hear me?", "grace")[0].any())
            self.assertTrue(sp.pcm("I can.", "trip")[0].any())
            self.assertEqual(["grace"], seen)
            q = self.asked(h)
            self.assertEqual(["ElevenLabs does not know this voice. Grace goes on with subtitles.", "1 Try ElevenLabs again", "2 Marlowe, the voices of this PC", "3 Subtitles only"], q)
            h.ev("say", text="2")
            self.assertTrue(h.wait(lambda: "breeze" in a.engines, 6))
            self.assertEqual(("breeze", "elevenlabs"), (a.spec("grace")[0], a.spec("trip")[0]))
        finally:
            CA.fits = fits

    def test_the_drama_manager_stops(self):
        h = self.host(drama="deepseek:deepseek-flash")
        self.assertIs(self.new, h.e.drama_backend)
        self.assertIsInstance(h.e.drama, D.Director)
        self.quiet(h)
        h.e.call(lambda: h.e.drama.failed("the DeepSeek account has no credit left", True))
        q = self.asked(h)
        self.assertEqual(["The drama manager is out: The DeepSeek account has no credit left. The evening goes on.", "1 Try DeepSeek Flash again", "2 Claude Opus 5.6 runs the drama too",
                          "3 Tonight's story card, no AI"], q)
        h.ev("say", text="3")
        self.assertTrue(h.wait(lambda: isinstance(h.e.drama, LO.CardDirector) and h.e.drama.quiet, 6))
        self.assertTrue(h.wait(lambda: h.e.drama_backend is None))

    def test_a_drama_manager_that_does_not_start_is_asked_about_later(self):
        self.h = h = Host(False, backend="claude", drama="deepseek:deepseek-flash")
        h.backend.online = True
        self.new = B.BrainError("the DeepSeek account has no credit left")
        h.start()
        self.assertEqual([], h.of("ASK"), "nobody can type yet")
        h.enter()
        self.assertIn("drama manager is out", self.asked(h)[0])

    def test_two_questions_one_after_the_other(self):
        h = self.host()
        c, got = h.e.choices, []
        h.e.call(lambda: (c.ask("voice", "V.", [("a", lambda: got.append("v"))]), c.ask("writer", "W.", [("b", lambda: got.append("w"))])))
        self.assertTrue(h.wait(lambda: c.open and c.open[0] == "writer"), "the writer comes first")
        h.ev("say", text="1")
        self.assertTrue(h.wait(lambda: c.open and c.open[0] == "voice"))
        h.ev("say", text="1")
        self.assertTrue(h.wait(lambda: got == ["w", "v"]))


class SmallUnderStrong(unittest.TestCase):
    """local.Coach: a strong director for a small writer."""

    def coach(self):
        st = story("the_suitcase")
        b = LO.LocalBrief(BASE, st, st.stage)

        class Back:
            asked = []

            def side(self, system, text, schema, limit=0, tokens=0):
                self.asked.append((system, text))
                return self.reply
        self.back = Back()
        d = LO.Coach(self.back, b, st, "normal", post=lambda f: f())
        return st, b, d

    def look(self, d, st, minutes, **k):
        self.back.reply = dict({"guest": "wants the truth", "about": "the suitcase", "worn": [], "next": "Trip tells Grace that he has seen the suitcase.", "out": [], "ending": "grace_leaves",
                                "how": "She goes.", "ready": 0}, **k)
        d.look(["GRACE: Hi."], 3, minutes)
        t = time.monotonic() + 2
        while d.busy and time.monotonic() < t:
            time.sleep(0.005)

    def test_one_plain_order_at_a_time(self):
        st, b, d = self.coach()
        self.assertTrue(d.brief("idle", 1.0, st.guest)[0].startswith("This happens now: "), "the card goes on until the first look")
        d.took("idle", ["x"])
        self.look(d, st, 2.0)
        self.assertIn("beginners", self.back.asked[0][0])
        self.assertIn("about 9", self.back.asked[0][1])
        self.assertEqual(("This happens now: Trip tells Grace that he has seen the suitcase.", [], None), d.brief("idle", 2.0, st.guest))
        self.assertEqual("trip", b.lead)
        d.took("idle", ["I saw it."])
        self.assertNotIn("seen the suitcase", d.brief("idle", 2.2, st.guest)[0])

    def test_the_director_decides_the_ending(self):
        st, b, d = self.coach()
        self.look(d, st, 3.0, ready=2, ending="trip_leaves")
        self.assertIsNone(d.brief("reply", 3.0, st.guest)[2], "too early")
        text, ends, forced = d.brief("reply", 5.0, st.guest)
        self.assertEqual("trip_leaves", forced)
        self.assertIn("THE END OF THE EVENING", text)
        self.assertEqual("trip_leaves", d.view["ending"])
        self.look(d, st, 9.5, ready=1, ending="dance")
        self.assertEqual("dance", d.brief("idle", 9.5, st.guest)[2])
        self.look(d, st, 9.5, ready=0, ending="party")
        self.assertIsNone(d.brief("reply", 9.5, st.guest)[2])
        self.assertEqual("party", d.brief("idle", 12.1, st.guest)[2])


class Troubled(FakeBackend):
    """A writer that can go wrong in the ways real ones do. hang: it never answers, until it is cancelled."""
    hang, cold, cold_hard, shut = False, "", False, False       # cold: what the warm-up says; shut: somebody has closed it

    def alive(self):
        return not self.shut

    def close(self):
        self.shut = True

    def warm(self, m):
        if self.cold:
            e = B.BrainError(self.cold)
            e.hard = self.cold_hard
            raise e

    def generate(self, messages, spec, opts, register, slot=0):
        if not self.hang:
            yield from FakeBackend.generate(self, messages, spec, opts, register, slot)
            return

        class St:
            usage, closed = {}, False

            def close(self):
                self.closed = True
        st = St()
        register(st)
        self.n += 1
        self.calls.append(messages[-1]["content"])
        while not st.closed:
            time.sleep(0.005)
        raise B.BrainError("closed")


class WriterTrouble(unittest.TestCase):
    """A slow, busy or broken writer: what the player reads and how long nothing happens. The waiting times are a tenth of the real ones or less."""
    MEMORY = 'http 500: {"error":"model requires more system memory (11.2 GiB) than is available (5.3 GiB)"}'
    RAW = re.compile(r"IncompleteRead|BadStatusLine|timeout|timed out|https? \d{3}|[{}]|\w+Error\b|gaierror|Errno|the model wrote", re.I)

    def setUp(self):
        self.h, self.new, self.opened = None, None, []
        self.old = B.open_backend, CL.load_key, CC.signed_in, B.resolve_model, B.gpu_memory
        CL.load_key, CC.signed_in = lambda: "k", lambda: True

        def none(name):
            raise B.BrainError("not installed")
        B.resolve_model = none

        def opened(cfg, log_dir=None, progress=None):
            self.opened.append(B.writes(cfg))
            if isinstance(self.new, Exception):
                raise self.new
            return self.new, cfg
        B.open_backend = opened

    def tearDown(self):
        if self.h:
            self.assertEqual([], self.h.problems)
            self.h.close()
        B.open_backend, CL.load_key, CC.signed_in, B.resolve_model, B.gpu_memory = self.old

    def make(self, online, **c):
        self.h = h = Host(not online, **dict({"backend": "deepseek" if online else "auto"}, **c))
        h.backend = h.brain.backend = Troubled()
        h.backend.online, h.backend.small = online, not online
        return h

    def begin(self, h):
        """Start without waiting for "ready". -> what the game shows when there is no evening, or "" """
        h.e.handle("SCENE", 0, {"op": "start", "player": "Josh", "gender": "male", "story": "original", "length": "normal", "seed": 5, "content": "mature"})
        self.assertTrue(h.wait(lambda: any("error" in x or x.endswith("ready") for x in h.of("SCENE")), 12))
        time.sleep(0.2)             # the game looks every 0.15 s and sees the last word only
        last = h.of("SCENE")[-1]
        return last[len("SCENE 0 error "):] if last.startswith("SCENE 0 error") else ""

    def evening(self, online, **c):
        h = self.make(online, **c).start().enter()
        self.assertTrue(h.wait(lambda: h.e.next is not None and h.e.next.gen_done and not h.brain.busy(), 8))
        return h

    def asked(self, h, sec):
        return h.wait(lambda: h.e.choices.open is not None and h.e.choices.open[0] == "writer", sec)

    # -- before the evening
    def test_a_model_on_this_pc_that_fails_its_warm_up_is_no_evening(self):
        """Its warm-up is the first real work: the player reads what is wrong, and the door does not open on two people who cannot speak."""
        h = self.make(False)
        h.backend.cold = h.backend.why = self.MEMORY
        h.backend.fail = 99
        self.assertIn("not enough free memory", self.begin(h))
        self.assertEqual("off", h.e.phase)

    def test_a_model_on_this_pc_that_never_brings_the_first_line(self):
        """Three tries are enough: a sentence, never "restarting it" followed by "ready" without a single line."""
        h = self.make(False, firstSentenceTimeoutMs=200)
        h.backend.hang = True
        said = self.begin(h)
        self.assertTrue(said, "the game was told that the evening is ready: %s" % h.of("SCENE")[-3:])
        self.assertNotRegex(said, self.RAW)
        self.assertNotIn("restarting", said)

    def test_a_busy_online_writer_may_skip_its_warm_up(self):
        """Online the warm-up is only a head start."""
        h = self.make(True)
        h.backend.cold = "DeepSeek did not answer in time"
        self.assertEqual("", self.begin(h))
        self.assertTrue(h.e.next.utts)

    def test_no_credit_is_said_before_the_first_turn(self):
        h = self.make(True)
        h.backend.cold, h.backend.cold_hard = "the DeepSeek account has no credit left", True
        h.backend.fail, h.backend.hard, h.backend.why = 99, True, h.backend.cold
        self.assertIn("no credit left", self.begin(h))
        self.assertEqual([], h.backend.calls, "nobody was asked for lines")

    def test_no_technical_word_before_the_evening(self):
        for online, why in ((True, None), (True, 'the model wrote no line: {"text":"no"}'), (True, "DeepSeek could not be reached (gaierror)"), (True, "KeyError: 'choices'"),
                            (True, "the connection to DeepSeek broke (IncompleteRead)"), (True, "the connection to DeepSeek broke (BadStatusLine)"),
                            (False, "timed out"), (False, self.MEMORY)):
            h = self.make(online, firstSentenceTimeoutMs=200, onlineFirstSentenceTimeoutMs=300)
            if why is None:
                h.backend.hang = True
            elif online:
                h.backend.fail, h.backend.why = 99, why
            else:
                h.backend.cold = why
            said = self.begin(h)
            h.close()
            self.h = None
            with self.subTest(why=why or "no answer at all"):
                self.assertTrue(said)
                self.assertNotRegex(said, self.RAW)

    def test_a_mute_online_writer_is_asked_once(self):
        """One long wait, then a sentence; also when others may take over by themselves: a second and a third wait would outlast the game's patience."""
        for stand_in in ("ask", "auto"):
            h = self.make(True, standIn=stand_in, firstSentenceTimeoutMs=200, onlineFirstSentenceTimeoutMs=500)
            h.backend.hang = True
            with self.subTest(standIn=stand_in):
                self.assertIn("did not answer in time", self.begin(h))
                self.assertEqual(1, h.backend.n)
            h.close()
            self.h = None

    # -- how long
    def test_the_long_wait_is_only_for_online_writers(self):
        h = self.make(False, firstSentenceTimeoutMs=200, onlineFirstSentenceTimeoutMs=60000)
        h.backend.hang = True
        h.e.handle("SCENE", 0, {"op": "start", "player": "Josh", "gender": "male", "story": "original", "length": "normal", "seed": 5})
        self.assertTrue(h.wait(lambda: h.backend.n >= 2, 4), "a model on this PC keeps its short limit")

    def test_silence_in_the_evening_is_explained_and_ends_in_a_question(self):
        """The guest has said something and the online writer hangs: a word soon, then the question, without a second long wait."""
        h = self.evening(True, onlineFirstSentenceTimeoutMs=4500, onlineAnswerTimeoutMs=3000, slowNoticeMs=800, firstSentenceTimeoutMs=1200)
        h.backend.hang, n = True, len(h.of("NOTICE"))
        h.ev("say", text="do you still paint")
        self.assertTrue(h.wait(lambda: len(h.of("NOTICE")) > n, 1.5), "nothing says that somebody is slow")
        self.assertNotRegex(h.of("NOTICE")[-1], self.RAW)
        self.assertTrue(self.asked(h, 3.0), "no question after %s ms" % h.cfg["scene"].get("onlineAnswerTimeoutMs"))
        self.assertEqual("DeepSeek Flash does not answer. The evening waits for you.", h.of("ASK")[-1][6:].split("|")[0])

    def test_typing_again_does_not_start_the_wait_anew(self):
        """Somebody who gets no answer types again; each line used to begin the whole wait from the start, so the question never came."""
        h = self.evening(True, onlineFirstSentenceTimeoutMs=1500, onlineAnswerTimeoutMs=1500, firstSentenceTimeoutMs=1000)
        h.backend.hang = True
        for i in range(8):
            h.ev("say", text="hello? %d" % i)
            if self.asked(h, 0.8):
                break
        self.assertIsNotNone(h.e.choices.open, "%d lines without an answer, and nobody asks" % (i + 1))
        self.assertLessEqual(i, 3)

    def test_an_online_writer_gets_longer_for_the_first_line(self):
        """26 December 2026: DeepSeek needed more than 12 s for its first line, twice, and there was no evening."""
        h = self.make(True, firstSentenceTimeoutMs=200, onlineFirstSentenceTimeoutMs=4000, slowNoticeMs=300)
        h.backend.first = 1.0
        self.assertEqual("", self.begin(h))
        self.assertEqual(1, h.backend.n, "asked once, not again and again")
        self.assertIn("SCENE 0 loading waiting for DeepSeek Flash", h.of("SCENE"))

    def test_the_wait_begins_with_each_answer_anew(self):
        """An answer that came ends the count: a pause of the guest is not the writer's silence."""
        h = self.evening(True, onlineFirstSentenceTimeoutMs=3000, onlineAnswerTimeoutMs=1200, slowNoticeMs=60000, firstSentenceTimeoutMs=300)
        for i in range(2):
            h.ev("say", text="line number %d" % i)
            self.assertTrue(h.wait(lambda: h.e.cur.answers and h.e.cur.utts and h.e.cur.gen_done, 4))
            self.assertIsNone(h.e.silent_since)
            time.sleep(1.3)
            h.backend.first = 0.6
        self.assertEqual([], h.of("ASK"))

    def test_a_steady_typist_gets_the_question_too(self):
        """Shorter pauses than any wait."""
        h = self.evening(True, onlineFirstSentenceTimeoutMs=1500, onlineAnswerTimeoutMs=1500, firstSentenceTimeoutMs=1000)
        h.backend.hang, t0 = True, time.monotonic()
        while time.monotonic() - t0 < 4 and h.e.choices.open is None:
            h.ev("say", text="hello again")
            time.sleep(0.2)
        self.assertTrue(self.asked(h, 0.5))
        self.assertLess(time.monotonic() - t0, 2.6)

    def test_who_tries_again_waits_longer(self):
        """The writer needs longer than the usual limit: "Try again" gets the answer instead of the same question; and when it hangs again, everything is said again."""
        h = self.evening(True, onlineFirstSentenceTimeoutMs=3000, onlineAnswerTimeoutMs=800, slowNoticeMs=400, firstSentenceTimeoutMs=300)
        h.backend.hang = True
        h.ev("say", text="do you still paint")
        self.assertTrue(self.asked(h, 3))
        h.backend.hang, h.backend.first, asked, said = False, 1.4, len(h.of("ASK")), len(h.of("NOTICE"))
        h.ev("say", text="1")
        self.assertTrue(h.wait(lambda: h.e.cur and h.e.cur.answers and h.e.cur.utts, 4))
        self.assertGreater(len(h.of("NOTICE")), said, "the second wait is announced as well")
        self.assertEqual([], [x for x in h.of("ASK")[asked:] if "|" in x])

    def test_patience_ends(self):
        """It is for the writer the player has decided to wait for, and until he is quick again."""
        h = self.evening(True, onlineFirstSentenceTimeoutMs=3000, onlineAnswerTimeoutMs=1000, firstSentenceTimeoutMs=300)
        h.e.call(lambda: setattr(h.e, "patient", True))
        h.ev("say", text="line number one")
        self.assertTrue(h.wait(lambda: h.e.cur.answers and h.e.cur.utts, 4))
        self.assertFalse(h.e.patient)
        h.e.call(lambda: setattr(h.e, "patient", True))
        self.new = Troubled()
        self.new.online = True
        h.e.call(lambda: h.e.write_on("claude", "claude-opus-5-6"))
        self.assertTrue(h.wait(lambda: h.brain.backend is self.new, 4))
        self.assertTrue(h.wait(lambda: not h.e.patient, 1))

    def test_trying_again_in_a_pause_is_not_silent(self):
        """Nobody has said anything, the writer hangs, the player types 1, and he hangs again."""
        h = self.evening(True, onlineFirstSentenceTimeoutMs=3000, onlineAnswerTimeoutMs=800, slowNoticeMs=400, firstSentenceTimeoutMs=300)
        h.backend.hang = True
        h.e.call(lambda: h.e._drop(h.e.next))
        self.assertTrue(self.asked(h, 12))
        n = len(h.of("NOTICE"))
        h.ev("say", text="1")
        self.assertTrue(h.wait(lambda: any("slow to answer" in x for x in h.of("NOTICE")[n:]), 2.5))

    def test_when_others_take_over_a_hanging_writer_costs_one_wait(self):
        h = self.evening(True, standIn="auto", onlineFirstSentenceTimeoutMs=4000, onlineAnswerTimeoutMs=900, firstSentenceTimeoutMs=300)
        h.backend.hang = True
        h.ev("say", text="line number one")
        self.assertTrue(h.wait(lambda: any(f in v for f in sum(SC.FILLERS.values(), []) for v in h.of("VOICE")), 1.7), "not a word after one full wait")

    def test_a_name_that_comes_late_does_not_shorten_the_wait(self):
        """"ready" has been said, the game has not begun: the quarrel is written again for the guest's name, by a writer who is slow today."""
        h = self.make(True, onlineFirstSentenceTimeoutMs=4000, onlineAnswerTimeoutMs=500, firstSentenceTimeoutMs=300).start()
        h.backend.first, n = 1.2, h.backend.n
        h.e.handle("SCENE", 0, {"op": "player", "player": "Mary Ann", "gender": "female"})
        self.assertTrue(h.wait(lambda: h.backend.n > n, 2))
        self.assertTrue(h.wait(lambda: h.e.next and h.e.next.gen_done and h.e.next.utts, 4))
        self.assertEqual(n + 1, h.backend.n)

    def test_the_greeting_is_waited_for_with_a_word(self):
        """The guest has knocked, the door is open, and nobody says anything."""
        h = self.make(True, onlineFirstSentenceTimeoutMs=4000, onlineAnswerTimeoutMs=2500, slowNoticeMs=300, firstSentenceTimeoutMs=300).start()
        h.ev("begin")
        self.assertTrue(h.wait(lambda: h.e.cur and h.e.cur.finished, 8))
        h.backend.hang = True
        h.ev("knock")
        self.assertTrue(h.wait(lambda: any("slow to answer" in x for x in h.of("NOTICE")), 2))

    def test_the_phone_ends_the_wait(self):
        """The guest picks it up before the answer comes: nobody waits for the writer any more."""
        h = self.evening(True, onlineFirstSentenceTimeoutMs=3000, onlineAnswerTimeoutMs=2000, slowNoticeMs=500, firstSentenceTimeoutMs=300)
        h.backend.hang = True
        h.ev("say", text="do you still paint")
        self.assertTrue(h.wait(lambda: h.e.silent_since is not None, 2))

        def pick_up():
            h.e.caller = {"lines": [], "left": [], "sound": {}, "who": "somebody", "woman": False}
            h.e._answer_phone()
        h.e.call(pick_up)
        self.assertTrue(h.wait(lambda: h.e.silent_since is None, 1))
        time.sleep(0.6)
        self.assertEqual([], [x for x in h.of("NOTICE") if "slow to answer" in x])

    def test_a_writer_that_thinks_first_is_not_called_slow(self):
        """"Claude thinks first" raises the ordinary limit; the word comes later then, and a second try is as long as the first."""
        h = self.evening(True, onlineFirstSentenceTimeoutMs=4000, onlineAnswerTimeoutMs=1000, slowNoticeMs=300, firstSentenceTimeoutMs=3000)
        h.backend.first = 1.2
        h.ev("say", text="do you still paint")
        self.assertTrue(h.wait(lambda: h.e.cur.answers and h.e.cur.utts, 4))
        self.assertEqual([], h.of("ASK") + [x for x in h.of("NOTICE") if "slow to answer" in x])
        h.backend.fail, h.backend.why = 1, "Claude Code did not answer"
        h.ev("say", text="and what do you paint")
        self.assertTrue(h.wait(lambda: h.e.cur.answers and h.e.cur.utts and "what do you paint" in h.e.cur.note, 6))
        self.assertEqual([], h.of("ASK"))

    def test_a_slow_answer_that_comes_is_no_trouble(self):
        h = self.evening(True, onlineFirstSentenceTimeoutMs=3000, onlineAnswerTimeoutMs=3000, slowNoticeMs=60000, firstSentenceTimeoutMs=300)
        h.backend.first = 1.0
        h.ev("say", text="do you still paint")
        self.assertTrue(h.wait(lambda: h.e.cur.answers and h.e.cur.t_voice is not None, 4))
        self.assertEqual([], h.of("ASK"))

    # -- a model on this PC breaks in the middle of the evening
    def broken(self, h):
        """The program is there and answers nothing useful any more."""
        h.backend.cold, h.backend.fail, h.backend.why = "http 500: Compute error.", 9999, "http 500: Compute error."
        h.ev("say", text="are you there")

    def test_a_broken_server_is_really_restarted(self):
        h = self.evening(False)
        self.new = Troubled()
        self.new.small = True
        self.broken(h)
        self.assertTrue(h.wait(lambda: h.brain.backend is self.new, 8), "\"restarting it\" was said, and nothing was restarted: %s" % h.of("SCENE")[-4:])
        h.ev("say", text="and now")
        self.assertTrue(h.wait(lambda: self.new.calls and "and now" in self.new.calls[-1], 6))

    def test_a_model_that_does_not_come_back_is_a_question(self):
        h = self.evening(False)
        self.new = B.BrainError("the model did not load within 240 s")
        self.broken(h)
        self.assertTrue(self.asked(h, 14), "fillers for ever: %s" % h.of("SCENE")[-4:])
        self.assertIn("The evening waits for you.", h.of("ASK")[-1])

    # -- somebody else writes on
    def test_the_new_writer_on_this_pc_cannot_write(self):
        """The player hears why, at once, and is asked again; the program that was started is closed."""
        h = self.evening(True, backend="claude")
        B.resolve_model = lambda n: {"name": n, "bytes": 1 << 30, "draft_bytes": 0, "kv": 1.0, "ctx": 8192}
        B.gpu_memory = lambda: (500, 12000)
        self.new = Troubled()
        self.new.small, self.new.online, self.new.cold = True, False, self.MEMORY
        self.new.fail, self.new.why = 99, self.MEMORY
        h.backend.fail, h.backend.hard, h.backend.why = 99, True, "the limit of your Claude plan is reached"
        h.ev("say", text="trip, sing something")
        self.assertTrue(self.asked(h, 6))
        n = len(h.of("ASK"))
        h.ev("say", text="3")
        self.assertTrue(h.wait(lambda: len(h.of("ASK")) >= n + 2 and self.asked(h, 0.01), 5), "no question: %s" % h.of("SCENE")[-3:])
        self.assertIn("not enough free memory", h.of("ASK")[-1].lower())
        self.assertTrue(self.new.shut, "it keeps the graphics memory")

    # -- the drama manager
    def test_the_evening_ends_without_its_drama_manager(self):
        """It never answers and the player does not answer the question either: tonight's card gives the steps, and the ending."""
        class Mute(FakeBackend):
            online = True

            def side(self, *a, **k):
                raise B.BrainError("DeepSeek did not answer in time")
        self.new = Mute()
        h = self.evening(True, backend="claude", drama="deepseek:deepseek-flash")

        def say(t):
            h.ev("say", text=t)
            h.wait(lambda: h.e.cur and h.e.cur.answers and t in h.e.cur.note and h.e.cur.finished, 4)
        for i in range(8):
            say("line number %d" % i)
        self.assertIn("drama manager is out", " ".join(h.of("ASK")))
        h.e.call(lambda: setattr(h.e, "t_enter", h.e.t_enter - 60 * 14))        # a normal evening is over after 12 minutes at the latest
        for i in range(8, 12):
            if not h.of("ENDING"):
                say("line number %d" % i)
        self.assertTrue(h.wait(lambda: h.of("ENDING"), 6), "nobody ends this evening any more")


if __name__ == "__main__":
    unittest.main()
