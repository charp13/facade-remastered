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
import re
import socket
import ssl
import threading
import time

log = logging.getLogger("facade-llm")

HOST = "api.deepseek.com"
HARD = (401, 402, 403)          # key or credit: asking again does not help
IDLE_S = 45          # a spare connection older than this is not trusted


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


def _connect(timeout=10):
    c = http.client.HTTPSConnection(HOST, 443, timeout=timeout, context=ssl.create_default_context())
    c.connect()
    c.sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
    return c


def check_key(key):
    """(ok, sentence, hard). Free call."""
    try:
        c = _connect()
        c.request("GET", "/user/balance", headers={"Authorization": "Bearer " + key, "Accept": "application/json"})
        r = c.getresponse()
        d = r.read()
        c.close()
    except Exception as e:
        return False, "DeepSeek could not be reached (%s)" % type(e).__name__, False
    if r.status != 200:
        return False, explain(r.status), r.status in HARD
    try:
        if not json.loads(d).get("is_available", True):
            return False, explain(402), True
    except ValueError:
        pass
    return True, "the key works", False


class _Sse:
    """A streaming answer; close() from any thread aborts it (and stops the billing)."""

    def __init__(self, conn, key, body, err):
        self.conn, self.closed, self.usage = conn, False, {}
        self.err = err
        try:
            conn.request("POST", "/chat/completions", json.dumps(body, ensure_ascii=False).encode("utf-8"),
                         {"Content-Type": "application/json", "Accept": "text/event-stream", "Authorization": "Bearer " + key})
            self.sock = conn.sock
            self.resp = conn.getresponse()
        except (OSError, http.client.HTTPException) as e:
            conn.close()
            raise err("DeepSeek could not be reached (%s)" % type(e).__name__)
        if self.resp.status != 200:
            msg = re.sub(r"sk-\S+", "sk-...", self.resp.read()[:300].decode("utf-8", "replace").replace(key, "..."))
            conn.close()
            log.warning("deepseek: http %d %s", self.resp.status, msg)
            e = err(explain(self.resp.status))
            e.status, e.hard = self.resp.status, self.resp.status in HARD
            raise e

    def events(self):
        try:
            while not self.closed:
                ln = self.resp.readline()
                if not ln:
                    return
                if ln.startswith(b"data:"):
                    d = ln[5:].strip()
                    if d == b"[DONE]":
                        return
                    yield json.loads(d)
        except (OSError, http.client.HTTPException, ValueError, AttributeError) as e:
            if not self.closed:
                raise self.err("the connection to DeepSeek broke (%s)" % type(e).__name__)

    def close(self):
        self.closed = True
        try:
            if self.sock:
                self.sock.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass
        try:
            self.conn.close()
        except Exception:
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
        if not ok:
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
        st = None
        for attempt in range(3):
            conn, reused = self._conn()
            try:
                st = _Sse(conn, self.key, body, self.err)
                break
            except self.err as e:
                status = getattr(e, "status", 0)
                if attempt == 2 or (status and status not in (429, 500, 502, 503)):
                    raise
                if not reused or status:        # a stale spare connection is simply replaced
                    time.sleep(0.3 * (attempt + 1))
        self._refill()
        register(st)
        out, held, any_text = "", None, False
        for d in st.events():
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
        st.close()

    def side(self, system, text, schema, limit=45.0, tokens=1400):
        """One answer as a dict, beside the running turn (the director)."""
        from .drama import parse_object
        open_, out, late = [], [], []

        def stop():                 # a busy server keeps the line open with empty comments, and no single read ever times out
            late.append(True)
            for s in open_:
                s.close()
        t = threading.Timer(limit, stop)
        t.daemon = True
        t.start()
        try:
            for x in self.generate([{"role": "system", "content": system}, {"role": "user", "content": text + ("" if schema else "\n(json)")}],
                                   {"schema": schema} if schema else {}, {"max_tokens": tokens, "temperature": 0.9}, open_.append):
                out.append(x)
        except self.err:
            if not late:
                raise
        finally:
            t.cancel()
        if late:
            raise self.err("DeepSeek did not answer in time")
        return parse_object("".join(out))

    def warm(self, messages):
        """Puts the long system prompt into DeepSeek's prefix cache."""
        for _ in self.generate(messages + [{"role": "user", "content": 'Reply with the json {"ok":1}'}], {}, {"max_tokens": 700}, lambda s: None):
            pass

    def close(self):
        self.closed = True
        with self.lock:
            s, self.spare = self.spare, None
        if s:
            s[0].close()
