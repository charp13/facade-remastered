"""Claude as the writer of remaster mode, through the Claude Code program the player is already signed in to (their own plan,
no API key). Same interface as the other backends in brain.py: start, alive, prefetch, generate (yields text), warm, close.

Every turn is one fresh `claude -p` process that gets the whole evening as one message: nothing can pile up or drift from what
was really heard. Starting it takes a second, so the next process is always started ahead of time and waits for its message.
No tools, no settings, no MCP servers, no session files, an empty working folder: it can only write text.
If Claude cannot answer (limit reached, not signed in), the player is asked who writes on (choices.py); only with
scene.standIn = "auto" and a stored key DeepSeek writes that turn.
"""
import json
import logging
import os
import queue
import re
import shutil
import subprocess
import tempfile
import threading
import time

from . import cloud
from .tts_neural import _Job

log = logging.getLogger("facade-llm")

NO_WINDOW = 0x08000000
# Without this the model thinks silently before about every second answer (2-3 s, measured); with it the first line is there after 1.7 s
FAST = "\nAnswer immediately: write the JSON at once, without thinking it over first."
MODEL = "claude-opus-5-6"


def find():
    for p in (shutil.which("claude"), os.path.join(os.path.expanduser("~"), ".local", "bin", "claude.exe")):
        if p and os.path.isfile(p):
            return p
    return None


# How Claude Code signs in is the player's business, also with a key of their own; only what belongs to a surrounding session is left out.
SESSION = re.compile(r"(CLAUDECODE|CLAUDE_CODE_(ENTRYPOINT|SESSION.*|SSE_PORT|CHILD.*|AGENT.*)|CLAUDE_AGENT_.*|CLAUDE_PROJECT_DIR)$", re.I)


def _env():
    env = {k: v for k, v in os.environ.items() if not SESSION.match(k)}
    env["CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC"] = "1"
    return env


def signed_in():
    """Can Claude Code answer at all? Reads local files only. The answer names the account, so it goes nowhere."""
    exe = find()
    if not exe:
        return False
    try:
        o = subprocess.run([exe, "auth", "status", "--json"], capture_output=True, timeout=8, env=_env(), creationflags=NO_WINDOW).stdout
        return json.loads(o).get("loggedIn") is not False
    except Exception:
        return True             # older versions do not know the command


def explain(text):
    """(sentence for the player without a full stop, hard) for what Claude Code answered instead of a text."""
    t = str(text or "")
    if re.search(r"limit", t, re.I) and not re.search(r"rate.?limit|token|context|length", t, re.I) or re.search(r"out of (?:extra )?usage", t, re.I):
        r = re.search(r"resets?(?: at| on)?\s+([^|\n.(]{2,40})", t, re.I)
        n = re.search(r"\|(\d{10})\b", t)
        when = r.group(1).strip() if r else time.strftime("%H:%M", time.localtime(int(n.group(1)))) if n else ""
        return "the limit of your Claude plan is reached" + ("; it starts again %s %s" % ("at" if when[0].isdigit() else "on", when) if when else ""), True
    if re.search(r"/login|not logged in|invalid api key|oauth|authenticat|\b401\b", t, re.I):
        return "Claude Code is not signed in any more", True
    if re.search(r"credit balance|billing|\b402\b", t, re.I):
        return "there is no credit left for Claude", True
    if re.search(r"selected model|not have access|not available|subscription|organization has been", t, re.I):
        return "your Claude plan does not include this model", True
    if re.search(r"overloaded|\b5(?:00|02|03|29)\b", t, re.I):
        return "Claude has too much to do at the moment", False
    return "Claude: %s" % ((t.splitlines() or ["no answer"])[0][:160] or "no answer"), False


class _Session:
    """One waiting `claude -p`. ask() sends the message; events() yields text; close() kills it at any time."""

    def __init__(self, exe, folder, system, model, effort):
        self.key = (system, model, effort)
        self.t0, self.closed, self.usage, self.got = time.monotonic(), False, {}, False
        path = os.path.join(folder, "system-%s.md" % abs(hash(system)))
        if not os.path.exists(path):
            with open(path, "w", encoding="utf-8") as f:
                f.write(system)
        env = _env()
        self.p = subprocess.Popen(
            [exe, "-p", "--input-format", "stream-json", "--output-format", "stream-json", "--include-partial-messages", "--verbose", "--tools", "",
             "--strict-mcp-config", "--setting-sources", "", "--disable-slash-commands", "--no-session-persistence", "--system-prompt-file", path,
             "--model", model, "--effort", effort],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, cwd=folder, env=env, creationflags=NO_WINDOW)
        # npm installs a claude.cmd: the program that answers is a child of it, and ending only the first one would leave it behind
        try:
            self.job = _Job()
            self.job.add(self.p)
        except (OSError, AttributeError):
            self.job = None
        self.q, self.said = queue.Queue(), b""
        threading.Thread(target=self._read, name="claude-read", daemon=True).start()
        threading.Thread(target=self._read_errors, name="claude-errors", daemon=True).start()

    def _read(self):
        try:
            for ln in self.p.stdout:
                self.q.put(ln)
        except (OSError, ValueError):
            pass
        self.q.put(None)

    def _read_errors(self):
        try:
            for ln in self.p.stderr:
                self.said = (self.said + ln)[-600:]
        except (OSError, ValueError):
            pass

    def usable(self):
        return not self.closed and self.p.poll() is None and time.monotonic() - self.t0 < 900

    def ask(self, text):
        self.p.stdin.write((json.dumps({"type": "user", "message": {"role": "user", "content": [{"type": "text", "text": text}]}}) + "\n").encode("utf-8"))
        self.p.stdin.flush()

    def take(self, err, wait):
        """The next piece of text, None when nothing came within `wait` seconds, "" when the answer is complete."""
        end = time.monotonic() + wait
        while not self.closed:
            try:
                ln = self.q.get(timeout=max(0.01, end - time.monotonic()))
            except queue.Empty:
                return None
            if ln is None:
                if self.closed:
                    return ""
                time.sleep(0.05)
                why = re.sub(r"sk-\S+", "sk-...", self.said.decode("utf-8", "replace").strip())
                log.warning("claude: ended by itself, code %s: %s", self.p.poll(), why or "without a word")
                raise err("Claude Code stopped; is it up to date?" if re.search(r"unknown (option|argument)|unexpected argument", why, re.I) else "Claude Code stopped")
            try:
                d = json.loads(ln)
            except ValueError:
                continue
            k = d.get("type")
            if k == "stream_event":
                e = d.get("event") or {}
                x = e.get("delta") or {}
                if e.get("type") == "content_block_delta" and x.get("type") == "text_delta" and x.get("text"):
                    self.got = True
                    return x["text"]
            elif k == "result":
                u = d.get("usage") or {}
                self.usage = {"prompt": (u.get("input_tokens") or 0) + (u.get("cache_read_input_tokens") or 0) + (u.get("cache_creation_input_tokens") or 0),
                              "cached": u.get("cache_read_input_tokens"), "out": u.get("output_tokens")}
                if d.get("is_error") or not self.got:
                    why, hard = explain(d.get("result") or d.get("subtype"))
                    e = err(why)
                    e.hard = hard
                    raise e
                return ""
            elif time.monotonic() >= end:
                return None
        return ""

    def events(self, err, limit=25.0):
        while not self.closed:
            x = self.take(err, limit)
            if x is None:
                raise err("Claude did not answer in time")
            if not x:
                return
            yield x

    def close(self):
        self.closed = True
        try:
            self.p.kill()
        except OSError:
            pass
        try:
            self.p.stdin.close()        # whoever still reads from it ends with it
        except (OSError, ValueError):
            pass
        if self.job:
            self.job.end()


class _Race:
    """The question goes to one session; when it says nothing for a while, a second one gets it too and the faster one answers."""
    AFTER, LIMIT = 3.5, 8.0

    def __init__(self, first, second, text, err, slow=1.0):
        self.AFTER, self.LIMIT = self.AFTER * slow, self.LIMIT * slow
        self.runs, self.second, self.text, self.err = [first], second, text, err
        self.t0, self.closed = time.monotonic(), False

    @property
    def usage(self):
        return self.runs[0].usage

    def events(self):
        last = None
        while not self.closed and self.runs:
            for s in list(self.runs):
                try:
                    x = s.take(self.err, 0.05 if len(self.runs) > 1 else 0.2)
                except self.err as e:
                    last = e
                    self.runs.remove(s)
                    s.close()
                    continue
                if x is not None:
                    for o in self.runs:
                        if o is not s:
                            o.close()
                    self.runs = [s]
                    if x:
                        yield x
                        yield from s.events(self.err, 12.0)
                    return
            if last is not None and getattr(last, "hard", False) and not self.runs:
                raise last              # a second question would hear the same
            t = time.monotonic() - self.t0
            if self.second and (t > self.AFTER or not self.runs) and not self.closed:
                s, self.second = self.second(), None
                if s:
                    log.info("claude: slow or failed after %.1f s, asking twice", t)
                    s.ask(self.text)
                    self.runs.append(s)
            if t > self.LIMIT:
                raise self.err("Claude did not answer in time")
        if last and not self.closed:
            raise last

    def close(self):
        self.closed = True
        for s in self.runs:
            s.close()


class ClaudeBackend:
    name = "claude"
    online = True

    def __init__(self, cfg, log_dir, error, verbs, moods):
        self.cfg, self.err, self.verbs, self.moods, self.log_dir = cfg, error, verbs, moods, log_dir
        self.model = cfg.get("claudeModel") or MODEL
        self.think = bool(cfg.get("claudeThink"))       # the player wants better answers and waits longer for them
        self.effort = "medium" if self.think else cfg.get("claudeEffort") or "low"
        self.exe, self.folder, self.lock = find(), None, threading.Lock()
        self.spare, self.closed, self.second, self.fails, self.rest_until = None, False, None, 0, 0.0

    def start(self, progress=lambda s: None):
        if not self.exe:
            e = self.err("Claude Code is not installed")
            e.hard = True
            raise e
        progress("connecting to Claude")
        self.folder = tempfile.mkdtemp(prefix="facade-claude-")
        s = _Session(self.exe, self.folder, "You answer with one word.", self.model, self.effort)
        try:
            s.ask("Say ready.")
            "".join(s.events(self.err, 20))
        finally:
            s.close()
        if self.cfg.get("standIn") == "auto" and cloud.load_key():
            self.second = cloud.DeepSeekBackend(self.cfg, self.log_dir, self.err, self.verbs, self.moods)

    def alive(self):
        return bool(self.exe and self.folder)

    def _spawn(self, system):
        def run():
            try:
                s = _Session(self.exe, self.folder, system, self.model, self.effort)
            except OSError as e:
                log.warning("claude: %s", e)
                return
            with self.lock:
                old, self.spare = self.spare, None if self.closed else s
            for x in (old, s if self.closed else None):
                if x:
                    x.close()
        threading.Thread(target=run, name="claude-start", daemon=True).start()

    wants_read = False          # it understands the guest without writing it down first (saves half a second)

    @staticmethod
    def _fast(system, think=False):
        return re.sub(r'(?m)^"read": .*\n', "", system) + ("" if think else FAST)

    def wire(self, system, text, spec):
        """What is really sent: the format rules travel with every message."""
        schema = (spec or {}).get("schema") or {}
        if "lines" in schema.get("properties", {}) and "reveal" in schema.get("properties", {}):
            return self._fast(system, self.think), text + "\n\n" + cloud.turn_rules(schema, self.verbs, self.moods)
        if schema:
            text += "\n\nAnswer with one JSON object that fits this JSON schema, nothing else:\n" + json.dumps(schema, ensure_ascii=False)
        return system, text

    def _take(self, system):
        """The waiting session when it fits, else a new one."""
        with self.lock:
            s, self.spare = self.spare, None
        if s and (s.key[0] != system or not s.usable()):
            s.close()
            s = None
        return s or _Session(self.exe, self.folder, system, self.model, self.effort)

    def prefetch(self):
        with self.lock:
            s = self.spare
        if s and not s.usable():
            self._spawn(s.key[0])

    def generate(self, messages, spec, opts, register, slot=0):
        schema = (spec or {}).get("schema") or {}
        turn = "lines" in schema.get("properties", {}) and "reveal" in schema.get("properties", {})
        system, text = self.wire(messages[0]["content"], "\n\n".join(m["content"] for m in messages[1:]), spec)
        t0 = time.monotonic()
        yielded = False
        if time.monotonic() >= self.rest_until:
            s = None
            try:
                s = _Race(self._take(system), lambda: self._take(system), text, self.err, 3.0 if self.think else 1.0)
                register(s)
                self._spawn(system)
                s.runs[0].ask(text)
                for piece in (cloud.checked(s.events(), schema) if turn else s.events()):
                    yielded = True
                    yield piece
                s.usage["ms"] = int(1000 * (time.monotonic() - t0))
                self.fails = 0
                return
            except (self.err, OSError) as e:
                if getattr(s, "closed", False):
                    return
                self.fails += 1
                log.warning("claude: %s", e)
                if self.fails >= 3 and self.second:
                    self.rest_until, self.fails = time.monotonic() + 180, 0      # let the other writer take over for a while
                if yielded:
                    return
                if not self.second:
                    x = self.err(str(e))
                    x.hard = getattr(e, "hard", False)
                    raise x
            finally:
                if s:
                    s.close()
        if not self.second:
            raise self.err("Claude is resting after several errors")
        yield from self.second.generate(messages, spec, opts, register, slot)

    def side(self, system, text, schema, limit=45.0, tokens=0):
        """One answer as a dict, beside the running turn: its own process, never the waiting one."""
        from .drama import parse_object
        plain, (system, text) = text, self.wire(system, text, {"schema": schema})
        s = None
        if time.monotonic() >= self.rest_until:
            try:
                s = _Session(self.exe, self.folder, system, self.model, self.effort)
                s.ask(text)
                return parse_object("".join(s.events(self.err, limit)))
            except (self.err, OSError, ValueError) as e:
                if not self.second:
                    raise
                log.warning("claude (director): %s", e)
            finally:
                if s:
                    s.close()
        if not self.second:
            raise self.err("Claude is resting after several errors")
        return self.second.side(system, plain, schema)

    def warm(self, messages):
        """Has the first real process ready before the evening begins."""
        self._spawn(self._fast(messages[0]["content"], self.think))

    def close(self):
        self.closed = True
        with self.lock:
            s, self.spare = self.spare, None
        if s:
            s.close()
        if self.second:
            self.second.close()
        if self.folder:
            shutil.rmtree(self.folder, ignore_errors=True)
