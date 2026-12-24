"""Build the dialog-line corpus (lines.jsonl) from the user's local Façade install.

    python build_corpus.py --facade <util/sources/facade> --classes <util/classes> --out <util/mod/llm/data/lines.jsonl>

Decodes animation/<char>/<char>Script.sbinary (ARCH §7.2), joins the facade.util.GraceScript / TripScript constant
names, reads each line's WAV header for the duration, and derives a beat tag, a mood hint, a
spoiler tier and a `usable` flag for retrieval.

The record's wav field is a zero-based index: the engine plays Sounds/<char>/<index//500+1:02d>/<index+1:05d>.wav
(verified live on 2026-12-22).

The output is derived from copyrighted game data: it is generated at build time on the user's machine into
util/mod/llm/data/ and must never be committed or redistributed. Read-only access to the game folders.
"""
import argparse
import json
import os
import re
import struct
import sys
import wave

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from class_consts import read_int_constants  # noqa: E402

REC_SEP = 199998
OP_BEGIN = 200000
OP_DIALOG = 200005
OP_END = 200007
CHARS = (("grace", 0, "GraceScript"), ("trip", 1, "TripScript"))

# beat families whose lines belong to the crisis / therapy / revelations / endings part of the story
SPOILER3 = ("CRISISP1", "REVBUILDUPP2", "REVELATIONSP2", "THERAPYGAMEP2", "ENDING", "C2TGGLUE", "BIGQ")
# families whose lines are tied to a specific moment (greeting at the door, phone call, throw-out, name calls ...)
LOCKED_FAMILIES = ("GGREETSP", "TGREETSP", "PBEHINDDOOR", "TFETCHESG", "PHONECALL", "T1L3THROWPLAYEROUT",
                   "AFFINITYCHANGES", "TOOMANYDEFLECTS", "MALE", "FEMALE", "XTRAS")
LOCKED_MARKERS = ("TXNIN", "TXNOUT", "INTERRUPTED", "INTERRUPTING", "REESTABLISH", "REWIND", "LAUNCH", "GIST",
                  "REPEATVERSION", "OFFSCREEN", "ANSWERINGMACHINE", "SELFSONLY", "RELATSONLY", "NOREV",
                  "INITIALSCORE", "ACCUSATION", "CHARFOCUS", "DRAMATICQUESTION", "ASKP", "VENT", "GTR", "TO",
                  "DOOR", "PHONE", "SHORTCAUSATIONPHRASE")
MOOD_WORDS = [
    (2, ("ANGRY", "FURIOUS", "ANGER", "SNAPS", "SNAPPING", "YELLING", "SHOUTING")),
    (5, ("ANNOYED", "IRRITATED", "IMPATIENT", "FRUSTRATED", "PEEVED", "EXASPERATED", "STONY", "COLD")),
    (4, ("UPSET", "SAD", "DOWN", "HURT", "REJECTED", "DEFEATED", "BITTER", "DESPERATE", "CRYING")),
    (3, ("NERVOUS", "TENSE", "CONCERNED", "AWKWARD", "WORRIED", "ANXIOUS", "PUZZLED", "UNCOMFORTABLE", "DEFENSIVE",
         "SHOCKED", "SURPRISED")),
    (1, ("UPBEAT", "WARM", "EXCITED", "SMILING", "PLEASED", "JOKING", "LAUGH", "HAPPY", "CHEERFUL", "ENTHUSIASTIC",
         "LIGHTHEARTED", "CONFIDENT")),
]
NAME_ONLY_RE = re.compile(r"^\s*(player|[A-Z][a-z]+)\s*[,.!?]*\s*$")


def script_names(classes, cls):
    try:
        consts = read_int_constants(classes, "facade.util." + cls)
    except Exception as e:  # corpus still builds without names
        print("warning: %s" % e)
        return {}
    names = {}
    for name, val in consts:
        if "_dialog_" in name or val not in names:
            names[val] = name
    return names


def parse_records(path):
    data = open(path, "rb").read()
    n = len(data) // 4
    ints = struct.unpack("<%di" % n, data[:n * 4])
    rec = []
    for x in ints:
        if x == REC_SEP:
            if rec:
                yield rec
            rec = []
        else:
            rec.append(x)
    if rec:
        yield rec


def decode_dialog(rec):
    """-> dict or None. Layout: id,a,b,c,200000,200005,wav,0,1,70, phonemes...,0, (t,cue)...,-1, id, chars...,-1,200007"""
    if len(rec) < 12 or rec[4] != OP_BEGIN or rec[5] != OP_DIALOG:
        return None
    sid, wav = rec[0], rec[6]
    i = 10
    phon = []
    while i < len(rec) and rec[i] != 0:
        phon.append(rec[i])
        i += 1
    i += 1
    cues = []
    while i + 1 < len(rec) and rec[i] != -1:
        cues.append([rec[i], rec[i + 1]])
        i += 2
    if i >= len(rec) or rec[i] != -1:
        return None
    i += 1
    if i < len(rec) and rec[i] == sid:
        i += 1
    chars = []
    while i < len(rec) and rec[i] not in (-1, OP_END):
        c = rec[i]
        chars.append(chr(c) if 0 < c < 0x110000 else "?")
        i += 1
    text = "".join(chars)
    text = re.sub(r"\s+", " ", text.replace("\r", " ").replace("\n", " ")).strip()
    return {"scriptId": sid, "wav": wav, "phonemes": phon, "cues": cues, "text": text}


def recorded(sounds):
    """The recordings of 2005, from the list the installer leaves in its copy of Sounds (the voice slots add files there); None = no list."""
    try:
        with open(os.path.join(sounds, ".recorded"), encoding="utf-8") as f:
            return set(f.read().split())
    except OSError:
        return None


def wav_info(sounds, char, wav, known=None):
    """wav = zero-based index of the script record -> (relative path, duration ms or None when there is no file)."""
    if wav is None or wav < 0:
        return None, None
    folder, name = "%02d" % (wav // 500 + 1), "%05d.wav" % (wav + 1)
    rel = "Sounds/%s/%s/%s" % (char, folder, name)
    full = os.path.join(sounds, char, folder, name)
    if not os.path.isfile(full) or known is not None and "%s/%s/%s" % (char, folder, name) not in known:
        return rel, None
    try:
        with wave.open(full, "rb") as w:
            return rel, int(round(w.getnframes() * 1000.0 / w.getframerate()))
    except Exception:
        return rel, None


def original_sounds(sounds):
    """Sounds may be the mod-owned copy whose slot WAVs are overwritten by the live story engine (util/own_sounds.ps1).
    Its .mod-owned marker names the original folder: read durations there (read only) so they stay those of 2005."""
    try:
        with open(os.path.join(sounds, ".mod-owned"), encoding="utf-8-sig", errors="replace") as f:
            orig = f.readline().strip()
        return orig if os.path.isdir(orig) else sounds
    except OSError:
        return sounds


def parse_tag(const_name, char):
    """egraceScript_dialog_AAT1N_... -> tag dict."""
    if not const_name:
        return {"beatTag": None, "family": None, "tier": None, "aff": None, "markers": []}
    pre = "e%sScript_dialog_" % char
    rest = const_name[len(pre):] if const_name.startswith(pre) else const_name
    parts = rest.split("_")
    tag = parts[0] if parts else ""
    markers = [p for p in parts[1:] if re.fullmatch(r"[A-Z][A-Z0-9]+", p)]
    tier = None
    m = re.search(r"T(12|1|2)", tag)
    if m:
        tier = m.group(1)
    elif tag.endswith("P2") or tag.endswith("P1"):
        tier = "P" + tag[-1]
    aff = None
    for a in ("NGPA", "NTPA", "GPA", "TPA"):
        if tag.endswith(a):
            aff = a
            break
    if aff is None and re.search(r"T[12]N$", tag):
        aff = "N"
    family = re.sub(r"(T12|T1|T2)?(L[123])?(NGPA|NTPA|GPA|TPA|N)?$", "", tag) or tag
    if re.match(r"^T(12|1|2)L", tag):  # global mix-ins: T1L2SATLSEX -> family SATLSEX, level 2
        family = re.sub(r"^T(12|1|2)L(12|1|2|3)", "", tag) or tag
    return {"beatTag": tag, "family": family, "tier": tier, "aff": aff, "markers": markers}


def mood_hint(markers):
    s = set(markers)
    for mood, words in MOOD_WORDS:
        if s.intersection(words):
            return mood
    return 0


def classify(line):
    tag = line["beatTag"] or ""
    text = line["text"]
    words = re.findall(r"[A-Za-z']+", text)
    name_only = bool(NAME_ONLY_RE.match(text)) or tag in ("MALE", "FEMALE") or (
        line["constName"] and re.search(r"_dialog_[a-z]+_[A-Z_]+$", line["constName"] or "") is not None
        and len(words) <= 2)
    if text.lower().startswith("player,") or text.lower() in ("player", "player."):
        name_only = True
    spoiler = 3 if any(tag.startswith(f) for f in SPOILER3) else (2 if line["tier"] in ("2",) else 1)
    reasons = []
    if line["durMs"] is None:
        reasons.append("noaudio")
    if name_only:
        reasons.append("nameonly")
    if not text or len(words) < 3:
        reasons.append("short")
    elif text[0].islower() or tag.endswith("EXPLAINPREFACE") or "SHORTCAUSATIONPHRASE" in line["markers"]:
        reasons.append("fragment")  # pieces that the ABL code splices together with other lines
    if any(tag.startswith(f) for f in LOCKED_FAMILIES):
        reasons.append("lockedfamily")
    if set(line["markers"]).intersection(LOCKED_MARKERS):
        reasons.append("lockedmarker")
    if "ENDING" in tag or "THROWPLAYEROUT" in tag:
        reasons.append("ending")
    return name_only, spoiler, reasons


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--facade", required=True, help="util/sources/facade (read only)")
    ap.add_argument("--classes", required=True, help="util/classes")
    ap.add_argument("--out", required=True)
    a = ap.parse_args()

    out_lines = []
    stats = {}
    for char, char_id, cls in CHARS:
        sbin = os.path.join(a.facade, "animation", char, "%sScript.sbinary" % char)
        if not os.path.isfile(sbin):
            raise SystemExit("missing %s" % sbin)
        names = script_names(a.classes, cls)
        sounds = original_sounds(os.path.join(a.facade, "Sounds"))
        known = recorded(sounds)
        n_rec = n_dialog = 0
        for rec in parse_records(sbin):
            n_rec += 1
            d = decode_dialog(rec)
            if not d:
                continue
            n_dialog += 1
            const = names.get(d["scriptId"])
            path, dur = wav_info(sounds, char, d["wav"], known)
            tag = parse_tag(const, char)
            line = {"speaker": char, "charId": char_id, "scriptId": d["scriptId"], "constName": const,
                    "wav": d["wav"], "path": path, "durMs": dur, "text": d["text"], "beatTag": tag["beatTag"],
                    "family": tag["family"], "tier": tag["tier"], "aff": tag["aff"], "markers": tag["markers"],
                    "moodHint": mood_hint(tag["markers"]), "phonemes": d["phonemes"], "cues": d["cues"]}
            name_only, spoiler, reasons = classify(line)
            line["nameOnly"] = name_only
            line["spoilerTier"] = spoiler
            line["exclude"] = reasons
            line["usable"] = not reasons
            out_lines.append(line)
        s = stats.setdefault(char, {})
        s["records"] = n_rec
        s["dialog"] = n_dialog
        s["withAudio"] = sum(1 for l in out_lines if l["speaker"] == char and l["durMs"] is not None)
        s["usable"] = sum(1 for l in out_lines if l["speaker"] == char and l["usable"])
    # retrieval index de-duplicates identical texts per speaker: mark later duplicates
    seen = set()
    for l in out_lines:
        if not l["usable"]:
            continue
        key = (l["speaker"], l["text"].lower())
        if key in seen:
            l["usable"] = False
            l["exclude"].append("duplicate")
        else:
            seen.add(key)
    os.makedirs(os.path.dirname(os.path.abspath(a.out)), exist_ok=True)
    tmp = a.out + ".tmp"
    with open(tmp, "w", encoding="utf-8", newline="\n") as f:
        for l in out_lines:
            f.write(json.dumps(l, ensure_ascii=False, separators=(",", ":")) + "\n")
    os.replace(tmp, a.out)
    total_usable = sum(1 for l in out_lines if l["usable"])
    for char, s in stats.items():
        print("%s: %d records, %d dialog, %d with audio, %d usable (before de-dup)" % (
            char, s["records"], s["dialog"], s["withAudio"], s["usable"]))
    print("wrote %s: %d lines, %d usable for retrieval" % (a.out, len(out_lines), total_usable))


if __name__ == "__main__":
    main()
