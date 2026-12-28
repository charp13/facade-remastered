"""DeepSeek as the writer of remaster mode (official API, OpenAI format, https://api-docs.deepseek.com).

Same interface as the local backends in brain.py: start, alive, generate (yields text), warm, close.
The API has no grammar, only `json_object`: the format rules travel with the last message, and the fields that steer the
game (reveal, end, numbers) are checked here before they reach the parser.

The key comes from DEEPSEEK_API_KEY or from a file encrypted by Windows for this user (tools/set_key.py). It is never
logged and never stored in the mod's settings.
"""
import http.client
import json
import logging
import os
import queue
import re
import socket
import ssl
import threading
import time

log = logging.getLogger("facade-llm")

HOST = "api.deepseek.com"
HARD = (401, 402, 403)          # key or credit: asking again does not help
IDLE_S = 45          # a spare connection older than this is not trusted
CONNECT_S = 10       # reaching api.deepseek.com
READ_S = 120         # a busy DeepSeek lets a request wait, in silence or with ": keep-alive" comments: whoever asks sets the limit, this is the longest
STREAM_S = 12        # but once the answer has begun, a silence this long is a stall
WARM_S = 20          # the warm-up only makes the first turn quicker
CHECK_S = 10         # the free question whether the key works
AGAIN = (0.5, 1, 2, 4, 8, 0)      # seconds before a request that was turned away (overloaded, no connection) is sent again


def key_file():
    return os.path.join(os.environ.get("LOCALAPPDATA") or os.path.expanduser("~"), "FacadeRemastered", "deepseek.key")


def load_key():
    k = (os.environ.get("DEEPSEEK_API_KEY") or "").strip()
    if k:
        return k
    try:
        import win32crypt
        with open(key_file(), "rb") as f:
            return win32crypt.CryptUnprotectData(f.read(), None, None, None, 0)[1].decode("utf-8").strip()
    except Exception:
        return ""


def save_key(key):
    import win32crypt
    p = key_file()
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "wb") as f:
        f.write(win32crypt.CryptProtectData(key.strip().encode("utf-8"), "Facade Remastered", None, None, None, 0))


def explain(status, body=""):
    """One sentence for the player."""
    return {400: "DeepSeek did not accept the request", 401: "DeepSeek does not accept the API key",
            402: "the DeepSeek account has no credit left", 403: "DeepSeek refused access",
            429: "DeepSeek is limiting requests right now", 500: "DeepSeek has a problem on its side",
            503: "DeepSeek is overloaded right now"}.get(status, "DeepSeek answered with error %s" % status)


def _connect(connect_timeout=CONNECT_S, read_timeout=READ_S):
    c = http.client.HTTPSConnection(HOST, 443, timeout=connect_timeout, context=ssl.create_default_context())
    c.connect()
    c.sock.settimeout(read_timeout)
    c.sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
    return c


def check_key(key):
    """(ok, sentence, hard). Free call. hard: True = asking again does not help, None = no answer in time, which says nothing about the key."""
    try:
        c = _connect(read_timeout=CHECK_S)
        c.request("GET", "/user/balance", headers={"Authorization": "Bearer " + key, "Accept": "application/json"})
        r = c.getresponse()
        d = r.read()
        c.close()
    except Exception as e:
        return False, "DeepSeek could not be reached (%s)" % type(e).__name__, None if isinstance(e, TimeoutError) else False
    if r.status != 200:
        return False, explain(r.status), r.status in HARD
    try:
        if not json.loads(d).get("is_available", True):
            return False, explain(402), True
    except ValueError:
        pass
    return True, "the key works", False


class _Call:
    """One request. Its own thread owns the connection from connecting to closing; everybody else only waits on the queue. (On Windows shutdown()
    does not wake a blocked recv(), and closing a response that is being read blocks the one who closes.)"""

    def __init__(self, take, key, body, err):
        self.take, self.key, self.body, self.err = take, key, body, err
        self.q, self.stop, self.sock, self.usage, self.last = queue.Queue(), threading.Event(), None, {}, None
        threading.Thread(target=self._run, name="deepseek-call", daemon=True).start()

    closed = property(lambda self: self.stop.is_set())

    def _run(self):
        for wait in AGAIN:                          # only when DeepSeek has not begun to work on it
            conn, again, e = None, True, None
            try:
                conn, reused = self.take()
                self.sock = conn.sock
                if self.closed:
                    return
                conn.request("POST", "/chat/completions", json.dumps(self.body, ensure_ascii=False).encode("utf-8"),
                             {"Content-Type": "application/json", "Accept": "text/event-stream", "Authorization": "Bearer " + self.key})
                r = conn.getresponse()
                again = r.status in (429, 500, 502, 503, 504)
                if r.status == 200:
                    for ln in r:
                        if ln.startswith(b"data:"):
                            self.q.put(None if ln[5:].strip() == b"[DONE]" else json.loads(ln[5:]))
                    return self.q.put(None)
                e = self.err(explain(r.status))
                e.status, e.hard = r.status, r.status in HARD
                log.warning("deepseek: http %d", r.status)
            except Exception as x:                  # a timeout is not asked again: that request is still being worked on, and billed
                again = conn is None or again and isinstance(x, (ConnectionError, ssl.SSLError))
                wait = 0.01 if conn and again and reused else wait
                e = x if conn is None else self.err("DeepSeek did not answer in time" if isinstance(x, TimeoutError) else "the connection to DeepSeek broke (%s)" % type(x).__name__)
            finally:
                if conn:
                    conn.close()
            self.last = e
            if not again or not wait or self.stop.wait(wait):
                return self.q.put(e)

    def events(self, limit):
        until, gap = time.monotonic() + limit, limit
        while not self.closed:
            try:
                x = self.q.get(timeout=max(0, min(gap, until - time.monotonic())))
            except queue.Empty:
                raise self.last or self.err("DeepSeek did not answer in time")
            if x is None or self.closed:
                return
            if isinstance(x, Exception):
                raise x
            yield x
            gap = STREAM_S                          # the answer has begun: from now on silence is a stall

    def close(self):
        """From any thread, never blocks: the caller goes on, DeepSeek sees the line end, the thread tidies up when its read returns."""
        self.stop.set()
        self.q.put(None)
        try:
            socket.socket.shutdown(self.sock, socket.SHUT_RDWR)     # SSLSocket.shutdown() would drop the encryption first
        except (OSError, TypeError):                # already closed, or not connected yet
            pass


def turn_rules(schema, verbs, moods):
    """What the local grammar enforces, in words."""
    p = schema["properties"]
    lines = p["lines"]
    rev = [x for x in p["reveal"]["enum"] if x]
    end = [x for x in p["end"]["enum"] if x]
    return (
        "FORMAT: one JSON object, keys in exactly this order: %s. No text around it.\n"
        "\"lines\": %d to %d strings, each exactly `Who>whom mood+strength action [voice]: words`, e.g. `Grace>Trip angry1 cross_arms [icy]: words`; [voice] may be left out. "
        "Who: Grace or Trip. whom: guest, Grace, Trip, nobody. mood: %s. strength 0-3, glued to the mood. action, one of: %s.\n"
        "\"reveal\": \"\" or one of: %s. \"end\": \"\"%s. tension, grace, trip, bond: whole numbers from -2 to 2."
    ) % (", ".join(p), lines.get("minItems", 1), max(1, min(4, lines.get("maxItems", 4))), " ".join(moods), " ".join(verbs),
         ", ".join(rev) or "(nothing: leave it empty)", " or " + ", ".join(end) if end else " (always empty now)")


def clean_tail(tail, schema):
    """The fields after the lines, checked against what is allowed now. Always returns text that closes the object."""
    p = schema["properties"]
    try:
        got = json.loads("{" + tail.strip().rstrip("`").strip())
    except ValueError:
        got = {}
    out = {}
    for k in ("reveal", "end"):
        v = str(got.get(k) or "")
        out[k] = v if v in p[k]["enum"] else ""
    out["fact"] = " ".join(str(got.get("fact") or "").replace('"', "'").split())[:90]
    for k in ("tension", "grace", "trip", "bond"):
        try:
            out[k] = max(-2, min(2, int(got.get(k) or 0)))
        except (TypeError, ValueError):
            out[k] = 0
    order = [k for k in p if k in out]
    return json.dumps({k: out[k] for k in order}, ensure_ascii=False, separators=(",", ":"))[1:]


def checked(pieces, schema):
    """Passes the lines of a turn on as they come; the fields after them only once they have been checked."""
    out, held = "", None
    for t in pieces:
        if held is not None:
            held += t
            continue
        out += t
        i = out.find('"reveal"')
        if i >= 0:
            yield out[:i]
            held = out[i:]
        elif len(out) > 9:              # the key may be split over two pieces
            yield out[:-9]
            out = out[-9:]
    yield out if held is None else clean_tail(held, schema)


class DeepSeekBackend:
    name = "deepseek"
    online = True

    def __init__(self, cfg, log_dir, error, verbs, moods):
        self.cfg, self.err, self.verbs, self.moods = cfg, error, verbs, moods
        self.key = load_key()
        self.spare = None            # (connection, opened at)
        self.lock = threading.Lock()
        self.closed = False
        self.model = cfg.get("cloudModel") or "deepseek-flash"

    # -- connections: the next one is opened ahead of time, so that a turn does not wait for the TLS handshake
    def _refill(self):
        def run():
            try:
                c = _connect()
            except Exception:
                return
            with self.lock:
                if self.spare is None and not self.closed:
                    self.spare = (c, time.monotonic())
                    return
            c.close()
        threading.Thread(target=run, name="deepseek-connect", daemon=True).start()

    def _conn(self):
        with self.lock:
            s, self.spare = self.spare, None
        if s and time.monotonic() - s[1] < IDLE_S:
            return s[0], True
        if s:
            s[0].close()
        try:
            return _connect(), False
        except Exception as e:
            raise self.err("DeepSeek could not be reached (%s)" % type(e).__name__)

    def start(self, progress=lambda s: None):
        if not self.key:
            raise self._hard("no DeepSeek API key is stored")
        progress("connecting to DeepSeek")
        ok, why, hard = check_key(self.key)
        if not ok and hard is None and self.cfg.get("standIn") != "auto":       # auto: the next best one is quicker than waiting
            log.warning("deepseek: the key check got no answer in time, going on")      # a wrong key shows with the first request
        elif not ok:
            raise self._hard(why) if hard else self.err(why)
        self._refill()

    def _hard(self, why):
        e = self.err(why)
        e.hard = True
        return e

    def alive(self):
        return bool(self.key)

    def prefetch(self):
        """The guest is typing: have a fresh connection ready."""
        with self.lock:
            fresh = self.spare and time.monotonic() - self.spare[1] < IDLE_S - 15
            if self.spare and not fresh:
                self.spare[0].close()
                self.spare = None
        if not fresh:
            self._refill()

    def wire(self, system, text, spec):
        """What is really sent."""
        schema = (spec or {}).get("schema") or {}
        if schema and not spec.get("lean"):         # lean: the system prompt has explained the format
            turn = "lines" in schema.get("properties", {}) and "reveal" in schema.get("properties", {})
            text += "\n\n" + (turn_rules(schema, self.verbs, self.moods) if turn else
                              "Answer with one JSON object that fits this JSON schema, nothing else:\n" + json.dumps(schema, ensure_ascii=False))
        return system, text

    def generate(self, messages, spec, opts, register, slot=0):
        schema = spec.get("schema") or {}
        turn = "lines" in schema.get("properties", {}) and "reveal" in schema.get("properties", {})
        msgs = [dict(m) for m in messages]
        msgs[-1]["content"] = self.wire("", msgs[-1]["content"], spec)[1]
        body = {"model": self.model, "messages": msgs, "stream": True, "stream_options": {"include_usage": True},
                "thinking": {"type": "disabled"}, "response_format": {"type": "json_object"},
                "temperature": opts.get("temperature", self.cfg.get("cloudTemperature", 1.2)),
                "max_tokens": max(700, opts.get("max_tokens", 700))}
        t0 = time.monotonic()
        st = _Call(self._conn, self.key, body, self.err)
        register(st)
        out, held, any_text = "", None, False
        try:
            for n, d in enumerate(st.events(opts.get("limit", READ_S))):
                if not n:
                    self._refill()
                if d.get("usage"):
                    u = d["usage"]
                    st.usage = {"prompt": u.get("prompt_tokens"), "cached": u.get("prompt_cache_hit_tokens"), "out": u.get("completion_tokens")}
                for ch in d.get("choices") or []:
                    t = (ch.get("delta") or {}).get("content") or ""
                    if ch.get("finish_reason") in ("length", "content_filter"):
                        st.usage["limit"] = ch["finish_reason"]
                    if not t:
                        continue
                    any_text = any_text or bool(t.strip())
                    if not turn:
                        yield t
                        continue
                    if held is None:
                        out += t
                        i = out.find('"reveal"')
                        if i < 0:
                            keep = 9                  # the key may be split over two pieces
                            if len(out) > keep:
                                yield out[:-keep]
                                out = out[-keep:]
                        else:
                            yield out[:i]
                            held = out[i:]
                    else:
                        held += t
            if st.closed:
                return
            if not any_text:
                raise self.err("DeepSeek sent an empty answer")
            if turn:
                if held is None:                      # cut off inside the lines: the parser copes with that
                    yield out
                else:
                    yield clean_tail(held, schema)
            if st.usage.get("prompt") is not None:
                st.usage["ms"] = int(1000 * (time.monotonic() - t0))
        finally:
            st.close()

    def side(self, system, text, schema, limit=45.0, tokens=1400):
        """One answer as a dict, beside the running turn (the director)."""
        from .drama import parse_object
        return parse_object("".join(self.generate([{"role": "system", "content": system}, {"role": "user", "content": text + ("" if schema else "\n(json)")}],
                                                  {"schema": schema} if schema else {}, {"max_tokens": tokens, "temperature": 0.9, "limit": limit}, lambda s: None)))

    def warm(self, messages):
        """Puts the long system prompt into DeepSeek's prefix cache. Bounded: a slow warm-up is skipped, not waited for."""
        for _ in self.generate(messages + [{"role": "user", "content": 'Reply with the json {"ok":1}'}], {}, {"max_tokens": 700, "limit": WARM_S}, lambda s: None):
            pass

    def close(self):
        self.closed = True
        with self.lock:
            s, self.spare = self.spare, None
        if s:
            s[0].close()
