"""Fake AI sidecar for util/test/facade/LlmBridgeTest.java (protocol: notes/llm_integration.md section 4).

Speaks the real wire protocol with canned replies; no network, no model, stdlib only. Behaviour is chosen by the
request text so the Java test can drive every path:

NLU  text containing   "slow"    -> replies after 3 s (the Java deadline fires first; CANCEL is logged)
                       "refuse"  -> END fallback refusal
                       "invalid" -> a DA with a gesture type (17), END ok (the Java veto must reject it)
                       "kids"    -> DA SystemDoesntUnderstand + NLUX offscript=1
                       "bad"     -> ERR <id> bad-request
                       "crash"   -> the process exits with code 3 (helper-exit path)
                       otherwise -> DA Praise to Trip + NLUX, END ok
ANSWER mode recorded  -> LINE + END ok;   mode generated -> SAY + MOUTH, waits for PLAY (8 s) -> PLAYING, DONE, END ok
BEAT                  -> two WEIGHTs, a NOTE, END ok
CANCEL <id>           -> "LOG info cancelled <id>" (no END for that id)
Startup: "LOG info pid=<pid>" then READY. --ignore-bye: BYE is ignored (exit on stdin EOF only).
Every exit writes "LOG info exit reason=<bye|eof|crash>". Nothing is ever written to stderr.
"""
import json
import os
import sys
import threading
import time

OUT = threading.Lock()
CANCELLED = set()
PLAY = {}  # id -> threading.Event
IGNORE_BYE = "--ignore-bye" in sys.argv


def send(line):
    with OUT:
        sys.stdout.write(line + "\n")
        sys.stdout.flush()


def bye(reason, code=0):
    send("LOG info exit reason=%s" % reason)
    os._exit(code)


def nlu(rid, p):
    text = str(p.get("text", ""))
    t0 = time.time()
    if "crash" in text:
        bye("crash", 3)
    if "bad" in text:
        send("ERR %d bad-request canned error" % rid)
        return
    if "slow" in text:
        time.sleep(3.0)
        if rid in CANCELLED:
            return
    if "refuse" in text:
        send("END %d fallback refusal %d fake-model" % (rid, int((time.time() - t0) * 1000)))
        return
    if "invalid" in text:
        lines = ["DA %d 17 -1 -1 -1 -1" % rid]
    elif "kids" in text:
        lines = ["DA %d 43 -1 -1 -1 -1" % rid, "NLUX %d offscript=1 conf=0.81 addressee=none asks whether they have kids" % rid]
    else:
        lines = ["DA %d 11 1 -1 -1 -1" % rid, "NLUX %d offscript=0 conf=0.92 addressee=trip praises Trip" % rid]
    if rid in CANCELLED:
        return
    for ln in lines:
        send(ln)
    send("END %d ok %d fake-model" % (rid, int((time.time() - t0) * 1000) + 5))


def answer(rid, p):
    mode = p.get("mode", "recorded")
    if mode == "recorded":
        send("LINE %d 0 1093 2100 1 2 So, about my decorating..." % rid)
        send("END %d ok 40 fake-model" % rid)
        return
    time.sleep(0.2)  # "synthesis"
    if rid in CANCELLED:
        return
    send("SAY %d 0 1 2 900 Hello there, it's so good to see you!" % rid)
    send("MOUTH %d 20 0,2,4,6,9,9,7,5,3,1,0,0,3,6,8,5,2,0" % rid)
    ev = threading.Event()
    PLAY[rid] = ev
    if not ev.wait(8.0) or rid in CANCELLED:
        if rid not in CANCELLED:
            send("LOG warn answer %d dropped: no PLAY" % rid)
            send("END %d fallback timeout 8000 fake-model" % rid)
        return
    send("PLAYING %d 900" % rid)
    time.sleep(0.9)
    if rid in CANCELLED:
        return
    send("DONE %d" % rid)
    send("END %d ok 210 fake-model" % rid)


def beat(rid, p):
    cands = [c.get("id") for c in p.get("candidates", []) if isinstance(c, dict)]
    for cid in cands[:2]:
        send("WEIGHT %d %d %.2f" % (rid, cid, 2.5 if cid == cands[0] else 0.5))
    send("NOTE %d Keep the marriage cracks visible; the player sides with Grace." % rid)
    send("END %d ok 300 fake-model" % rid)


def main():
    send("LOG info pid=%d" % os.getpid())
    send("READY 0 1 provider=fake auth=ok corpus=3 tts=fake")
    for raw in sys.stdin:
        line = raw.strip()
        if not line:
            continue
        parts = line.split(" ", 2)
        op = parts[0]
        try:
            rid = int(parts[1]) if len(parts) > 1 else 0
        except ValueError:
            send("ERR 0 bad-id")
            continue
        try:
            p = json.loads(parts[2]) if len(parts) > 2 else {}
        except ValueError as e:
            send("ERR %d bad-json %s" % (rid, str(e).replace("\n", " ")))
            continue
        if op == "CONFIG":
            ok = isinstance(p.get("models"), dict) and isinstance(p.get("deadlines"), dict)
            send("OK %d config" % rid if ok else "ERR %d bad-config" % rid)
        elif op == "STATUS":
            send("STATUS 0 provider=fake auth=ok model=fake-model corpus=3 tts=fake "
                 "voices=Microsoft_Zira_Desktop|Microsoft_David_Desktop lastError=-")
        elif op == "PING":
            send("PONG %d" % rid)
        elif op == "BYE":
            if not IGNORE_BYE:
                bye("bye")
        elif op == "CANCEL":
            CANCELLED.add(rid)
            ev = PLAY.get(rid)
            if ev:
                ev.set()
            send("LOG info cancelled %d" % rid)
        elif op == "PLAY":
            ev = PLAY.get(rid)
            if ev:
                ev.set()
            else:
                send("ERR %d no-audio" % rid)
        elif op == "NLU":
            threading.Thread(target=nlu, args=(rid, p), daemon=True).start()
        elif op == "ANSWER":
            threading.Thread(target=answer, args=(rid, p), daemon=True).start()
        elif op == "BEAT":
            threading.Thread(target=beat, args=(rid, p), daemon=True).start()
        else:
            send("ERR %d unknown-op" % rid)
    bye("eof")


if __name__ == "__main__":
    main()
