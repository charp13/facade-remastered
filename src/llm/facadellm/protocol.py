"""Line protocol (spec §4): serialized stdout writer and per-request state.

Every line the sidecar writes goes through Writer.send(), which replaces CR/LF in the line with spaces, encodes UTF-8,
appends "\n" and flushes, all under one lock, so lines from worker threads never interleave.
"""
import logging
import re
import threading
import time

log = logging.getLogger("facade-llm")

_WS = re.compile(r"[\r\n\t\x00-\x08\x0b\x0c\x0e-\x1f]+")


def clean_text(s, max_len=600):
    """Free text for the end of a protocol line: one line, no control chars, trimmed."""
    if s is None:
        return ""
    s = _WS.sub(" ", str(s)).strip()
    s = re.sub(r" {2,}", " ", s)
    if len(s) > max_len:
        s = s[:max_len].rstrip()
    return s


def token(s, default="-"):
    """A single space-free token."""
    s = clean_text(s, 200).replace(" ", "_")
    return s or default


class Writer:
    def __init__(self, stream, on_broken=None):
        self._stream = stream
        self._lock = threading.Lock()
        self._on_broken = on_broken
        self.broken = False

    def send(self, line):
        data = (_WS.sub(" ", line).rstrip() + "\n").encode("utf-8", "replace")
        with self._lock:
            if self.broken:
                return False
            try:
                self._stream.write(data)
                self._stream.flush()
            except (OSError, ValueError) as e:
                self.broken = True
                log.warning("stdout broken: %s", e)
                if self._on_broken:
                    self._on_broken()
                return False
        if log.isEnabledFor(logging.DEBUG):
            log.debug("<- %s", line if len(line) < 400 else line[:400] + "...")
        return True


class Request:
    """One NLU / ANSWER / BEAT request. State machine: running -> ended | cancelled.

    `emit_final(lines, status, reason, model)` writes the result lines plus END atomically (nothing is written if the
    request already timed out or was cancelled). The deadline timer calls `timeout()`.
    """

    def __init__(self, server, op, rid, payload, deadline_ms):
        self.server = server
        self.op = op
        self.id = rid
        self.payload = payload
        self.t0 = time.monotonic()
        self.deadline_ms = deadline_ms
        self.cancel_event = threading.Event()
        self.lock = threading.Lock()
        self.state = "running"   # running | audio | ended | cancelled
        self.model = "-"
        self.timer = None
        self.latency_ms = None

    def elapsed_ms(self):
        return int((time.monotonic() - self.t0) * 1000)

    def remaining_s(self, floor=0.05):
        if not self.deadline_ms:
            return 600.0
        return max(floor, self.deadline_ms / 1000.0 - (time.monotonic() - self.t0))

    @property
    def active(self):
        return self.state in ("running", "audio") and not self.cancel_event.is_set()

    def _write_end(self, status, reason, model):
        ms = self.latency_ms if self.latency_ms is not None else self.elapsed_ms()
        if status == "ok" or status == "none":
            return "END %d %s %d %s" % (self.id, status, ms, token(model))
        return "END %d %s %s %d %s" % (self.id, status, token(reason, "error"), ms, token(model))

    def emit_final(self, lines, status="ok", reason=None, model=None):
        """Write result lines + END. Returns False if the request was already finished."""
        with self.lock:
            if self.state not in ("running", "audio") or self.cancel_event.is_set():
                return False
            self.state = "ended"
            self._stop_timer()
            out = list(lines) + [self._write_end(status, reason, model or self.model)]
            for ln in out:
                self.server.writer.send(ln)
        self.server.finish(self, status, reason)
        return True

    def emit_partial(self, lines, next_state=None):
        """Write lines without ending the request (generated answers: SAY + MOUTH, then wait for PLAY)."""
        with self.lock:
            if self.state not in ("running", "audio") or self.cancel_event.is_set():
                return False
            if next_state:
                self.state = next_state
                if next_state == "audio":
                    self.latency_ms = self.elapsed_ms()
                    self._stop_timer()
            for ln in lines:
                self.server.writer.send(ln)
        return True

    def timeout(self):
        with self.lock:
            if self.state != "running" or self.cancel_event.is_set():
                return
            self.state = "ended"
            self.cancel_event.set()  # tell the worker its result is no longer wanted
            self.server.writer.send(self._write_end("fallback", "timeout", self.model))
        log.info("request %d (%s) timed out after %d ms", self.id, self.op, self.elapsed_ms())
        self.server.finish(self, "fallback", "timeout")

    def cancel(self):
        with self.lock:
            was = self.state
            if was in ("ended", "cancelled"):
                return was
            self.state = "cancelled"
            self.cancel_event.set()
            self._stop_timer()
        self.server.finish(self, "cancelled", None)
        return was

    def start_timer(self):
        if self.deadline_ms and self.deadline_ms > 0:
            self.timer = threading.Timer(self.deadline_ms / 1000.0, self.timeout)
            self.timer.daemon = True
            self.timer.start()

    def _stop_timer(self):
        if self.timer is not None:
            self.timer.cancel()
            self.timer = None
