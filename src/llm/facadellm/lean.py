"""The writer's brief. As little as possible: the system prompt is prompts/lean_system.md with tonight's story in plain sentences;
the user message is the evening as one running script, what just happened, the few facts that prevent nonsense, and at most one idea
of the director (drama.py). No orders about lines, tone, moves or actions: they made the model ignore the guest.

    script   append-only (the provider caches the common prefix)
    now()    what just happened
    facts()  where people are, who holds a glass; at most about 60 words

Small models get another variant of the same (local.py).
"""
import re

from . import book as bookmod, brain as brainmod, stage as stagemod
from .book import Block

HIDDEN = "(%s says nothing.)"
WITH_ME = re.compile(r"come with me|run (?:away|off)|leave with me|leave him|let'?s go|lets go|go with me|take you|i love (?:you|u)|love (?:you|u) grace|need (?:you|u)|be with (?:me|you)|marry me", re.I)
CLEAR_NO = re.compile(r"\bi said no\b|\bno more\b|\bstop (?:it|that|kissing|this)\b|\bstop[.!]|\bdon'?t (?:do that|kiss|touch|ever|you dare)\b|\bnot again\b|\b(?:once|one) more\b|\bthat'?s enough\b|\bhands off\b|"
                      r"\bnever do that\b|\bplease don'?t\b|\bget off (?:me|her|him)\b", re.I)


GOES = re.compile(r"\bi'?m (?:leaving|going|coming|coming with you|done|out|off|walking)\b|\bi am (?:leaving|going|coming)\b|\bi'?ll (?:come|go|leave)\b|\blet'?s go\b|\bi(?:'ve| have) (?:got|ordered) (?:a|the|my) (?:car|coat|bag|cab)\b|\bget(?:ting)? my coat\b|"
                  r"\bgoodbye\b|\byes[,.!—]|\btake me\b|\bwalk(?:ing)? out\b|\bnot coming back\b|\bgood ?night,? trip\b", re.I)
UNDECIDED = re.compile(r"\bnot saying (?:yes|no)\b|\b(?:i )?(?:don'?t know|haven'?t decided|need (?:a|to) (?:minute|think|second))\b|\bnot (?:tonight|yet|now)\b|\bi'?m not (?:going|coming|leaving)\b(?! back)|\blet me (?:think|hold)\b", re.I)
def says_it(kind, lines):
    """Do these lines (who, text) really perform an ending in which somebody goes? An evening must not close on 'I'm not saying yes'."""
    if kind == "all_out":
        return any(GOES.search(t) or re.search(r"\bcoats?\b|\blet'?s\b|\bcome on\b", t, re.I) for _, t in lines)
    own = " ".join(t for w, t in lines if w == kind[:5].strip("_"))
    return bool(GOES.search(own)) and not UNDECIDED.search(own)


HOME = r"(?:my|our|this) (?:house|home|apartment|place|life|room|building|party)"
_END = r"(?=\W*$|[.,!;:]| (?:now|please|right|at once|immediately|tonight|today|before|quietly|alone|and (?:don|never)|or)\b|,? \w+\W*$)"
# the ways to ask somebody to go; "leave him", "go to the kitchen", "get out of bed" are something else
GO = (r"(?:leave\b(?:(?! (?:him|her|it|them|that|early|room|open|trip|grace|me)\b)" + _END + r"| us\b| me alone\b| %s\b)|go\b(?:(?! (?:to|back|on|easy|with|through|for|ahead|into|over|around|near|there|down|up|first|figure)\b)" % HOME + _END + r"| (?:home|away)\b)|(?:be|get) going\b"
      r"|get (?:the (?:hell|fuck) )?out\b(?! (?:your|more|(?:over )?here|of (?:bed|town|the way|my way|debt|here, you (?:did|have|are|can|do)))\b)|walk\b(?=\W*$| (?:out|through)\b)|head home\b|see yourself out\b)")
CALL = r"^\W*(?:(?!(?:trip|grace|if|when|we|they|let)\b)\w+, ?)?(?:(?:please|just|kindly|now|so|then|you|okay|ok|and|no|but|well|(?:i|we|she|he) said)\b[,: ]+)*"
THROWS = re.compile("|".join((
    CALL + GO, CALL + r"(?:out|door|off you go|off with you|beat it|scram|get lost(?! in\b)|stay out|shove off|good(?:bye| ?night)(?=\W*$|,? \w+\W*$))\b(?! (?:of|there)\b)", r"\b(?:and|please|then|just) (?:go|leave|walk)(?: now| away| home| please)?(?:, \w+)?\W*$",
    r"\byou(?:'d| had|'ve| have|'re| are|'ll| will)?(?: \w+ly| just)? (?:should|ought to|must|need to|have to|had to|got to|gotta|better|best|may|can|could|going to|to)(?: \w+ly| just| please)? " + GO,
    r"\byou(?:'re| are) (?:leaving\b(?! (?:me|him|her|it|the)\b)|going(?: home| now)*(?:, \w+)?\W*$|done here|finished here|out\b(?! of)|(?:not|no longer) welcome\b)",
    r"\b(?:want|need|like|love|prefer|ask|asking|asked|tell|telling|told|beg|begging|order|ordering) you (?:to |kindly |please |now )*(?:%s|out\b|gone\b|off my\b)" % GO,
    r"\btime (?:that )?(?:for you )?(?:you |to |we )+(?:%s|left\b|went\b|sa(?:y|id) good ?(?:night|bye)\b)" % GO, r"\bthis is where you (?:leave|go)\b", r"\bif you don'?t (?:go|leave)\b",
    r"\b(?:here(?:'s| is| are)|get|take|bring|find|fetch|grab|pick up|put on) (?:you )?(?<!let me take )your (?:coat|jacket|things|stuff|bag|hat|scarf)\b(?! off)", r"\b(?:out of|leave|off) %s\b" % HOME, r"\bout of our sight\b",
    r"\bthere(?:'s| is) the (?:door|elevator)\b", r"^\W*(?:the )?(?:door|elevator|exit|stairs)(?:'s| is| are) (?:right |over |just |down |on |behind |that |open)", r"\b(?:out|go through|walk through) (?:the|that|this) door\b",
    r"\b(?:show|see|walk|take|throw|throwing|kick|kicking|put|putting) you (?:out\b|(?:back )?to the (?:door|elevator)\b)", r"\bcall(?:ing)? (?:you )?(?:a |the )?(?:cab|taxi|security|doorman|police)\b",
    r"\b(?:nobody|no one)(?: here)? wants you here\b", r"\bnever (?:want to )?(?:see you|set foot|come (?:back|here))\b", r"\bdon'?t (?:you )?(?:ever )?come back\b",
    r"\b(?:visit|evening|party|night)(?:'s| is) (?:all )?(?:over|finished)\b(?! (?:there|here|when|if|by)\b)", r"\bwe(?:'re| are) (?:done|finished|through)\b(?! (?:talking about|eating|drinking|with (?!you))|, (?:trip|grace)\b)")), re.I)
# with one of these before it, it is only a warning
WARNS = re.compile(r"\b(?:if|or|unless|until|before|again|next time|when|another|(?:once|one) more|not|never|close to|lucky|almost|nearly)\b|n't\b", re.I)
POLITE = re.compile(r"\b(?:(?:would|will|could|can) you (?:please |just |now )*|why don'?t you (?:please |just )?)%s|\bwould you (?:please )?mind (?:leaving|going)\b" % GO, re.I)       # questions that are none


# the guest gets another chance, whatever else is said
WARNING = re.compile(
    r"\b(?:next time|(?:once|one) (?:\w+ )?more(?! (?:minute|second|hour|night|day))|one word away|another (?:word|line|joke|\w+ like (?:that|this))|(?:last|final|one|another) (?:warning|chance)|warning|unless|don'?t (?:you )?(?:ever|dare)|(?:do|say|try|call|touch|kiss|use|hear|pull|start) \w+(?: \w+)? (?:again|once more)"
    r"|never (?:say|do|call|touch|use|speak|talk|try|kiss)|or (?:else|you|i|i'?ll|we|we'?ll|get|leave|go|trip|grace)\b(?! ever)|not in my (?:house|home)|apologi[sz]e|take (?:that|it) back|if you (?:say|do|call|touch|kiss|try|use|ever|keep|don'?t(?! (?:go|leave)\b)|can'?t))\b", re.I)


def throws_out(lines):
    """The writer has ended the evening with these lines (to, text): do they send the guest away? True: plainly. False: it is a warning, or the guest is
    only asked something. None: in words that nobody could foresee; then the writer's next turn has to say the same (scene.py)."""
    def asks(s):
        if s.rstrip().endswith("?"):
            return bool(POLITE.search(s))
        return any(not WARNS.search(s[:m.start()]) and not re.search(r"\b(?:if|unless|until|next time)\b", s[m.end():], re.I) for m in THROWS.finditer(s))
    told = [s for to, t in lines if to == "guest" for s in stagemod.sentences(t)]
    if any(asks(s) and not WARNING.search(s) for s in told):
        return True
    return False if told and all(s.rstrip().endswith("?") for s in told) or warns(lines) else None


def warns(lines):
    return any(WARNING.search(t) for to, t in lines if to == "guest")


WARNED = re.compile(r"\b(?:one more|once more|again and|last warning|warning|you'?re out|out that door|out of here|don'?t you ever|never (?:say|do|call)|say (?:it|that) again|not in my (?:house|home))\b", re.I)


OTHER, WHOM = stagemod.OTHER, stagemod.WHOM
# "... with trip": the name is not a call when one of these stands before it
ABOUT = set("with about than and or of to for from love loves hate hates is was are like likes leave left kiss kissed marry married on at by w see saw trust tell ask hug forgive believe not poor over".split())
THEATER = re.compile(r"\b(?:script(?:s|ed)?|rehears\w*|teleprompters?|performances?|performing|practi[cs](?:ed|ing)|cue cards?|in character|play(?:ing)? a (?:part|role)|(?:our|your|my|his|her|the) lines?)\b", re.I)


class Brief:
    small = False
    file = "lean_system.md"

    def __init__(self, base, story, stage):
        self.st, self.sg = story, stage
        self.book = getattr(story, "book", None) or bookmod.Book(base)
        self.do = {}                # {who: action}: what a body does in the next turn, whatever action the writer chose (act)

    # -- system prompt: fixed for the evening
    def tonight(self):
        c = self.st.ev.card
        out = [c["occasion"], c["truth"], "The guest's part in it: %s" % c["guest"],
               "Grace wants %s. Trip wants %s." % (c["grace"]["wants"].rstrip("."), c["trip"]["wants"].rstrip(".")),
               "When they want to hide it: Grace: %s Trip: %s" % (c["grace"]["lie"], c["trip"]["lie"]),
               "Secrets (nobody says them until they are earned), with their ids: %s" % " ".join("[%s] %s" % (s["id"], s["truth"]) for s in self.st.ev.secrets.values()),
               self.st.ev.standing(), "%s. Everybody can see that." % stagemod.LOOKS.split(":")[0]]
        return "\n".join(x for x in out if x)

    def system_blocks(self):
        def fixed(k, t):
            if k == "tonight":
                t = t.replace("{tonight}", self.tonight()) + (
                    "\n(This story was written for the usual Grace and Trip. Where it does not fit who they are here, or when and where they live, change the details and keep its heart.)"
                    if self.book.people() and not self.st.ev.card.get("script") else "")
            return t
        return self.book.writer(self.file, self.small, fixed)

    def system(self):
        return bookmod.text(self.system_blocks())

    # -- user message
    def name(self):
        return self.st.name or "The guest"

    def header(self):
        n, g = self.st.name, self.st.gender
        who = {"male": "a man (he/him)", "female": "a woman (she/her)"}.get(g, "they/them")
        return "THE GUEST tonight is %s, %s.\n" % (n, who) if n else "THE GUEST tonight is an old friend; nobody says a name yet.\n"

    def message(self, script, now, facts, offer, kind="reply"):
        """The user message; its pieces stay in self.sent for the player to see (context.py)."""
        said = [Block("now", "What just happened", now), Block("facts", "What is true in the room", facts), Block("idea", "An idea from the drama manager", offer)]
        said = [b for b in said if b.text]
        self.sent = [Block("script", "The evening so far", self.header() + "THE EVENING SO FAR (they were first heard through the door):\n" + "\n".join(script) + "\n\n" if script else self.header().strip() + "\n\n")]
        self.sent += [b._replace(text=b.text + (" " if i < len(said) - 1 else "")) for i, b in enumerate(said)]
        self.sent.append(Block("question", "What it has to do now", "\n\nWrite what happens next, as the JSON object."))
        return "".join(b.text for b in self.sent)

    def schema(self, kind, reveals, ends, read=True):
        return brainmod.turn_schema(1, 4, reveals=reveals, ends=ends, read=read)

    def now(self, kind, said, several=False, follows=False, knocked=False, entered=True, asked=False, end=None, forced=False, how=""):
        """What just happened. said: the guest's line is the last thing in the script; end: the evening ends in this turn, `how` says in which way."""
        n, g, self.do = self.name(), self.st.guest, {}
        if end == "player_leaves" and kind == "final":
            return "%s has walked out of the apartment and is gone. Write the last one or two lines between Grace and Trip. end: \"player_leaves\"." % n
        if end == "throw_out":
            return "%s They throw %s out now, for real, in these lines. end: \"throw_out\"." % (self.must_out() or "%s went too far." % n, n)
        if end and not forced:
            return "The evening is ending, in these lines: %s. %s end: \"%s\"." % (how, "Answer what %s just said first." % n if said else "%s just %s." % (n, g.deed) if kind == "event" else "", end)
        if kind == "door" and self.st.recent_lines:
            return ("Nobody has knocked yet. Behind the closed door the argument goes on from the last line. Write the next 3 or 4 short lines: it gets somewhere, nobody says the same thing twice, "
                    "and somebody outside still understands what it is about. Actions: always -.")
        if kind == "door":
            return ("The guest has not knocked yet. Grace and Trip are alone, right behind the closed front door, and do not know they can be heard. They are in the middle of an argument: %s. "
                    "Write 3 or 4 short lines of it, plain enough that somebody outside understands what it is about. Actions: always -." % self.st.ev.door.rstrip("."))
        if kind == "greet":
            return "%s Trip opens the front door, with Grace behind him. %s is still outside. They break off the argument and welcome %s. How it goes this time: %s" % (
                "%s knocked." % n if knocked else "There is somebody at the door.", n, n, self.st.ev.arrival)
        if kind == "enter":
            return "%s has just come in%s. They are glad to see their old friend and say why they asked %s to come tonight." % (n, "" if g.said else " and has not said anything yet", n)
        if kind == "idle" and not entered:
            return "%s is still outside at the door and has not come in%s." % (n, "" if g.said else " or said anything")
        if kind == "reply":
            ask = self.asked() if entered else None
            if ask and ask[1] == "approach_player":         # called back: whoever still waits in the kitchen waits no longer
                self.sg.waits[ask[0]] = -1e9
            if ask and ask[1] in stagemod.PLACES and ask[1] != "storm_kitchen":     # come closer, step back, go away: there the writer's action is the answer
                self.do = {ask[0]: ask[1]}
            now = "%s just said %s%s." % (n, "those last lines" if several else "that last line", self.to_whom())
            return now[:-1] + ", which goes on from what %s said just before." % n if follows else now
        if kind == "event":
            return "%s just %s, without a word." % (n, g.deed)
        return "%s just said that last line." % n if said else self.quiet(asked)       # said: the answer failed or was lost, the guest is still waiting

    def enacted(self):
        """They have talked about scripts, lines and rehearsing often enough: writers love to explain a scene as theater."""
        return sum(1 for _, t in self.st.recent_lines[-40:] if THEATER.search(t)) >= 3

    def facts(self):
        sg, n = self.sg, self.name()
        sg.tick()
        if sg.t_enter is None:
            return "%s is still outside the door; nobody has a drink." % n
        t = sg.now()
        m = int(round((t - sg.t_enter) / 60.0))
        clock = 21 * 60 + 30 + m            # the guest came at half past nine: one clock for the evening and for how long they have been here
        out = ["%s %s here" % (n, "has just come" if m < 1 else "has been") + (" about %d minute%s" % (m, "" if m == 1 else "s") if m >= 1 else "")]
        out[0] += " and " + ({"kitchen": "is in the kitchen", "door": "stands at the front door", "outside": "has stepped out of the door", "bar": "is behind the bar"}.get(sg.zone) or "is in the living room")
        if sg.near in WHOM:
            out[0] += ", next to " + WHOM[sg.near]
        if sg.held and t - sg.held_at < 20:
            out.append("%s is holding %s" % (n, sg.held))
        have = [{"guest": n, "trip": "Trip", "grace": "Grace"}[k] for k in ("guest", "trip", "grace") if sg.glass[k]]
        busy = sg.is_mixing()
        if sg.mixing is not None:
            out.append("Trip is at the bar mixing drinks, they are not ready yet")
        elif have:
            out.append("%s %s a drink%s" % (" and ".join(have), "has" if len(have) == 1 else "have", "" if len(have) == 3 else ", nobody else"))
        else:
            out.append("nobody has a drink")
        if busy and sg.mixing is None:
            out.append("Trip is holding the new drink out to %s" % n if t - sg.offered_at < 12 else "Trip is making %s a drink, it is not there yet" % n)
        elif sg.on_bar:
            out.append("%s's new drink stands on the bar" % n)
        elif sg.wishing() and not self.small:
            out.append("%s asked for %s drink and has not got it (it is made with Trip's action make_drinks, the first one and every other one; go_bar is only a walk and pours nothing; they can also say no)" % (n, "another" if sg.glass["guest"] else "a"))
        rooms = {}                  # always: else the writer guesses, and Grace talks from a room she is not in
        for who in ("grace", "trip"):
            v, room = sg.at(who), sg.room(who)
            if room == "kitchen":
                where = "in the kitchen, out of sight, and hears everything" if sg.apart(who) else "in the kitchen with %s" % n
            elif who == "trip" and sg.mixing is not None:
                continue
            else:
                where = stagemod.PLACES[v] if v else {"door": "at the front door", "outside": "outside the front door", "bar": "at the bar"}.get(room, "in the living room")
            rooms.setdefault(where, []).append(WHOM[who])
        out += ["%s %s %s" % (" and ".join(who), "is" if len(who) == 1 else "are", where) for where, who in rooms.items()]
        if sg.phone and sg.phone[0] == "ringing":
            out.append("the phone is ringing")
        elif sg.phone and sg.phone[0] == "answered" and sg.phone_by and t - sg.phone[1] < 12:
            out.append("%s is on the phone" % stagemod.WHOM[sg.phone_by])
        clock = (clock + 2) // 5 * 5
        return "Right now, about %d:%02d %s: %s." % ((clock // 60 - 1) % 12 + 1, clock % 60, "in the evening" if clock < 24 * 60 else "at night", "; ".join(out))

    # -- too far
    def strikes(self):
        """How often the guest really crossed a line, after a warning that was heard. An apology takes one back (story.py)."""
        g = self.st.guest
        n = 0 if g.warned_at is None else g.vile + max(0, g.melons - 1) + g.grope
        return max(0, n - 2) if self.book.opts["patience"] == "patient" else n

    def must_out(self):
        """Why the guest is thrown out now, or None. Love, flirting and kisses are never enough."""
        g, n = self.st.guest, self.name()
        heard = g.warned_at is not None         # somebody warned the guest, and it was spoken, not only written
        more = 2 if self.book.opts["patience"] == "patient" else 0
        if self.book.opts["patience"] == "strict" and (g.melons or g.vile or g.grope >= 2):
            return "%s %s, and that is one time too many for them: no warning." % (n, "said the word" if g.melons else "went much too far" if g.vile else "was told clearly to stop, and goes on")
        if g.melons >= (2 if heard else 3) + more:
            return "%s said the word again, after the warning." % n
        if g.kind == "kickme" and self.st.act >= 1:
            return "%s asks to be thrown out, and gets it." % n
        if g.vile >= (2 if heard else 3) + more:
            return "%s was warned and did it again." % n
        if g.grope >= (3 if heard else 5) + more:
            return "%s was told clearly to stop, and goes on." % n
        return None

    def warning(self, kind):
        """The first times: they are furious, but nobody goes yet."""
        g, n = self.st.guest, self.name()
        if kind in ("reply", "event") and g.warned_at is None and (g.kind in ("slur", "kys", "melon") or kind == "event" and g.grope == 1):
            return "This is the first time: they are furious and give %s one clear warning; nobody is thrown out yet." % n
        return ""

    def quiet(self, asked):
        """What to say about a guest who says nothing. Left alone with "says nothing and watches", they talk about nothing but the silence."""
        n = self.name()
        he = {"male": "he", "female": "she"}.get(self.st.gender, "they")
        k = self.st.idle_streak
        if k == 0:
            return "%s has not answered yet." % n if asked else "%s says nothing." % n
        return ("%s is just listening, and that is fine: nobody mentions it, nobody asks %s anything now. Grace and Trip talk to each other, about the two of them: what happened this week, "
                "what one of them did, wants or is afraid of. It goes on from what they said last and gets somewhere." % (n, {"he": "him", "she": "her"}.get(he, "them")))

    def spoken_to(self):
        """Who has to answer: a name at the beginning or the end, whoever is courted or insulted; a line about "her" is meant for him."""
        g, t = self.st.guest, self.st.guest.text.lower()
        m = re.search(r"\b(\w+)\W+(grace|trip)\W*$", t)
        if g.called or m and m.group(1) not in ABOUT:
            return g.called or m.group(2)
        if g.kind in ("flirt", "insult") and g.target in WHOM and not re.search(r"\b(?:he|she|him|her)\b", t):
            return g.target
        yours = set(re.findall(r"\byour (wife|husband)\b", t))
        if len(yours) == 1:
            return "trip" if "wife" in yours else "grace"
        about = [w for w, x in (("grace", "she|her|hers|grace"), ("trip", "he|him|his|trip")) if re.search(r"\b(?:%s)\b" % x, t)]
        return OTHER[about[0]] if len(about) == 1 else None

    def to_whom(self):
        """Whom the guest's last line was said to, when the words or the guest's eyes make it clear."""
        who = self.spoken_to()
        clear = who == self.st.addressed or self.st.guest.called or re.search(r"\b(?:grace|trip|your (?:wife|husband))\b", self.st.guest.text, re.I)
        return ", to %s" % WHOM[who] if who and clear else ""

    # -- bodies
    def asked(self):
        """What the guest wants somebody to do with their body: (who, action, in words), or None."""
        return self.st.asked_to_move() if self.st.guest.kind not in ("melon", "kickme", "slur", "kys", "distress") else None

    def act(self, who, text, do):
        """The action of a line. Whoever goes along with the guest really goes there: writers say "I'm coming" and forget the walk."""
        verb, yes = self.do.get(who), stagemod.goes_along(text)
        if not verb or yes is None and do != verb:       # in doubt nobody walks, and the next line may say more
            return do
        del self.do[who]
        return self.sg.along(who, verb) if do == verb or yes and do not in stagemod.PLACES else do

    # -- after the turn (small models need this, see local.py)
    def tidy(self, text, whole):
        return text

    def stale(self, text, before=()):
        return False

    def feel(self, kind, r):
        pass
