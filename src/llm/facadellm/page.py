"""One transcript per evening.

The engine writes its own "Facade Stageplay <time>.txt" when an evening ends, and its end menu ("View Your Generated
Stageplay") opens that file. It only knows what the guest typed and did, so its text is replaced here with the full
script. Runs as a small separate process, because the engine writes the file while the AI helper is already closing.

    python page.py "<our transcript>"
"""
import glob
import os
import subprocess
import sys
import time

WAIT_S = 240
BOM = b"\xef\xbb\xbf"


def mark(base):
    return os.path.join(base, "tmp", "evening.txt")


def begin(base):
    """An evening begins: whoever still waits for the engine's file of an earlier one gives up (that game was closed before its end)."""
    try:
        os.makedirs(os.path.dirname(mark(base)), exist_ok=True)
        with open(mark(base), "w") as f:
            f.write("%d %.3f" % (os.getpid(), time.time()))
    except OSError:
        pass


def start(path, base=""):
    """Called right after our own transcript was written."""
    if os.path.basename(os.path.dirname(path)).lower() != "stageplays":
        return                                      # tests write elsewhere
    try:
        subprocess.Popen([sys.executable, "-I", os.path.abspath(__file__), path] + ([mark(base)] if base else []), close_fds=True, stdin=subprocess.DEVNULL,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=0x00000008 | 0x00000200)
    except OSError:
        pass


def newest_engine_file(folder, since):
    best = None
    for f in glob.glob(os.path.join(glob.escape(folder), "Facade Stageplay*.txt")):
        try:
            t = os.path.getmtime(f)
        except OSError:
            continue
        if t >= since and (best is None or t > best[0]):
            best = (t, f)
    return best[1] if best else None


def _read(f):
    try:
        with open(f) as s:
            return s.read()
    except OSError:
        return ""


def merge(ours, wait=WAIT_S, evening=""):
    """True when the engine's file now holds the full script (and ours is gone)."""
    tonight = _read(evening) if evening else ""
    since = os.path.getmtime(ours) - 1
    end = time.monotonic() + wait
    while time.monotonic() < end:
        if evening and _read(evening) != tonight:
            return False                            # the next evening has begun: its file is not ours
        f = newest_engine_file(os.path.dirname(ours), since)
        if not f:
            time.sleep(0.1)
            continue
        size = -1
        while size != os.path.getsize(f):           # the engine is still writing
            size = os.path.getsize(f)
            time.sleep(0.15)
        with open(ours, "rb") as s:
            text = s.read()
        for _ in range(20):
            try:
                with open(f, "wb") as d:
                    d.write((b"" if text.startswith(BOM) else BOM) + text)
                os.remove(ours)
                return True
            except PermissionError:
                time.sleep(0.2)
        return False
    return False


if __name__ == "__main__":
    merge(sys.argv[1], evening=sys.argv[2] if len(sys.argv) > 2 else "")
