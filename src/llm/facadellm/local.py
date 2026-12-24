"""Small models (Ollama, 7 to 14 billion parameters): the brief and the director that suit them.

They write well when they are told little, in the plainest words, right before they answer, and when they see how it should sound:

    LocalBrief    prompts/lean_local.md and what is openly known tonight (the card's "plain" part); behind the evening's script three
                  examples that fit what the guest just did, who is who, and what happened. Secrets are not in the prompt at all:
                  a small model tells them at once, or mixes up whose they are.
    CardDirector  the story from the card, in code: one step at a time, a secret when the guest digs for it or its time has come, the
                  ending the guest has earned. The model only answers one simple question now and then: what is this guest after?

    Coach         a strong director (Claude, DeepSeek, a large local model) for a small writer: what it wants next arrives as one plain
                  sentence, the endings in the words that small models can play.

The CardDirector is also the choice "cards" (no AI runs the drama) and speaks for a local model that is too small to direct alone.
"""
import json
import os
import random
import re

from . import book as bookmod, brain as brainmod, drama, lean, stage as stagemod, story as storymod
from .book import Block

OTHER = {"grace": "trip", "trip": "grace"}
WHOM = {"grace": "Grace", "trip": "Trip"}
DOES = {"make_drinks": "goes to the bar to make drinks", "refill": "goes to the bar for another round", "go_couch": "comes to the couch", "go_bar": "goes to the bar", "go_window": "goes to the window", "go_kitchen": "goes to the kitchen",
        "storm_kitchen": "goes away to the kitchen, hurt", "go_paintings": "goes to the paintings", "approach_player": "comes closer", "step_back": "steps back", "go_phone": "goes to the phone"}
# "... with trip": the name is not a call when one of these stands before it
ABOUT = set("with about than and or of to for from love loves hate hates is was are like likes leave left kiss kissed marry married on at by w see saw trust tell ask hug forgive believe not poor over".split())
OUT = re.compile(r"\b(?:get out\b(?! of (?:here|bed|town))|go home|leave now|leave my|you (?:need|have) to (?:leave|go)|get lost)\b|^(?:just )?(?:go|leave|out)\b(?: now)?[.!]", re.I)
SCRIPT_CHARS = 9000         # about 2500 tokens: more of the evening than this only confuses them


def _words(t):
    return re.findall(r"[a-z0-9']+", t.lower().replace("\u2019", "'"))


# ------------------------------------------------------------------------------------------------------------ the brief
class Examples:
    """prompts/lean_local_examples.txt: how it should sound."""

    def __init__(self, base, rng):
        self.rng, self.groups, self.recent = rng, {}, []
        with open(os.path.join(base, "prompts", "lean_local_examples.txt"), encoding="utf-8") as f:
            for ln in (x.strip() for x in f):
                if ln.startswith("["):
                    g = self.groups.setdefault(ln[1:-1], [])
                elif ln.startswith(">"):
                    g.append((ln[2:], []))
                elif ln and ln[0] != "#":
                    g[-1][1].append(ln)

    def pick(self, kinds, said="", n=3, new=()):
        """n examples of these groups, the least recently shown first; never one with the guest's own words: that is copied at once.
        new: whoever the player has made somebody else; his lines from here would pull him back to who he was."""
        w = set(_words(said))
        groups = self.groups
        if new and len(new) == 2:       # nothing of the usual two fits; without any example a small model loses the form
            kinds, groups = ["form"], self.groups
        elif new:
            kinds = [k for k in kinds] + ["form"]
            groups = {k: self.groups[k] if k == "form" else [(g, keep) for g, ls in groups[k] for keep in [[x for x in ls if x.split(">")[0].lower() not in new]] if keep] for k in kinds}
        pool = [x for k in kinds for x in groups[k] if not w or x[0][0] == "*" or len(w & set(_words(x[0]))) < 0.6 * max(len(w), 1)]
        self.rng.shuffle(pool)
        pool.sort(key=lambda x: self.recent.index(x[0]) if x[0] in self.recent else -1)
        self.recent = [r for r in self.recent if r not in [p[0] for p in pool[:n]]] + [p[0] for p in pool[:n]]
        return pool[:n]


class LocalBrief(lean.Brief):
    small = True
    file = "lean_local.md"

    def __init__(self, base, story, stage):
        lean.Brief.__init__(self, base, story, stage)
        self.plain = plain(story.ev.card)
        self.examples = Examples(base, random.Random(story.ev.seed))
        self.cut_at, self.summary = 0, ""
        self.lead = "trip"          # who begins the next turn; always known: an open choice halves the speed of the grammar
        self.closing = None         # the ending of this turn
        self.do = {}                # {who: action}: what a body does in the next turn; the model only writes words

    def new(self):
        """Who is somebody else tonight than in the examples."""
        return [w for w in ("grace", "trip") if w in self.book.own]

    def fill(self, t):
        return t.replace("{guest}", self.name()).replace("{GUEST}", self.name().upper())

    def name(self):
        return self.st.name or "the guest"

    def they(self):
        return {"male": "he", "female": "she"}.get(self.st.gender, "they")

    def system_blocks(self):
        g = {"male": "a man (he, him)", "female": "a woman (she, her)"}.get(self.st.gender, "somebody")

        def fixed(k, t):
            if k != "tonight":
                return t
            if "past" in self.book.own:         # the player says how they know each other
                t = re.sub(r"^\{GUEST\} is \{gender\}.*", "{GUEST} is {gender}. {guest} is their guest tonight and is only visiting.", t)
            tonight, k = list(self.plain["tonight"]), self.st.ev.known
            if k in self.plain["secrets"]:      # the story comes back, and this one is out between the two of them
                tonight.append("Something came out this morning, and Grace and Trip are still angry about it: %s {guest} does not know that." % self.plain["secrets"][k][0])
            return t.replace("{gender}", g).replace("{tonight}", "\n".join(tonight))
        out = [b._replace(text=self.fill(b.text)) for b in self.book.writer(self.file, True, fixed)]
        if self.st.content != "mature":
            out[-1] = out[-1]._replace(text=out[-1].text.rstrip() + "\nLanguage as on television: nothing worse than damn or hell.")
        return out

    # -- user message
    def told(self, script):
        """The evening so far; the middle of a long one as a short summary. The cut only moves in big steps: the server keeps what it has read."""
        size = [len(x) + 1 for x in script]
        if sum(size[self.cut_at:]) > SCRIPT_CHARS:
            while len(script) - self.cut_at > 25 and sum(size[self.cut_at:]) > SCRIPT_CHARS * 0.6:
                self.cut_at += 1
            did = [w for _, w in self.st.deeds][-8:]
            self.summary = "(Earlier tonight%s%s.)" % (": %s %s" % (self.name(), "; ".join(did)) if did else "", self.known(". "))
        return ([self.summary] if self.summary else []) + script[self.cut_at:]

    def known(self, lead=""):
        """What is out, in plain words."""
        out = [self.plain["secrets"][i][0] for i in self.st.revealed if i in self.plain["secrets"]]
        return self.fill(lead + "Everybody in the room knows now: " + " ".join(out)).rstrip(".") if out else ""

    def message(self, script, now, facts, offer, kind="reply"):
        n, new = self.name(), self.new()
        shown = "\n\n".join("%s\n%s" % ("(%s %s)" % (n, g.strip("*")) if g[0] == "*" else "%s: %s" % (n.upper(), g), json.dumps({"lines": ls}, ensure_ascii=False))
                            for g, ls in self.examples.pick(self.kinds(kind), self.st.guest.text if kind == "reply" else "", new=new))
        out = [Block("script", "The evening so far", "THE EVENING SO FAR\n" + "\n".join(self.told(script)) + "\n\n")] if script else []
        if shown:
            out.append(Block("examples", "How it should sound", ("HOW TO WRITE IT DOWN (only the form, from an evening with other people; never use these words)\n" if new else
                                                                 "HOW IT SHOULD SOUND (from other evenings, never use these words)\n") + self.fill(shown) + "\n\n"))
        married = "Trip is Grace's husband. Grace is Trip's wife. " if "past" not in self.book.own or re.search(r"\b(?:married|marriage|husband|wife|wed)", self.book.own["past"], re.I) else ""
        who = "".join("\n%s now: %s" % (w.capitalize(), self.fill(bookmod.Book.guest(self.book.short(w), True))) for w in new)        # last thing it reads: small models play what is near
        special = "\nSpecial tonight: %s" % self.fill(self.book.short("wishes", 300)) if "wishes" in self.book.own else ""
        out.append(Block("facts", "What is true in the room", "REMEMBER\n%s%s (%s) is their guest. %s%s%s%s\n\n" % (
            married, n[0].upper() + n[1:], self.they(), facts, "\n" + self.known() + "." if self.known() else "", who, special)))
        what = [Block("now", "What just happened", now), Block("idea", "An idea from the drama manager", offer)]
        out += [b._replace(text=b.text + "\n") for b in (what if kind != "reply" else what[::-1]) if b.text]
        out.append(Block("question", "What it has to do now", "What do Grace and Trip say now?"))
        self.sent = out
        return "".join(b.text for b in out)

    def kinds(self, kind):
        """The groups of examples that fit what the guest just did."""
        g, t = self.st.guest, self.st.guest.text
        who = g.target or "grace"
        if self.closing:
            return [END_EXAMPLES.get(self.closing, "end night")]
        if kind == "event":
            return {"kiss": ["kiss " + who], "hug": ["hug"], "comfort": ["hug"]}.get(g.did, ["mean"])
        if kind != "reply":
            return [kind if kind in ("door", "enter") else "enter" if kind == "greet" else "idle"]
        k = {"flirt": ["flirt " + who], "insult": ["insult " + who] if g.called or re.search(r"\b(?:you|u|bitch|slut|whore)\b", t, re.I) else ["mean"], "slur": ["vile"], "kys": ["vile"],
             "distress": ["sad"], "kickme": ["mean"]}.get(g.kind) or ([g.kind] if g.kind in self.examples.groups else ["talk"])
        if lean.WITH_ME.search(t) and g.kind in ("flirt", "talk", "news", "marriage", "short"):
            k = ["come with me"] + (k if g.kind == "flirt" else [])
        elif storymod.SPLIT.search(t):
            k = ["split"]
        elif storymod.MEND.search(t):
            k = ["help"]
        elif g.kind != "flirt" and any(rx.search(t) for rx in storymod.SIDE.values()):
            k = ["side"]
        elif re.search(r"\b(?:leave us|go away|get lost|leave the (?:room|apartment|house)|give us a minute)\b", t, re.I):
            k = ["go away"]
        elif g.kind == "talk" and not g.asks:
            k = ["silly", "talk"]
        return k

    def schema(self, kind, reveals, ends, read=True):
        n = {"door": 3, "greet": 2, "enter": 2, "final": 3}.get(kind) or (3 if self.closing in ENDINGS else self.st.rng.choices((1, 2, 3), (1, 5, 2) if kind != "idle" else (0, 3, 3))[0])
        first, to_guest = [], kind in ("reply", "event", "greet")
        if self.closing in OPENINGS:
            first, to_guest = [[self.fill(x) for x in OPENINGS[self.closing]]], self.closing == "throw_out"
        elif self.warning(kind):
            n, first = 2, [["Say that word once more", "One more time"] if self.st.guest.kind == "melon" else ["One more word like that", "Do that once more", "One more time"]]
        return brainmod.local_schema(n, self.lead or "trip", to_guest, first)

    def now(self, kind, said, several=False, follows=False, knocked=False, entered=True, asked=False, end=None, forced=False, how=""):
        text = self._now(kind, said, follows, entered, end, forced, how)
        self.lead = LEADS.get(end, self.lead)
        return text

    def _now(self, kind, said, follows, entered, end, forced, how):
        n, he, g = self.name(), self.they(), self.st.guest
        last = self.st.recent_lines[-1][0] if self.st.recent_lines else "trip"
        idea, self.lead, self.closing = self.lead, OTHER[last], end     # idea: who begins the director's step
        self.do = self.bodies(kind, said, end)
        close = "\nTHIS IS THE END OF THE EVENING, now, in these lines. %s" % how if end and not forced else ""
        if kind == "door" and self.st.recent_lines:
            return "%s is not here yet. Grace and Trip are still alone behind the closed door and go on arguing. Write the next 3 or 4 short lines. Nobody says the same thing twice." % n
        if kind == "door":
            return "%s is not here yet. Grace and Trip are alone in the apartment, behind the closed door. They are arguing about this: %s. Write 3 or 4 short lines of it." % (n, self.st.ev.door.rstrip("."))
        if kind == "greet":
            self.lead = "trip"
            return "Trip opens the front door. %s is standing outside. They have been waiting for %s. Trip and Grace stop arguing and say hello. %s" % (n, n, self.st.ev.arrival)
        if kind == "enter":
            return "%s has just come in. Trip and Grace are happy to see %s. They say why %s is here tonight." % (n, n, n)
        if end == "player_leaves":
            return "%s has just walked out and is gone. Grace and Trip are alone now. They say one last thing to each other about it." % n
        if end == "throw_out":
            return "%s They throw %s out of the apartment now: get out, there is the door." % (self.must_out() or "%s went too far." % n, n)
        if not entered:
            return "%s is still standing outside the open door. They ask %s to come in." % (n, n)
        if kind == "event":
            to = g.target or "grace"
            self.lead = to if g.did != "kiss" or self.st.rng.random() < 0.5 else OTHER[to]
            return "%s just did this, without a word: %s %s." % (n, he, g.deed)
        if said:
            to = self.spoken_to()
            self.lead = "trip" if g.kind == "melon" else next(iter(self.do), None) or to or self.st.addressed or self.lead
            does = "".join("\n%s does what %s wants and %s." % (WHOM[w], n, DOES[v]) for w, v in self.do.items() if v in DOES)
            return '%s just said%s: "%s"%s%s%s' % (n, " to " + WHOM[to] if to else "", g.text.replace('"', "'"), " (this goes on from what %s said just before)" % n if follows else "", does or ("\n%s answers first." % WHOM[to] if to else ""), close)
        self.lead = idea or self.lead
        return "%s says nothing and listens. Grace and Trip talk to each other.%s" % (n, close)

    def spoken_to(self):
        """Who has to answer: a name at the beginning or the end, whoever is courted or insulted; a line about "her" is meant for him."""
        g, t = self.st.guest, self.st.guest.text.lower()
        m = re.search(r"\b(\w+)\W+(grace|trip)\W*$", t)
        if g.called or m and m.group(1) not in ABOUT:
            return g.called or m.group(2)
        if g.kind in ("flirt", "insult") and g.target in WHOM and not re.search(r"\b(?:he|she|him|her)\b", t):
            return g.target
        about = [w for w, x in (("grace", "she|her|hers|grace"), ("trip", "he|him|his|trip")) if re.search(r"\b(?:%s)\b" % x, t)]
        return OTHER[about[0]] if len(about) == 1 else None

    def bodies(self, kind, said, end):
        """Who does what in the next turn: what the guest asked for, or now and then a walk through the room."""
        st, sg = self.st, self.sg
        if kind == "reply" and said and not end:
            if st.guest.kind == "drink" and (sg.dry() or sg.another_round()):
                return {"trip": "make_drinks" if sg.dry() else "refill"}
            ask = st.asked_to_move() if st.guest.kind not in ("melon", "kickme", "slur", "kys", "distress") else None
            return {ask[0]: ask[1]} if ask else {}
        if kind == "idle" and not end and st.rng.random() < 0.4:
            who = st.rng.choice(("grace", "trip"))
            verb = sg.wander(who) if sg.now() - sg.moved[who] > 40 else None
            return {who: verb} if verb else {}
        return {}

    def quiet(self, asked):
        return ""

    def warning(self, kind):
        g = self.st.guest
        if kind in ("reply", "event") and g.warned_at is None and (g.kind in ("slur", "kys", "melon") or kind == "event" and g.grope == 1):
            return "They are shocked and furious. They warn %s: one more time and you are out. %s stays for now." % (self.name(), self.name())
        return ""

    # -- after the turn
    def tidy(self, text, whole):
        """What small models get wrong mechanically. A line that ran into the limit ends with its last whole sentence."""
        text = re.sub(r"s'(?=[a-z]{3})", "s' ", re.sub(r"in'(?=[a-z]{3})", "ing ", re.sub(r"\bTrip(?!s\b|ped|ping|le|od)[a-z]+", "Trip", text)))
        text = re.sub(r"\b(\w+)(?:[- ,]+\1\b){3,}(?:-\w+)*", r"\1", text)          # Jane-Jane-Jane-Jane
        text = re.sub(r"\b(\w+[.!?]+)(?:\s+\1){2,}", r"\1 \1", text)                # Mine! Mine! Mine! Mine!
        if len(re.sub(r"[.?!]+ |[,;:] |[a-z]'[a-z]", "x", whole)) > brainmod.LINE_MAX - 5:
            m = re.match(r".*[.?!](?= )", text)
            text = m.group(0) if m else "" if len(text) < 60 else text
        text = re.sub(r"[-,;:\s]+([.?!])", r"\1", re.sub(r"(?<=[.?!\u2014])(?:\s+[.?!]+|\u2014)$", "", text))
        return self.unworn(re.sub(r"(?<=[.?!] )(?:Mr|Mrs|Dr)\.$", "", text)).strip()

    def unworn(self, text):
        """Without the sentences that have become a habit ("What's going on?"). "" when nothing is left."""
        def parts(t):
            return [x for x in re.split(r"(?<=[.?!\u2026])\s+", t) if x]
        seen, keep = {}, []
        for _, t in self.st.recent_lines[-40:]:
            for x in parts(t):
                k = tuple(_words(x)[:3])
                seen[k] = seen.get(k, 0) + 1
        enacted = self.enacted()
        for x in parts(text):
            w = _words(x)
            if enacted and lean.THEATER.search(x):
                continue
            if not self.closing and OUT.search(x) and not re.search(r"\bmore\b|\bagain\b", x, re.I):
                continue            # nobody is thrown out before it is really over
            if len(w) < 3 or seen.get(tuple(w[:3]), 0) < (1 if len(w) < 7 else 3):
                keep.append(x)
        return " ".join(keep) if keep and any(len(_words(x)) > 1 for x in keep) or len(keep) == len(parts(text)) else ""

    def stale(self, text, before=()):
        """Said before tonight, or copied from an example: small models love both."""
        w = _words(text)
        if len(w) < 3:
            return not w
        grams, some = {tuple(w[i:i + 5]) for i in range(len(w) - 4)}, set(w)
        for t in [x for _, x in self.st.recent_lines[-70:]] + list(before) + [ln.split(": ", 1)[1] for g in self.examples.groups.values() for x in g for ln in x[1]]:
            v = _words(t)
            if v == w or len(grams & {tuple(v[i:i + 5]) for i in range(len(v) - 4)}) or len(w) > 4 and len(some & set(v)) >= 0.75 * max(len(some), len(set(v))):
                return True
        return False

    def feel(self, kind, r):
        """What the guest's line changes, instead of numbers from the model."""
        g = self.st.guest
        if kind not in ("reply", "event"):
            return
        me = g.target if g.target in WHOM else None
        up = {"flirt": 1, "nice": 1, "sorry": 1, "news": 1, "distress": 1, "insult": -1, "slur": -2, "kys": -2}.get(g.kind, 0) if kind == "reply" else {"kiss": 1, "hug": 1, "comfort": 1, "throw_drink": -2}.get(g.did, 0)
        for w in WHOM:
            r[w] = up if w == me or (g.kind in ("nice", "sorry", "slur", "news", "distress") and kind == "reply") else 0
        if me and (g.kind == "flirt" and kind == "reply" or g.did == "kiss" and kind == "event"):
            r[OTHER[me]], r["bond"] = -1, -1
        r["tension"] = 1 if min(r["grace"], r["trip"]) < 0 else 0


# -------------------------------------------------------------------------------------------------------- the director
# kind: (what leads up to it, how it ends). The first name speaks first.
ENDINGS = {
    "reconcile": ("Trip tells Grace one honest thing that he has never said before. No joke. Grace did not expect that.",
                  "Grace and Trip make up. One of them says sorry, the other one says stay. It is clumsy and warm. They thank {guest} and say good night."),
    "dance": ("Trip hums the song they danced to at their wedding. He gets it wrong. Grace knows how it goes.",
              "Trip asks Grace to dance, here, without music. She says yes. Nothing is solved, but tonight they are fine. They say good night to {guest}."),
    "grace_leaves": ("Grace says that she has decided something. Trip is afraid to ask what it is.",
                     "Grace leaves Trip, now. She says it plainly: I'm leaving. She says why. Trip asks her to stay. She says goodbye to {guest} and goes."),
    "trip_leaves": ("Trip is suddenly calm and does not joke any more. Grace asks him what is wrong with him.",
                    "Trip leaves Grace, now. He says it plainly: I'm leaving. He says why. Grace does not believe it until he has said goodbye to {guest}."),
    "grace_with_guest": ("Grace asks {guest} quietly if {guest} really means it. Trip hears it.",
                         "Grace goes away with {guest}, now. She says it plainly to Trip: I'm going with {guest}. Trip asks her to stay. She says goodbye to him."),
    "trip_with_guest": ("Trip asks {guest} if {guest} really means it. Grace hears it.",
                        "Trip goes away with {guest}, now. He says it plainly to Grace: I'm going with {guest}. Grace cannot believe it. He says goodbye to her."),
    "separate": ("Grace asks Trip when they were last happy at the same time. They both think about it honestly.",
                 "Grace and Trip agree that it is over. They say it out loud, and they are kind to each other, kinder than in years. They thank {guest}."),
    "truth": ("Trip asks if there is anything else they have not told each other. Grace says one last small thing.",
              "Grace and Trip have told each other everything. They do not know what happens tomorrow. They ask {guest} to stay for one last glass."),
    "alone": ("Grace says that she is tired of talking. Trip says that he is tired of not being heard.",
              "Grace and Trip give up for tonight. Each of them says one tired sentence that does not reach the other one. They tell {guest} to go home, it is late."),
    "all_out": ("Trip says that he cannot stay in this room for one more minute. Grace says that this is the first good idea tonight.",
                "Grace, Trip and {guest} all leave the apartment together to get something to eat. They look for coats and argue about pancakes. For once it is fun."),
    "party": ("Grace has to laugh about this evening, she cannot stop. Trip starts to laugh too.",
              "Grace and Trip have had more fun tonight than in months. They say so. The trouble can wait until tomorrow. They ask {guest} to come again soon."),
    "fade": ("Trip says that it was a lovely evening. Grace says yes, lovely. Neither of them means it.",
             "Grace and Trip say good night to {guest} as if nothing had happened. They are very polite. One small word shows that nothing is fine."),
}
END_EXAMPLES = {"grace_leaves": "end leaves", "trip_leaves": "end leaves", "grace_with_guest": "end with guest", "trip_with_guest": "end with guest", "reconcile": "end together", "dance": "end together",
                "separate": "end over", "all_out": "end out", "throw_out": "end thrown out"}
# the first words of the ending: a small model would rather talk about something else
OPENINGS = {"grace_leaves": ["I'm leaving you", "I'm leaving", "I'm going"], "trip_leaves": ["I'm leaving", "I'm going", "I'm done"], "grace_with_guest": ["I'm going with {guest}", "I'm leaving with {guest}"],
            "trip_with_guest": ["I'm going with {guest}", "I'm leaving with {guest}"], "separate": ["It's over", "It's over, isn't it"], "reconcile": ["I'm sorry", "Stay"], "dance": ["Dance with me"],
            "all_out": ["Get your coat", "Come on", "Let's go"], "throw_out": ["Get out", "That's it. Get out", "Out"]}
LEADS = {"grace_leaves": "grace", "grace_with_guest": "grace", "trip_leaves": "trip", "trip_with_guest": "trip", "dance": "trip", "all_out": "trip", "throw_out": "trip"}      # who says it
AFTER = ("%s says plainly how that feels. %s answers.", "%s asks the question that has to come now. %s answers it honestly.", "%s cannot leave it like that and wants to know one thing exactly. %s tells it.")
AIMS = {"loves_grace": "wants Grace for {self}, flirts with her or kisses her", "loves_trip": "wants Trip for {self}, flirts with him or kisses him", "helps": "wants Grace and Trip to stay together and be happy",
        "splits": "wants Grace and Trip to break up", "for_grace": "is on Grace's side against Trip", "for_trip": "is on Trip's side against Grace", "jokes": "only makes silly jokes",
        "cruel": "insults them and wants to hurt them", "curious": "asks questions to find out the truth", "listens": "says almost nothing"}
EARNS = {"loves_grace": {"grace_with_guest": 3, "grace_leaves": 1}, "loves_trip": {"trip_with_guest": 3, "trip_leaves": 1}, "helps": {"reconcile": 3, "dance": 2, "truth": .5}, "splits": {"separate": 3, "grace_leaves": 1.5, "trip_leaves": 1.5},
         "for_grace": {"grace_leaves": 3, "separate": 1}, "for_trip": {"trip_leaves": 3, "separate": 1}, "jokes": {"all_out": 2.5, "party": 2.5, "dance": 1}, "cruel": {"alone": 3, "separate": 1, "fade": .5},
         "curious": {"truth": 3, "separate": 1}, "listens": {"fade": 1, "truth": 1, "alone": 1, "separate": 1, "reconcile": 1}}


class CardDirector(drama.Director):
    """The same interface as drama.Director."""

    def __init__(self, backend, brief, story, length, recent=(), post=None):
        drama.Director.__init__(self, backend, brief, story, length, recent, post)
        self.p = plain(story.ev.card)
        self.rng = random.Random("beats-%s" % story.ev.seed)
        # (what happens, id of the secret that comes out in it or None)
        self.beats = [(m.group(2), m.group(1)) for m in (re.match(r"(?:\[(\w+)\] )?(.*)", x) for x in story.ev.steps(self.p["beats"]))]
        self.n_beats = max(1, len(self.beats))
        self.small = story.ev.small_beats(self.rng)
        self.step, self.after, self.heading, self.led, self.said_at = None, None, None, False, 0.0
        self.aims, self.plan = {}, {"about": ""}
        self.tries = {}
        self.quiet = False              # "cards": no model is asked anything but the epilogue

    def system_blocks(self):
        return self.b.system_blocks()

    @staticmethod
    def _blocks(text):
        """Our questions begin with the evening so far; the rest is the question."""
        i = text.rfind("\n\n") + 2
        return [Block("script", "The evening so far", text[:i]), Block("question", "What it has to decide", text[i:])]

    def _run(self, name, blocks, schema, done):
        self.fails = 0          # a dropped question is no failure
        return hasattr(self.backend, "side") and drama.Director._run(self, name, blocks, schema, done)

    def start_plan(self, mix=None):
        return False

    # -- what the guest is after
    def due(self, turns):
        return turns - self.seen_at >= 4 and self.st.guest.said and not self.busy and not self.quiet

    def look(self, script, turns, minutes):
        self.seen_at = turns
        n = self.b.name()
        him = {"male": "himself", "female": "herself"}.get(self.st.gender, "themselves")
        text = "THE EVENING SO FAR\n%s\n\nStop the play for a moment. Read what %s said and did tonight. Which one is true about %s? %s\nAnswer with JSON: {\"guest\": \"...\"}" % (
            "\n".join(self.b.told(script) if hasattr(self.b, "told") else script), n.upper(), n, "; ".join("%s: %s %s" % (k, n, v.replace("{self}", him)) for k, v in AIMS.items()))

        def done(r):
            if r.get("guest") in AIMS:
                self.aims[r["guest"]] = self.aims.get(r["guest"], 0) * 0.7 + 1
        return self._run("look", self._blocks(text), {"type": "object", "additionalProperties": False, "required": ["guest"], "properties": {"guest": {"enum": list(AIMS)}}}, done)

    def aim(self):
        """{aim: weight}: what the guest did, counted, and what the model thinks."""
        g = self.st.guest
        a = {"loves_grace": g.flirts["grace"] + 1.5 * g.kisses["grace"], "loves_trip": g.flirts["trip"] + 1.5 * g.kisses["trip"], "helps": 1.2 * max(0, g.mend), "splits": 1.2 * g.splits,
             "for_grace": g.side["grace"] - g.side["trip"], "for_trip": g.side["trip"] - g.side["grace"], "jokes": 0.6 * g.jokes, "cruel": 0.8 * sum(g.insults.values()) + 2 * g.vile,
             "curious": 0.4 * sum(self.st.pressure.values()), "listens": 2.0 if g.said < 4 else 0.3}
        for k, v in self.aims.items():
            a[k] = max(0, a[k]) + v
        return {k: min(4.0, v) for k, v in a.items() if v > 0}

    def choose(self):
        """The ending this guest has earned."""
        s = {k: 0.0 for k in ENDINGS}
        for a, v in self.aim().items():
            for k, x in EARNS[a].items():
                s[k] += v * x
        s[self.st.ev.leaver + "_leaves"] += 1
        for i, k in enumerate(reversed(self.recent[-3:])):
            if k in s:
                s[k] *= (0.5, 0.65, 0.8)[i]
        for k in s:
            s[k] += self.rng.uniform(0, 1.0) if s[k] else 0
        return max(s, key=lambda k: s[k])

    # -- the next step
    def _next(self, minutes):
        """The next step of the card whose time has come. A late evening skips steps without a secret."""
        n = self.n_beats
        k = n - len(self.beats)
        span = min(self.minutes, 60)
        while self.beats and (self.beats[0][1] in self.st.revealed or not self.beats[0][1] and minutes > 0.5 + (k + 1.6) * 0.75 * span / n):
            self.beats.pop(0)
            k += 1
        return self.beats[0] if self.beats and minutes >= 0.5 + k * 0.75 * span / n - 0.1 else None

    def _love(self, kind):
        """The guest courts one of them: that has to grow, or the ending comes out of nowhere."""
        g = self.st.guest
        if g.target not in WHOM or g.refused or not (g.kind == "flirt" if kind == "reply" else g.did == "kiss"):
            return None
        n, me, other = g.flirts[g.target] + g.kisses[g.target], WHOM[g.target], WHOM[OTHER[g.target]]
        return (("%s is surprised and flattered, and it shows. %s is jealous." if n < 2 else "%s likes {guest} more than is good for this evening. That is not a no. %s hears it." if n < 4 else
                 "%s is tempted to go with {guest}, and says what still holds her here. %s is afraid of losing her." if me == "Grace" else "%s is tempted to go with {guest}, and says what still holds him here. %s is afraid of losing him.") % (me, other))

    def _dug(self):
        """The guest's line touched a secret: what happens to it. -> sentence or None"""
        for i in sorted((i for i in self.st.hits if i in self.p["secrets"] and i not in self.st.revealed), key=lambda i: (self.st.ev.secrets[i]["owner"] != self.st.guest.called, self.st.ev.secrets[i]["tier"])):
            s, (truth, lie) = self.st.ev.secrets[i], self.p["secrets"][i]
            if self.st.pressure[i] >= s["tier"] or self.st.progress > 0.2 * s["tier"]:
                self.step = (truth, i)
                return "This is true, and %s did not know it: %s %s admits it now, in plain words, if it answers the question." % (self.b.name(), truth, WHOM[s["owner"]])
            return "If they are asked about it: %s" % lie
        return None

    def brief(self, kind, minutes, guest):
        self.step, self.b.lead = None, None
        if kind == "enter":
            return "", [], None
        if guest.distress > 1:
            return self._fill("They forget their own fight. They are kind to {guest}, and practical." if kind == "idle" else ""), [], None
        go = self._goes(minutes)
        if go or minutes >= (1.0 if kind == "idle" else 1.15) * self.minutes and guest.distress < 1:
            k = go or self.heading or self.choose()
            self.view = {"ending": k, "how": self._fill(ENDINGS[k][1])}
            return "THIS IS THE END OF THE EVENING, now, in these lines. %s" % self.view["how"], [k], k
        if kind != "idle":
            return self._fill(self._love(kind) or (kind == "reply" and guest.kind not in ("melon", "slur", "kys", "kickme", "meta") and self._dug()) or ""), [], None
        if self.heading is None and minutes >= 0.72 * self.minutes:
            self.heading = self.choose()
            self.beats = [b for b in self.beats if b[1]][:1]
        if not self.small:
            self.small = self.st.ev.small_beats(self.rng)
        self.step = (self.after and (self.after, "after")) or self._next(minutes) or (self.heading and not self.led and (ENDINGS[self.heading][0], "led")) or (self.small[-1], "small")
        say = self._fill(self.step[0])
        m = re.match(r"(Grace|Trip)\b", say)
        self.b.lead = m.group(1).lower() if m else None
        return ("They stay with this. " if self.step[1] == "after" else "This happens now: ") + say, [], None

    def wait(self):
        self.step = None

    def took(self, kind, lines=()):
        """A turn was heard: did the step happen in it?"""
        step, self.step = self.step, None
        if not step or not lines:
            return
        text, sid = step
        if sid == "after":
            self.after = None
        elif sid == "led":
            self.led = True
        elif sid == "small":
            self.small.pop()
        else:
            def stems(t):
                return {w[:5] for w in _words(t) if len(w) > 3} - {"grace", "trip'", "their", "that", "with", "from", "they", "have"}
            self.tries[text] = self.tries.get(text, 0) + 1
            if sid and len(stems(" ".join(lines)) & stems(self.p["secrets"][sid][0])) < 2 and self.tries[text] < 2:
                return              # it was not said yet: once more
            self.beats = [b for b in self.beats if b[0] != text and (not sid or b[1] != sid)]
            self.said_at = self.st.elapsed
            if sid:
                self.st.reveal(sid)
                a = OTHER[self.st.ev.secrets[sid]["owner"]]
                self.after = self.rng.choice(AFTER) % (WHOM[a], WHOM[OTHER[a]])

    def hurry(self):
        """A guest who talks all the time leaves no silence for the story: its next step follows right after the answer."""
        g = self.st.guest
        return g.distress < 1 and g.kind not in ("flirt", "melon", "slur", "kys", "sorry") and self.st.elapsed - self.said_at > 0.7 and bool(self._next(self.st.elapsed - 0.4))

    def _fill(self, t):
        return t.replace("{guest}", self.b.name())

    def _goes(self, minutes):
        """The guest asks for it, and it has been built up: somebody goes along, right now."""
        g = self.st.guest
        if minutes < max(self.earliest, 0.65 * self.minutes) or not g.text or self.st.idle_streak:
            return None
        if lean.WITH_ME.search(g.text) and g.target in WHOM and g.flirts[g.target] + 1.5 * g.kisses[g.target] >= 3:
            return g.target + "_with_guest"
        return "all_out" if g.jokes >= 4 and re.search(r"\b(?:lets|let's|let us) (?:all |just )*(?:go|get)\b", g.text, re.I) else None

    def epilogue(self, script, kind, done):
        n = self.b.name()
        what = drama.KINDS.get(kind) or {"throw_out": "%s was thrown out" % n, "player_leaves": "%s walked out" % n}.get(kind, kind)
        text = ("THE EVENING SO FAR\n%s\n\nThe play is over: %s. Write one last sentence for the dark screen: what became of Grace and Trip a few months later. It comes from what happened tonight and names one small thing from it. "
                "Plain words, past tense, at most 25 words. %s is called \"you\".\nAnswer with JSON: {\"text\": \"...\"}" % (
                    "\n".join(self.b.told(script) if hasattr(self.b, "told") else script), what, n))
        return self._run("epilogue", self._blocks(text), {"type": "object", "additionalProperties": False, "required": ["text"], "properties": {"text": {"type": "string", "pattern": '^[A-Z][^"\\\\]{20,200}[.]$'}}},
                         lambda r: done(" ".join(str(r.get("text") or "").split())[:240]))


class Coach(CardDirector):
    """drama.Director for a small writer. The director plans, looks and decides the ending; the writer hears one short order at a time,
    in the same words as from the card. Until the first look, and whenever the last idea is used up, the card's own steps go on."""
    HOW = """

The two actors are beginners: they understand only short, plain, literal sentences, and never more than one at a time. So "next" is one sentence of at most 16 simple words that says who does or says what and names the people: "Grace tells Trip that she has rented a studio." No "if", no "or", no feelings to be hinted at. Everything they may know has to be in that sentence."""

    def system_blocks(self):
        return drama.Director.system_blocks(self) + [Block("beginners", "For a small writer", self.HOW)]

    _run = drama.Director._run
    due = drama.Director.due
    epilogue = drama.Director.epilogue

    def __init__(self, *a, **k):
        CardDirector.__init__(self, *a, **k)
        self.plan, self.planned = None, self.minutes
        self.minutes = self.latest          # time alone ends the evening later than under the card: the director decides

    def start_plan(self, mix=None):
        limit, self.minutes = self.minutes, self.planned
        try:
            return drama.Director.start_plan(self, mix)
        finally:
            self.minutes = limit

    def choose(self):
        return self.view["ending"] if self.view and self.view.get("ending") in ENDINGS else CardDirector.choose(self)

    def _goes(self, minutes):
        """Decided, or earned and late, or the guest asks for it."""
        v, r = self.view or {}, (self.view or {}).get("ready", 0)
        if self.st.guest.distress < 1 and v.get("ending") in ENDINGS and (r == 2 and minutes >= self.earliest or r == 1 and minutes >= self.planned):
            return v["ending"]
        return CardDirector._goes(self, minutes)

    def _next(self, minutes):
        """The director's idea comes first; the card fills the time before the first look."""
        v = self.view
        if v and v.get("next") and not self.next_used:
            return v["next"], "next"
        return None if v else CardDirector._next(self, minutes)

    def look(self, script, turns, minutes):
        limit, self.minutes = self.minutes, self.planned
        try:
            return drama.Director.look(self, script, turns, minutes)
        finally:
            self.minutes = limit

    def brief(self, kind, minutes, guest):
        keep = self.view
        out = CardDirector.brief(self, kind, minutes, guest)
        if self.view is not keep:           # the ending: the rest of the last look stays
            self.view = dict(keep or {"guest": "", "about": "", "next": "", "worn": [], "ready": 2}, **self.view)
        return out

    def took(self, kind, lines=()):
        if self.step and self.step[1] == "next":
            self.step = None
            if lines:
                self.next_used, self.said_at = True, self.st.elapsed
            return
        CardDirector.took(self, kind, lines)


# ------------------------------------------------------------------------------------------------------------ the cards
def plain(card):
    """The card in the plainest words: {"tonight": [...], "secrets": {id: [truth, what they say instead]}, "beats": ["[id] step", ...]}.
    Hand-written for our cards; made from the other fields for a card that a model wrote."""
    if card.get("plain"):
        return card["plain"]

    def named(t, who):
        """'She has rented a room' -> 'Grace has rented a room'."""
        he, she = ("He", "She") if who == "trip" else ("She", "He")
        return re.sub(r"^%s\b" % he, WHOM[who], re.sub(r"^%s\b" % she, WHOM[OTHER[who]], t))
    secrets = {s["id"]: [named(s["truth"], s["owner"]), named(card[s["owner"]]["lie"], s["owner"])] for s in card["secrets"]}
    steps, outs = [x for a in "123" for x in card["acts"][a]], ["[%s] %s" % (s["id"], secrets[s["id"]][0]) for s in sorted(card["secrets"], key=lambda s: s["tier"])]
    beats = []
    while steps or outs:
        beats += steps[:2] + outs[:1]
        steps, outs = steps[2:], outs[1:]
    return {"tonight": [card["occasion"]] + [named(card[w]["lie"], w) for w in ("grace", "trip")], "secrets": secrets, "beats": beats}
