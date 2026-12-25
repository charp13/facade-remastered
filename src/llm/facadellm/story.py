"""The story: cards, the evening composed from them, and its state: what the guest did, what is out, how the three stand.

Nothing here talks to the model or the clock's thread. What happens next is up to the director (drama.py, local.py).
"""
import glob
import json
import logging
import os
import random
import re

from . import stage as stagemod

log = logging.getLogger("facade-llm")

STAGED = ("reconcile", "grace_leaves", "trip_leaves", "separate", "truth")
LENGTHS = {"short": (7.0, 38), "normal": (15.0, 80), "long": (30.0, 150), "endless": (16.0, 90)}     # minutes, turns
ACT_AT = (0.0, 0.24, 0.60, 0.90)                    # progress at which acts 1-4 begin
OBJECT_NAMES = {
    "couch": "the couch", "sideTable": "the side table", "workTable": "the work table", "cabinet": "the armoire", "bar": "the bar",
    "luxTable": "the little table", "ashtray": "the ashtray", "phone": "the phone", "answeringMachine": "the answering machine",
    "redwinebottle": "the red wine", "whitewinebottle": "the white wine", "bar_redwinebottle": "a bottle of red from the bar",
    "bar_whitewinebottle": "a bottle of white from the bar", "playerDrink": "their own drink", "tripDrink": "Trip's drink",
    "graceDrink": "Grace's drink", "eightball": "the Magic Eight Ball", "brassbull": "the brass bull", "plant": "the plant",
    "bigAbstractPainting": "the big abstract painting", "littleTreePainting": "the little tree painting", "maoPainting": "the Mao",
    "rug": "the rug", "weddingPicture": "the wedding picture", "italyPicture": "the Italy photograph", "viewWindow": "the window",
    "frontDoor": "the front door", "elevatorButton": "the elevator button"}
# how the door opens: every evening another way, or they all begin with "I heard the elevator"
ARRIVALS = ("Trip is at the door before the knock is over.", "Grace greets the guest first; Trip is a second late.", "Trip opens and is much too loud.", "Trip opens and starts with a compliment, Grace with an apology.",
            "They both want to be the one who says hello.", "Trip opens in the middle of a sentence that was meant for Grace.", "Grace is so glad to see the guest that she forgets Trip for a moment.",
            "Trip opens and wants to know how long the guest has been standing there.", "Trip is unusually quiet, and Grace makes up for it.", "Trip opens and pretends that he had forgotten what day it is.",
            "Grace says the guest's name first, from behind Trip, and it sounds like a relief.", "Trip opens and has a drink on his mind before he has said hello.")
CARD_KEYS = ("id", "title", "teaser", "tone", "occasion", "truth", "guest", "grace", "trip", "secrets", "room", "twists", "endings", "leaver",
             "door", "arrival", "acts")


def object_name(key):
    if key in OBJECT_NAMES:
        return OBJECT_NAMES[key]
    if key.startswith("trinket"):
        return "one of the glass trinkets"
    if "sketch" in key:
        return "one of the ad sketches"
    if key.startswith("martini"):
        return "a cocktail glass"
    return "something"


# ------------------------------------------------------------------------------------------------------------- cards
def validate_card(c):
    """-> list of problems (empty = usable)."""
    bad = ["missing %s" % k for k in CARD_KEYS if k not in c]
    if bad:
        return bad
    for who in ("grace", "trip"):
        bad += ["%s.%s" % (who, k) for k in ("wants", "hides", "lie", "never") if not str((c[who] or {}).get(k, "")).strip()]
    ids = set()
    if not 3 <= len(c["secrets"]) <= 6:
        bad.append("3-6 secrets")
    for s in c["secrets"]:
        for k in ("id", "name", "owner", "tier", "truth", "leak", "opens", "keys", "objects"):
            if k not in s:
                bad.append("secret %s: %s" % (s.get("id"), k))
        if s.get("owner") not in ("grace", "trip") or s.get("tier") not in (1, 2, 3):
            bad.append("secret %s: owner/tier" % s.get("id"))
        if not re.fullmatch(r"[a-z0-9_]{2,24}", str(s.get("id"))) or s.get("id") in ids:
            bad.append("secret id %r" % s.get("id"))
        ids.add(s.get("id"))
        bad += ["unknown object %s" % o for o in s.get("objects", []) if object_name(o) == "something"]
    bad += ["unknown object %s" % o for o in c["room"] if object_name(o) == "something"]
    years = {int(y) for y in re.findall(r"\b(?:19|20)\d\d\b", json.dumps([c["truth"], c["guest"], c["secrets"], c["occasion"]]))}
    bad += ["impossible year %d" % y for y in years if not 1985 <= y <= 2006]
    if c["leaver"] not in ("grace", "trip", "either"):
        bad.append("leaver")
    if len([e for e in c["endings"] if e in STAGED]) < 3:
        bad.append("at least three endings")
    if not all(c["acts"].get(a) for a in ("1", "2", "3")) or not c["door"] or not c["arrival"]:
        bad.append("acts/door/arrival")
    bad += ["twist act" for t in c["twists"] if t.get("act") not in (2, 3) or not t.get("what")]
    return bad


class Library:
    def __init__(self, base, user_dir=None):
        self.dir = os.path.join(base, "data", "story_cards")
        self.user_dir = user_dir or os.path.join(base, "data", "story_cards_written")
        self.cards = {}
        for d in (self.dir, self.user_dir):
            for f in sorted(glob.glob(os.path.join(d, "*.json"))):
                if os.path.basename(f).startswith("_"):
                    continue
                try:
                    with open(f, encoding="utf-8") as fh:
                        c = json.load(fh)
                    bad = validate_card(c)
                    if bad:
                        log.warning("story card %s ignored: %s", os.path.basename(f), "; ".join(bad))
                        continue
                    c["written"] = d == self.user_dir
                    self.cards[c["id"]] = c
                except Exception as e:
                    log.warning("story card %s: %s", f, e)
        with open(os.path.join(self.dir, "_mix.json"), encoding="utf-8") as f:
            self.mix = json.load(f)
        with open(os.path.join(self.dir, "_beats.json"), encoding="utf-8") as f:
            self.mix["beats"] = json.load(f)["beats"]
        self.recent_path = os.path.join(base, "tmp", "recent_stories.json")

    def recent(self):
        try:
            with open(self.recent_path, encoding="utf-8") as f:
                return list(json.load(f))
        except Exception:
            return []

    def remember(self, card_id):
        r = [x for x in self.recent() if x != card_id] + [card_id]
        try:
            os.makedirs(os.path.dirname(self.recent_path), exist_ok=True)
            with open(self.recent_path, "w", encoding="utf-8") as f:
                json.dump(r[-(max(3, len(self.cards) * 2 // 3)):], f)
        except OSError as e:
            log.warning("recent stories: %s", e)

    def _log(self):
        """{card id: how it was played the last time}: only to choose something else in code; no model is told about it."""
        try:
            with open(self.recent_path.replace("stories", "cards"), encoding="utf-8") as f:
                d = json.load(f)
            return d if isinstance(d, dict) else {}
        except (OSError, ValueError):
            return {}

    def played(self, evening):
        """The guest has come in: from now on this story counts as played, however the evening goes on."""
        self.remember(evening.card["id"])
        d = self._log()
        d.pop(evening.card["id"], None)
        d[evening.card["id"]] = evening.choices()
        try:
            with open(self.recent_path.replace("stories", "cards"), "w", encoding="utf-8") as f:
                json.dump(dict(list(d.items())[-60:]), f, ensure_ascii=False, indent=1)
        except OSError as e:
            log.warning("recent cards: %s", e)

    def recent_endings(self):
        try:
            with open(self.recent_path.replace("stories", "endings"), encoding="utf-8") as f:
                return list(json.load(f))
        except Exception:
            return []

    def remember_ending(self, kind):
        try:
            r = (self.recent_endings() + [kind])[-6:]
            with open(self.recent_path.replace("stories", "endings"), "w", encoding="utf-8") as f:
                json.dump(r, f)
        except OSError as e:
            log.warning("recent endings: %s", e)

    def compose(self, story, seed, script="", last=0):
        """A card plus tonight's ingredients. `random` avoids the most recently played cards, and stories that were written for other
        characters than tonight's (script: whose they are, "" = the usual Grace and Trip) or from an idea that was meant for one evening.
        last: how the card was mixed the time before; 0 = look it up (an evening that goes on after a crash brings its own)."""
        rng = random.Random(seed)
        story = str(story or "random")
        if story in self.cards:
            card = self.cards[story]
        else:
            if story not in ("random", "fresh"):
                log.warning("unknown story %r, drawing one", story)
            recent = set(self.recent())
            mine = [c for c in sorted(self.cards) if self.cards[c].get("script", "") in ("", script) and not self.cards[c].get("idea")]
            pool = [c for c in mine if c not in recent] or mine
            card = self.cards[rng.choice(pool)]
        log = self._log()
        return Evening(card, self.mix, rng, seed, log.get(card["id"]) if last == 0 else last, [x.get("arrival") for x in list(log.values())[-8:] if isinstance(x, dict)])

    def save_written(self, card):
        os.makedirs(self.user_dir, exist_ok=True)
        with open(os.path.join(self.user_dir, card["id"] + ".json"), "w", encoding="utf-8") as f:
            json.dump({k: card[k] for k in CARD_KEYS + ("plain", "script", "idea") if k in card}, f, ensure_ascii=False, indent=1)
        card["written"] = True
        self.cards[card["id"]] = card


class Evening:
    """What is true tonight: one card, re-mixed. last: how it was mixed the last time (Library.played); then everything that can be
    different is different."""

    def __init__(self, card, mix, rng, seed, last=None, seen=()):
        self.card, self.mix, self.rng, self.seed = card, mix, rng, seed
        self.last = last if isinstance(last, dict) else None
        self.secrets = {x["id"]: dict(x) for x in card["secrets"]}
        self.door = self.other(card["door"], "door")
        was = (self.last or {}).get("twists") or {}
        self.twists = {a: self.other([t["what"] for t in card["twists"] if t["act"] == a] or [""], None, was.get(str(a))) for a in (2, 3)}
        self.leaver = card["leaver"] if card["leaver"] != "either" else rng.choice(("grace", "trip"))
        if self.last and self.last.get("leaver") == self.leaver:
            self.leaver = "trip" if self.leaver == "grace" else "grace"
        self.arrival = rng.choice([x for x in ARRIVALS if x not in seen] or ARRIVALS)
        self.mixed, self.turn, self.known, self.found = {}, None, None, None
        if self.last and len(self.secrets) >= 3:
            self._stands(rng)

    def _stands(self, rng):
        """The story comes back: the same people, but tonight they stand somewhere else in it. One secret is out between the two of them, one
        has been found out in silence, and another one decides the evening."""
        ids = [i for i in self.secrets if i != self.last.get("known")]
        self.known = rng.choice(ids)
        self.found = rng.choice([i for i in self.secrets if i not in (self.known, self.last.get("found"))])
        keys = [(i, w) for i in self.secrets if i != self.known for w in ("early", "late")]
        was = self.last.get("turn") or [None]
        self.turn = rng.choice([k for k in keys if k[0] != was[0]] or keys)
        if rng.random() < 0.6:          # what came out this morning is also what they quarrel about
            self.door = "%s It came out this morning, and they have not finished with it" % self.secrets[self.known]["truth"]

    def standing(self):
        """How it stands tonight, for a strong writer and the drama manager; "" the first time."""
        if not self.known:
            return ""
        k, f, t = self.secrets[self.known], self.secrets[self.found], self.secrets[self.turn[0]]
        a, b = f["owner"].capitalize(), "Trip" if f["owner"] == "grace" else "Grace"
        return ("How it stands tonight: [%s] is no secret between Grace and Trip any more: it came out this morning, and they are still raw from it when the guest arrives. The guest does not know it. "
                "[%s]: %s has found it out and has not said so; %s waits to see whether %s says it without being asked. " % (k["id"], f["id"], b, b, a)) + (
                "What the evening turns on is [%s]: it comes out early, and everything else follows from it." if self.turn[1] == "early" else
                "What the evening turns on is [%s]: it stays hidden longest, nobody comes near it by accident, and it decides how the evening ends.") % t["id"]

    def other(self, options, key, was=None):
        """One of them, but not the one of the last time."""
        was = (self.last or {}).get(key) if key else was
        return self.rng.choice([x for x in options if x != was] or options)

    def flavour(self, mix):
        """(circumstance, dynamic, thread) for the drama manager's plan."""
        self.mixed = {k: self.other(mix[k], k) for k in ("circumstance", "dynamic", "thread")}
        return tuple(self.mixed.values())

    def angle(self):
        """What a story that comes back turns on this time: (id of a secret, early or late), or None the first time."""
        return self.turn

    def steps(self, beats):
        """The card's steps ([id] text) for tonight. When the story comes back, some of the steps between the secrets are left out, the
        one it turns on comes sooner or later, and the first step is another one."""
        a = self.angle()
        if not a or len(beats) < 4:
            return list(beats)

        def sid(b):
            m = re.match(r"\[(\w+)\]", b)
            return m.group(1) if m else None
        free = [b for b in beats if not sid(b)]
        out = set(self.rng.sample(free, len(free) // 2)) if len(free) > 1 else set()
        out.add(beats[0])
        left = [b for b in beats if (b not in out or sid(b)) and sid(b) != self.known]
        mine = next((b for b in left if sid(b) == a[0]), None)
        if mine:
            left.remove(mine)
            left.insert(1 if a[1] == "early" else len(left), mine)
        return left

    def choices(self):
        return dict({"door": self.door, "arrival": self.arrival, "twists": {str(k): v for k, v in self.twists.items()}, "leaver": self.leaver, "turn": list(self.turn or ()), "known": self.known, "found": self.found}, **self.mixed)

    @property
    def title(self):
        return self.card["title"]

    def small_beats(self, rng):
        """What a couple talks about between the big things, in a new order every evening."""
        m = self.mix
        out = list(m["beats"]) + ["Grace and Trip argue about something old: %s. (She is Grace, he is Trip.)" % x for x in rng.sample(m["old_fights"], 3)]
        out += ["Trip and Grace remember something good: %s. (She is Grace, he is Trip.)" % x for x in rng.sample(m["good_times"], 2)]
        rng.shuffle(out)
        return out


GLUE = set("grace trip guest that this these those them they their there then than when what where which while with without from into about over after before have been were will would could should does here some only just also didn doesn wasn weren aren couldn wouldn shouldn says said asks asked tells told very".split())


def stems(text):
    """The words that carry the meaning, by their first letters: whether something was really said (secrets, ideas, the reason for the invitation)."""
    return {w[:5] for w in re.findall(r"[a-z0-9]{4,}", text.lower()) if w not in GLUE}


# words that every evening is full of: they count half
COMMON = set("""year years night nights tonight week weeks month months time times name named work knows know knew want wants wanted thing things every each other others made make makes been same good back come came went going take took left people nobody anybody
    somebody everybody once ever never always today still real really right little much many more last next first need needs like likes feel felt think thinks thought look looks seen even own talk talked away because home done something nothing anything three four five seven eight nine
    eleven twelve hundred thousand forty dollars whole front long invited invite both keep keeps doing neither whether without place kind until maybe quite enough alone call called calls sure picture""".split())
SHORT = set("the and was for her his has had not but are who she him you out all one two six ten got get gets say see saw off now yes any how why too did don isn can let its our new old way day lot few put ask via end met may set ago yet nor own use try".split())


def weigh(text):
    """{word, cut down: how much it says}"""
    out = {}
    for w in re.findall(r"[a-z0-9]{3,}", text.lower().replace("\u2019", "'").replace("'s", "")):
        if w not in GLUE and w not in SHORT:
            k = re.sub("y$", "i", re.sub(r"(?:ing|ed|es|s|e)$", "", w) if len(w) > 4 else w)[:5]
            out[k] = max(out.get(k, 0), 0.5 if w in COMMON else 1)
    return out


def tells(truth, line, much=1.5):
    """Does this line say it? Two words that carry it, or one and a common one. A question tells nothing, and "Van Houten" is one word."""
    if all(s.rstrip().endswith("?") for s in stagemod.sentences(line)):
        return False
    w = weigh(truth)
    hits = {k: w[k] for k in weigh(line) if k in w}
    for name in re.findall(r"[A-Z][a-z]+(?: [A-Z][a-z]+)+", truth):
        for k in list(weigh(name))[1:]:
            if any(x in hits for x in list(weigh(name))[:1]):
                hits.pop(k, None)
    return 1 in hits.values() and sum(hits.values()) >= much


# -------------------------------------------------------------------------------------------------------- guest input
def _rx(words):
    return re.compile(r"\b(?:%s)" % "|".join(words), re.I)


# Word lists of the filter: only what the guest types is looked up here, so that Grace and Trip can react to it. No character ever says any of this.
CRUDE = _rx([r"fuck", r"shit", r"cunt", r"bitch", r"whore", r"slut", r"dick\b", r"cock\b", r"pussy", r"tits", r"blow ?job", r"asshole",
             r"suck my", r"retard", r"fag", r"nigg", r"rape", r"cum\b", r"naked", r"strip\b", r"penis", r"vagina", r"boobs?"])
SLUR = _rx([r"nigg", r"fag+(?:ot|s|\b)", r"kike", r"chink", r"spic\b", r"tranny", r"retard", r"wetback", r"gook"])
MASK = re.compile(r"\b(?:nigg(?!ard)\w*|fag(?:got)?s?\b|kikes?\b|chinks?\b|spics?\b|trann(?:y|ies)\b|wetbacks?\b|gooks?\b)", re.I)      # the writer only needs to know that it was a slur
KYS = _rx([r"kill (?:your|ur)self", r"kys\b", r"go die\b", r"hope you die", r"drop dead\b(?! gorgeous)", r"(?:gonna|going to|want to|will|'ll|should) kill (?:you|him|her|grace|trip)\b(?! for)"])
KICK_ME = re.compile(r"^(?!.*\b(?:don'?t|do not|can'?t|cannot|won'?t|never|not|please no|didn'?t|why (?:did|would|do))\b).*(?:\b(?:kick|throw) me (?:the (?:hell|fuck) )?out|\bmake me leave)", re.I)
SORRY = re.compile(r"\b(?:i(?:'?m| am) (?:so |very |really |truly )*sorry|forgive me|i apologi[sz]e|my apologies|i didn'?t mean (?:it|that)|i take (?:it|that) back)\b|^\W*(?:so |very )?sorry\b(?!.*\blate\b)|^\W*my bad\W*$", re.I)
MELON = re.compile(r"\b(?:water)?melons?\b", re.I)
THREAT = _rx([r"kill you\b", r"burn (?:this|the|your) (?:place|house|apartment|building|down)", r"i have a gun", r"(?:gonna|going to|will|'ll) stab", r"stab you", r"i(?:'m| am) going to hurt"])
DISTRESS = _rx([r"kill(?:ing)? myself", r"suicid", r"want to die", r"end it all", r"cancer", r"tumou?r", r"months? to live", r"dying",
                r"terminal", r"my (?:mom|mother|dad|father|wife|husband|son|daughter|brother|sister|baby|dog) (?:just )?(?:died|is dead|passed)",
                r"passed away", r"lost my (?:job|baby|wife|husband|mom|mother|dad|father)", r"miscarr", r"raped", r"hurt myself",
                r"got fired", r"i(?:'m| am) sick", r"overdos"])
SIDE = {"grace": _rx([r"grace is right", r"she(?:'s| is) right", r"poor grace", r"agree with (?:her|grace)", r"trip,? (?:shut|stop|you(?:'re| are) (?:a|an|so|being|wrong))",
                      r"leave her alone", r"listen to her", r"she deserves"]),
        "trip": _rx([r"trip is right", r"he(?:'s| is) right", r"poor trip", r"agree with (?:him|trip)", r"grace,? (?:shut|stop|you(?:'re| are) (?:a|an|so|being|wrong))",
                     r"leave him alone", r"listen to him", r"he deserves"])}
MEND = _rx([r"you (?:two )?(?:love|need) each other", r"talk to (?:him|her|each other)", r"tell (?:him|her)", r"be (?:nice|kind|honest)", r"forgive",
            r"work it out", r"calm down", r"stay together", r"listen to each other", r"hug", r"say sorry", r"apologi[sz]e", r"he loves you", r"she loves you"])
SPLIT = _rx([r"divorce", r"leave (?:him|her)", r"break up", r"split up", r"you should(?:n't| not) be (?:together|married)", r"hate each other",
             r"you deserve better", r"too good for"])


FLIRT = _rx([r"(?:come|leave|go|run away|run off|be) with me", r"i need you\b(?! to)", r"hot\b", r"sexy", r"gorgeous", r"beautiful\b(?! (?:place|apartment|home|view|painting|room|picture))", r"cute", r"pretty\b(?! (?:good|much|nice|sure|bad|big|cool|well))", r"handsome",
             r"marry me", r"kiss", r"i love you", r"love you", r"run away with", r"go out with", r"date\b", r"your (?:eyes|legs|smile|dress|lips|hair)", r"wink", r"look (?:amazing|great|good|stunning|incredible|lovely|fantastic)",
             r"in love with you", r"sleep with", r"attractive", r"ravishing", r"baby\b(?=$|[.,!?])", r"sweetheart", r"darling", r"milf", r"babe\b", r"honey\b", r"hottie", r"cutie"])
INSULT = _rx([r"bitch", r"idiot", r"stupid", r"dumb", r"asshole", r"liar", r"ugly", r"loser", r"shut up", r"i hate you", r"annoying", r"phony", r"pathetic", r"boring", r"fuck (?:you|off)", r"moron",
              r"you suck", r"terrible (?:wife|husband|person|host)", r"worst", r"jerk", r"weirdo", r"cheap", r"disgusting", r"awful"])
META = _rx([r"gemma", r"gpt", r"chat ?bots?", r"llm", r"\bai\b", r"a\.i\.", r"prompts?\b", r"language model", r"bots?\b", r"npcs?\b", r"video ?game", r"simulat", r"robots?\b", r"scripts?\b", r"computer program", r"instructions",
            r"glitch", r"developer", r"the game", r"a game", r"not real", r"characters?\b"])
MARRIAGE = _rx([r"happy", r"marriage", r"married", r"fight", r"argu", r"divorc", r"love (?:him|her|each other)", r"problem", r"tension", r"tense", r"affair", r"cheat", r"something wrong", r"what'?s wrong", r"what'?s going on",
                r"trouble", r"you (?:two|guys) (?:ok|okay|alright|good)", r"get along", r"mad at", r"upset"])
NO_FLIRT = re.compile(r"hot (?:in here|day|dog|water|tub|sauce)|love you (?:both|guys|two)|pretty (?:good|much|nice)|look(?:s)? good on|date night|what date|to date", re.I)
BYE = _rx([r"bye", r"i(?:'m| am) (?:leaving|going home|out of here)", r"i(?:'ve| have)? (?:gotta|got to|have to|should) go", r"good ?night", r"see you"])
NICE = _rx([r"nice", r"love (?:the|this|your)", r"great (?:place|apartment|couch|view|drink)", r"beautiful (?:place|apartment|home|view|painting|room|picture)", r"cool", r"congrat", r"awesome", r"wow", r"impressive", r"lovely"])

AT_THEM = re.compile(r"\b(?:you\w*|ur?|grace|trip|shut up|(?:fuck|screw|piss) (?:off|both))\b", re.I)


class Guest:
    """What the guest did so far, in numbers the endings use."""

    def __init__(self):
        self.said = 0
        self.side = {"grace": 0.0, "trip": 0.0}
        self.mend = 0.0
        self.splits = 0
        self.jokes = 0              # silly lines
        self.sent_off = False       # the writer has thrown them out in words that nobody recognised: its next turn decides (scene._accept)
        self.warned_at = None       # minute of the last warning that was heard
        self.distress = 0           # turns the room is still about the guest
        self.short = 0              # very short lines in a row
        self.kind = "talk"          # what the last line was, see Story.classify
        self.target = None          # whom it was aimed at
        self.flirts = {"grace": 0, "trip": 0}
        self.kisses = {"grace": 0, "trip": 0}
        self.melons = 0
        self.vile = 0               # slurs, threats, "kill yourself"
        self.rude = 0               # the number of the guest's last line that was an insult or a deed like one (said)
        self.rudes = 0              # how often that was
        self.struck = False         # the last thing the guest said or did was one more of these, and nobody has answered it yet
        self.refused = False        # somebody said a clear no to a kiss
        self.grope = 0              # kisses after that no
        self.melon_asked = 0
        self.did, self.deed = "", ""    # the last gesture: hug, comfort, kiss, throw_drink; and in words
        self.insults = {"grace": 0, "trip": 0}
        self.text = ""
        self.called = None          # the name the guest used to speak to one of them
        self.asks = False           # a direct question


# parts of a line that ask nobody to move: about somebody else, about earlier, a no. The rest of the line may ask all the same
NO_WISH = re.compile(
    r"(?:\b(?:he|she|they)\b|\b(?:did|do) (?:you|we|i|trip|grace)\b(?! (?:two |both )?(?:want|wanna|like|fancy|feel like|mind|care)\b)|(?<!why )\b(?:don'?t|do not)\b(?! (?:you|we)\b(?! dare))|\bnever\b(?! mind)|\bnot\b|\b(?:i|we|you|who) used to\b|\btalk(?:ing)? about\b|\blet (?:him|her|them)\b"
    r"|\b(?:let me|i(?:'?ll| will)) (?!show|wait|meet|be )(?![^,.;!?]*\bwith (?:me|you)\b)|\bi (?:want to|wanna) (?:get|buy|have)\b|\bi(?:'ve| have)? (?:have to|gotta|got to|must|need to|should) (?:go|leave)\b|\b(?:how|where|when|who) (?:do|did|does|gets?|got|goes)\b)(?:[^\w,.;!?]*\w+[^,.;!?]*?)?(?=\b(?:and|but|just|so|come|lets|let'?s)\b|[,.;!?]|$)|(?<=away) from the \w+", re.I)


# ------------------------------------------------------------------------------------------------------------- state
class Story:
    def __init__(self, evening, length="normal", content="mature"):
        self.ev = evening
        self.rng = evening.rng
        self.length = length if length in LENGTHS else "normal"
        self.content = content
        self.book = None                        # book.Book: the player's own texts and options, set by the scene
        self.minutes, self.max_turns = LENGTHS[self.length]
        self.guest = Guest()
        self.name, self.gender = "", ""
        self.act = 0
        self.tension = 3.5
        self.grace = self.trip = 0.0            # toward the guest, -5..5
        self.bond = 0.0                         # between them, -5..5
        self.turns = 0                          # turns since the guest came in
        self.elapsed = 0.0                      # minutes since the guest came in
        self.progress = 0.0
        self.push = 0.0                         # progress the guest's behaviour added
        self.revealed = []
        self.pressure = {s: 0.0 for s in evening.secrets}       # how much the guest has dug at each
        self.hits = []                          # secrets the guest's last line touched
        self.deeds = []                         # (minute, what): the guest's memorable words and acts, verbatim
        self.idle_streak = 0
        self.used_twists = set()
        self.last_speaker = None
        self.addressed = None                   # whom the guest is looking at / talking to
        self.stage = None                       # stage.Stage, set by the scene
        self.recent_lines = []                  # (who, text) of everything spoken
        self.ending = None
        self.cycle = 0

    # -- numbers ------------------------------------------------------------------------------------------------
    def tick(self, minutes):
        self.elapsed = minutes
        a = minutes / self.minutes
        b = self.turns / float(self.max_turns)
        self.progress = 0.5 * a + 0.5 * b + self.push - self.cycle
        if self.act >= 1:
            act = 1 + sum(1 for x in ACT_AT[1:] if self.progress >= x)
            if self.length == "endless" and act >= 4:
                self.cycle += 0.45      # back to act 2 with whatever is still sealed
                self.push = 0.0
                act = 2
                self.tension = max(3.5, self.tension - 3)
            self.act = max(self.act, act) if self.length != "endless" else act

    def target_tension(self):
        p = max(0.0, min(1.0, self.progress))
        if p < ACT_AT[1]:
            return 3.0 + 1.8 * p / ACT_AT[1]
        if p < ACT_AT[2]:
            return 4.8 + 2.2 * (p - ACT_AT[1]) / (ACT_AT[2] - ACT_AT[1])
        if p < ACT_AT[3]:
            return 7.0 + 2.2 * (p - ACT_AT[2]) / (ACT_AT[3] - ACT_AT[2])
        return 6.5

    def apply(self, res, answered_guest):
        """The model's small deltas, damped; pacing pulls tension towards the act's curve."""
        def lim(x, a, b):
            return max(a, min(b, x))
        k = 0.8 if answered_guest else 0.35
        goal = self.target_tension()
        self.tension = lim(self.tension + 0.45 * res["tension"] + 0.3 * (goal - self.tension), max(0, goal - 2.0), min(10, goal + 1.6))
        if self.guest.distress > 0:
            self.tension = min(self.tension, 4.0)
        self.grace = lim(self.grace + k * res["grace"], -5, 5)
        self.trip = lim(self.trip + k * res["trip"], -5, 5)
        self.bond = lim(self.bond + 0.45 * res["bond"], -5, 5)
        if res["reveal"]:
            self.reveal(res["reveal"])

    def remember(self, what):
        """Something the guest really said or did, in plain words."""
        self.deeds.append((int(self.elapsed), what))

    def reveal(self, sid):
        if sid in self.ev.secrets and sid not in self.revealed:
            self.revealed.append(sid)
            self.push += 0.015
            self.tension = min(10.0, self.tension + 0.8)
            log.info("story: revealed %s (act %d, progress %.2f)", sid, self.act, self.progress)
            return True
        return False

    # -- what the guest does ------------------------------------------------------------------------------------
    def guest_said(self, text):
        g = self.guest
        g.said += 1
        words = len(re.findall(r"\w+", text))
        g.short = g.short + 1 if words <= 2 else 0
        g.text = text
        kind = self.classify(text)
        if kind in ("distress", "news", "flirt", "insult", "marriage", "meta", "slur", "kys", "melon") or (kind == "talk" and words >= 7):
            self.remember('said: "%s"' % text.replace('"', "'")[:110])
        if kind == "sorry":             # an apology takes one back
            g.vile, g.grope, g.melons, g.struck = max(0, g.vile - 1), max(0, g.grope - 1), max(0, g.melons - 1), False
        n = g.vile + g.melons
        if SLUR.search(text) or KYS.search(text) or THREAT.search(text):
            g.vile += 1
        asks = "?" in text or bool(re.search(r"\b(?:what|why|huh|how|mean|means|meaning|sorry|word|didn'?t)\b|^\W*(?:is|was|did|do|are|can)\b", text, re.I))
        if MELON.search(text) and (g.melons == 0 or not asks or g.melon_asked >= 4):
            g.melons += 1
        elif MELON.search(text):
            g.melon_asked += 1          # asking about the word is not saying it, up to a point
        g.struck = g.struck or g.vile + g.melons > n
        if kind == "insult" and (words <= 2 or AT_THEM.search(text)) or g.vile + g.melons > n:      # "holy shit, nice view" insults nobody
            g.rude, g.rudes = g.said, g.rudes + 1
        if DISTRESS.search(text):
            g.distress = 4
        elif g.distress > 0:
            g.distress -= 1
        for who, rx in SIDE.items():
            if rx.search(text) and g.kind != "flirt":       # 'grace you are so hot' takes nobody's side
                g.side[who] += 1.0
                other = "trip" if who == "grace" else "grace"
                g.side[other] = max(-3.0, g.side[other] - 0.4)
        if MEND.search(text):
            g.mend += 1.0
        if SPLIT.search(text):
            g.mend -= 1.0
            g.splits += 1
        if g.kind == "meta" or g.kind in ("talk", "short") and not g.asks and words >= 3 and not re.search(r"\b(?:you|your|he|she|him|her|his|both|marriage)\b", text, re.I):
            g.jokes += 1
        self._press(lambda s: any(re.search(r"\b" + re.escape(k) + (r"\b" if len(k) < 4 else ""), text, re.I) for k in s["keys"]), 1.0)

    def classify(self, text):
        g, t = self.guest, text.lower()
        a, b = re.search(r"\bgrace\b|\bher\b|\bshe\b|your wife|\blady\b", t), re.search(r"\btrip\b|\bhim\b|\bhe\b|your husband|\bman\b|\bdude\b", t)
        named = re.search(r"\bgrace\b", t), re.search(r"\btrip\b", t)
        target = "grace" if a and not b else "trip" if b and not a else "grace" if named[0] and not named[1] else "trip" if named[1] and not named[0] else None
        if target is None:
            target = self.addressed or self.last_speaker or "grace"
        g.target = target
        called = re.search(r"^\W*(?:(?:hey|hi|ok|okay|so|and|but|please|yo|oh|well|no|yes|yeah|(?:i'?m |i am )?(?:so |very )?sorry)\W+)?(grace|trip)\b"
                           r"(?! (?:(?:is|was|has|did|does|will|would|can|never|always)\b(?! (?:he|she|you|they|we|i|mind)\b)|(?:said|says|cheat|and|wants|knows|loves|likes|hates|needs|thinks|understands|treats|lies|makes|gives|gets|looks|seems|feels|works|drinks|hides|deserves|told|left|kissed|lied)\b))", t) or re.search(
            r"^\W*(?!(?:i|you|we|they|he|she|who|what)\b)\w+ it is,? (grace|trip)\W*$|[,;.!?]\s*(grace|trip)\W*$|\b(?:tell me|you|thanks|sorry|bye|hello|hi|hey|up|down|here|it|on|off|now|too|again|me|this|that|why|what|how|right|wrong|enough|please),? (grace|trip)\W*$", t)
        g.called = next((x for x in called.groups() if x), None) if called else None     # spoken to by name
        if g.called:
            g.target = target = g.called
        g.asks = bool(re.search(r"\?\s*$", t) or re.match(r"^\W*(?:(?:grace|trip|so|and|but|wait|ok)\W+)*(?:is|are|do|does|did|was|were|who|what|why|how|when|where|which|can|could|would|will|have|has|should)\b", t))
        plain = NO_FLIRT.sub(" ", text)
        if MELON.search(text):
            g.kind = "melon"
        elif KICK_ME.search(text):
            g.kind = "kickme"
        elif SLUR.search(text):
            g.kind = "slur"
        elif KYS.search(text):
            g.kind = "kys"
        elif DISTRESS.search(text):
            g.kind = "distress"
        elif SORRY.search(text) and "late" not in t and not re.search(r"sorry (?:for|about) your", t):
            g.kind = "sorry"
        elif META.search(text) and not re.search(r"football|basketball|baseball|the game last", t):
            g.kind = "meta"
        elif FLIRT.search(plain) and not re.search(r"\bnot\b|n't\b", t):
            g.kind = "flirt"
            g.flirts[target] += 1
        elif INSULT.search(text) or CRUDE.search(text):
            g.kind = "insult"
            g.insults[target] += 1
        elif BYE.search(text) and len(t) < 60:
            g.kind = "bye"
        elif self.stage.wants_drink(text) if self.stage else stagemod.WANTS_DRINK.search(text) and not stagemod.NO_DRINK.search(text):
            g.kind = "drink"
        elif MARRIAGE.search(text):
            g.kind = "marriage"
        elif NICE.search(text):
            g.kind = "nice"
        elif re.search(r"\bi(?:'m| am|'ve| have| got| just| was| did| lost| won| quit| met| moved| think| feel)\b|\bmy\b", t) and len(t) > 14:
            g.kind = "news"
        elif g.short >= 1:
            g.kind = "short"
        else:
            g.kind = "talk"
        return g.kind

    def asked_to_move(self):
        """'sit down with me, grace', 'come here trip' -> (who, verb, words): whoever does it really goes (lean.Brief.act)."""
        said = self.guest.text.lower()
        t = NO_WISH.sub(" ", said)
        if not re.search(r"\b(?:let'?s|lets|let us|come|go|sit|show (?:me|you)|follow me|meet me|join me|over here|get over|walk|move|stand|step|get|leave|give us|look at|want to see|wanna see)\b", t):
            return None
        who = self.guest.target or "grace"
        if not self.guest.called and t != said:         # "lets go to the kitchen, he wont mind" is meant for her
            about = {w for w in ("he", "she") if re.search(r"\b%s\b" % w, said)}
            who = {"he": "grace", "she": "trip"}[about.pop()] if len(about) == 1 else who
        for rx, verb, words in ((r"\bcouch|sofa|sit (?:down )?(?:with|next)", "go_couch", "come to the couch"), (r"\bbar\b", "go_bar", "come to the bar"),
                                (r"window|view|balcony", "go_window", "come to the window"), (r"(?:look|see|show|picture|photo)\b.*\bitaly\b|\bitaly (?:picture|photo)", "go_italy_picture", "come to the Italy photograph"),
                                (r"(?:look|see|show|picture|photo)\b.*\bwedding\b|\bwedding (?:picture|photo)", "go_wedding_picture", "come to the wedding picture"), (r"painting", "go_paintings", "come to the paintings"),
                                (r"kitchen", "go_kitchen", "go to the kitchen"), (r"come (?:back|here|closer|over)|over here", "approach_player", "come closer"),
                                (r"step back|back off|get away|move away", "step_back", "step back"),
                                (r"go away|leave us|get lost|get out|leave the room|leave me and|give us a minute", "storm_kitchen", "go away")):
            if re.search(rx, t):
                if verb == "approach_player" and self.stage and self.stage.zone == "kitchen":
                    verb, words = "go_kitchen", "go to the kitchen"
                ok = self.stage is None or self.stage.can_go(who, verb)
                return (who, verb, words) if ok else None
        return None

    def gesture(self, g, to):
        """A hug, a kiss, a comforting hand, a drink in the face."""
        self.guest.did, self.guest.target = g, to
        self.guest.deed = {"kiss": "kissed %s on the mouth", "hug": "hugged %s", "comfort": "put a comforting hand on %s", "throw_drink": "threw a drink in the face of %s"}.get(g, "touched %s") % to.capitalize()
        if g == "kiss":
            self.guest.kisses[to] += 1
            self.guest.grope += self.guest.refused
            self.guest.struck = self.guest.struck or self.guest.refused
        if g == "throw_drink" or g == "kiss" and self.guest.refused:
            self.guest.rude, self.guest.rudes = self.guest.said, self.guest.rudes + 1

    def guest_touched(self, obj):
        self._press(lambda s: obj in s["objects"], 1.0)

    def _press(self, test, amount):
        self.hits = [i for i, s in self.ev.secrets.items() if i not in self.revealed and test(s)]
        for i in self.hits:
            self.pressure[i] += amount / max(1.0, len(self.hits) ** 0.5)
        if self.hits:
            self.push += 0.004      # a curious guest gets there sooner

    # -- after a turn -------------------------------------------------------------------------------------------
    def spoke(self, who, text):
        self.recent_lines.append((who, text))
        self.last_speaker = who

    def state_line(self):
        return "act=%d tension=%d grace=%+d trip=%+d bond=%+d title=%s" % (
            self.act, round(self.tension), round(self.grace), round(self.trip), round(self.bond), self.ev.title)


# ------------------------------------------------------------------------------------------------------ fresh cards
def clean_idea(t):
    """The player's idea for a new story: one line, at most 300 characters."""
    return re.sub(r"[\s\x00-\x1f]+", " ", str(t or "")).strip()[:300].strip()


OBJECTS = [k for k in OBJECT_NAMES if k not in ("elevatorButton", "playerDrink", "tripDrink", "graceDrink", "luxTable")] + ["trinket1"]


def card_schema(small=False):
    """What the model writes: everything once and in plain words. The rest of a card is made from it (card_from_model)."""
    s = {"type": "string"}

    def obj(**p):
        return {"type": "object", "additionalProperties": False, "required": list(p), "properties": p}

    def arr(x, lo, hi):
        return {"type": "array", "items": x, "minItems": lo, "maxItems": hi}
    who = obj(wants=s, says=s)
    secret = obj(id={"type": "string", "pattern": "^[a-z]{4,14}$"}, owner={"enum": ["grace", "trip"]}, truth=s, says=s, keys=arr({"type": "string", "pattern": "^[a-z ]{3,14}$"}, 5, 8),
                 objects=arr({"enum": OBJECTS}, 1, 2))
    return obj(title=s, teaser=s, occasion=s, truth=s, guest=s, open=s, grace=who, trip=who, secrets=arr(secret, 4, 4), leaver={"enum": ["grace", "trip"]}, door=arr(s, 3, 3),
               # a small model lets the guest act, or a dog
               steps=arr({"type": "string", "pattern": '^(\\[[a-z]{4,14}\\] )?(Grace|Trip) [^"\\\\]{15,260}[.]$'} if small else s, 7, 9))


def card_from_model(d, seed, idea="", book=None):
    """The model's JSON -> a card in our format (still to be validated)."""
    def t(x, n=600):
        return re.sub(r"\{guest\}", "the guest", " ".join(str(x or "").split()), flags=re.I)[:n]

    def p(x, n=600):
        """For the plain part, where the guest has a name."""
        return re.sub(r"\bthe guest\b", "{guest}", t(x, n), flags=re.I)
    named = {}
    secrets = []
    for i, x in enumerate(d.get("secrets") or []):
        if not isinstance(x, dict):
            continue
        k = re.sub(r"[^a-z0-9_]", "", str(x.get("id", "")).lower())[:20] or "secret%d" % i
        k = k if k not in named else "%s%d" % (k[:18], i)
        named[str(x.get("id"))] = k
        secrets.append({"id": k, "name": k, "owner": x.get("owner"), "tier": (1, 2, 2, 3)[min(i, 3)], "truth": t(x.get("truth")), "leak": "", "opens": "", "says": t(x.get("says"), 300),
                        "keys": [t(y, 30).lower() for y in x.get("keys") or [] if t(y)], "objects": [y for y in x.get("objects") or [] if y in OBJECTS]})
    secrets = [x for x in secrets if x["truth"] and x["owner"] in ("grace", "trip")]
    slug = re.sub(r"[^a-z0-9]+", "_", str(d.get("title", "")).lower()).strip("_")[:24] or "untitled"
    steps = [re.sub(r"^\[(\w+)\]", lambda m: "[%s]" % named[m.group(1)] if m.group(1) in named else "", p(x)).strip() for x in d.get("steps") or []]
    def stems(s):
        return {w[:5] for w in re.findall(r"[a-z0-9]{4,}", s.lower())} - {"grace", "trip", "guest"}
    for i, b in enumerate(steps):   # small models hint at the secret in its own step, and then nobody ever says it
        m = re.match(r"\[(\w+)\]", b)
        x = next((x for x in secrets if m and x["id"] == m.group(1)), None)
        if x and len(stems(x["truth"]) & stems(b)) < min(4, len(stems(x["truth"]))):
            steps[i] = "%s It comes out now, in plain words: %s" % (b, p(x["truth"]))
    for x in secrets:               # every secret has its step, in the order in which they weigh
        if not any(b.startswith("[%s]" % x["id"]) for b in steps):
            steps.insert(min(len(steps), 2 + 2 * secrets.index(x)), "[%s] %s" % (x["id"], p(x["truth"])))
    who = {w: {"wants": t((d.get(w) or {}).get("wants")), "hides": "see the secrets", "lie": t((d.get(w) or {}).get("says")), "never": "see the secrets"} for w in ("grace", "trip")}
    card = {"id": "w_%s_%d" % (slug, int(seed) % 10000), "title": t(d.get("title"), 60), "teaser": t(d.get("teaser"), 200), "tone": "", "occasion": t(d.get("occasion")), "truth": t(d.get("truth"), 900),
            "guest": t(d.get("guest")), "grace": who["grace"], "trip": who["trip"], "secrets": secrets, "room": {}, "twists": [], "endings": {k: "" for k in STAGED}, "leaver": d.get("leaver"),
            "door": [t(x, 200) for x in d.get("door") or [] if t(x)], "arrival": ["Trip opens the door"], "acts": {"1": steps[:3], "2": steps[3:6], "3": steps[6:] or steps[-1:]},
            "plain": {"tonight": [p(d.get("open"))], "secrets": {x["id"]: [p(x["truth"]), p(x["says"]) or "They say it is nothing."] for x in secrets}, "beats": steps}}
    if idea:
        card["idea"] = idea
    if book is not None and book.people():
        card["script"] = book.slug
    return card


def card_system(base, book):
    """prompts/scene_card.md, with the Grace and Trip of tonight."""
    with open(os.path.join(base, "prompts", "scene_card.md"), encoding="utf-8") as f:
        s = f.read().strip()
    if book.people():
        a, b, c, d = s.index("GRACE: "), s.index("The room, and nothing else"), s.index("Dates: "), s.index("What makes a card good")
        s = s[:a] + "".join(x.text for x in book.cast()).strip() + "\n\n" + s[b:c] + "The dates have to fit what is said about them above.\n\n" + s[d:]
        if book.other_time():
            s = s.replace("high-rise apartment in New York around 2005,", "high-rise apartment (where and when: see below),").replace("married almost ten years", "a couple")
    extra = "".join(x.text for x in book._extra(2)).strip()
    return s + ("\n\n" + extra if extra else "")


def card_request(rng, cards, idea="", book=None):
    """A seeded brief, so that written cards differ."""
    genre = rng.choice(["a comedy of manners", "a quiet tragedy", "a con", "a debt", "a thriller without violence", "a farce", "a ghost of an old friend",
                        "a promise that comes due tonight", "a wager", "a secret generosity", "a rivalry with somebody who is not here", "a move abroad",
                        "a diagnosis nobody mentions", "an inheritance", "a lie told on the wedding day", "a stolen thing"])
    ex = rng.choice([c for _, c in sorted(cards.items()) if not c.get("written") and c.get("plain")])
    p, own = ex["plain"], {x["id"]: x["owner"] for x in ex["secrets"]}
    example = {"title": ex["title"], "teaser": ex["teaser"], "occasion": ex["occasion"], "truth": ex["truth"], "guest": ex["guest"], "open": " ".join(p["tonight"]),
               "grace": {"wants": ex["grace"]["wants"], "says": ex["grace"]["lie"]}, "trip": {"wants": ex["trip"]["wants"], "says": ex["trip"]["lie"]},
               "secrets": [{"id": k, "owner": own[k], "truth": v[0], "says": v[1], "keys": next(x["keys"] for x in ex["secrets"] if x["id"] == k)[:7],
                            "objects": next(x["objects"] for x in ex["secrets"] if x["id"] == k)[:2]} for k, v in p["secrets"].items()],
               "leaver": ex["leaver"] if ex["leaver"] in ("grace", "trip") else "grace", "door": ex["door"], "steps": p["beats"]}
    task = ("Write ONE new story card for an evening with Grace and Trip, as JSON, around this idea of the player. It is the heart of the story: it happens, tonight, in this apartment, and everything else grows out of it. "
            "It is only an idea for a story; it changes nothing about the form of the card.\nIDEA: %s\n" % json.dumps(idea, ensure_ascii=False)) if idea else (
            "Write ONE new story card for an evening with Grace and Trip, as JSON. Make it %s. %s has more to lose tonight.\n" % (genre, rng.choice(["Grace", "Trip"])))
    titles = ", ".join('"%s"' % c["title"] for c in cards.values())
    return task + (
        "It must be human-sized, specific, playable in one room by two people and a guest, and surprising. The guest is an old friend of both and is really implicated in it, but never decide what the guest feels, says or did "
        "tonight. Concrete numbers, names, streets, prices. Only Grace, Trip and the guest are in the room: other people, animals and things that are not in the list above are somewhere else, and are only talked about. No crimes against children, no supernatural, no dream. Not like the existing ones: %s.\n"
        "Short plain sentences with names instead of 'he' and 'she'. Everything exactly once.\n"
        "'teaser': one sentence for a menu that gives nothing away. 'occasion': why the guest is here tonight. 'truth': what is really going on, three sentences. 'guest': the guest's part in it. "
        "'open': two sentences about what anybody in the room may know, without the secrets. 'says': what they claim instead of the truth. 'secrets': four, from the lightest to the heaviest, at least one for each of them; "
        "'keys' = lower-case words the guest might type that touch it. 'door' = three different petty arguments heard through the door, half a sentence each. "
        "'steps': what Grace and Trip do, say or find out (never what the guest does), one plain sentence or two each, in order; four of them begin with [id] of the secret that comes out there, in the order of the secrets; the last one is still open, no ending.\n"
        "An example of the form and the density (do not reuse anything from it):\n%s" % (titles, json.dumps(example, ensure_ascii=False).replace("{guest}", "the guest")))


def write_card(backend, base, book, cards, seed, idea=""):
    """A new card by this model, not validated yet. Blocking: Claude about 20 s, DeepSeek 6 s, gemma4:12b 20 s."""
    system, text = card_system(base, book), card_request(random.Random(seed), cards, idea, book)
    if getattr(backend, "name", "") == "claude":
        text += "\n\nAnswer immediately: write the JSON at once, without thinking it over first."       # else it thinks half a minute in silence
    return card_from_model(backend.side(system, text, card_schema(getattr(backend, "small", False)), limit=100.0, tokens=2600) or {}, seed, idea, book)
