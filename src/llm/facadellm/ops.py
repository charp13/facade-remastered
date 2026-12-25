"""Request handlers for NLU (seam 1), ANSWER (seams 3 + 4) and BEAT (seam 5). Each runs on a worker thread."""
import logging
import re
import time

from .prompts import MOODS
from .protocol import clean_text
from .providers import ProviderError
from . import tts

log = logging.getLogger("facade-llm")

SPEAKER_ID = {"grace": 0, "trip": 1}
MOOD_ID = {m: i for i, m in enumerate(MOODS)}


# ----------------------------------------------------------------------------------------------------------- helpers
def data_text(s, n=300):
    """Player/game text placed inside the prompt's data blocks: one line, no angle brackets (cannot close a tag)."""
    s = clean_text(s, n)
    return s.replace("<", "(").replace(">", ")")


def num(v, default=0.0):
    try:
        return float(v)
    except (TypeError, ValueError):
        return default


def fmt_beat(b):
    if not isinstance(b, dict) or not b:
        return "unknown"
    return "%s %s \"%s\" status=%s gist_reached=%s" % (
        b.get("id", "?"), data_text(b.get("name", "?"), 80), data_text(b.get("title", ""), 120),
        data_text(b.get("status", "?"), 30), "yes" if b.get("gist") else "no")


def fmt_affinity(a):
    a = int(num(a, 0))
    if a < 0:
        return "%d (the player has sided with Grace)" % a
    if a > 0:
        return "+%d (the player has sided with Trip)" % a
    return "0 (neutral)"


def tension_tier(t):
    t = num(t, 1.0)
    return 3 if t >= 3 else (2 if t >= 2 else 1)


def fmt_recent(corpus, recent, n=8):
    out = []
    if not isinstance(recent, list):
        return out
    for r in recent[-n:]:
        if not isinstance(r, dict):
            continue
        who = str(r.get("who", "")).lower()
        if "script" in r and r.get("script") is not None:
            try:
                sid = int(r["script"])
            except (TypeError, ValueError):
                continue
            line = corpus.find_any(sid, who) if corpus else None
            if line:
                out.append("%s: %s" % (line["speaker"].upper(), data_text(line["text"], 200)))
            else:
                out.append("%s: (line %d)" % ((who or "?").upper(), sid))
        elif r.get("text"):
            out.append("%s: %s" % ((who or "player").upper(), data_text(r["text"], 200)))
    return out


def recent_scripts(payload):
    ids = set()
    for v in payload.get("recentScripts") or []:
        try:
            ids.add(int(v))
        except (TypeError, ValueError):
            pass
    for r in payload.get("recent") or []:
        if isinstance(r, dict) and r.get("script") is not None:
            try:
                ids.add(int(r["script"]))
            except (TypeError, ValueError):
                pass
    return ids


def words_limit(text, n):
    w = text.split()
    return " ".join(w[:n]) if len(w) > n else text


def run_provider(server, req, role, system, user, schema):
    prov = server.provider
    req.model = prov.model_for(role if role != "rerank" else "answer", server.cfg)
    return prov.complete(role, system, user, schema, req.remaining_s(), req.cancel_event)


def fail(server, req, e):
    if isinstance(e, ProviderError):
        server.set_error(e.reason if e.reason != "error" else (e.detail.split(":")[0] or "error"))
        log.info("request %d %s fallback %s: %s", req.id, req.op, e.reason, e.detail[:300])
        req.emit_final([], "fallback", e.reason, e.model if e.model != "-" else req.model)
    else:
        server.set_error(type(e).__name__)
        log.exception("request %d %s failed", req.id, req.op)
        req.emit_final([], "fallback", "error", req.model)


# --------------------------------------------------------------------------------------------------------------- NLU
def nlu_user(server, p):
    da = server.da
    ctx = ["beat: %s" % fmt_beat(p.get("beat")),
           "tension: %s (1 = polite surface, 2 = open bickering, 3 = crisis)" % num(p.get("tension"), 1.0),
           "affinity: %s" % fmt_affinity(p.get("affinity"))]
    contexts = [data_text(c, 60) for c in (p.get("contexts") or []) if c][:8]
    if contexts:
        ctx.append("active reaction contexts: %s" % ", ".join(contexts))
    rec = fmt_recent(server.corpus, p.get("recent"))
    ctx.append("recent dialogue (oldest first):" + ("\n" + "\n".join(rec) if rec else " (none)"))
    tds = [da.describe_int_da(d) for d in (p.get("template_das") or []) if isinstance(d, dict)]
    tds = [t for t in tds if t]
    ctx.append("template DAs from the game's keyword rules: %s" % ("; ".join(tds) if tds else "(none)"))
    return ("<context>\n%s\n</context>\n<player_text>\n%s\n</player_text>\n"
            "Classify the player text. Output only the JSON object." % ("\n".join(ctx), data_text(p["text"], 400)))


def handle_nlu(server, req):
    p = req.payload
    try:
        user = nlu_user(server, p)
        res = run_provider(server, req, "nlu", server.prompts.nlu_system, user, server.prompts.nlu_schema)
        obj = res.obj if isinstance(res.obj, dict) else {}
        das = obj.get("das") if isinstance(obj.get("das"), list) else None
        if das is None:
            raise ProviderError("invalid", "no das", res.model)
        out, seen, bad = [], set(), []
        for d in das:
            if not isinstance(d, dict):
                continue
            ints, err = server.da.to_ints(d)
            if err:
                bad.append(err)
                continue
            if ints in seen:
                continue
            seen.add(ints)
            out.append(ints)
        sdu = server.da.types["SystemDoesntUnderstand"]
        if len(out) > 1:
            out = [x for x in out if x[0] != sdu] or out[:1]
        out = out[:3]
        if das and not out:
            raise ProviderError("invalid", "; ".join(bad)[:200], res.model)
        if bad:
            log.info("request %d dropped invalid DAs: %s", req.id, bad)
        conf = max(0.0, min(1.0, num(obj.get("confidence"), 0.5)))
        addr = str(obj.get("addressee", "none")).lower()
        addr = addr if addr in ("grace", "trip", "none") else "none"
        gist = words_limit(clean_text(obj.get("gist", ""), 200), 12)
        off = 1 if obj.get("offscript") is True else 0
        lines = ["DA %d %d %d %d %d %d" % ((req.id,) + x) for x in out]
        lines.append("NLUX %d offscript=%d conf=%.2f addressee=%s %s" % (req.id, off, conf, addr, gist))
        log.info("NLU %d %r -> %s off=%d conf=%.2f gist=%r (%d ms)", req.id, p.get("text"),
                 [server.da.type_name(x[0]) for x in out], off, conf, gist, res.ms)
        req.emit_final(lines, "ok", model=res.model)
    except Exception as e:
        fail(server, req, e)


# ------------------------------------------------------------------------------------------------------------ ANSWER
def answer_context(server, p):
    ctx = ["beat: %s" % fmt_beat(p.get("beat")),
           "tension: %s (spoiler tier %d)" % (num(p.get("tension"), 1.0), tension_tier(p.get("tension"))),
           "affinity: %s" % fmt_affinity(p.get("affinity"))]
    rec = fmt_recent(server.corpus, p.get("recent"), 10)
    ctx.append("recent dialogue (oldest first):" + ("\n" + "\n".join(rec) if rec else " (none)"))
    if server.director_note:
        ctx.append("director note: %s" % data_text(server.director_note, 400))
    if p.get("gist"):
        ctx.append("what the player meant (paraphrase): %s" % data_text(p.get("gist"), 200))
    return "\n".join(ctx)


def handle_answer(server, req):
    p = req.payload
    mode = str(p.get("mode", "recorded")).lower()
    try:
        if mode == "generated":
            return _answer_generated(server, req, p)
        return _answer_recorded(server, req, p)
    except Exception as e:
        fail(server, req, e)


def _responder(p):
    r = str(p.get("responder", "either")).lower()
    return r if r in ("grace", "trip") else "either"


def _answer_recorded(server, req, p):
    if server.scene is not None:        # a Remastered evening: the recordings of 2005 stay silent
        req.emit_final([], "none")
        return
    corpus = server.corpus
    if not corpus or not corpus.loaded:
        server.set_error("no-corpus")
        req.emit_final([], "fallback", "error", "-")
        return
    responder = _responder(p)
    speakers = (responder,) if responder != "either" else ("grace", "trip")
    tier = tension_tier(p.get("tension"))
    ids = recent_scripts(p)
    ex = {(s, i) for s in ("grace", "trip") for i in ids}
    ex_texts = [corpus.get(s, i)["text"] for s, i in ex if corpus.get(s, i)]
    query = "%s %s" % (p.get("text", ""), p.get("gist", ""))
    t0 = time.monotonic()
    cands = corpus.search(query, speakers, tier, ex, ex_texts, k=30)
    log.info("ANSWER %d recorded: %d candidates for %r in %d ms", req.id, len(cands), p.get("text"),
             (time.monotonic() - t0) * 1000)
    if not cands:
        req.model = server.provider.model_for("answer", server.cfg)
        req.emit_final([], "none", model=req.model)
        return
    rows = []
    for k, c in enumerate(cands):
        tags = [t for t in (c.get("beatTag"), MOODS[c.get("moodHint", 0)] if c.get("moodHint") else None) if t]
        rows.append("k=%d [%s] (%s) %s" % (k, c["speaker"], ", ".join(tags) or "-", data_text(c["text"], 220)))
    user = ("Mode: recorded. Responder: %s.\n<context>\n%s\n</context>\n<player_text>\n%s\n</player_text>\n"
            "<candidates>\n%s\n</candidates>\nChoose the best candidate k, or null if none is a natural direct "
            "reply. Output only the JSON object." % (responder, answer_context(server, p),
                                                     data_text(p.get("text", ""), 400), "\n".join(rows)))
    res = run_provider(server, req, "rerank", server.prompts.answer_system, user, server.prompts.rerank_schema)
    obj = res.obj if isinstance(res.obj, dict) else {}
    k = obj.get("k")
    if isinstance(k, bool) or not isinstance(k, int) or not (0 <= k < len(cands)):
        log.info("ANSWER %d recorded: model chose none (%r)", req.id, k)
        req.emit_final([], "none", model=res.model)
        return
    c = cands[k]
    mood = MOOD_ID.get(str(obj.get("mood", "")).lower(), c.get("moodHint", 0))
    strength = int(obj.get("strength", 1)) if str(obj.get("strength", "")).isdigit() else 1
    strength = max(0, min(3, strength))
    line = "LINE %d %d %d %d %d %d %s" % (req.id, c["charId"], c["scriptId"], c["durMs"] or 0, mood, strength,
                                          clean_text(c["text"], 400))
    log.info("ANSWER %d recorded -> %s %d %r", req.id, c["speaker"], c["scriptId"], c["text"])
    req.emit_final([line], "ok", model=res.model)


_META = re.compile(r"\b(as an ai|language model|chatbot|system prompt|i am an ai|i'm an ai)\b", re.I)


def _answer_generated(server, req, p):
    engine = server.tts
    if engine is None or engine.name == "none" and not getattr(engine, "chosen_silence", False):
        server.set_error("no-tts")
        req.emit_final([], "fallback", "error", "-")
        return
    responder = _responder(p)
    user = ("Mode: generated. Responder: %s.\n<context>\n%s\n</context>\n<player_text>\n%s\n</player_text>\n"
            "Write the reply. Output only the JSON object." % (responder, answer_context(server, p),
                                                              data_text(p.get("text", ""), 400)))
    res = run_provider(server, req, "answer", server.prompts.answer_system, user, server.prompts.generate_schema)
    obj = res.obj if isinstance(res.obj, dict) else {}
    speaker = responder if responder != "either" else str(obj.get("speaker", "")).lower()
    if speaker not in SPEAKER_ID:
        speaker = "grace"
    text = clean_text(obj.get("text", ""), 400).strip().strip('"').strip()
    text = words_limit(text, 25)
    if not text or _META.search(text):
        raise ProviderError("invalid", "empty or meta text %r" % text, res.model)
    mood = MOOD_ID.get(str(obj.get("mood", "")).lower(), 0)
    strength = obj.get("strength", 1)
    strength = max(0, min(3, int(strength))) if isinstance(strength, int) and not isinstance(strength, bool) else 1
    if not req.active:
        return
    path = server.new_audio_path(req.id)
    t0 = time.monotonic()
    try:
        dur = engine.synth(text, speaker, server.cfg, path)
        dur = tts.trim_silence(path) or dur
        levels = tts.mouth_levels(path, int(server.cfg["mouth"].get("frameMs", 50)),
                                  float(server.cfg["mouth"].get("gateDb", -42.0)))
    except Exception as e:
        server.remove_file(path)
        server.set_error("tts")
        log.warning("ANSWER %d tts failed: %s", req.id, e)
        req.emit_final([], "fallback", "error", res.model)
        return
    log.info("ANSWER %d generated %s %r (tts %d ms, audio %d ms, %d frames)", req.id, speaker, text,
             (time.monotonic() - t0) * 1000, dur, len(levels))
    frame = int(server.cfg["mouth"].get("frameMs", 50))
    say = "SAY %d %d %d %d %d %s" % (req.id, SPEAKER_ID[speaker], mood, strength, dur, text)
    mouth = "MOUTH %d %d %s" % (req.id, frame, ",".join(str(v) for v in levels) or "0")
    req.model = res.model
    server.hold_audio(req, path, dur)          # registered before SAY so an immediate PLAY finds it
    if not req.emit_partial([say, mouth], next_state="audio"):
        server.drop_audio(req.id, quiet=True)


# -------------------------------------------------------------------------------------------------------------- BEAT
def handle_beat(server, req):
    p = req.payload
    try:
        cands = [c for c in (p.get("candidates") or []) if isinstance(c, dict) and "id" in c]
        ids = set()
        rows = []
        for c in cands[:40]:
            try:
                cid = int(c["id"])
            except (TypeError, ValueError):
                continue
            ids.add(cid)
            rows.append("id=%d %s \"%s\" %s" % (cid, data_text(c.get("name", ""), 80), data_text(c.get("title", ""), 120),
                                               data_text(c.get("about", ""), 300)))
        if not rows:
            req.model = server.provider.model_for("director", server.cfg)
            req.emit_final(["NOTE %d %s" % (req.id, clean_text(server.director_note or "", 400))] if
                           server.director_note else [], "ok", model=req.model)
            return
        hist = ["%s %s \"%s\"" % (h.get("id", "?"), data_text(h.get("name", ""), 80), data_text(h.get("title", ""), 120))
                for h in (p.get("history") or []) if isinstance(h, dict)]
        pl = [data_text(x, 200) for x in (p.get("playerLines") or [])[-10:] if x]
        user = ("<context>\nbeats so far (oldest first):\n%s\ncandidate beats:\n%s\ntension: %s\naffinity: %s\n"
                "player's last lines (oldest first):\n%s\n</context>\nReturn weights for the candidates you want to "
                "change and a director note. Output only the JSON object." % (
                    "\n".join(hist) or "(none)", "\n".join(rows), num(p.get("tension"), 1.0),
                    fmt_affinity(p.get("affinity")), "\n".join(pl) or "(none)"))
        res = run_provider(server, req, "director", server.prompts.director_system, user,
                           server.prompts.director_schema)
        obj = res.obj if isinstance(res.obj, dict) else {}
        lines, done = [], set()
        for w in obj.get("weights") or []:
            if not isinstance(w, dict):
                continue
            try:
                bid, val = int(w.get("id")), float(w.get("w"))
            except (TypeError, ValueError):
                continue
            if bid not in ids or bid in done or val != val:
                continue
            done.add(bid)
            lines.append("WEIGHT %d %d %.2f" % (req.id, bid, max(0.1, min(5.0, val))))
        note = words_limit(clean_text(obj.get("note", ""), 400), 40)
        if note:
            server.director_note = note
            lines.append("NOTE %d %s" % (req.id, note))
        log.info("BEAT %d -> %s note=%r (%d ms)", req.id, lines[:-1] if note else lines, note, res.ms)
        req.emit_final(lines, "ok", model=res.model)
    except Exception as e:
        fail(server, req, e)
