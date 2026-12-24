"""Façade AI sidecar entry point (notes/llm_integration.md §3-4, notes/llm_sidecar.md).

Started by Java as:   util/mod/llm/venv/Scripts/pythonw.exe -u facade_llm.py --parent-pid <pid>   (cwd util/mod/llm)
Protocol: UTF-8 lines on stdin/stdout. READY is written first, unsolicited. Nothing is ever written to stderr: stderr
and any stray print go to logs/facade-llm-<yyyyMMdd-HHmmss>.log in the mod root (newest 10 kept).
Exits on stdin EOF, BYE, or when the parent process dies.

    python facade_llm.py --selftest      load everything, synthesize a test line (no audio), print a summary
"""
import argparse
import ctypes
import glob
import logging
import os
import sys
import tempfile
import threading
import time

BASE = os.path.dirname(os.path.abspath(__file__))
KEEP_LOGS = 10


def find_mod_root(base):
    d = base
    for _ in range(5):
        if os.path.isdir(os.path.join(d, "util", "mod")) or os.path.isdir(os.path.join(d, "util")) and os.path.isdir(os.path.join(d, "src")):
            return d
        parent = os.path.dirname(d)
        if parent == d:
            break
        d = parent
    return base


def setup_tmp():
    # The mod folder may carry a Low-integrity label, so this process cannot write to %TEMP%. Keep every temporary
    # file (TTS output, library temp files) inside util/mod/llm/tmp.
    tmp = os.path.join(BASE, "tmp")
    os.makedirs(tmp, exist_ok=True)
    os.environ["TEMP"] = os.environ["TMP"] = tmp
    tempfile.tempdir = tmp


def setup_logging(log_dir, debug):
    os.makedirs(log_dir, exist_ok=True)
    olds = sorted(glob.glob(os.path.join(log_dir, "facade-llm-*.log")))
    for f in olds[: max(0, len(olds) - (KEEP_LOGS - 1))]:
        try:
            os.remove(f)
        except OSError:
            pass
    path = os.path.join(log_dir, "facade-llm-%s.log" % time.strftime("%Y%m%d-%H%M%S"))
    stream = open(path, "a", encoding="utf-8", buffering=1)
    h = logging.StreamHandler(stream)
    h.setFormatter(logging.Formatter("%(asctime)s.%(msecs)03d %(levelname)s [%(threadName)s] %(message)s",
                                     "%H:%M:%S"))
    root = logging.getLogger()
    root.handlers[:] = [h]
    root.setLevel(logging.DEBUG if debug else logging.INFO)
    for noisy in ("httpx", "httpx2", "httpcore", "httpcore2", "anthropic", "urllib3"):
        logging.getLogger(noisy).setLevel(logging.WARNING)
    return stream, path


class _PE32(ctypes.Structure):
    _fields_ = [("dwSize", ctypes.c_uint32), ("cntUsage", ctypes.c_uint32), ("th32ProcessID", ctypes.c_uint32),
                ("th32DefaultHeapID", ctypes.c_void_p), ("th32ModuleID", ctypes.c_uint32),
                ("cntThreads", ctypes.c_uint32), ("th32ParentProcessID", ctypes.c_uint32),
                ("pcPriClassBase", ctypes.c_long), ("dwFlags", ctypes.c_uint32), ("szExeFile", ctypes.c_wchar * 260)]


def _k32():
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.OpenProcess.restype = ctypes.c_void_p
    k32.CloseHandle.argtypes = [ctypes.c_void_p]
    k32.WaitForSingleObject.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
    k32.GetExitCodeProcess.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_uint32)]
    k32.CreateToolhelp32Snapshot.restype = ctypes.c_void_p
    k32.Process32FirstW.argtypes = [ctypes.c_void_p, ctypes.POINTER(_PE32)]
    k32.Process32NextW.argtypes = [ctypes.c_void_p, ctypes.POINTER(_PE32)]
    k32.GetProcessTimes.argtypes = [ctypes.c_void_p] + [ctypes.POINTER(ctypes.c_uint64)] * 4
    return k32


def process_table():
    """pid -> (parent pid, exe name) from a toolhelp snapshot."""
    k32 = _k32()
    snap = k32.CreateToolhelp32Snapshot(0x2, 0)  # TH32CS_SNAPPROCESS
    out = {}
    if not snap or snap == ctypes.c_void_p(-1).value:
        return out
    try:
        e = _PE32()
        e.dwSize = ctypes.sizeof(_PE32)
        ok = k32.Process32FirstW(snap, ctypes.byref(e))
        while ok:
            out[e.th32ProcessID] = (e.th32ParentProcessID, e.szExeFile)
            ok = k32.Process32NextW(snap, ctypes.byref(e))
    finally:
        k32.CloseHandle(snap)
    return out


def creation_time(pid):
    k32 = _k32()
    h = k32.OpenProcess(0x1000, False, pid)
    if not h:
        return None
    try:
        c, x, kt, ut = (ctypes.c_uint64() for _ in range(4))
        if not k32.GetProcessTimes(h, ctypes.byref(c), ctypes.byref(x), ctypes.byref(kt), ctypes.byref(ut)):
            return None
        return c.value
    finally:
        k32.CloseHandle(h)


def resolve_watch_pids(arg_pid):
    """--parent-pid N: watch N. --parent-pid 0 (Java 1.4 cannot read its own pid): watch our parent and, when that
    parent is the venv launcher (venv/Scripts/pythonw.exe spawns the real interpreter as its child), also the
    launcher's parent, i.e. the JVM. A candidate created after its child is a reused pid and is ignored."""
    if arg_pid > 0:
        return [arg_pid]
    log = logging.getLogger("facade-llm")
    me = os.getpid()
    table = process_table()
    pids = []
    child, child_t = me, creation_time(me)
    for depth in range(2):
        ppid = table.get(child, (0, ""))[0]
        if not ppid or ppid not in table:
            break
        pt = creation_time(ppid)
        if pt is not None and child_t is not None and pt > child_t:
            log.info("parent pid %d of %d was reused; not watched", ppid, child)
            break
        pids.append(ppid)
        exe = table[ppid][1].lower()
        in_venv = sys.prefix != getattr(sys, "base_prefix", sys.prefix)
        if depth == 0 and in_venv and exe in ("python.exe", "pythonw.exe"):
            child, child_t = ppid, pt  # our parent is the venv launcher: also watch the launcher's parent
            continue
        break
    log.info("watching parent process(es) %s %s", pids, [table.get(p, (0, "?"))[1] for p in pids])
    return pids


class ParentWatch(threading.Thread):
    """Exit when a watched parent (the game's JVM, or the venv launcher) dies. Uses SYNCHRONIZE handles; if a process
    cannot be opened that way, polls its exit code; if even that is denied, stdin EOF remains the exit signal."""

    def __init__(self, pids, on_exit):
        super().__init__(name="parent-watch", daemon=True)
        self.pids, self.on_exit = list(pids), on_exit

    def run(self):
        log = logging.getLogger("facade-llm")
        k32 = _k32()
        SYNCHRONIZE, QUERY_LIMITED = 0x00100000, 0x1000
        handles = []
        for pid in self.pids:
            h = k32.OpenProcess(SYNCHRONIZE | QUERY_LIMITED, False, pid)
            if not h:
                err = ctypes.get_last_error()
                if err == 87:  # ERROR_INVALID_PARAMETER: no such process
                    log.info("parent %d is not running", pid)
                    self.on_exit("parent-gone")
                    return
                h = k32.OpenProcess(QUERY_LIMITED, False, pid)
                if not h:
                    log.warning("cannot watch parent %d (error %d); relying on stdin EOF", pid, err)
                    continue
            handles.append((pid, h))
        if not handles:
            return
        code = ctypes.c_uint32()
        while True:
            for pid, h in handles:
                r = k32.WaitForSingleObject(h, 0)
                gone = r == 0
                if r not in (0, 0x102):  # no SYNCHRONIZE right: fall back to the exit code
                    gone = not k32.GetExitCodeProcess(h, ctypes.byref(code)) or code.value != 259  # STILL_ACTIVE
                if gone:
                    log.info("parent %d exited", pid)
                    self.on_exit("parent-exit")
                    return
            time.sleep(0.5)


def selftest():
    sys.path.insert(0, BASE)
    from facadellm import tts as ttsmod
    from facadellm.server import Server

    class Sink:
        def write(self, b):
            pass

        def flush(self):
            pass

    from facadellm.protocol import Writer
    srv = Server(BASE, Writer(Sink()), lambda why: None)
    import json
    for name in ("nlu_schema", "rerank_schema", "generate_schema", "director_schema"):
        json.dumps(getattr(srv.prompts, name))
    print("selftest: datypes %d types, nlu prompt %d chars (%d examples), corpus %d lines (%d usable), tts=%s voices=%s"
          % (len(srv.da.types), len(srv.prompts.nlu_system), srv.prompts.n_examples, len(srv.corpus),
             len(srv.corpus.usable_idx), srv.tts_name(), srv.tts.voices() if srv.tts else []))
    if srv.tts and srv.tts.name != "none":
        path = srv.new_audio_path(0)
        dur = srv.tts.synth("Hello, this is a voice test.", "grace", srv.cfg, path)
        lv = ttsmod.mouth_levels(path)
        os.remove(path)
        print("selftest: tts %d ms, %d mouth frames, max level %d" % (dur, len(lv), max(lv) if lv else 0))
    hits = srv.corpus.search("do you want a drink martini", max_tier=1)[:3]
    print("selftest: retrieval sample: %s" % [h["text"][:50] for h in hits])
    srv.close()
    return 0


def main():
    ap = argparse.ArgumentParser(add_help=True)
    ap.add_argument("--parent-pid", type=int, default=0)
    ap.add_argument("--log-dir", default="")
    ap.add_argument("--debug", action="store_true")
    ap.add_argument("--selftest", action="store_true")
    args = ap.parse_args()

    setup_tmp()
    if args.selftest:
        return selftest()

    # protocol streams: raw fds, binary; stray prints and stderr go to the log
    try:
        inp = open(0, "rb", closefd=False)
        out = open(1, "wb", buffering=0, closefd=False)
    except OSError:
        return 2
    log_dir = args.log_dir or os.path.join(find_mod_root(BASE), "logs")
    debug = args.debug or os.environ.get("FACADE_LLM_DEBUG") == "1"
    log_stream, log_path = setup_logging(log_dir, debug)
    sys.stdout = sys.stderr = log_stream
    log = logging.getLogger("facade-llm")
    log.info("facade-llm starting: pid %d parent %d python %s base %s", os.getpid(), args.parent_pid,
             sys.version.split()[0], BASE)

    sys.path.insert(0, BASE)
    from facadellm.protocol import Writer
    from facadellm.server import Server

    stop = threading.Event()
    reason = {"why": "eof"}
    state = {"server": None}

    def shutdown(why):
        if stop.is_set():
            return
        reason["why"] = why
        stop.set()
        log.info("shutting down (%s)", why)
        srv = state["server"]
        try:
            if srv:
                srv.close()
        except Exception:
            log.exception("close failed")
        logging.shutdown()
        # After audio playback, ExitProcess can spend seconds in DLL teardown (winmm/SAPI). Nothing is left to flush
        # (every protocol line is flushed when written, logs were just closed), so terminate immediately.
        try:
            k32 = ctypes.WinDLL("kernel32")
            k32.GetCurrentProcess.restype = ctypes.c_void_p
            k32.TerminateProcess.argtypes = [ctypes.c_void_p, ctypes.c_uint]
            k32.TerminateProcess(k32.GetCurrentProcess(), 0)
        finally:
            os._exit(0)

    writer = Writer(out, on_broken=lambda: threading.Thread(target=shutdown, args=("stdout-closed",)).start())
    try:
        watch = resolve_watch_pids(args.parent_pid)
    except Exception:
        log.exception("could not resolve the parent process")
        watch = []
    if watch:
        ParentWatch(watch, shutdown).start()
    t0 = time.monotonic()
    try:
        srv = Server(BASE, writer, shutdown)
    except Exception:
        log.exception("startup failed")
        writer.send("LOG error sidecar startup failed, see %s" % os.path.basename(log_path))
        writer.send("READY 0 1 provider=none auth=n/a corpus=0 tts=none")
        srv = None
    state["server"] = srv
    if srv:
        writer.send(srv.ready_line())
        if srv.tts_name() == "none" and getattr(srv.tts, "reason", "") == "tts-low-integrity":
            writer.send("LOG warn generated answers unavailable: speech synthesis fails at Low integrity "
                        "(Windows permissions, on the Status page of the launcher)")
    log.info("ready in %d ms", (time.monotonic() - t0) * 1000)

    while not stop.is_set():
        try:
            raw = inp.readline()
        except (OSError, ValueError):
            break
        if not raw:
            break
        line = raw.decode("utf-8", "replace").strip()
        if not line:
            continue
        if srv is None:
            if line.split(" ", 1)[0].upper() == "BYE":
                break
            writer.send("ERR 0 not-ready startup failed")
            continue
        try:
            srv.handle_line(line)
        except Exception:
            log.exception("error handling a line")
    shutdown(reason["why"] if stop.is_set() else "stdin-eof")
    return 0


if __name__ == "__main__":
    sys.exit(main())
