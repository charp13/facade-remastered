"""What is physically true in the room, and what the two bodies do.

lean.Brief.facts() tells the writer what is true here. `verbs()` says which actions make sense for a character now, `body()` adds the
obvious actions the model left out, from the text and the mood. `fix_period()` keeps the evening in 2005.
"""
import random
import re

YEAR = 2005
LOOKS = "Trip wears a green sweater and grey trousers, Grace a light blue sleeveless top and grey trousers: no suit, no tie, no jacket, no dress"
WHOM = {"grace": "Grace", "trip": "Trip"}
OTHER = {"grace": "trip", "trip": "grace"}

GESTURES = ("cross_arms", "hands_on_hips", "open_arms", "point", "shrug", "plead", "dismiss", "suggest", "think", "clear_throat")
MOVES = ("approach_player", "approach_spouse", "step_back", "turn_away", "face_spouse", "face_player")
PLACES = {"go_bar": "at the bar", "go_window": "at the window", "go_couch": "by the couch", "go_kitchen": "in the kitchen, out of sight",
          "storm_kitchen": "in the kitchen, out of sight", "go_italy_picture": "at the Italy photograph", "go_wedding_picture": "at the wedding picture",
          "go_paintings": "at the paintings", "go_door": "at the front door", "go_phone": "at the phone"}
STAY = 28.0             # seconds a go_* verb keeps somebody at that place
MIX = 50.0              # seconds Trip needs to mix and serve
NO_SHOW = 85.0          # after this long the game would have reported glasses: something went wrong, forget the drinks

# words in a line -> object to look at (ACT look_at)
LOOK = [(r"\b(couch|sofa)\b", "couch"), (r"\b(wedding (?:picture|photo)|at the wedding)\b", "weddingPicture"), (r"\bitaly\b", "italyPicture"),
        (r"\b(brass bull|the bull)\b", "brassbull"), (r"\b(little tree|the tree)\b", "littleTreePainting"), (r"\bmao\b", "maoPainting"),
        (r"\b(big painting|abstract)\b", "bigAbstractPainting"), (r"\bthe rug\b", "rug"), (r"\bthe plant\b", "plant"), (r"\beight ?ball\b", "eightball"),
        (r"\b(the phone|answering machine|the machine)\b", "phone"), (r"\b(armoire|closet)\b", "cabinet"), (r"\b(the window|the view|the city|skyline)\b", "viewWindow"),
        (r"\b(the bar|the bottles?)\b", "bar"), (r"\b(the front door|the elevator)\b", "frontDoor"), (r"\b(sketch(?:es)?|gowns?)\b", "gownsketch1")]
LOOK = [(re.compile(a, re.I), b) for a, b in LOOK]

DRINK = r"(?:drink|glass|martini|merlot|wine|scotch|whisk(?:e)?y|vodka|gin|cocktail|champagne|bottle|sangria|negroni|manhattan|bourbon|round|double|something (?:cold|strong|stronger|nice))"
PROMISE = re.compile(
    r"\b(?:let me|i'?ll|i(?:'m| am) (?:going to|gonna)|lemme|allow me to|time to|i can|i was about to)\b[^.?!]{0,30}\b(?:pour|mix|fix|make|get|open|build|shake|stir|start)\b[^.?!]{0,40}(?:\b%s|\b(?:you one|a real one|us all one)\b)"
    r"|\blet me (?:pour|mix)\b|\b%ss?\b[^.?!]{0,12}\bcoming (?:right )?up\b|\bi(?:'m| am) (?:pouring|mixing|making (?:you|us|the drinks|drinks)|getting (?:the ice|your drink|you a drink))\b" % (DRINK, DRINK), re.I)
ORDER = re.compile(r"\btrip\b[^.?!]{0,30}\b(?:make|get|pour|fix|mix|give)\b[^.?!]{0,30}\b%s|\b(?:make|get|pour|fix) (?:him|her|them|us|(?:the |our )?\w+) (?:a|some|one|something)\b[^.?!]{0,20}" % DRINK, re.I)
WANTS_DRINK = re.compile(r"\b(?:drinks?|vodkas?|beers?|wines?|martinis?|whisk(?:e)?ys?|scotch|gin|rum|tequila|cocktails?|champagne|thirsty|booze|bourbon|margaritas?|shots?|corkscrew|a toast"
                         r"|(?:get|getting|got|be) (?:\w+ )?(?:hammered|wasted|drunk|tipsy|smashed|plastered)|pour (?:me|us|it|them|one|some|the))\b", re.I)
# only about drinks when drinks were the subject a moment ago: "go then", "hurry up", "where are they"
GO_ON = re.compile(r"\b(?:pour|go then|then go|go on then|go get|go ahead|get (?:them|it|one|some)|hurry|come on|do it|still waiting|i(?:'?m| am) waiting|where(?:'s| is| are) (?:it|they|mine|my|the|our)|yes please|sure|please)\b", re.I)
AGAIN = re.compile(r"\b(?:another|refill|top (?:you|that|it) (?:up|off)|fill (?:you|that|it) up|fresh|second|one more|a new)\b", re.I)
DRINKS = re.compile(r"\b(?:drinks?|glass(?:es)?|martinis?|merlot|wine|scotch|whisk(?:e)?y|vodka|gin|cocktails?|champagne|bottle|corkscrew|bourbon|toast|pour(?:ed|ing)?)\b", re.I)
# anybody, not only Trip, says that the drinks are on their way: then somebody has to go
ON_THE_WAY = re.compile(
    r"\b(?:i'?m|i am|we'?re|i'?ll|i will|we'?ll|let me|lemme|let'?s|i can)\b(?! (?:not|never))[^.?!]{0,28}\b(?:get|getting|grab|grabbing|fetch|fetching|find|finding|pour|pouring|mix|mixing|open|opening|fix|fixing"
    r"|make|making|bring|bringing|have|drink|start with|stick to)\b[^.?!]{0,28}\b(?:glasses|glass|drinks?|corkscrew|ice|bottle|champagne|wine|martinis?|scotch|whisk(?:e)?y|vodka|gin|cocktails?)\b"
    r"|\bi(?:'?ve got| have) (?:a|the|some) (?:\w+ )?(?:bottle|corkscrew|glasses|martinis?|wine|champagne)\b|\b(?:pour|open) (?:the|those|that|some) (?:\w+ )?(?:drinks?|champagne|wine|bottle|glasses)\b"
    r"|\bthe corkscrew\b|\bdrinks?\b[^.?!]{0,20}\b(?:coming|on (?:the|their) way)\b|\btime for (?:a|the) (?:drink|toast)\b", re.I)
REFUSES = re.compile(r"\b(?:no|not|nobody|never|won'?t|can'?t|cannot|don'?t|enough|water|sober|coffee|later)\b", re.I)        # the answer to "a vodka, please" was not a yes
FIRM = re.compile(r"\b(?:you'?ve had enough|no more|not (?:one|another|a) (?:more )?(?:drop|drink|glass)|won'?t|cut off)\b", re.I)
NO_DRINK = re.compile(r"\b(?:no (?:thanks|thank you|drinks?|alcohol)|don'?t (?:want|drink)|do not drink|not thirsty|i'?m sober|nothing for me|did ?n.?t drink|did not drink)\b", re.I)
KITCHEN = re.compile(r"\b(?:let me|i'?ll|i(?:'m| am) going to)\b[^.?!]{0,30}\b(?:check (?:on )?the (?:oven|food|chicken|kitchen)|get (?:the|some|you some|you a glass of) (?:ice|water|cheese|food|snacks|glass of water)|be right back|be in the kitchen)", re.I)
# claims that a drink exists or was drunk
CLAIM = re.compile(r"\b(?:it'?s the (?:champagne|wine|scotch|gin|vodka|drink|martini)s?|(?:your|her|his|my|our) (?:glass|drink|martini|wine|champagne)|you(?:'ve| have)? (?:had (?:a|one|two|three|too many|too much|enough)\b(?! nap| dog| day| point| chance| good)|drunk|finished your)|(?:another|second|third) (?:drink|glass|round|one)|"
                   r"refill|top (?:you|that|it) (?:up|off)|cheers|drink up|sip (?:it|that)|how(?:'s| is) (?:the|your) (?:drink|wine|martini)|while it'?s cold)\b", re.I)


def straight(text):
    """With I'll instead of I\u2019ll."""
    return text.replace("\u2019", "'").replace("\u2018", "'")


class Stage:
    """Physical facts, updated from the game's events and from the actions we send."""

    def __init__(self, now, rng=None):
        self.now = now                  # clock function
        self.rng = rng or random.Random()
        self.name, self.gender = "", ""
        self.t_enter = None
        self.zone, self.near = "outside", "none"
        self.held = None                # object the guest holds (readable name)
        self.held_key = None
        self.held_at = -99.0
        self.glass = {"guest": False, "trip": False, "grace": False}
        self.reported = False           # the game sends `glasses` events
        self.asked_drink = -1e9     # when the guest last asked for one
        self.asks = 0               # how often they asked and got nothing
        self.drink_talk = -1e9      # when drinks were last the subject
        self.phone_by = ""          # who went to the phone
        self.mixing = None              # time Trip started
        self.served = 0                 # times glasses appeared
        self.round_at = None            # Trip has gone for another round
        self.got_at = -1e9          # when somebody last got a glass
        self.sips = {"grace": 0, "trip": 0}
        self.place = {"grace": (None, 0.0), "trip": (None, 0.0)}      # (verb, until)
        self.moved = {"grace": -99.0, "trip": -99.0}
        self.phone = None               # None | ("ringing", t) | ("machine", t) | ("guest", t)
        self.last = []                  # (who, verb) of the last actions
        self.flow = []                  # did the last lines carry an action?

    # -- events ---------------------------------------------------------------------------------------------------
    def glasses(self, guest, trip, grace):
        new = {"guest": bool(guest), "trip": bool(trip), "grace": bool(grace)}
        got = [k for k in new if new[k] and not self.glass[k]]
        self.reported = True
        self.glass = new
        if got:
            self.served += 1
            self.asks = 0
            self.got_at = self.now()
        if new["guest"] or (new["trip"] and new["grace"]):
            self.mixing = None
        return got

    def tick(self):
        """Without a report from the game: assume the drinks were served, or never came."""
        if self.mixing is not None:
            t = self.now() - self.mixing
            if not self.reported and t > MIX:
                self.glass = {"guest": True, "trip": True, "grace": True}
                self.mixing = None
                self.served += 1
            elif t > NO_SHOW:
                self.mixing = None
        if self.phone and self.now() - self.phone[1] > 120:
            self.phone = None

    def is_mixing(self):
        self.tick()
        return self.mixing is not None

    def any_glass(self):
        return any(self.glass.values())

    def dry(self):
        """Nobody has a drink and none is being made."""
        return not self.any_glass() and not self.is_mixing()

    def another_round(self):
        """There are drinks, and the guest can have another: the same glass again, or one from the bar if theirs was never taken or is gone."""
        t = self.now()
        if not self.any_glass() or self.mixing is not None or self.round_at is not None and t - self.round_at < 40:
            return False
        return self.glass["guest"] or t - self.got_at > 25          # Trip may still be on his way with the first one

    def on_the_way(self, text):
        """The line promises drinks that do not exist yet. Whoever says it: the game lets Trip make them."""
        t = straight(text)
        return bool(PROMISE.search(t) or ON_THE_WAY.search(t)) and (self.dry() or self.another_round() and (not self.glass["guest"] or bool(AGAIN.search(t))))

    def wants_drink(self, text):
        """The guest asks for a drink, in so many words or because it was just talked about."""
        t = straight(text)
        if NO_DRINK.search(t):
            return False
        return bool(WANTS_DRINK.search(t) or GO_ON.search(t) and self.now() - self.drink_talk < 60 and self.dry())

    def at(self, who):
        v, until = self.place[who]
        if v in ("go_kitchen", "storm_kitchen"):
            return v
        return v if v and self.now() < until else None

    def in_kitchen(self, who):
        return self.at(who) in ("go_kitchen", "storm_kitchen")

    def did(self, who, verb):
        """An action was sent."""
        if verb == "-":
            return
        t = self.now()
        self.last = (self.last + [(who, verb)])[-10:]
        if verb in PLACES:
            self.place[who] = (verb, t + STAY)
            self.moved[who] = t
        elif verb in ("approach_player", "approach_spouse", "come_back"):
            self.place[who] = (None, 0.0)
            self.moved[who] = t
        elif verb == "make_drinks":
            self.mixing = t
            self.place["trip"] = ("go_bar", t + MIX)
            self.moved["trip"] = t
        elif verb == "refill":
            self.round_at = t
            self.place["trip"] = ("go_bar", t + 9)
            self.moved["trip"] = t
        elif verb == "sip":
            self.sips[who] += 1

    def undo(self, who, verb):
        """The line was cut before its action began."""
        if verb == "make_drinks":
            self.mixing = None
        if verb in PLACES or verb == "make_drinks":
            self.place[who] = (None, 0.0)

    # -- bodies ---------------------------------------------------------------------------------------------------
    def verbs(self, who, tension=3.0):
        """Actions that make sense now, freshest first. Without '-'."""
        if who == "trip" and self.mixing is not None:
            return []
        recent = [v for w, v in self.last[-7:] if w == who] + [v for w, v in self.last[-2:]]
        if self.in_kitchen(who):
            return ["come_back"]
        out = [v for v in GESTURES + MOVES if v not in recent]
        if self.now() - self.moved[who] > 24:
            here = self.at(who)
            busy = self.at(OTHER[who])
            out += [v for v in ("go_bar", "go_window", "go_couch", "go_italy_picture", "go_wedding_picture", "go_paintings", "go_kitchen")
                    if v != here and v != busy and v not in recent]
            if tension >= 6.5 and not self.in_kitchen(OTHER[who]):
                out.append("storm_kitchen")
        if self.in_kitchen(OTHER[who]):
            out = [v for v in out if v not in ("go_kitchen", "approach_spouse", "face_spouse")]
        if self.glass[who] and self.sips[who] < 8 and "sip" not in recent:
            out.append("sip")
        if tension >= 7.5:
            out.append("cry")
        return out

    def wander(self, who):
        """A place this character could drift to now, or None."""
        ok = [v for v in self.verbs(who) if v in PLACES and v not in ("go_kitchen", "storm_kitchen")]
        return self.rng.choice(ok) if ok else None

    def body(self, line, text, do, tension):
        """Final action of a line: repairs what cannot be, adds what is obvious. -> (verb, look_at object or None)"""
        who, to = line.who, line.to
        text = straight(text)
        low = text.lower()
        obj = next((o for rx, o in LOOK if rx.search(text)), None)
        ok = self.verbs(who, tension)
        if self.in_kitchen(who):
            return "come_back", None
        if who == "trip":
            if self.mixing is not None:
                return "-", None
            if not self.any_glass() and (do == "make_drinks" or self.on_the_way(text) or do == "go_bar" and self.now() - self.asked_drink < 45):
                return "make_drinks", None
            if self.another_round() and (do in ("make_drinks", "refill") or self.on_the_way(text)):
                return "refill", None
        elif (do == "make_drinks" or do in ("-",) + GESTURES and self.on_the_way(text)) and self.dry():
            return "go_bar", None       # she goes along; Trip does the mixing (scene.py)
        if do == "make_drinks":
            do = "-"
        if do == "come_back":
            do = "face_player"
        if do == "sip" and not self.glass[who]:
            do = "-"
        if do == "-" and KITCHEN.search(text) and "go_kitchen" in ok:
            do = "go_kitchen"
        if do != "-":
            self.flow = (self.flow + [1])[-8:]
            return do, obj if do in ("point", "suggest", "shrug", "-") else None
        # nothing chosen: two lines in three may stay still, but not the obvious ones
        density = sum(self.flow[-6:]) / 6.0 if len(self.flow) >= 6 else 0.3
        m, s = line.mood, line.strength
        hot = m in ("angry", "impatient")
        cand = []
        if to == OTHER[who] and "?" in text:
            cand.append(("face_spouse", 0.75))
        if re.search(r"\b(?:look at (?:this|that|it|her|him)|see that|this one|that one|over there|right there)\b", low):
            cand.append(("point", 0.9))
        if re.search(r"\b(?:sit down|sit|have a seat|make yourself|come in|come on in)\b", low):
            cand.append(("suggest", 0.8))
        if re.search(r"\b(?:i (?:didn'?t|never|did not|wasn'?t)|that'?s not (?:true|fair|what)|not my fault|what'?s that supposed)\b", low):
            cand.append(("cross_arms" if s < 2 else "hands_on_hips", 0.7))
        if re.search(r"\b(?:please|come on|i'?m begging|for once)\b", low):
            cand.append(("plead", 0.6))
        if re.search(r"\b(?:whatever|never ?mind|forget it|fine\.|drop it|not now|enough)\b", low):
            cand.append(("dismiss", 0.7))
        if re.search(r"\b(?:i don'?t know|who knows|no idea|maybe|apparently|i guess)\b", low):
            cand.append(("shrug", 0.6))
        if m == "hurt" and s >= 2:
            cand.append(("turn_away", 0.6))
        if hot and s >= 2:
            cand.append(("point" if to == OTHER[who] else "hands_on_hips", 0.6))
        if hot and s == 1:
            cand.append(("cross_arms", 0.35))
        if m == "anxious" and s >= 1:
            cand.append(("clear_throat" if who == "trip" else "think", 0.3))
        if m == "happy" and s >= 2 and to == "guest":
            cand.append(("open_arms", 0.45))
        if to == OTHER[who]:
            cand.append(("face_spouse", 0.3))
        for v, p in cand:
            if v in ok and self.rng.random() < p * (1.25 if density < 0.34 else 0.5 if density > 0.6 else 1.0):
                do = v
                break
        self.flow = (self.flow + [0 if do == "-" else 1])[-8:]
        return do, obj

    def look(self, line, do):
        """Where the eyes go at the start of the line."""
        if line.to == "nobody":
            return "down" if line.mood == "hurt" else "away"
        if line.mood == "hurt" and line.strength >= 2 and self.rng.random() < 0.5:
            return "down"
        if do == "turn_away":
            return "away"
        return {"guest": "player"}.get(line.to, line.to)

    # -- text -----------------------------------------------------------------------------------------------------
    def false_claim(self, text):
        """The line talks about a drink nobody has."""
        self.tick()
        text = straight(text)
        return not self.any_glass() and not self.served and bool(CLAIM.search(text)) and not PROMISE.search(text) and not ON_THE_WAY.search(text)


# ------------------------------------------------------------------------------------------------------------- period
MODERN = [(r"\b(?:smart ?phones?|i ?phones?|androids?)\b", "cell phone"), (r"\btext(?:ed)? me on (?:whatsapp|signal|messenger)\b", "called me"),
          (r"\b(?:whatsapp|facetime|messenger|slack|discord)\b", "the phone"), (r"\b(?:instagram|facebook|tik ?tok|snapchat|twitter|linkedin|social media|reddit)\b", "the papers"),
          (r"\b(?:netflix|hulu|spotify|streaming(?: service)?|youtube)\b", "cable"), (r"\bpodcasts?\b", "radio show"), (r"\bubers?\b", "cab"), (r"\bairbnbs?\b", "hotel"),
          (r"\bzoom (?:call|meeting)s?\b", "conference call"), (r"\bselfies?\b", "picture"), (r"\bemojis?\b", "exclamation marks"), (r"\b(?<!-)apps\b", "programs"), (r"\bapp\b", "program"),
          (r"\bwi-?fi\b", "cable"), (r"\b(?:hash ?tags?|influencers?)\b", "magazines"), (r"\bgoing viral\b", "getting around"), (r"\bwent viral\b", "got around"),
          (r"\b(?:covid|the pandemic|lockdown)\b", "the blackout"), (r"\b(?:tesla|cybertruck)\b", "Lexus"), (r"\balexa\b", "the radio"), (r"\bcrypto|bitcoin\b", "tech stocks"),
          (r"\bghosted\b", "stopped calling"), (r"\btinder\b", "the personals"), (r"\bdoordash|uber eats\b", "takeout")]
MODERN = [(re.compile(a, re.I), b) for a, b in MODERN]
YEARS = re.compile(r"\b20(0[6-9]|[1-9]\d)\b")


def no_buddy(text, name=""):
    """Trip's 'buddy' is for men."""
    t = re.sub(r",\s*(?:buddy|my man|man|pal|dude|bro)(?=[,.!?\u2014\u2026]|\s*$)", "", text, flags=re.I)
    t = re.sub(r"^(?:buddy|my man|pal|dude|bro)([,!.?\u2014])", lambda m: (name or "Hey") + m.group(1), t, flags=re.I)
    t = re.sub(r"(?<=[.!?\u2014] )(?:buddy|pal|dude|bro)(?=[,.!?\u2014])", name or "hey", t, flags=re.I)
    return t.strip() or text


def fix_period(text, guest_said="", rng=random):
    """No year after 2005 and nothing that did not exist, unless the guest brought the word up."""
    g = guest_said.lower()

    def year(m):
        if m.group(0) in g:
            return m.group(0)
        before = text[max(0, m.start() - 12):m.start()].lower()
        return str(rng.choice((1996, 1997, 1998, 1999)) if re.search(r"since|from|in|of|back", before) else YEAR)
    out = YEARS.sub(year, text)
    for rx, repl in MODERN:
        m = rx.search(out)
        if m and m.group(0).lower() not in g:
            out = rx.sub(repl, out)
            out = re.sub(r"\b(an?|the|your|my|his|her) (a|the) ", r"\2 ", out)
    return out
