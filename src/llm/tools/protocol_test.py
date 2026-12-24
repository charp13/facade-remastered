"""End-to-end protocol test of the deployed sidecar (util/mod/llm), started exactly like Java starts it:
venv/Scripts/pythonw.exe -u facade_llm.py --parent-pid <pid>, cwd util/mod/llm, stdin/stdout pipes.

    python src/llm/tools/protocol_test.py --provider ollama [--model NAME] [--volume 50]
    python src/llm/tools/protocol_test.py --provider claude      (no credentials -> clean END ... fallback error)
    python src/llm/tools/protocol_test.py --provider none

Every line the sidecar writes is checked against the grammar in sidecar_client.GRAMMAR; stderr must stay empty.
Exit code 0 = all checks passed.
"""
import argparse
import os
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from sidecar_client import Sidecar  # noqa: E402

RESULTS = []


def check(name, cond, detail=""):
    RESULTS.append((name, bool(cond), detail))
    print("[%s] %s%s" % ("PASS" if cond else "FAIL", name, (" - " + detail) if detail else ""), flush=True)
    return cond


def show(lines, indent="    "):
    for _, ln in lines:
        print(indent + (ln if len(ln) < 220 else ln[:220] + "..."), flush=True)


def end_of(lines):
    for _, ln in lines:
        if ln.startswith("END "):
            return ln
    return None


def end_ms(line):
    p = line.split()
    return int(p[3]) if p[2] in ("ok", "none") else int(p[4])


BEAT = {"id": 14, "name": "RockyMarriage_GPA_T1", "title": "The Italy picture", "status": "running", "gist": False}
RECENT = [{"who": "grace", "script": 1093}, {"who": "player", "text": "hi"}]


def run_common(sc, args):
    # ---- STATUS / PING
    sc.send("STATUS")
    _, st = sc.wait(lambda l: l.startswith("STATUS "), 10)
    check("STATUS reply", st is not None, st or "")
    sc.send("PING")
    _, pong = sc.wait(lambda l: l.startswith("PONG"), 5)
    check("PING -> PONG", pong == "PONG 0", pong or "")
    # ---- bad input
    sc.send_raw("NLU 77 {not json")
    _, err = sc.wait(lambda l: l.startswith("ERR 77"), 5)
    check("bad JSON -> ERR", err is not None, err or "")
    sc.send("FROB", 78, {})
    _, err = sc.wait(lambda l: l.startswith("ERR 78"), 5)
    check("unknown op -> ERR", err is not None, err or "")
    sc.send("NLU", 79, {"text": "  "})
    _, err = sc.wait(lambda l: l.startswith("ERR 79"), 5)
    check("empty NLU text -> ERR", err is not None, err or "")
    return st


def test_ollama(sc, args):
    lat = {}
    # warm-up NLU with a long deadline (first call loads the model if the background warm-up has not finished)
    t0 = sc.send("NLU", 1, {"text": "you two should see a therapist", "beat": BEAT, "affinity": -1, "tension": 1.0,
                            "contexts": ["Context_GlobalMixIn", "Context_RM_ItalyGuessingGame"], "recent": RECENT,
                            "template_das": [{"type": 25, "char": -1, "p1": 113, "p2": -1, "p3": -1}],
                            "deadline_ms": 180000})
    out = sc.collect(1, 200)
    show(out)
    e = end_of(out)
    check("NLU warm-up -> END ok", e is not None and " ok " in e, e or "no END")
    check("NLU warm-up has NLUX", any(l.startswith("NLUX 1 ") for _, l in out))
    # measured NLU calls with the real 1.5 s deadline
    texts = ["Grace is right", "could I have some white wine", "do you guys have kids?",
             "your apartment is beautiful", "Trip, you're a liar"]
    nlu_ms = []
    for i, txt in enumerate(texts):
        rid = 10 + i
        sc.send("NLU", rid, {"text": txt, "beat": BEAT, "affinity": 0, "tension": 1.0, "recent": RECENT,
                             "template_das": [{"type": 43, "char": -1, "p1": -1, "p2": -1, "p3": -1}],
                             "deadline_ms": args.nlu_deadline})
        o = sc.collect(rid, args.nlu_deadline / 1000.0 + 10)
        show(o)
        e = end_of(o)
        check("NLU %d END present" % rid, e is not None, e or "")
        if e and " ok " in e:
            nlu_ms.append(end_ms(e))
    lat["nlu"] = nlu_ms
    # ---- ANSWER recorded
    sc.send("ANSWER", 2, {"mode": "recorded", "text": "Can you make me a drink, Trip?", "gist":
                          "Player asks Trip for a drink.", "responder": "either", "beat": BEAT, "affinity": 0,
                          "tension": 1.0, "recent": RECENT, "recentScripts": [1093], "deadline_ms": args.answer_deadline})
    out = sc.collect(2, args.answer_deadline / 1000.0 + 10)
    show(out)
    e = end_of(out)
    check("ANSWER recorded -> END ok|none", e is not None and (" ok " in e or " none " in e), e or "")
    if e and " ok " in e:
        check("ANSWER recorded has LINE", any(l.startswith("LINE 2 ") for _, l in out))
        lat["answer_recorded"] = [end_ms(e)]
    # ---- ANSWER generated + PLAY
    sc.send("ANSWER", 3, {"mode": "generated", "text": "do you guys have kids?", "gist": "Player asks if they have kids.",
                          "responder": "either", "beat": BEAT, "affinity": 0, "tension": 1.0, "recent": RECENT,
                          "recentScripts": [], "deadline_ms": args.answer_deadline})
    out = sc.collect(3, args.answer_deadline / 1000.0 + 10, until=("MOUTH", "END"))
    show(out)
    say = next((l for _, l in out if l.startswith("SAY 3 ")), None)
    mouth = next((l for _, l in out if l.startswith("MOUTH 3 ")), None)
    if check("ANSWER generated -> SAY + MOUTH", say and mouth, end_of(out) or ""):
        dur = int(say.split()[5])
        frames = mouth.split()[3].split(",")
        check("MOUTH frame count matches duration", abs(len(frames) * 50 - dur) <= 60,
              "%d frames x 50 ms vs %d ms" % (len(frames), dur))
        tp = sc.send("PLAY", 3)
        o2 = sc.collect(3, dur / 1000.0 + 10)
        show(o2)
        playing = next(((t, l) for t, l in o2 if l.startswith("PLAYING 3 ")), None)
        done = next(((t, l) for t, l in o2 if l.startswith("DONE 3")), None)
        e = end_of(o2)
        check("PLAY -> PLAYING", playing is not None)
        check("audio finished -> DONE", done is not None)
        if playing and done:
            check("DONE after ~durMs", abs((done[0] - playing[0]) * 1000 - dur) < 800,
                  "%d ms vs %d ms" % ((done[0] - playing[0]) * 1000, dur))
            check("PLAYING within 300 ms of PLAY", (playing[0] - tp) < 0.3, "%d ms" % ((playing[0] - tp) * 1000))
        check("generated END ok after DONE", e is not None and " ok " in e, e or "")
        if e and " ok " in e:
            lat["answer_generated"] = [end_ms(e)]
    # ---- generated without PLAY -> dropped after 8 s (only with --hold-test, it takes a while)
    if args.hold_test:
        sc.send("ANSWER", 4, {"mode": "generated", "text": "what is your favorite movie?", "responder": "trip",
                              "tension": 1.0, "deadline_ms": args.answer_deadline})
        out = sc.collect(4, args.answer_deadline / 1000.0 + 20)
        show(out)
        e = end_of(out)
        check("no PLAY -> END fallback timeout after hold", e is not None and "fallback timeout" in e, e or "")
    # ---- BEAT
    sc.send("BEAT", 5, {"history": [{"id": 1, "name": "TGreetsP_T1", "title": "Trip greets you"},
                                    {"id": 3, "name": "GGreetsP_T1", "title": "Grace greets you"}],
                        "candidates": [{"id": 17, "name": "ArtistAdvertising_GPA_T1", "title": "Grace's decorating",
                                        "about": "Grace criticizes her own decorating and fishes for agreement"},
                                       {"id": 14, "name": "RockyMarriage_GPA_T1", "title": "The Italy picture",
                                        "about": "Trip shows off the Italy photo; Grace mocks it"},
                                       {"id": 9, "name": "FAskDrink_T1", "title": "Trip offers drinks",
                                        "about": "Trip insists on fancy drinks"}],
                        "affinity": -1, "tension": 1.0,
                        "playerLines": ["hi", "your apartment is nice", "grace your couch is great",
                                        "what's wrong with the couch?"], "deadline_ms": args.director_deadline})
    out = sc.collect(5, args.director_deadline / 1000.0 + 10)
    show(out)
    e = end_of(out)
    check("BEAT -> END ok", e is not None and " ok " in e, e or "")
    check("BEAT has NOTE", any(l.startswith("NOTE 5 ") for _, l in out))
    if e and " ok " in e:
        lat["director"] = [end_ms(e)]
    # ---- CANCEL
    sc.send("NLU", 6, {"text": "tell me about Italy", "deadline_ms": 5000})
    sc.send("CANCEL", 6)
    out = sc.collect(6, 6.5)
    show(out)
    check("CANCEL -> no further lines for the id", not out, "%d lines" % len(out))
    return lat


def test_claude(sc, args):
    sc.send("NLU", 1, {"text": "you two should see a therapist", "beat": BEAT, "tension": 1.0, "recent": RECENT,
                       "deadline_ms": 1500})
    out = sc.collect(1, 10)
    show(out)
    e = end_of(out)
    check("claude NLU without credentials -> END fallback error", e is not None and "fallback error" in e, e or "")
    sc.send("ANSWER", 2, {"mode": "recorded", "text": "Can you make me a drink, Trip?", "tension": 1.0, "deadline_ms": 6000})
    out = sc.collect(2, 10)
    show(out)
    e = end_of(out)
    check("claude ANSWER -> END fallback error", e is not None and "fallback error" in e, e or "")
    sc.send("BEAT", 3, {"candidates": [{"id": 17, "name": "X", "title": "Y"}], "deadline_ms": 20000})
    out = sc.collect(3, 10)
    show(out)
    e = end_of(out)
    check("claude BEAT -> END fallback error", e is not None and "fallback error" in e, e or "")
    sc.send("STATUS")
    _, st = sc.wait(lambda l: l.startswith("STATUS "), 5)
    check("STATUS after failures reports lastError", st and "lastError=auth-missing" in st, st or "")
    return {}


def test_none(sc, args):
    sc.send("NLU", 1, {"text": "hello"})
    out = sc.collect(1, 5)
    show(out)
    e = end_of(out)
    check("provider none -> END fallback disabled", e is not None and "fallback disabled" in e, e or "")
    return {}


def test_parent_death(args):
    """A sidecar whose --parent-pid process dies must exit on its own."""
    dummy = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
    sc = Sidecar(parent_pid=dummy.pid)
    _, ready = sc.wait(lambda l: l.startswith("READY"), 30)
    check("parent-death test: READY", ready is not None, ready or "")
    time.sleep(2.0)
    sc.send("PING")
    _, pong = sc.wait(lambda l: l.startswith("PONG"), 5)
    check("parent-death test: alive while parent lives", pong is not None and sc.proc.poll() is None)
    dummy.kill()
    dummy.wait()
    t0 = time.monotonic()
    try:
        sc.proc.wait(10)
        check("sidecar exits when parent dies", True, "%.1f s" % (time.monotonic() - t0))
    except subprocess.TimeoutExpired:
        check("sidecar exits when parent dies", False, "still running after 10 s")
    sc.close()


FAKE_JVM = r"""
import os, subprocess, sys, time
exe, cwd = sys.argv[1], sys.argv[2]
r, w = os.pipe()
os.set_inheritable(w, True)
# a second process keeps the write end of the sidecar's stdin open, so stdin EOF cannot end the sidecar
holder = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(120)"], stdout=w, close_fds=False)
side = subprocess.Popen([exe, "-u", "facade_llm.py", "--parent-pid", "0"], cwd=cwd, stdin=r,
                        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
os.close(r)
print(side.pid, holder.pid, flush=True)
time.sleep(120)
"""


def pid_alive(pid):
    out = subprocess.run(["tasklist", "/FI", "PID eq %d" % pid, "/NH"], capture_output=True, text=True).stdout
    return (" %d " % pid) in out


def children_of(pid):
    cmd = "Get-CimInstance Win32_Process -Filter 'ParentProcessId=%d' | ForEach-Object { $_.ProcessId }" % pid
    out = subprocess.run(["powershell", "-NoProfile", "-Command", cmd], capture_output=True, text=True).stdout
    return [int(x) for x in out.split() if x.strip().isdigit()]


def test_parent_zero():
    """Java passes --parent-pid 0: the sidecar must find the JVM (parent of the venv launcher) and exit when it is
    force-killed, even though its stdin pipe stays open."""
    from sidecar_client import default_deploy_dir
    d = default_deploy_dir()
    exe = os.path.join(d, "venv", "Scripts", "pythonw.exe")
    jvm = subprocess.Popen([sys.executable, "-c", FAKE_JVM, exe, d], stdout=subprocess.PIPE, text=True)
    holder = None
    try:
        launcher, holder = (int(x) for x in jvm.stdout.readline().split())
        time.sleep(4.0)
        kids = children_of(launcher)
        check("--parent-pid 0: launcher + interpreter running", pid_alive(launcher) and kids,
              "launcher %d, interpreter %s" % (launcher, kids))
        jvm.kill()
        jvm.wait()
        t0 = time.monotonic()
        while time.monotonic() - t0 < 10 and (pid_alive(launcher) or any(pid_alive(k) for k in kids)):
            time.sleep(0.25)
        gone = not pid_alive(launcher) and not any(pid_alive(k) for k in kids)
        check("--parent-pid 0: sidecar exits when the JVM is killed (stdin still open)", gone,
              "%.1f s" % (time.monotonic() - t0))
    finally:
        if jvm.poll() is None:
            jvm.kill()
        if holder:
            subprocess.run(["taskkill", "/F", "/PID", str(holder)], capture_output=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--provider", default="ollama", choices=("ollama", "claude", "none"))
    ap.add_argument("--model", default="gemma4:latest")
    ap.add_argument("--url", default="http://localhost:11434")
    ap.add_argument("--volume", type=int, default=50)
    ap.add_argument("--nlu-deadline", type=int, default=1500)
    ap.add_argument("--answer-deadline", type=int, default=6000)
    ap.add_argument("--director-deadline", type=int, default=20000)
    ap.add_argument("--hold-test", action="store_true", help="also test the 8 s PLAY timeout")
    ap.add_argument("--no-parent-test", action="store_true")
    args = ap.parse_args()

    t0 = time.monotonic()
    sc = Sidecar()
    _, ready = sc.wait(lambda l: l.startswith("READY"), 30)
    check("READY first line", ready is not None and sc.lines and sc.lines[0][1] == ready,
          "%s (%.1f s)" % (ready, time.monotonic() - t0))
    cfg = {"provider": args.provider,
           "models": {"nlu": "claude-opus-5-5", "answer": "claude-opus-5-5", "director": "claude-opus-5-5"},
           "effort": {"nlu": "low", "answer": "low", "director": "medium"},
           "ollama": {"url": args.url, "model": args.model},
           "tts": {"engine": "sapi", "grace": "Microsoft Zira Desktop", "trip": "Microsoft David Desktop",
                   "rate": 0, "volume": args.volume},
           "deadlines": {"nlu": args.nlu_deadline, "answer": args.answer_deadline, "director": args.director_deadline}}
    sc.send("CONFIG", 0, cfg)
    _, ok = sc.wait(lambda l: l.startswith("OK 0"), 10)
    check("CONFIG -> OK 0 config", ok == "OK 0 config", ok or "")
    st = run_common(sc, args)
    if args.provider == "ollama":
        lat = test_ollama(sc, args)
    elif args.provider == "claude":
        check("claude auth=missing reported", st and "auth=missing" in st, st or "")
        lat = test_claude(sc, args)
    else:
        lat = test_none(sc, args)
    tb = time.monotonic()
    sc.send("BYE")
    try:
        sc.proc.wait(10)
        check("BYE -> process exits", True, "exit %s in %.2f s" % (sc.proc.returncode, time.monotonic() - tb))
    except subprocess.TimeoutExpired:
        check("BYE -> process exits", False)
    sc.close()
    time.sleep(0.3)
    check("every line matches the grammar", not sc.bad, "; ".join("%r: %s" % b for b in sc.bad[:5]))
    check("nothing on stderr", not "".join(sc.stderr).strip(), "".join(sc.stderr)[:300])
    if not args.no_parent_test:
        test_parent_death(args)
        test_parent_zero()
    print("\nlines received: %d" % len(sc.lines))
    for k, v in lat.items():
        if v:
            print("latency %-16s n=%d  min %d  median %d  max %d ms" % (k, len(v), min(v), sorted(v)[len(v) // 2],
                                                                        max(v)))
    failed = [r for r in RESULTS if not r[1]]
    print("\n%d checks, %d failed" % (len(RESULTS), len(failed)))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
