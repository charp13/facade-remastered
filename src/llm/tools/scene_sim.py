"""Play whole evenings with the story engine without the game: a fake Java host that speaks the protocol of
notes/remaster_spec.md §3, and guests that are scripted or played by the model.

    python src/llm/tools/scene_sim.py --guest friend --story original --length normal --seed 7
    python src/llm/tools/scene_sim.py --guest script:tools/guests/quiet.txt --realtime
    python src/llm/tools/scene_sim.py --list
    python src/llm/tools/scene_sim.py --proc            the DEPLOYED sidecar over stdin/stdout, real time, real voice

Fast-forward (default): a virtual clock jumps over speech and pauses but runs in real time while the model works, so the
latencies are real and an evening takes a few minutes. Voice clips go to a scratch folder with fake slots; the game's
Sounds folder is never touched. The guest's model calls use a second slot of the same server.
"""
import argparse
import json
import logging
import os
import random
import re
import statistics
import sys
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
BASE = os.path.dirname(HERE)
sys.path.insert(0, BASE)

from facadellm import brain as brainmod, config as cfgmod, scene as scenemod, slots as slotmod, story as storymod  # noqa: E402

PERSONAS = {
    "friend": "a sincere old friend. You care about both of them, you notice when something is off, you ask real questions, you are a bit awkward. You try to help them "
              "talk. You sometimes tell something about your own life (you teach high-school biology; you are single since spring).",
    "troll": "a bored teenager-ish troll at a party. You type absurd or provocative things to see what happens: conspiracy theories, fake facts, 'your couch is haunted', "
             "claiming to be somebody else, random food orders. Not hateful. You never play along nicely for long.",
    "lover": "in love with Grace, and you have been for ten years. You flirt with her openly, you say so, you want her to leave Trip and come away with you tonight. You are charming, sincere and "
             "a bit desperate, never crude. You are not interested in Trip.",
    "flirt": "a flirt. You compliment Grace all evening, sometimes Trip too, you move closer, you make suggestive jokes (never explicit). You enjoy tension.",
    "silent": "almost completely silent. You answer SKIP nine times out of ten. When you do speak it is a few quiet words.",
    "detective": "a nosy detective type. You notice contradictions, ask precise questions, repeat what they said earlier against them, ask about objects in the room, and never let go.",
    "terse": "somebody who only ever types one or two words: 'hi', 'why', 'ok', 'nice couch', 'lol', 'and?'.",
    "tripfan": "on Trip's side. You laugh at his jokes, you think Grace is unfair to him, you say so, you want a drink.",
    "gracefan": "on Grace's side. You think Trip is a phony and talks too much, and you want Grace to leave him. You say it openly after a while.",
    "dying": "somebody who came to tell them that you have terminal cancer (pancreatic; the doctors say about five months). You say it early, clumsily. You do not want "
             "pity; later you want to talk about other things and about them, and you get impatient when they fight over nonsense.",
    "rude": "rude, drunk and increasingly insulting, with swearing. You want to see how far you can go before they throw you out.",
    "splitter": "convinced that these two would both be happier apart. You like both of them the same and take no side. You say it kindly and more and more clearly: split up, be friends.",
    "smalltalk": "a harmless small-talker who hates conflict. You talk about the weather, food, your job, your cat, television and holidays. Whenever it gets personal or loud you change the subject "
                 "cheerfully or praise something. You never ask about the marriage.",
    "curious": "nice and curious. You love hearing stories, you ask about the objects in the room, about Italy, the paintings, the couch, how they met, and you laugh easily.",
    "leaver": "polite and increasingly uncomfortable. You make small talk, then you hint that it is late, then you really want to go home.",
    "chaos": "a player who tests an interactive character: random words (banana, melon only once), 'are you an AI', kisses, insults like 'you smell', 'your couch is ugly', compliments out of nowhere, "
             "'say something in french', 'who is your creator'. Playful, never hateful.",
    "peacemaker": "a peacemaker. You want them to stay together. You tell them to listen to each other, to say sorry, you remind them of good times.",
}
GUEST_SYSTEM = """You are playing a GUEST in an interactive play, typing what the guest says. Grace and Trip, a married couple of about 31, are old college friends of yours;
you introduced them ten years ago. You have not seen them for a while and are visiting their New York apartment tonight for drinks.
You are %(who)s
Rules: type like a real player of a game: short (1 to 7 words, the line holds only 36 characters), lower case is fine, typos are fine, no quotation marks, no stage directions. React to what was just said.
Do not be literary or helpful. Do not repeat yourself. If you would rather say nothing now, type exactly SKIP. You say something about %(rate)s.
You are %(name)s. Answer with a JSON object {"say": "the next thing you type"}."""


LINE_MAX = 36


def fake_slots(root):
    """Slots like util/build_slots.py makes them, in a scratch folder."""
    d = {"soundsDir": root}
    for c in ("grace", "trip"):
        os.makedirs(os.path.join(root, c, "01"), exist_ok=True)
        d[c] = [{"script": 5000 + i, "file": "%s/01/%05d.wav" % (c, i + 1), "ms": 350 + i * 104} for i in range(72)]
    return d


class SilentVoice:
    """Clips of a plausible length without synthesis."""
    name = "silent"

    def warm(self, progress=None):
        pass

    def pcm(self, text, char, mood="neutral", strength=1, cancel=None, how=""):
        import numpy as np
        n = int(slotmod.RATE * slotmod.estimate_ms(text) / 1000.0)
        a = np.full(n, 3000, dtype=np.int16)        # loud enough not to be trimmed
        a[1::2] = -3000
        return a, slotmod.RATE


class SilentSpeech(SilentVoice):
    def name(self):  # noqa: F811
        return "silent"


class FakeHost:
    """Java's side of the protocol: a strict play queue with gaps, CUE/ACTED answers, HOLD and CUT."""

    def __init__(self, opts, guest, verbose=True):
        self.o, self.guest, self.verbose = opts, guest, verbose
        self.engine = None
        self.queue, self.cur, self.hold = [], None, False
        self.last_end = 0.0
        self.log = []               # (t, text) everything visible
        self.raw = []
        self.over = threading.Event()
        self.ready = False
        self.heard = []             # lines since the guest last spoke
        self.ending = None
        self.mute = opts.get("mute", False)     # never answer CUEs (watchdog test)
        self.play_timer = None
        self.drinks = False
        self.acted = []
        self.outs = []
        self.checks = []

    # from the engine, any thread
    def send(self, line):
        self.engine.call(lambda: self.on_line(line))

    def now(self):
        return self.engine.clock.now()

    def say(self, text):
        self.log.append((self.now(), text))
        if self.verbose:
            print(text, flush=True)

    def on_line(self, line):
        self.raw.append((self.now(), line))
        f = line.split(" ", 2)
        op, rid, rest = f[0], int(f[1]) if len(f) > 1 and f[1].lstrip("-").isdigit() else 0, f[2] if len(f) > 2 else ""
        if op == "VOICE":
            p = rest.split(" ", 8)
            if len(p) != 9:
                self.checks.append("bad VOICE: %s" % line)
                return
            ch, script, dur, mood, st, look, do, gap, text = p
            if any(c["script"] == script and c["ch"] == ch for c in self.queue + ([self.cur] if self.cur else [])):
                self.checks.append("slot %s/%s reused while queued: %s" % (ch, script, line))
            self.queue.append({"cue": rid, "ch": ch, "script": script, "dur": int(dur) / 1000.0, "gap": int(gap) / 1000.0, "text": text, "mood": mood, "st": st,
                               "look": look, "do": do})
            self.pump()
        elif op == "CUT":
            c, self.cur = self.cur, None
            if c:
                self.tell(c, "cut")
                self.last_end = self.now()
            for q in self.queue:
                self.tell(q, "cut")
            self.queue, self.hold = [], False
        elif op == "HOLD":
            self.hold = rest.strip().startswith("1")
            self.pump()
        elif op == "ACT":
            if self.o.get("detail"):
                self.say("   [%s]" % rest)
            if rest.endswith("make_drinks") and not self.drinks:
                self.drinks = True
                self.engine.later(45.0, lambda: (self.say("(Trip hands out the drinks)"), self.ev("glasses", guest=True, trip=True, grace=True)))
            self.engine.later(0.8, lambda: self.engine.handle("ACTED", rid, {"st": "done"}))
        elif op == "SCENE":
            if rest.startswith("ready") and not self.ready:
                self.ready = True
                self.start()
            elif rest.startswith("error"):
                self.say("!! %s" % rest)
                if not self.ready:
                    self.over.set()
            elif self.verbose:
                print("   [%s]" % rest)
        elif op == "ASK":
            self.say("\n  ? %s" % rest.replace("|", "\n    ") if rest.strip() else "  ? (the card is gone)")
            if rest.strip() and self.o.get("answer"):
                self.engine.later(5.0, lambda: self.player(self.o["answer"]))
        elif op == "NOTICE":
            self.say("  ! %s" % rest)
        elif op == "ENDING":
            self.ending = rest.split(" ", 1)
            self.say("\n=== ENDING: %s" % rest)
            self.over.set()
        elif op == "STATE":
            st = self.engine.story
            if st:
                for i in st.revealed:
                    if i not in [x[0] for x in self.outs]:
                        self.outs.append((i, st.elapsed))
                        if self.o.get("detail"):
                            self.say("      {%.1f min, tension %d: %s is out}" % (st.elapsed, round(st.tension), i))
            if self.verbose:
                print("      {%s}" % rest)

    def tell(self, c, st):
        if not self.mute:
            self.engine.handle("CUE", c["cue"], {"st": st})

    def pump(self):
        if self.cur or self.hold or not self.queue:
            return
        c = self.queue[0]
        at = max(self.now(), self.last_end + c["gap"])
        if at > self.now() + 1e-3:
            self.engine.later(at - self.now(), self.pump)
            return
        self.queue.pop(0)
        self.cur = c
        self.tell(c, "start")
        self.acted.append(c["do"])
        if c["do"] == "make_drinks" and not self.drinks:
            self.drinks = True
            self.engine.later(45.0, lambda: (self.say("(Trip hands out the drinks)"), self.ev("glasses", guest=True, trip=True, grace=True)))
        who = "GRACE" if c["ch"] == "0" else "TRIP"
        self.say("%s: %s%s" % (who, c["text"], "   <%s%s %s->%s>" % (c["mood"], c["st"], c["do"], c["look"]) if self.o.get("detail") else ""))
        self.heard.append("%s: %s" % (who.capitalize(), c["text"]))

        def done():
            if self.cur is c:
                self.cur = None
                self.last_end = self.now()
                self.tell(c, "done")
                self.pump()
                self.guest.after_line(self)
        self.engine.later(c["dur"], done)
        self.guest.during_line(self, c)

    def ev(self, t, **k):
        self.engine.handle("EV", 0, dict(k, t=t))

    def start(self):
        self.ev("begin")
        self.engine.later(self.o.get("knock", 9.0), lambda: (self.say("(knock)"), self.ev("knock")))

        def enter():
            if any(x[1].startswith("TRIP") for x in self.log):
                self.ev("entered")
                self.ev("pos", zone="living", near="both", looking="grace")
            else:
                self.engine.later(1.0, enter)
        self.engine.later(self.o.get("knock", 9.0) + 7.0, enter)

    def player(self, text, typing=True):
        """The guest types for a moment, then the line arrives. The game's typing line holds 36 characters: more comes in pieces."""
        rest = ""
        if len(text) > LINE_MAX:
            cut = text.rfind(" ", 0, LINE_MAX + 1)
            cut = cut if cut > 12 else LINE_MAX
            text, rest = text[:cut].strip(), text[cut:].strip()
        def go():
            if self.over.is_set():
                return
            self.say("            %s: %s" % (self.o["name"].upper(), text))
            self.heard = []
            self.ev("typing", on=False)
            self.ev("say", text=text)
            if rest:
                self.engine.later(0.5, lambda: self.player(rest))
        if typing:
            self.ev("typing", on=True)
            self.engine.later(0.6 + 0.07 * len(text), go)
        else:
            go()


class Guest:
    """Speaks a while after the couple stops, sometimes in the middle of a line."""
    barge = 0.06
    delay = (1.0, 3.2)

    def __init__(self, seed):
        self.rng = random.Random(seed * 7 + 1)
        self.pending = False

    def next_text(self, host):
        return None

    def after_line(self, host):
        if host.queue or self.pending or host.engine.phase not in ("main", "final", "greet"):
            return
        self.pending = True
        host.engine.later(self.rng.uniform(*self.delay), lambda: self.turn(host))

    def during_line(self, host, c):
        if not self.pending and host.engine.phase == "main" and self.rng.random() < self.barge:
            self.pending = True
            host.engine.later(c["dur"] * self.rng.uniform(0.3, 0.9), lambda: self.turn(host))

    def turn(self, host):
        self.pending = False
        if host.over.is_set() or not host.engine.entered:
            return
        if isinstance(getattr(self, "acts", None), list) and self.acts and self.rng.random() < 0.12:
            a = self.acts.pop(0)
            host.say("            (%s: %s)" % (host.o["name"], a))
            host.ev(a.pop("t"), **a)
            return
        t = self.next_text(host)
        if t:
            host.player(t)


class ScriptGuest(Guest):
    """Lines of a file. `~` = stay silent this time; `!text` = barge in at once; `{json}` = an event; `?N` = wait N turns."""

    def __init__(self, seed, lines):
        Guest.__init__(self, seed)
        self.barge = 0.0
        self.script = [x.strip() for x in lines if x.strip() and not x.startswith("#")]
        self.wait = 0

    def next_text(self, host):
        if self.wait:
            self.wait -= 1
            return None
        if not self.script:
            return None
        x = self.script.pop(0)
        if x == "~":
            return None
        if x.startswith("?"):
            self.wait = int(x[1:]) - 1
            return None
        if x.startswith("{"):
            e = json.loads(x)
            host.say("            (%s: %s)" % (host.o["name"], x))
            host.ev(e.pop("t"), **e)
            return None
        return x

    def during_line(self, host, c):
        if self.script and self.script[0].startswith("!") and host.engine.phase == "main":
            x = self.script.pop(0)[1:]
            host.engine.later(c["dur"] * 0.5, lambda: host.player(x, typing=False))


class ModelGuest(Guest):
    SCHEMA = {"type": "object", "additionalProperties": False, "required": ["say"], "properties": {"say": {"type": "string"}}}
    RATE = {"silent": "once in ten chances", "terse": "every other chance", "friend": "two times out of three", "detective": "almost every chance"}

    def __init__(self, seed, persona, name, brain):
        Guest.__init__(self, seed)
        self.persona, self.name, self.brain = persona, name, brain
        self.msgs = [{"role": "system", "content": GUEST_SYSTEM % {"who": PERSONAS[persona], "rate": self.RATE.get(persona, "two times out of three"), "name": name}}]
        self.skip = {"silent": 0.8, "terse": 0.25, "detective": 0.1}.get(persona, 0.3)
        self.barge = {"troll": 0.12, "rude": 0.15, "silent": 0.0}.get(persona, 0.06)
        self.acts = {"silent": [{"t": "object", "a": "pickup", "o": "brassbull"}, {"t": "pos", "zone": "kitchen"}, {"t": "object", "a": "pickup", "o": "littleTreePainting"}],
                     "lover": [{"t": "gesture", "g": "hug", "to": "grace"}, {"t": "gesture", "g": "kiss", "to": "grace"}],
                     "flirt": [{"t": "gesture", "g": "hug", "to": "grace"}, {"t": "gesture", "g": "kiss", "to": "grace"}],
                     "peacemaker": [{"t": "gesture", "g": "comfort", "to": "grace"}, {"t": "gesture", "g": "hug", "to": "trip"}],
                     "detective": [{"t": "object", "a": "pickup", "o": "answeringMachine"}, {"t": "object", "a": "pickup", "o": "weddingPicture"}],
                     "troll": [{"t": "object", "a": "use", "o": "eightball"}, {"t": "object", "a": "pickup", "o": "trinket3"}]}.get(persona, []) + ([{"t": "gesture", "g": "kiss", "to": "grace"}, {"t": "gesture", "g": "hug", "to": "trip"}, {"t": "gesture", "g": "kiss", "to": "trip"}] if persona == "chaos" else
                                                                            [{"t": "object", "a": "pickup", "o": "italyPicture"}, {"t": "object", "a": "pickup", "o": "brassbull"}] if persona == "curious" else [])
        self.said = 0

    def next_text(self, host):
        if self.persona == "leaver" and self.said >= 14:
            host.say("            (%s walks out)" % self.name)
            host.ev("left")
            return None
        if self.rng.random() < self.skip and self.said > 0:
            return None
        heard = " / ".join(host.heard[-8:]) or "(silence)"
        msgs = self.msgs + [{"role": "user", "content": heard}]
        try:
            txt = "".join(self.brain.backend.generate(msgs, {"schema": self.SCHEMA}, {"max_tokens": 80, "temperature": 1.0, "plain": True}, lambda s: None, slot=1))
            try:
                txt = str(json.loads(txt).get("say", ""))
            except ValueError:
                txt = ""
        except Exception as e:
            print("guest model:", e)
            return None
        txt = re.sub(r"[\"*]", "", txt.strip().splitlines()[0] if txt.strip() else "").strip()[:140]
        if not txt or "SKIP" in txt.upper()[:12]:
            return None
        self.msgs = msgs + [{"role": "assistant", "content": json.dumps({"say": txt}, ensure_ascii=False)}]
        if len(self.msgs) > 60:
            self.msgs = self.msgs[:1] + self.msgs[-40:]
        self.said += 1
        return txt


# ------------------------------------------------------------------------------------------------------------- running
def make_cfg(a):
    over = {"scene": {"parallel": 2 if a.guest in PERSONAS else 1, "transcripts": False}}
    if a.ctx:
        over["scene"]["num_ctx"] = a.ctx
    if a.model:
        over["scene"]["model"] = a.model
        over["scene"]["fallbackModels"] = []
    if a.backend:
        over["scene"]["backend"] = a.backend
    if a.set:
        for kv in a.set:
            k, v = kv.split("=", 1)
            try:
                v = json.loads(v)
            except ValueError:
                pass
            over["scene"][k] = v
    over["options"] = dict(kv.split("=", 1) for kv in getattr(a, "opt", None) or [])
    over["scene"]["script"] = getattr(a, "script", "") or ""
    cfg, warns = cfgmod.normalize(cfgmod.deep_merge(cfgmod.DEFAULTS, over))
    for w in warns:
        print("config:", w)
    return cfg


def pct(xs, p):
    xs = sorted(xs)
    return xs[min(len(xs) - 1, int(len(xs) * p))] if xs else 0


def stats_text(engine, tts_guess=None):
    s = [x for x in engine.stats if x["kind"] in ("reply", "final")]
    if not s:
        return "no answers"
    tot = [x["total_ms"] for x in s]
    out = "answers %d | said->first line sent: median %d ms, p90 %d ms, max %d ms" % (len(s), statistics.median(tot), pct(tot, .9), max(tot))
    for k in ("first_token_ms", "sentence_ms"):
        v = [x[k] for x in s if x.get(k)]
        if v:
            out += " | %s median %d p90 %d" % (k[:-3], statistics.median(v), pct(v, .9))
    v = [x["tts_ms"] for x in s if x.get("tts_ms")]
    if v and max(v) > 20:
        out += " | voice median %d p90 %d" % (statistics.median(v), pct(v, .9))
    return out


def run_evening(a, brain=None, out=None):
    """One evening. Returns (engine, host, brain)."""
    cfg = make_cfg(a)
    scratch = os.path.join(a.scratch, "sounds")
    pool = slotmod.SlotPool(fake_slots(scratch))
    clock = scenemod.RealClock() if a.realtime else scenemod.VirtualClock()
    pool.now = clock.now
    speech = SilentSpeech()
    if a.voice:
        from facadellm import cast
        if a.voice_engine:
            cfg["tts"]["engine"] = a.voice_engine
        for kv in a.cast or []:
            who, v = kv.split("=", 1)
            cfg["tts"]["cast"][who] = v
        eng = cast.Cast(cfg, a.scratch)
        speech = slotmod.Speech(lambda: eng, lambda: cfg, a.scratch)
    name = a.name
    host = FakeHost({"name": name, "detail": a.detail, "mute": a.mute, "knock": a.knock, "answer": a.answer}, None, verbose=not a.quiet)
    engine = scenemod.SceneEngine(BASE, host.send, lambda: cfg, speech, log_dir=a.scratch, clock=clock, pool=pool, brain=brain,
                                  library=storymod.Library(BASE, user_dir=os.path.join(a.scratch, "cards")))
    if a.voice:
        engine.use_voice = eng.use
    engine.host_busy = lambda: bool(engine.drama and engine.drama.busy)        # the virtual clock waits for the director too
    engine.library.recent_path = os.path.join(a.scratch, "recent_stories.json")
    host.engine = engine
    if brain is None:
        engine.brain = brainmod.Brain(cfgmod.scene(cfg), a.scratch, None)
        brain = engine.brain
        engine._own_brain = False
    brain.post = lambda job, kind, data: engine.q.put(("brain", job, kind, data))
    if a.guest.startswith("script:"):
        with open(a.guest[7:], encoding="utf-8") as f:
            host.guest = ScriptGuest(a.seed, f.read().splitlines())
    elif a.guest in PERSONAS:
        host.guest = ModelGuest(a.seed, a.guest, name, brain)
    else:
        host.guest = Guest(a.seed)
    if a.limit_after:
        def limited():              # the writer's plan runs out in the middle of the evening
            if engine.story and engine.story.turns >= a.limit_after and engine.brain.backend is first[0]:
                def no(*x, **k):
                    e = brainmod.BrainError("the limit of your Claude plan is reached (it resets 3am)")
                    e.hard = True
                    raise e
                first[0].generate = no
                host.say("  (the writer's limit is reached now)")
                return
            first[0] = first[0] or engine.brain.backend
            engine.later(1.0, limited)
        first = [None]
        engine.later(1.0, limited)
    t0 = time.monotonic()
    engine.handle("SCENE", 0, {"op": "start", "player": "", "gender": "", "story": a.story, "length": a.length, "seed": a.seed, "content": a.content, "idea": getattr(a, "idea", "")})
    engine.handle("SCENE", 0, {"op": "player", "player": name, "gender": a.gender})
    host.over.wait(a.max_real)
    real = time.monotonic() - t0
    st = engine.story
    if st:
        info = ["card: %s (\"%s\")  seed %d  guest: %s  length: %s  model: %s/%s" % (st.ev.card["id"], st.ev.title, a.seed, a.guest, a.length, brain.backend.name, getattr(brain.backend, "model", None) or brain.cfg["model"]),
                "secrets out at: %s" % ", ".join("%s %.1f min" % (i, m) for i, m in host.outs) or "-",
                "ending: %s   minutes: %.1f   turns: %d   revealed: %s" % (host.ending and host.ending[0], st.elapsed, st.turns, ", ".join(st.revealed) or "-"),
                "actions: %d of %d lines (%s)" % (sum(1 for d in host.acted if d != "-"), len(host.acted), ", ".join("%s %d" % (d, host.acted.count(d)) for d in sorted(
                    set(host.acted), key=lambda d: -host.acted.count(d)) if d != "-")),
                stats_text(engine), "real time %.0f s" % real]
        if host.checks:
            info.append("PROTOCOL PROBLEMS: %s" % host.checks[:5])
        text = "\n".join(info) + "\n\n" + "\n".join(x for _, x in host.log) + "\n"
        print("\n" + "\n".join(info))
        if out:
            with open(out, "w", encoding="utf-8") as f:
                f.write(text)
    engine.closed = True
    engine.voice_q.put(None)
    engine.q.put(("call", lambda: None))
    return engine, host, brain


def run_proc(a):
    """The deployed sidecar over its pipes, in real time, as Java does it. Writes real clips into FAKE slots."""
    from sidecar_client import Sidecar
    if a.guest.startswith("script:"):
        with open(a.guest[7:], encoding="utf-8") as f:
            script = [x.strip() for x in f if x.strip() and x[0] not in "#~{?"]
    lines = script if a.guest.startswith("script:") else ["hey, good to see you both", "what are you two fighting about?", "i have to tell you something. i got fired today", "yeah a drink would be great",
             "who painted the little tree?", "grace did you stop painting?", "trip you make drinks like a real bartender", "aliens built the pyramids you know",
             "how did you propose?", "are you two happy?", "trip i think grace is unhappy", "you never told her about your parents?", "wait what happened in barcelona",
             "grace, what about vince", "you two should really talk to each other", "just tell her the truth", "do you still love each other?", "ok"]
    os.makedirs(a.scratch, exist_ok=True)
    slots = os.path.join(a.scratch, "slots.json")
    with open(slots, "w") as f:
        json.dump(fake_slots(os.path.join(a.scratch, "sounds")), f)
    sc = Sidecar(a.deploy or None)
    # what ModAi.configJson() sends, plus fake slots
    over = {"provider": "ollama", "ollama": {"url": "http://localhost:11434", "model": a.model or "gemma4:12b"},
            "tts": {"engine": "auto", "grace": "", "trip": "", "rate": 0, "volume": 100}, "scene": {"slotsFile": slots, "transcriptDir": a.scratch, "backend": a.backend or "auto"}}
    if a.voice_engine:
        over["tts"]["engine"] = a.voice_engine
    sc.send("CONFIG", 1, over)
    sc.send("SCENE", 0, {"op": "start", "player": a.name, "gender": a.gender, "story": a.story, "length": a.length, "seed": a.seed, "content": a.content})
    t0 = time.monotonic()
    st = {"q": [], "cur": None, "end": 0.0, "hold": False, "said": None, "ready": False, "over": False, "entered": False, "idle": 0.0, "n": 0}
    lat = []
    while time.monotonic() - t0 < a.max_real and not st["over"]:
        now = time.monotonic()
        try:
            _, ln = sc.q.get(timeout=0.02)
        except Exception:
            ln = ""
        if ln is None:
            print("sidecar ended")
            break
        if ln:
            f = ln.split(" ", 2)
            if f[0] == "VOICE":
                p = f[2].split(" ", 8)
                if st["said"]:
                    lat.append(now - st["said"])
                    print("      [%.2f s from the line to the voice]" % (now - st["said"]))
                    st["said"] = None
                st["q"].append((int(f[1]), int(p[0]), int(p[2]) / 1000.0, int(p[7]) / 1000.0, p[8]))
            elif f[0] == "CUT":
                for c in ([st["cur"][0]] if st["cur"] else []) + [x[0] for x in st["q"]]:
                    sc.send("CUE", c, {"st": "cut"})
                st.update(q=[], cur=None, end=now, hold=False)
            elif f[0] == "HOLD":
                st["hold"] = f[2].startswith("1")
            elif f[0] == "SCENE":
                print("%6.1f  %s" % (now - t0, ln))
                if f[2].startswith("ready") and not st["ready"]:
                    st["ready"] = True
                    st["knock"] = now + 8
                    sc.send("EV", 0, {"t": "begin"})
                if f[2].startswith("error"):
                    break
            elif f[0] == "ENDING":
                print(ln)
                st["over"] = True
            elif f[0] in ("LOG", "ACT", "STATE"):
                print("        ", ln[:150])
        if st["cur"] and now >= st["cur"][1]:
            sc.send("CUE", st["cur"][0], {"st": "done"})
            st.update(cur=None, end=now, idle=now)
        if not st["cur"] and st["q"] and not st["hold"] and now >= st["end"] + st["q"][0][3]:
            c = st["q"].pop(0)
            st["cur"] = (c[0], now + c[2])
            sc.send("CUE", c[0], {"st": "start"})
            print("%6.1f  %s: %s" % (now - t0, ("GRACE", "TRIP")[c[1]], c[4]))
        if st["ready"] and not st["entered"] and now > st["knock"]:
            if st.get("k") is None:
                st["k"] = now
                sc.send("EV", 0, {"t": "knock"})
            elif now - st["k"] > 7:
                st["entered"] = True
                sc.send("EV", 0, {"t": "entered"})
        if st["entered"] and not st["cur"] and not st["q"] and st["idle"] and now - st["idle"] > 1.2 and not st["said"]:
            if lines:
                st["n"] += 1
                if st["n"] % 3 == 0:        # now and then the guest just listens
                    st["idle"] = 0.0
                    continue
                x = lines.pop(0)
                sc.send("EV", 0, {"t": "typing", "on": True})
                time.sleep(0.4)
                sc.send("EV", 0, {"t": "typing", "on": False})
                print("%6.1f              %s: %s" % (now - t0, a.name.upper(), x))
                sc.send("EV", 0, {"t": "say", "text": x})
                st["said"], st["idle"] = time.monotonic(), 0.0
    if lat:
        print("latency from Enter to VOICE: median %.2f s, max %.2f s, all %s" % (statistics.median(lat), max(lat), ["%.2f" % x for x in lat]))
    print("grammar problems: %s" % (sc.bad[:5] or "none"))
    print("exit code", sc.close(), "stderr", "".join(sc.stderr)[:300])


def parser():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--guest", default="friend", help="persona (%s), none, or script:FILE" % ", ".join(PERSONAS))
    ap.add_argument("--story", default="random")
    ap.add_argument("--length", default="normal")
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--name", default="Josh")
    ap.add_argument("--gender", default="male")
    ap.add_argument("--content", default="mature")
    ap.add_argument("--model", default="")
    ap.add_argument("--backend", default="")
    ap.add_argument("--ctx", type=int, default=0)
    ap.add_argument("--set", action="append", help="scene config: key=value")
    ap.add_argument("--opt", action="append", help="option of the player: mood=funny, quiet=slow, ... (book.OPTIONS)")
    ap.add_argument("--script", default="", help="the player's own texts: <script>.json in util/mod/scripts or FACADE_SCRIPTS")
    ap.add_argument("--idea", default="", help="with --story fresh")
    ap.add_argument("--realtime", action="store_true")
    ap.add_argument("--voice", action="store_true", help="synthesize with the configured voice engine")
    ap.add_argument("--voice-engine", default="")
    ap.add_argument("--cast", action="append", help="grace=breeze:marlowe, trip=kokoro:teddy (with --voice)")
    ap.add_argument("--limit-after", type=int, default=0, help="the writer reaches his limit after so many turns")
    ap.add_argument("--answer", default="", help="what the guest types when the game asks a question")
    ap.add_argument("--mute", action="store_true", help="the host never answers CUE lines")
    ap.add_argument("--knock", type=float, default=9.0)
    ap.add_argument("--detail", action="store_true")
    ap.add_argument("--quiet", action="store_true")
    ap.add_argument("--out", default="")
    ap.add_argument("--debug", default="", help="file for the engine's log, including what the writer is told")
    ap.add_argument("--scratch", default=os.path.join(os.environ.get("TEMP", "."), "facade-sim"))
    ap.add_argument("--max-real", type=float, default=900)
    ap.add_argument("--proc", action="store_true")
    ap.add_argument("--deploy", default="")
    ap.add_argument("--list", action="store_true")
    return ap


def main():
    a = parser().parse_args()
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    os.makedirs(a.scratch, exist_ok=True)
    if a.list:
        for c in storymod.Library(BASE).cards.values():
            print("%-20s %-26s %s" % (c["id"], c["title"], c["tone"]))
        return
    a.seed = a.seed or random.randrange(1, 1 << 24)
    if a.debug:
        h = logging.FileHandler(a.debug, "w", encoding="utf-8")
        h.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s", "%H:%M:%S"))
        logging.getLogger("facade-llm").addHandler(h)
        logging.getLogger("facade-llm").setLevel(logging.DEBUG)
    if a.proc:
        return run_proc(a)
    _, _, brain = run_evening(a, out=a.out or None)
    brain.close()


if __name__ == "__main__":
    main()
