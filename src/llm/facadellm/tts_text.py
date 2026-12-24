"""Turns a written dialogue line into something a speech model can say.

Nothing that is not meant to be spoken may reach the model: stage directions such as (sighs), *laughs* or [beat] become
either a sound the model can really make ("Ha ha,", "Ugh,") or a pause, or are dropped. "..." and "--" become pauses,
and a "--" at the very end is a cut-off.
"""
import re

# direction stem -> spoken sound ("" = silent). Checked in order against the first words of the direction.
_SOUNDS = [
    (r"(burst\w* (out|into) )?(laugh|cackl|crack\w* up)", "Ha ha ha!", "laugh"),
    (r"(chuckl|giggl|snicker|titter)", "Heh heh,", "chuckle"),
    (r"(scoff|snort|tut|huff|puff)", "Pff,", "scoff"),
    (r"(sigh|exhal|breath\w* out|groan|moan|grumbl)", "Ugh...", "sigh"),
    (r"(gasp|inhal|startl)", "Oh!", "gasp"),
    (r"(clear\w* (his|her|their|the)? ?throat|ahem|cough)", "Ahem,", "clears throat"),
    (r"(hesitat|stammer|stutter|falter)", "Um,", None),
]
_SOUND_RE = [(re.compile(r"\b" + p, re.I), s) for p, s, _ in _SOUNDS]
_EVENTS = {s: chr(14 + i) for i, (_, s, e) in enumerate(_SOUNDS) if e}      # one control character per sound, see below
# a bracketed remark counts as a direction when it holds one of these, or an -ly/-ing word, and is short
_ACTION = re.compile(
    r"\b(pauses?|beats?|silence|smil\w*|grin\w*|frown\w*|nods?|shrugs?|shakes?|rolls?|looks?|turns?|walks?|crosses|"
    r"cry\w*|cries|sobs?|weeps?|sniff\w*|whispers?|mutters?|murmurs?|shouts?|yells?|screams?|snaps?|sings?|hums?|"
    r"coldly|softly|quietly|loudly|sarcastic\w*|bitter\w*|angrily|angry|sad|sadly|nervous\w*|happily|to (grace|trip|himself|"
    r"herself|the player|player|guest)|off(screen|stage)?|aside|under (his|her) breath|voice \w+|tone|stares?|glares?|"
    r"glances?|gestures?|points?|sips?|drinks?|pours?|sits?|stands?|steps?|leans?|waves?|winks?|\w+ly|\w+ing)\b", re.I)
_BRACKET = re.compile(r"\(([^()]{0,120})\)|\[([^\[\]]{0,120})\]|\*{1,2}([^*]{1,120})\*{1,2}|<([a-zA-Z /]{1,40})>|~([^~]{1,60})~")
_ACRONYMS = {"TV", "OK", "USA", "US", "UK", "NYC", "LA", "MBA", "PR", "CEO", "DVD", "CD", "PC", "AC", "FBI", "IKEA", "DJ",
             "ID", "AM", "PM", "RSVP", "XO", "UFO", "MFA", "HBO", "GPS", "PS", "SUV"}
_CHARS = {"‘": "'", "’": "'", "“": '"', "”": '"', "…": "...", "—": "--", "–": "--",
          "−": "-", " ": " ", "`": "'", "​": "", "﻿": ""}
_NAMES = re.compile(r"^\s*(grace|trip|player|narrator)\s*[:>]\s*", re.I)


# adverbs people really say with stress: *really*, *finally* ... are speech, not directions
_SPOKEN_LY = re.compile(r"(really|actually|only|finally|exactly|totally|honestly|literally|completely|absolutely|"
                        r"seriously|obviously|clearly|probably|definitely|especially|family|early|friendly|lovely)$", re.I)
_SPEECH = re.compile(r"\b(i|i'm|i've|you|you're|we|we're|my|your|it's|me|us)\b", re.I)


def _is_action(inner, words):
    if _SPEECH.search(inner) or _SPOKEN_LY.match(inner):
        return False
    hit = _ACTION.search(inner)
    return bool(hit) and not (_SPOKEN_LY.match(hit.group(0)) and len(words) > 1 and hit.start() > 0)


def _direction(m, events=False):
    inner = next(g for g in m.groups() if g is not None).strip()
    star = m.group(3) is not None
    words = inner.split()
    short = len(words) <= 7
    if short:
        for rx, sound in _SOUND_RE:
            if rx.search(inner) and (len(words) <= 4 or rx.match(inner)):
                return " %s " % (_EVENTS[sound] if events and sound in _EVENTS else "\x01" + sound)
    if not re.search(r"[A-Za-z]", inner):
        return " "
    action = short and _is_action(inner, words)
    if star and not action and len(words) <= 3:
        return inner                      # *really* = emphasis, keep the word
    if m.group(4) is not None:
        return " "                        # <tag>
    if action:
        return " \x02 "                   # silent direction = a small beat
    if star or m.group(2) is not None:
        return " "
    return ", %s," % inner                # a spoken aside in parentheses


def _caps(m):
    w = m.group(0)
    return w if w in _ACRONYMS else (w.capitalize() if m.start() == 0 else w.lower())


def normalize_speech(text, events=False):
    """Written line -> speakable text ("" when nothing is left to say). events: for models that can make the sound itself,
    "(laughs)" becomes the tag "(laugh)" instead of the spoken "Ha ha ha!"."""
    t = str(text or "")
    for a, b in _CHARS.items():
        t = t.replace(a, b)
    t = re.sub(r"[\r\n\t]+", " ", t)
    t = _NAMES.sub("", t)
    t = _BRACKET.sub(lambda m: _direction(m, events), t)
    t = re.sub(r"[*_#|<>{}\[\]\\^~=]|\((?=\s*$)|[()]", " ", t)
    t = re.sub(r"[^\x01\x02\x0e-\x14\x20-\x7eÀ-ɏ]", " ", t)      # emoji and the like
    t = t.replace('"', "")
    t = re.sub(r"\b[A-Z][A-Z']+\b", _caps, t)                        # SHOUTING would be spelled out
    t = re.sub(r"\b(\w)(?:-\1)+-(?=\1)", r"\1-", t, flags=re.I)     # w-w-what -> w-what
    t = re.sub(r"(\w)\1{3,}", r"\1\1\1", t)                          # nooooooo -> nooo
    # cut-off at the end, pauses inside
    t = re.sub(r"\s*-{2,}\s*([!?.,]*)\s*$", lambda m: (m.group(1)[:1] if m.group(1)[:1] in "!?" and m.group(1) else "") + "\x03", t)
    t = re.sub(r"\s*-{2,}\s*|\s+-\s+", ", ", t)
    t = re.sub(r"\.{2,}|(?:\. ){2,}\.", "...", t)
    t = re.sub(r"^\s*\.\.\.\s*", "", t)
    t = re.sub(r"\s*\x02\s*", "... ", t)
    t = t.replace("\x03", "-")
    # sounds keep their own punctuation
    t = re.sub(r"\x01(Ha ha ha!|Heh heh,|Pff,|Ugh\.\.\.|Oh!|Ahem,|Um,)\s*[,.;:]*\s*", r"\1 ", t)
    t = re.sub(r"([!?])[!?]*([!?])", lambda m: "?!" if m.group(1) != m.group(2) else m.group(1), t)
    t = re.sub(r"\s+([,.;:!?])", r"\1", t)
    t = re.sub(r",(\s*,)+", ",", t)
    t = re.sub(r"([.!?])\s*,+(?=\s|$)", r"\1", t)
    t = re.sub(r",\s*([.!?])", r"\1", t)
    t = re.sub(r"\.{4,}", "...", t)
    t = re.sub(r"^[\s,.;:!?-]+", "", t)
    t = re.sub(r"([!?]\s+|\w\.\s+)([a-z])", lambda m: m.group(1) + m.group(2).upper(), t)
    t = re.sub(r"\s{2,}", " ", t).strip()
    if not re.search(r"[A-Za-z0-9\x0e-\x14]", t):
        return ""
    if re.search(r"[A-Za-z0-9]$", t):
        t += "."
    if t.endswith(","):
        t = t[:-1] + "."
    t = re.sub(r"([\x0e-\x14])\s*[,.;:]*\s*([A-Za-z]?)", lambda m: m.group(1) + " " + m.group(2).upper() if m.start() == 0 else m.group(0), t)
    for _, sound, tag in _SOUNDS:
        if tag:
            t = re.sub(r"\s*%s\s*" % _EVENTS[sound], " (%s) " % tag, t)
    t = re.sub(r"\s+([,.;:!?])", r"\1", t).strip()
    return t[0].upper() + t[1:]


def split_clauses(text, first_max=60, rest_max=160):
    """Pieces for engines that only speak whole texts: a short first piece (early audio), longer ones after it."""
    parts = re.findall(r".+?(?:\.\.\.|[.!?;,]+)(?=\s|$)|.+$", text)
    out, cur = [], ""
    for p in (x.strip() for x in parts):
        limit = first_max if not out else rest_max
        hard = re.search(r"[.!?;]$", cur)
        if cur and (len(cur) + 1 + len(p) > limit or (not out and hard and len(cur) > 12)):
            out.append(cur)
            cur = p
        else:
            cur = (cur + " " + p).strip()
    if cur:
        out.append(cur)
    # a two-word orphan sounds bad on its own
    merged = []
    for c in out:
        if merged and len(c.split()) < 3 and len(merged) > 1:
            merged[-1] += " " + c
        else:
            merged.append(c)
    return merged
