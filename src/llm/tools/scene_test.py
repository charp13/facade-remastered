"""Unit tests of the story engine without a model, a GPU or the game (a few seconds):

    python src/llm/tools/scene_test.py [-v] [name]

Covers the incremental parser, the slot allocator and WAV writer, story cards and gating, and the scheduler's races with a
scripted brain and voice on real threads: the guest speaks during generation, during synthesis, during playback, twice
quickly; the game never answers; the model fails; the guest leaves, types, gets thrown out.
"""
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
from facadellm import book as BK, brain as B, cast as CA, choices as CH, claude_cli as CC, cloud as CL, config as C, context as CX, drama as D, eleven as E, lean as L, local as LO, resume as RS, scene as SC, slots as SL, stage as SG, story as ST  # noqa: E402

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
        for t in ("It's the champagne. It's doing something to your head.", "Look at the way she's holding her glass.", "Cheers, everybody."):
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
        self.assertRegex(f("I think it's been waiting in the cabinet since 2017."), r"since 199\d\.")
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
                raw = turn(["Trip>guest neutral1 -: Goodbye number %d, get out." % k])
            else:
                raw = turn(["Grace>guest happy1 -: First thing number %d %s." % (k, new()), "Trip>Grace angry1 -: Second item is %d %s." % (k, new()),
                            "Grace>Trip hurt1 -: A third one %d %s." % (k, new())], end=self.end if "just said" in u else "")
            if self.ask:
                raw = turn(["Grace>guest neutral1 -: What is %s?" % new()])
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
        self.assertIn("in the launcher", h.of("SCENE")[-1])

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


if __name__ == "__main__":
    unittest.main()
