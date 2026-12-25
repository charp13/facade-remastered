"""The drama manager of remaster mode: a director who watches the evening and tells the writer where it could go.

The writer (lean.py) answers the guest line by line and must be fast. The director thinks beside it, in its own thread and with
its own calls, and never holds up an answer:

    plan      while the game loads: what this evening is about, five things that can happen, four ways it can end
    look      every few turns: what the guest is after, what is worn out, what happens next, which ending is being earned
    epilogue  when the ending is certain: one or two sentences about afterwards, shown while the picture fades

Who thinks here is the player's choice (scene.drama, notes/choices.md): the writer's model, another one, or nobody. Models that are
too small for it get local.CardDirector, which has the same interface and takes the story from the card; a small writer under a
strong director gets local.Coach, which passes the director's ideas on one plain sentence at a time.
"""
import json
import logging
import os
import re
import threading
import time

from . import book as bookmod
from .book import Block
from .story import stems, tells

log = logging.getLogger("facade-llm")

# minutes: planned length, earliest ending, latest ending
PACE = {"short": (5.0, 2.8, 7.0), "normal": (9.0, 4.5, 12.0), "long": (18.0, 9.0, 24.0), "endless": (1e9, 1e9, 1e9)}
KINDS = {
    "reconcile": "they find each other again, honestly and a bit clumsily",
    "dance": "something in the room makes them close again without a word being solved",
    "grace_leaves": "Grace leaves Trip and goes out of the door alone",
    "trip_leaves": "Trip leaves Grace and goes out of the door alone",
    "grace_with_guest": "Grace goes out of the door together with the guest",
    "trip_with_guest": "Trip goes out of the door together with the guest",
    "separate": "they agree that it is over, and are kind about it",
    "truth": "everything has been said, and they stay in the room without knowing what comes next",
    "alone": "nobody can talk to anybody any more; all three are alone in one room",
    "all_out": "all three leave the apartment together, for food or a walk or because of something silly",
    "party": "it turns into a really good evening; the trouble waits until tomorrow",
    "fade": "they say goodnight as if nothing had happened, and everybody knows it",
}
# Drawn by lot before the evening is planned. Left alone, a model plans the same story in the same way every time.
FIRST = ("by accident, in front of everybody", "because one of them tells the guest alone, while the other one is out of the room", "because the other one guesses it from something small",
         "in anger, as a weapon", "because the one who hides it cannot stand it any more and simply says it", "as a joke that turns out to be true", "because the other one has known it for a while and says so",
         "because the guest is asked for advice about 'a friend'")
TURN = ("the two change sides: whoever was accused is now the one who accuses", "it gets really funny and they forget their quarrel, until one sentence brings it back", "one of them wants to call the evening off and nearly does",
        "for a while the two of them stand together against the guest", "one of them asks the guest to decide something for them", "one of them does something generous that makes everything harder",
        "one of them wants to go out of the door and has to be talked to", "they stop shouting and speak quietly and honestly, and that is worse", "one of them says what they really think of the guest",
        "they remember the same day in two completely different ways")
LEANS = {"": dict.fromkeys(KINDS, 2), "funny": {"all_out": 3, "party": 3, "dance": 2, "trip_with_guest": 1, "grace_with_guest": 1, "reconcile": 1, "fade": 1},
         "dark": {"grace_leaves": 3, "trip_leaves": 3, "separate": 2, "alone": 3, "grace_with_guest": 1, "trip_with_guest": 1, "truth": 1, "fade": 2}, "warm": {"reconcile": 3, "dance": 3, "party": 2, "truth": 2, "all_out": 2, "separate": 1}}
LEANS[""] = dict(LEANS[""], grace_with_guest=1, trip_with_guest=1)

LEAVING = ("grace_leaves", "trip_leaves", "grace_with_guest", "trip_with_guest", "all_out")

ACTS = {"type": "string", "pattern": '^(Grace|Trip) [^"\\\\]{15,220}[.]$'}      # a small director forgets that the guest is not his to move


def _clip(x, n):
    return " ".join(str(x or "").replace("\n", " ").split())[:n]


class Director:
    """prompts/drama_system.md is its system prompt, with what the player changed in it (book.py)."""

    def system_blocks(self):
        return self.b.book.drama()

    @property
    def system(self):
        return bookmod.text(self.system_blocks())

    def __init__(self, backend, brief, story, length, recent=(), post=None):
        """backend.side(system, text, schema) -> dict or raises; post(fn) runs fn on the scene's thread."""
        self.backend, self.b, self.st, self.post = backend, brief, story, post or (lambda f: f())
        self.minutes, self.earliest, self.latest = PACE.get(length, PACE["normal"])
        self.recent = list(recent)
        self.plan, self.view = None, None
        self.lean = None                # the planned ending this evening leans to when the guest does not decide it: another one each time
        self.busy, self.closed, self.seen_at, self.looks = False, False, 0, 0
        self.next_used = False          # the writer took what the director proposed
        self.offered = 0
        self.fails, self.errors = 0, 0  # errors: real ones in a row (a question that gave way to an answer is none)
        self.failed = None              # failed(why, hard): it does not answer, the scene asks the player
        self.own = None                 # (kind, model) when it is not the writer's model
        self.sent = None                # sent(director, system blocks, message blocks, schema): for the player to see (context.py)

    # -- calls ---------------------------------------------------------------------------------------------------
    def _run(self, name, blocks, schema, done):
        """blocks: [Block], together the message."""
        if self.busy or self.closed or self.fails >= 4:
            return False
        self.busy = True
        text, system = "".join(b.text for b in blocks), self.system
        if self.sent:
            self.sent(self, self.system_blocks(), blocks, schema)

        def work():
            t0, r, why, hard = time.monotonic(), None, "", False
            try:
                r = self.backend.side(system, text, schema, tokens=1400, limit=90.0 if getattr(self.backend, "small", False) else 45.0)
                log.info("director: %s in %.1f s: %s", name, time.monotonic() - t0, json.dumps(r, ensure_ascii=False)[:900])
            except Exception as e:
                why, hard = str(e), bool(getattr(e, "hard", False))
                log.warning("director: %s failed: %s", name, e)

            def back():
                self.busy = False
                self.fails = 0 if r else self.fails + 1
                if r and not self.closed:
                    done(r)
                self.errors = 0 if r else self.errors + bool(why)
                if why and self.failed and not self.closed and (hard or self.errors >= 3):
                    self.failed(why, hard)
            self.post(back)
        threading.Thread(target=work, name="director", daemon=True).start()
        return True

    def start_plan(self, mix=None):
        extra = "" if not mix else "Tonight's flavour, use it or lose it: %s %s A running detail: %s.\n" % self.st.ev.flavour(mix)
        if self.st.ev.standing():       # the story comes back: another way through it (Evening._stands)
            extra += "Build the evening on how it stands tonight (above): the first thing that happens comes from what is already out between the two of them, not from the secret that lies nearest.\n"
        rng, near = self.st.rng, [x["truth"] for x in self.st.ev.secrets.values() if x["tier"] < 3] or [x["truth"] for x in self.st.ev.secrets.values()]
        w = {k: n for k, n in LEANS.get(self.b.book.opts["mood"] if getattr(self.b, "book", None) else "", LEANS[""]).items() if k not in self.recent[-3:]} or LEANS[""]
        lean, first, how, turn = rng.choices(list(w), list(w.values()))[0], rng.choice(near), rng.choice(FIRST), rng.choice(TURN)
        log.info("director: lots: leans to %s; first out: %s, %s; then %s", lean, first, how, turn)
        extra += ("What has been drawn for tonight, build the evening on it:\n%s- In the middle %s.\n- It leans towards this ending: %s (%s). "
                  "It is the first of your four; the evening gets there by itself unless the guest wants something else.\n" % (
                      "" if self.st.ev.standing() else "- The first thing that comes out: %s It comes out %s.\n" % (first, how), turn, lean, KINDS[lean]))
        old = "The guest has already seen evenings that ended like this, so aim for something else: %s.\n" % "; ".join(self.recent[-5:]) if self.recent else ""
        text = [Block("situation", "Tonight's story", "TONIGHT'S SITUATION\n%s\n\n" % self.b.tonight()), Block("question", "What it has to decide", "%s%sPlan the evening. It lasts about %d minutes.\n\"about\": the one question of this evening, in one plain sentence.\n"
                "\"beats\": five things that can happen, in order, each one sentence: who does or finds out what. Each changes the situation. One is really funny. One is something nobody would expect of them.\n"
                "\"endings\": four different ways this evening can end, as different from each other as possible. kind: one of the list; when: what the guest would have done to earn it; how: what we see, one sentence.\n"
                "Kinds: %s." % (extra, old, int(min(30, self.minutes)), "; ".join("%s (%s)" % x for x in KINDS.items())))]
        schema = {"type": "object", "additionalProperties": False, "required": ["about", "beats", "endings"], "properties": {
            "about": {"type": "string"}, "beats": {"type": "array", "items": {"type": "string"}},
            "endings": {"type": "array", "items": {"type": "object", "additionalProperties": False, "required": ["kind", "when", "how"],
                                                   "properties": {"kind": {"enum": list(KINDS)}, "when": {"type": "string"}, "how": {"type": "string"}}}}}}

        if getattr(self.backend, "small", False):
            schema["properties"]["beats"] = {"type": "array", "items": ACTS, "minItems": 5, "maxItems": 5}

        def done(r):
            self.plan = {"about": _clip(r.get("about"), 240), "beats": [_clip(x, 260) for x in (r.get("beats") or [])][:6],
                         "endings": [{"kind": e.get("kind"), "when": _clip(e.get("when"), 200), "how": _clip(e.get("how"), 220)}
                                     for e in (r.get("endings") or []) if isinstance(e, dict) and e.get("kind") in KINDS][:5]}
            self.lean = next((e for e in self.plan["endings"] if e["kind"] == lean), {"kind": lean, "how": KINDS[lean]})
        return self._run("plan", text, schema, done)

    def due(self, turns):
        """Look again after every three turns that were really heard, sooner when the writer has used the last idea."""
        if self.busy or self.closed:
            return False
        n = turns - self.seen_at
        how = self.b.book.opts["looks"]
        if how == "rare":
            return n >= 6 or (self.view is None and n >= 2)
        if how == "often" and (n >= 2 or self.next_used and n >= 1):
            return True
        return n >= 3 or (n >= 2 and (self.view is None or self.next_used)) or (n >= 1 and self.view is None and turns >= 2)

    def look(self, script, turns, minutes):
        self.seen_at = turns
        left = [(i, s["truth"]) for i, s in self.st.ev.secrets.items() if i not in self.st.revealed]
        plan = ""
        if self.plan:
            plan = "YOUR PLAN (made before the guest came; drop whatever the guest has made pointless)\nAbout: %s\n%s\nPossible endings: %s\n\n" % (
                self.plan["about"], "\n".join("- " + x for x in self.plan["beats"]), "; ".join("%s: %s, when %s" % (e["kind"], e["how"], e["when"]) for e in self.plan["endings"]))
            if self.lean:
                plan = plan[:-1] + "Unless the guest clearly pushes the evening somewhere else, it goes towards this one, step by step, for reasons that anybody in the room would understand: %s (%s)\n\n" % (self.lean["kind"], self.lean["how"].rstrip("."))
        n = self.b.name()
        when = ("Minute %.1f of about %d." % (minutes, self.minutes) if self.minutes < 1000 else "This evening has no fixed end.") + (
            " Too early for an ending." if minutes < self.earliest else " It should come to its ending soon." if minutes > self.minutes else "")
        text = [Block("situation", "Tonight's story", "TONIGHT'S SITUATION\n%s\n\n" % self.b.tonight()), Block("plan", "Its plan for the evening", plan),
                Block("script", "The evening so far", "THE EVENING SO FAR (first heard through the door)\n%s\n\n" % "\n".join(script[-150:])), Block("question", "What it has to decide", "%s\nStill unsaid: %s.\n\n"
                "\"guest\": what %s is really after tonight and whom they are pulling at, at most 20 words.\n"
                "\"about\": what the scene is about right now, at most 12 words.\n"
                "\"worn\": up to six objects, jokes, words or questions that have been used enough and must rest.\n"
                "\"next\": the next thing that happens, one plain sentence: what Grace or Trip does, says or finds out (never the guest: nobody can tell a guest what to do). It follows from what %s did last, is new, and changes the situation. Not a line of dialogue.\n"
                "\"out\": ids of the secrets that have been said out loud so that everybody knows: from the list above, else empty.\n"
                "\"ending\": the ending this evening is honestly heading for%s. Kinds: %s.\n\"how\": what we would see and hear in that ending tonight, one or two sentences.\n"
                "\"ready\": 0 = something important is still open; 1 = one more step and it can end; 2 = it has been decided, end it in the next lines." % (
                    when, "; ".join("[%s] %s" % x for x in left) or "nothing", n, n,
                    "; the last evenings ended with %s, so only choose that again if this guest has earned exactly that" % " and ".join(dict.fromkeys(self.recent[-3:])) if self.recent else "",
                    "; ".join("%s (%s)" % x for x in KINDS.items())))]
        schema = {"type": "object", "additionalProperties": False, "required": ["guest", "about", "worn", "next", "out", "ending", "how", "ready"], "properties": {
            "guest": {"type": "string"}, "about": {"type": "string"}, "worn": {"type": "array", "items": {"type": "string"}}, "next": {"type": "string"},
            "out": {"type": "array", "items": {"type": "string"}}, "ending": {"enum": list(KINDS)}, "how": {"type": "string"}, "ready": {"enum": [0, 1, 2]}}}

        if getattr(self.backend, "small", False):
            schema["properties"]["next"] = ACTS

        def done(r):
            self.looks += 1
            v = {k: _clip(r.get(k), m) for k, m in (("guest", 200), ("about", 120), ("next", 280), ("how", 320))}
            v["worn"] = [_clip(x, 40) for x in (r.get("worn") or []) if x][:6]
            v["ending"] = r.get("ending") if r.get("ending") in KINDS else "truth"
            try:
                v["ready"] = max(0, min(2, int(r.get("ready") or 0)))
            except (TypeError, ValueError):
                v["ready"] = 0
            self.view, self.next_used, self.offered = v, False, 0
            for i in (str(x).strip("[] ") for x in r.get("out") or []):
                if self.spoken(i):
                    self.st.reveal(i)
                elif i in self.st.ev.secrets and i not in self.st.revealed:
                    log.info("director: %s is not out, nobody has said it", i)
        return self._run("look", text, schema, done)

    def spoken(self, sid):
        """Has one of them really said this secret, a while ago at most? A director also marks what it has only planned, and then it could never come out."""
        s, plain = self.st.ev.secrets.get(sid), (self.st.ev.card.get("plain") or {}).get("secrets") or {}
        if not s:
            return False
        says, last = [], None           # what one of them says without a break is one line
        for who, t in self.st.recent_lines[-40:]:
            says, last = says[:-1] + [says[-1] + " " + t] if who == last else says + [t], "" if t.rstrip().endswith("?") else who
        truth = s["truth"] + " " + (plain.get(sid) or [""])[0]          # in one line, or bit by bit in the last few
        return any(tells(truth, x) for x in says) or tells(truth, " ".join(t for _, t in self.st.recent_lines[-12:]), 3)

    def epilogue(self, script, kind, done):
        n = self.b.name()
        what = KINDS.get(kind) or {"throw_out": "%s was thrown out of the apartment" % n, "player_leaves": "%s walked out" % n}.get(kind, kind)
        text = [Block("script", "The evening", "THE EVENING\n%s\n\n" % "\n".join(script[-150:])), Block("question", "What it has to write", "It has just ended: %s.\nWrite the epilogue that appears on the dark screen: one or two short plain sentences, at most 30 words in all, about what became of them afterwards "
                "(the next morning, that spring, ten years later). It must come from what happened tonight and mention one small thing from it. Funny, sad or both. Past tense, no moral. %s is \"you\"." % (what, n))]
        return self._run("epilogue", text, {"type": "object", "additionalProperties": False, "required": ["text"], "properties": {"text": {"type": "string"}}},
                         lambda r: done(_clip(r.get("text"), 240)))

    # -- what the writer gets ------------------------------------------------------------------------------------
    def brief(self, kind, minutes, guest):
        """(sentences for the writer, endings that are possible now, ending that must happen now)"""
        v = self.view
        if not v:
            if self.plan and kind in ("enter", "reply", "idle"):
                return "What this evening is about, underneath: %s" % self.plan["about"], [], None
            return "", [], None
        out = ["What %s seems to be after: %s" % (self.b.name(), v["guest"].rstrip(".") + ".")]
        if v["worn"]:
            out.append("Used up, let it rest: %s." % ", ".join(v["worn"]))
        ends, forced = [], None
        if minutes >= self.latest and guest.distress < 1:
            forced = v["ending"]
            out.append("This is the end of the evening, in these lines: %s Answer the guest first if something was just said. Say it so plainly that nobody can doubt it. end: \"%s\"." % (v["how"], forced))
            ends = [forced]
        elif v["ready"] == 2 and minutes >= self.earliest and guest.distress < 1:
            ends = [v["ending"]]
            out.append("It has been decided. The evening can end now, in these lines, if it feels right: %s Then end: \"%s\"." % (v["how"], v["ending"]))
        elif not self.next_used and v["next"] and guest.distress < 2:
            if kind == "idle" or self.offered < 2:
                self.offered += 1
                out.append("%s: %s" % ("Now, if nothing speaks against it" if kind == "idle" else "If it fits after answering", v["next"]))
        return " ".join(out), ends, forced

    def took(self, kind, lines=()):
        """A turn with the current idea in it was heard. A silent turn plays the idea, an answer when its lines show it; after two answers it counts as used as well."""
        if self.view and self.offered and (kind == "idle" or self.offered >= 2 or self.played(lines)):
            self.next_used = True

    def played(self, lines):
        """Do these lines play the idea?"""
        idea = stems(self.view["next"]) - stems(self.b.name())
        n = len(idea & stems(" ".join(lines)))
        return n >= 3 and n >= 0.4 * len(idea)

    def keep(self):
        """What took() changes, for back(): the turn was interrupted before most of it was heard."""
        return self.view, self.next_used

    def back(self, kept):
        if self.view is kept[0]:
            self.next_used = kept[1]

    def wait(self):
        """Something else happens in this turn: the idea it was offered with is not used up."""
        self.offered = max(0, self.offered - 1)

    def hurry(self):
        """Should the next silent turn follow at once?"""
        return False

    def close(self):
        self.closed = True


def load_mix(base):
    try:
        with open(os.path.join(base, "data", "story_cards", "_mix.json"), encoding="utf-8") as f:
            m = json.load(f)
        return m if all(m.get(k) for k in ("circumstance", "dynamic", "thread")) else None
    except (OSError, ValueError):
        return None


def parse_object(text):
    """The JSON object in a model's answer, or an exception."""
    m = re.search(r"\{.*\}", text, re.S)
    d = json.loads(m.group(0) if m else text)
    if not isinstance(d, dict):
        raise ValueError("no object")
    return d
