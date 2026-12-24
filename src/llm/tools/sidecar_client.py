"""Start the deployed sidecar exactly like Java does and talk the line protocol (used by protocol_test / nlu_eval)."""
import json
import os
import queue
import re
import subprocess
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
SRC_LLM = os.path.dirname(HERE)
MOD_ROOT = os.path.dirname(os.path.dirname(SRC_LLM)) if os.path.basename(SRC_LLM) == "llm" else SRC_LLM


def default_deploy_dir():
    # works both from src/llm/tools and from util/mod/llm/tools
    d = SRC_LLM
    if os.path.isfile(os.path.join(d, "venv", "Scripts", "pythonw.exe")):
        return d
    root = d
    for _ in range(4):
        cand = os.path.join(root, "util", "mod", "llm")
        if os.path.isdir(cand):
            return cand
        root = os.path.dirname(root)
    raise SystemExit("deployed sidecar not found (run util/build_llm.ps1)")


GRAMMAR = [
    ("READY", r"^READY 0 1 provider=(claude|ollama|none) auth=(ok|missing|n/a) corpus=\d+ tts=\S+$"),
    ("OK", r"^OK \d+ config$"),
    ("STATUS", r"^STATUS 0 provider=(claude|ollama|none) auth=(ok|missing|n/a) model=\S+ corpus=\d+ tts=\S+ "
               r"voices=\S+ lastError=\S+$"),
    ("PONG", r"^PONG \d+$"),
    ("LOG", r"^LOG (info|warn|error) \S.*$"),
    ("ERR", r"^ERR -?\d+ \S+( \S.*)?$"),
    ("DA", r"^DA \d+ \d+ -?\d+ -?\d+ -?\d+ -?\d+$"),
    ("NLUX", r"^NLUX \d+ offscript=[01] conf=[01]\.\d\d addressee=(grace|trip|none)( \S.*)?$"),
    ("END", r"^END \d+ ((ok|none) \d+ \S+|fallback (timeout|refusal|invalid|error|disabled) \d+ \S+)$"),
    ("LINE", r"^LINE \d+ [01] \d+ \d+ [0-5] [0-3] \S.*$"),
    ("SAY", r"^SAY \d+ [01] [0-5] [0-3] \d+ \S.*$"),
    ("MOUTH", r"^MOUTH \d+ \d+ \d(,\d)*$"),
    ("PLAYING", r"^PLAYING \d+ \d+$"),
    ("DONE", r"^DONE \d+$"),
    ("WEIGHT", r"^WEIGHT \d+ -?\d+ \d+\.\d\d$"),
    ("NOTE", r"^NOTE \d+ \S.*$"),
    # remaster mode (notes/remaster_spec.md §3)
    ("SCENE", r"^SCENE 0 (ready|loading|error)( \S.*)?$"),
    ("VOICE", r"^VOICE \d+ [01] \d+ \d+ -?[0-5]? ?[0-3] (grace|trip|player|away|down|-) ([a-z_]+|-) \d+ \S.*$"),
    ("NOTICE", r"^NOTICE 0 \S.*$"),
    ("ASK", r"^ASK 0( [^|]+(\|[1-3] [^|]+){1,3})?$"),
    ("DUR", r"^DUR \d+ \d+$"),
    ("CUT", r"^CUT 0 \d+$"),
    ("HOLD", r"^HOLD 0 [01]$"),
    ("ACT", r"^ACT \d+ (-1|0|1) [a-z_]+( \S.*)?$"),
    ("THINK", r"^THINK 0 (-1|0|1) [01]$"),
    ("STATE", r"^STATE 0 act=\d tension=\d+ grace=[+-]\d trip=[+-]\d bond=[+-]\d title=\S.*$"),
    ("ENDING", r"^ENDING 0 (reconcile|dance|grace_leaves|trip_leaves|grace_with_guest|trip_with_guest|separate|truth|alone|all_out|party|throw_out|player_leaves|fade)( \S.*)?$"),
]
_GR = {k: re.compile(v) for k, v in GRAMMAR}


def check_line(line):
    """-> (ok, type, why)"""
    t = line.split(" ", 1)[0]
    rx = _GR.get(t)
    if rx is None:
        return False, t, "unknown message type"
    if not rx.match(line):
        return False, t, "does not match grammar"
    if t == "WEIGHT":
        w = float(line.split()[3])
        if not 0.1 <= w <= 5.0:
            return False, t, "weight out of range"
    if t == "DA":
        typ = int(line.split()[2])
        if not (0 <= typ <= 34 or typ in (42, 43)) or typ in (16, 17, 18):
            return False, t, "DA type not allowed by the vetoes"
    return True, t, ""


class Sidecar:
    def __init__(self, deploy_dir=None, parent_pid=None, extra_args=(), env=None):
        self.dir = deploy_dir or default_deploy_dir()
        exe = os.path.join(self.dir, "venv", "Scripts", "pythonw.exe")
        pid = parent_pid if parent_pid is not None else os.getpid()
        self.cmd = [exe, "-u", "facade_llm.py", "--parent-pid", str(pid)] + list(extra_args)
        self.t_start = time.monotonic()
        self.proc = subprocess.Popen(self.cmd, cwd=self.dir, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                     stderr=subprocess.PIPE, bufsize=0, env=env)
        self.q = queue.Queue()
        self.lines = []          # (t, line)
        self.bad = []
        self.stderr = []
        threading.Thread(target=self._read, daemon=True).start()
        threading.Thread(target=self._read_err, daemon=True).start()

    def _read(self):
        for raw in iter(self.proc.stdout.readline, b""):
            line = raw.decode("utf-8", "replace").rstrip("\r\n")
            t = time.monotonic()
            ok, typ, why = check_line(line)
            if not ok:
                self.bad.append((line, why))
            self.lines.append((t, line))
            self.q.put((t, line))
        self.q.put((time.monotonic(), None))

    def _read_err(self):
        for raw in iter(self.proc.stderr.readline, b""):
            self.stderr.append(raw.decode("utf-8", "replace"))

    def send(self, op, rid=0, payload=None):
        line = "%s %d %s\n" % (op, rid, json.dumps(payload if payload is not None else {}, ensure_ascii=False))
        self.proc.stdin.write(line.encode("utf-8"))
        self.proc.stdin.flush()
        return time.monotonic()

    def send_raw(self, text):
        self.proc.stdin.write((text + "\n").encode("utf-8"))
        self.proc.stdin.flush()

    def wait(self, pred, timeout):
        """Wait for a line satisfying pred(line) -> returns (t, line) or (None, None) on timeout/EOF."""
        end = time.monotonic() + timeout
        while True:
            left = end - time.monotonic()
            if left <= 0:
                return None, None
            try:
                t, line = self.q.get(timeout=left)
            except queue.Empty:
                return None, None
            if line is None:
                return None, None
            if pred(line):
                return t, line

    def collect(self, rid, timeout, until=("END",)):
        """All lines for request id until one of `until` types arrives -> list of lines (or partial on timeout)."""
        out = []
        end = time.monotonic() + timeout
        pending = []
        while time.monotonic() < end:
            try:
                t, line = self.q.get(timeout=max(0.01, end - time.monotonic()))
            except queue.Empty:
                break
            if line is None:
                break
            parts = line.split(" ")
            if len(parts) > 1 and parts[1] == str(rid) and parts[0] not in ("READY", "STATUS", "LOG"):
                out.append((t, line))
                if parts[0] in until:
                    break
            else:
                pending.append((t, line))
        for p in pending:  # keep unrelated lines for later waits
            self.q.put(p)
        return out

    def close(self, timeout=5):
        try:
            if self.proc.poll() is None:
                try:
                    self.send("BYE")
                except OSError:
                    pass
                self.proc.wait(timeout)
        except subprocess.TimeoutExpired:
            pass
        finally:
            if self.proc.poll() is None:
                self.proc.kill()
                self.proc.wait(5)
        return self.proc.returncode
