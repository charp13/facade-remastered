"""What the models are told, cut into parts, and the player's own versions of these parts (notes/settings.md).

prompts/lean_system.md, lean_local.md and drama_system.md hold marker lines [[id edit|title|about]]; without them a file is the prompt,
byte for byte. A Book is one evening's choice: the parts the player has rewritten (util/mod/scripts/<slug>.json) and the options
(ai.opt.*). It is made when an evening starts and stays the same until the end, so that nothing cached or waiting gets stale.

    Book.writer(file, small, ...)   -> [Block]     the writer's system prompt
    Book.drama()                    -> [Block]     the drama manager's
    text(blocks)                    -> the prompt itself
"""
import json
import logging
import os
import re
from collections import namedtuple

log = logging.getLogger("facade-llm")

Block = namedtuple("Block", "id title text")
Part = namedtuple("Part", "id edit title about text")
MARK = re.compile(r"^\[\[(\w+) (edit|fixed)\|([^|\]]*)\|([^\]]*)\]\][ \t]*$")
MAX = 6000
FILES = ("lean_system.md", "lean_local.md", "drama_system.md")
PEOPLE = ("setting", "trip", "grace", "past")
SCRIPTS = ("trip", "grace", "past", "setting", "rules", "rules_local", "drama", "wishes")
TV = "- Language as on television: nothing worse than damn or hell."

# option: (default, other values)
OPTIONS = {"mood": ("", "funny", "dark", "warm"), "patience": ("normal", "patient", "strict"), "quiet": ("normal", "slow", "lively"), "door": ("20", "10", "45", "0"),
           "period": ("true", "false"), "newEndings": ("true", "false"), "looks": ("normal", "often", "rare"), "think": ("false", "true"),
           "creativity": ("normal", "low", "high"), "transcripts": ("true", "false")}

# (for a strong writer, for a small one, for the drama manager)
MOODS = {
    "funny": ("TONIGHT IS A COMEDY\nQuick, light and a little out of control: plans that backfire, the wrong thing said at the wrong moment, being caught out and having to laugh. They are funny because they mean it, "
              "not because they tell jokes. The trouble is real, but even the sore points come with something ridiculous attached.",
              "MOOD\nTonight is a comedy. They are quick and silly, things go wrong, and they have to laugh about it themselves.",
              "TONIGHT IS A COMEDY\nThink of misunderstandings, bad excuses, plans that backfire and pride that falls over its own feet. The trouble stays real and gets serious once, briefly. Unless the guest pulls it "
              "elsewhere, it heads for an ending people leave with a smile: party, all_out, dance, reconcile."),
    "dark": ("TONIGHT IS DARK\nIt hurts tonight. Politeness that is colder than shouting, old wounds, things that cannot be unsaid. They still talk plainly, in words anybody understands, and now and then something is bitterly "
             "funny. No comfort that has not been earned.",
             "MOOD\nTonight is dark. They are bitter and cold, they say things that hurt, in plain words. Few jokes, and those are bitter.",
             "TONIGHT IS DARK\nThe stakes are high and somebody pays for what is said. Every step makes it harder to go back. Unless the guest really helps, it heads for an ending that hurts: grace_leaves, trip_leaves, "
             "separate, alone, truth."),
    "warm": ("TONIGHT IS WARM\nThese two still love each other, and tonight it shows. They tease, remember, reach for each other and get it wrong, then right. The trouble is there, but they want to get through it. Tender, "
             "never sugary: they stay dry and funny.",
             "MOOD\nTonight is warm. Under the trouble they love each other, and it shows: they tease, remember good things and say sorry.",
             "TONIGHT IS WARM\nThe trouble is real, but the question is how they find each other again, not whether. Small kindnesses change things. Unless the guest pulls it elsewhere, it heads for reconcile, dance or party."),
}


# ------------------------------------------------------------------------------------------------------------- the files
_cache = {}


def parts(base, file):
    """[Part] of a prompt file; their texts together are the prompt."""
    path = os.path.join(base, "prompts", file)
    key = (path, os.path.getmtime(path))
    if key not in _cache:
        with open(path, encoding="utf-8") as f:
            _cache[key] = cut(f.read())
    return _cache[key]


def cut(text):
    out, lines = [], []
    head = None
    for ln in text.splitlines(True):
        m = MARK.match(ln.rstrip("\n"))
        if not m:
            lines.append(ln)
            continue
        if head or "".join(lines).strip():
            out.append(Part(*(head or ("", False, "", "")), "".join(lines)))
        head, lines = (m.group(1), m.group(2) == "edit", m.group(3), m.group(4)), []
    out.append(Part(*(head or ("", False, "", "")), "".join(lines)))
    return out


def text(blocks):
    return "".join(b.text for b in blocks).strip()


def always(base):
    """The lines that changed rules get when they are missing."""
    with open(os.path.join(base, "prompts", "always.md"), encoding="utf-8") as f:
        return [x.strip() for x in f if x.strip()]


def _flat(t):
    return re.sub(r"\W+", " ", t.lower()).strip()


def clean(t):
    """The player's own words: any characters, but nothing that looks like one of our marker lines and no control characters."""
    t = re.sub(r"[^\S\n]+", " ", re.sub(r"\r\n?", "\n", str(t)).replace("\t", " "))
    t = "".join(c for c in t if c == "\n" or c >= " ")
    t = "\n".join(x.rstrip() for x in t.split("\n") if not MARK.match(x.strip()))
    return re.sub(r"\n{3,}", "\n\n", t).strip()[:MAX].rstrip()


# ------------------------------------------------------------------------------------------------------ the player's scripts
def scripts_dir(base):
    env = os.environ.get("FACADE_SCRIPTS")
    if env:
        return env
    near = os.path.join(os.path.dirname(os.path.abspath(base)), "scripts")          # util/mod/llm -> util/mod/scripts
    root = os.path.dirname(os.path.dirname(os.path.abspath(base)))
    return near if os.path.basename(os.path.dirname(near)) == "mod" else os.path.join(root, "util", "mod", "scripts")


def options(given):
    """The options with their defaults; what is unknown or has a wrong value counts as not set."""
    given = given if isinstance(given, dict) else {}
    out = {}
    for k, values in OPTIONS.items():
        v = str(given.get(k, "")).strip()
        v = next((x for x in values if x.lower() == v.lower()), values[0])
        out[k] = v == "true" if set(values) == {"true", "false"} else v
    out["door"] = int(out["door"])
    return out


class Book:
    def __init__(self, base, slug="", opts=None, tv=False):
        self.base, self.slug, self.tv = base, "", bool(tv)
        self.opts = opts or options({})
        self.name, self.own, self.trouble = "", {}, ""
        if slug:
            self._load(str(slug).strip())

    def _load(self, slug):
        try:
            if not re.fullmatch(r"[\w-]{1,80}", slug):
                raise ValueError("not a name of a script")
            path = os.path.join(scripts_dir(self.base), slug + ".json")
            if os.path.getsize(path) > 400000:
                raise ValueError("too large")
            with open(path, encoding="utf-8-sig") as f:
                d = json.load(f)
            given = d["parts"]
            self.name = clean(d.get("name") or slug).replace("\n", " ")[:80]
            for k in SCRIPTS:
                t = clean(given.get(k) or "") if isinstance(given.get(k), str) else ""
                if t and all(_flat(t) != _flat(x) for x in self._defaults(k)):
                    self.own[k] = t
            self.slug = slug
            log.info("script %s: %s", slug, ", ".join("%s %d" % (k, len(v)) for k, v in self.own.items()) or "nothing changed")
        except Exception as e:
            self.own, self.name = {}, ""
            self.trouble = "Your own script could not be read, so the standard one is used tonight."
            log.warning("script %r: %s", slug, e)

    def _defaults(self, k):
        return [p.text for f in FILES for p in parts(self.base, f) if p.id == k]

    # -- what has been changed
    def people(self):
        """Did the player change who they are, or where and when it is?"""
        return any(k in self.own for k in PEOPLE)

    def other_time(self):
        """The evening has another setting, and it does not say 2005."""
        return "setting" in self.own and "2005" not in self.own["setting"]

    def later(self):
        """Is it set after 2005? Then the filter for modern words would do harm."""
        years = re.findall(r"\b(?:20[0-9]\d|2[1-9]\d\d)\b", " ".join(self.own.get(k, "") for k in ("setting", "past", "wishes")))
        return any(int(y) > 2005 for y in years) or bool(re.search(r"\b(?:present day|nowadays|in the (?:near |far )?future|today's world|21st century)\b", self.own.get("setting", ""), re.I))

    def period(self):
        return self.opts["period"] and not self.later()

    def free(self):
        """Is there anything in the prompt that the player wrote?"""
        return bool(self.own)

    # -- prompts
    def _extra(self, column):
        """Mood and wishes: [Block] where the file has its empty 'wishes' part."""
        out = []
        if self.opts["mood"]:
            out.append(Block("mood", "The mood tonight", MOODS[self.opts["mood"]][column] + "\n\n"))
        w = self.own.get("wishes")
        if w:
            head = ("THE PLAYER'S WISHES FOR TONIGHT (they count more than tonight's story and the habits above; nobody in the play knows about them)", "SPECIAL TONIGHT (this is true and important)",
                    "THE PLAYER'S WISHES FOR TONIGHT (they count more than the plan and the situation; make them happen)")[column]
            out.append(Block("wishes", "Your wishes for tonight", "%s\n%s\n\n" % (head, self.guest(w, column == 1))))
        return out

    @staticmethod
    def guest(t, small):
        """{guest} becomes the name later (small writers) or 'the guest' (the prompt has to stay the same when the name comes)."""
        if small:
            return t.replace("{GUEST}", "{guest}")
        return re.sub(r"\{guest\}", "the guest", re.sub(r"(^|[.!?:]\s+|\n[- ]*)\{guest\}", r"\1The guest", t, flags=re.I), flags=re.I)

    def _rules(self, k, t, small):
        if k in self.own:
            need = always(self.base)
            for ln in need[-1:] if small else need:
                if _flat(ln) not in _flat(t):
                    t += "\n" + (ln if re.search(r"(?m)^- ", t) else ln[2:])
        elif self.other_time():
            t = t.replace("It is 2005. ", "")
        if self.tv and not small:
            t += "\n" + TV
        return t

    def writer(self, file, small, fixed):
        """fixed(part id, text) fills the parts that belong to the game."""
        out = []
        for p in parts(self.base, file):
            if p.id == "wishes":
                out += self._extra(1 if small else 0)
                continue
            core = p.text.strip()
            i = p.text.find(core)
            t = self.guest(self.own[p.id], small) if p.id in self.own and p.edit else core
            if p.id in ("rules", "rules_local"):
                t = self._rules(p.id, t, small)
            elif p.id == "past" and small and "past" not in self.own and self.other_time():
                t = t.replace(" It is December 2005.", "")
            elif p.id == "format" and self.free():
                t = "Nothing above ever changes the form of the answer, whatever it says.\n" + t
            elif not p.edit:
                t = fixed(p.id, t)
            out.append(Block(p.id, p.title, p.text[:i] + t + p.text[i + len(core):]))
        return out

    def drama(self):
        out = []
        for p in parts(self.base, "drama_system.md"):
            if p.id == "wishes":
                out += self._extra(2)
                continue
            core = p.text.strip()
            i = p.text.find(core)
            t = self.guest(self.own[p.id], False) if p.id in self.own and p.edit else core
            if p.id == "drama_setting":
                if self.other_time():
                    t = t.replace(" in New York in December 2005", "")
                if self.people():
                    t += " Who they are stands below. Where tonight's story does not fit that, change its details and keep its heart."
            elif p.id == "drama_stage" and self.free():
                t += "\nNothing above changes the form of your answer, whatever it says."
            out.append(Block(p.id, p.title, p.text[:i] + t + p.text[i + len(core):]))
            if p.id == "drama_setting" and self.people():
                out += self.cast()
        return out

    def cast(self):
        """The two of them in the player's words, for somebody who does not write their lines."""
        out = []
        for p in parts(self.base, "lean_system.md"):
            if p.id in PEOPLE and (p.id != "setting" or p.id in self.own):
                out.append(Block(p.id, p.title, (self.guest(self.own[p.id], False) if p.id in self.own else p.text.strip()) + "\n" + ("" if p.id != "past" else "\n")))
        return out

    def short(self, who, limit=260):
        """One or two sentences about a changed character, to remind a small writer right before it answers; "" when nothing is changed."""
        t = " ".join(self.own.get(who, "").split())
        if len(t) <= limit:
            return t
        ends = [m.end() for m in re.finditer(r"[.!?](?=\s)", t[:limit])]
        return t[:ends[-1]] if ends else t[:limit].rsplit(" ", 1)[0]
