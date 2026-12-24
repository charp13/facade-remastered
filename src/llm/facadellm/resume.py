"""Picks an evening up where it stopped when the helper had to be restarted: the same story, script and secrets."""
import json
import logging
import os
import time

log = logging.getLogger("facade-llm")
MAX_AGE = 15 * 60


def _path(base):
    return os.path.join(base, "tmp", "evening.json")


def save(e):
    """After every turn that was heard. e = SceneEngine."""
    if not e.entered or not e.story or e.story.ending:
        return
    st, d = e.story, e.drama
    data = {"at": time.time(), "story": st.ev.card["id"], "last": st.ev.last, "seed": st.ev.seed, "length": st.length, "script": e.script[-400:], "elapsed": st.elapsed, "turns": st.turns,
            "revealed": st.revealed, "grace": st.grace, "trip": st.trip, "bond": st.bond, "tension": st.tension, "warned": st.guest.warned_at, "vile": st.guest.vile, "melons": st.guest.melons,
            "plan": d.plan if d else None, "view": d.view if d else None}
    try:
        p = _path(e.base)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p + ".tmp", "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False)
        os.replace(p + ".tmp", p)
    except OSError as x:
        log.warning("resume: %s", x)


def forget(base):
    try:
        os.remove(_path(base))
    except OSError:
        pass


def load(base):
    try:
        with open(_path(base), encoding="utf-8") as f:
            d = json.load(f)
        return d if time.time() - d["at"] < MAX_AGE and d["script"] else None
    except (OSError, ValueError, KeyError, TypeError):
        return None


def apply(e, d):
    """The new story takes over what had happened. The caller goes on in the main phase."""
    st = e.story
    e.script = list(d["script"])
    st.act, st.elapsed, st.turns = 1, d["elapsed"], d["turns"]
    st.revealed = [i for i in d["revealed"] if i in st.ev.secrets]
    st.grace, st.trip, st.bond, st.tension = d["grace"], d["trip"], d["bond"], d["tension"]
    st.guest.warned_at, st.guest.vile, st.guest.melons = d["warned"], d["vile"], d["melons"]
    if e.drama:
        e.drama.plan, e.drama.view, e.drama.seen_at = d["plan"] or e.drama.plan, d["view"], d["turns"]
    log.info("resume: %s goes on at minute %.1f with %d lines", d["story"], d["elapsed"], len(e.script))
