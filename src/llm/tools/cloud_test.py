"""Offline checks of the connection to DeepSeek against a server on this PC (no key, nothing billed).

    python src/llm/tools/cloud_test.py

A busy DeepSeek lets a request wait: without a word, or with ": keep-alive" comments. That is waited for; whoever asks sets the limit, and
the limit holds, whatever the server does.
"""
import http.client
import json
import os
import sys
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
BASE = os.path.dirname(HERE)
sys.path.insert(0, BASE)
from facadellm import cloud as CL  # noqa: E402

REAL_CONNECT = CL._connect


class Err(Exception):
    pass


class QuietServer(ThreadingHTTPServer):
    """The client may stop a request at its deadline; the mock server's aborted connection is expected."""

    def handle_error(self, request, client_address):
        pass


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *a):
        pass

    def do_POST(self):
        n = int(self.headers.get("content-length", 0))
        self.rfile.read(n)
        plan = self.server.plan
        self.server.asked += 1
        try:
            if plan.get("refuse"):
                self.send_response(plan["refuse"].pop(0))
                self.send_header("Content-Length", "0")
                self.end_headers()
                if not plan["refuse"]:
                    del plan["refuse"]
                return
            time.sleep(plan.get("header_delay", 0))         # it does not notice that the client has hung up: as good as a mute server
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Transfer-Encoding", "chunked")
            self.end_headers()

            def chunk(s):
                b = s.encode("utf-8")
                self.wfile.write(b"%x\r\n" % len(b) + b + b"\r\n")
                self.wfile.flush()

            for delay, s in plan.get("parts", []):
                if delay:
                    time.sleep(delay)
                chunk(s)
            chunk("data: [DONE]\n\n")
            self.wfile.write(b"0\r\n\r\n")
            self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError, OSError):
            pass


def sse(obj):
    return "data: %s\n\n" % json.dumps(obj)


class Timeouts(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.srv = QuietServer(("127.0.0.1", 0), Handler)
        cls.srv.plan, cls.srv.asked, cls.srv.daemon_threads, cls.srv.block_on_close = {}, 0, True, False
        threading.Thread(target=cls.srv.serve_forever, name="cloud-test-server", daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        cls.srv.server_close()

    def setUp(self):
        self.srv.plan, self.srv.asked = {}, 0
        self.old_warm, CL.WARM_S = CL.WARM_S, 20
        self.old_stream = CL.STREAM_S

        def connect(connect_timeout=CL.CONNECT_S, read_timeout=CL.READ_S):
            c = http.client.HTTPConnection("127.0.0.1", self.srv.server_address[1], timeout=connect_timeout)
            c.connect()
            c.sock.settimeout(read_timeout)
            return c

        CL._connect = connect
        self.backend = CL.DeepSeekBackend({"cloudModel": "deepseek-flash"}, HERE, Err, [], [])
        self.backend.key = "sk-test"
        self.backend._refill = lambda: None

    def tearDown(self):
        self.backend.close()
        CL.WARM_S = self.old_warm
        CL.STREAM_S = self.old_stream
        CL._connect = REAL_CONNECT

    def test_connect_timeouts_leave_queue_time_to_the_caller(self):
        """The HTTP wait must outlast the 10 s that was enough to lose a queued DeepSeek request."""
        seen = {}

        class Sock:
            def settimeout(self, t):
                seen["read"] = t

            def setsockopt(self, *a):
                pass

        class Conn:
            def __init__(self, host, port, timeout=None, context=None):
                seen["connect"] = timeout
                self.sock = Sock()

            def connect(self):
                pass

            def close(self):
                pass

        old = http.client.HTTPSConnection
        http.client.HTTPSConnection = Conn
        try:
            c = REAL_CONNECT()
            c.close()
        finally:
            http.client.HTTPSConnection = old
        self.assertEqual(CL.CONNECT_S, seen["connect"])
        self.assertEqual(CL.READ_S, seen["read"])
        self.assertGreaterEqual(CL.READ_S, 60)
        self.assertLessEqual(CL.CONNECT_S, 15)
        self.assertGreater(CL.STREAM_S, 5)
        self.assertLess(CL.STREAM_S, CL.READ_S)

    def test_keep_alives_are_waited_through_until_the_first_word(self):
        """The answer starts after a queue; keep-alive comments must not be read as text, nor end the wait."""
        self.srv.plan = {"parts": [
            (0.0, ": keep-alive\n\n"),
            (0.15, ": keep-alive\n\n"),
            (0.15, sse({"choices": [{"delta": {"content": '{"ok":'}}]})),
            (0.05, sse({"choices": [{"delta": {"content": "1}"}, "finish_reason": "stop"}]})),
        ]}
        out = []
        for x in self.backend.generate([{"role": "user", "content": "hi"}], {}, {"max_tokens": 20}, lambda s: None):
            out.append(x)
        self.assertEqual('{"ok":1}', "".join(out))

    def test_the_callers_deadline_stops_a_request_that_still_waits_for_headers(self):
        """A turn / director / card deadline must not depend on the socket timeout."""
        self.srv.plan = {"header_delay": 2.0}
        t0 = time.monotonic()
        with self.assertRaises(Err) as x:
            self.backend.side("system", "question", {}, limit=0.2)
        self.assertIn("did not answer in time", str(x.exception))
        self.assertLess(time.monotonic() - t0, 1.2, "the deadline did not wake the waiting HTTP request")

    def test_the_callers_deadline_stops_a_stream_that_only_keeps_alive(self):
        """The same deadline must end a queued stream whose headers have already arrived."""
        self.srv.plan = {"parts": [(0.0, ": keep-alive\n\n"), (2.0, sse({"choices": [{"delta": {"content": "{}"}}]}))]}
        t0 = time.monotonic()
        with self.assertRaises(Err) as x:
            self.backend.side("system", "question", {}, limit=0.2)
        self.assertIn("did not answer in time", str(x.exception))
        self.assertLess(time.monotonic() - t0, 1.2, "the deadline did not wake the waiting stream")

    def test_a_stall_after_the_answer_began_is_given_up_quickly(self):
        """Once tokens have started, a silent stream is a stall, not a queue: recover in seconds, not in two minutes."""
        CL.STREAM_S = 0.3
        self.srv.plan = {"parts": [
            (0.0, sse({"choices": [{"delta": {"content": "{\"about\": \"x\"}"}}]})),
            (2.0, sse({"choices": [{"delta": {"content": "}"}}]})),
        ]}
        t0 = time.monotonic()
        with self.assertRaises(Err) as x:
            list(self.backend.generate([{"role": "user", "content": "hi"}], {}, {"max_tokens": 20}, lambda s: None))
        self.assertIn("did not answer in time", str(x.exception))
        self.assertLess(time.monotonic() - t0, 1.3)

    def test_warm_gives_up_after_its_own_limit(self):
        """Warming is an optimisation; a queued warm-up must not hold the boot for minutes."""
        self.srv.plan = {"header_delay": 2.0}
        CL.WARM_S = 0.2
        t0 = time.monotonic()
        with self.assertRaises(Err) as x:
            self.backend.warm([{"role": "system", "content": "system"}])
        self.assertIn("did not answer in time", str(x.exception))
        self.assertLess(time.monotonic() - t0, 1.2)

    def test_a_queueing_answer_returns_when_the_stream_ends(self):
        """The normal answer, behind keep-alives and a delayed first token, is still parsed as one object."""
        self.srv.plan = {"parts": [
            (0.0, ": keep-alive\n\n"),
            (0.25, sse({"choices": [{"delta": {"content": "{\"about\":"}}]})),
            (0.05, sse({"choices": [{"delta": {"content": " \"something\"}"}, "finish_reason": "stop"}]})),
        ]}
        self.assertEqual({"about": "something"}, self.backend.side("system", "question", {}, limit=2.0))

    def ask(self, limit=5.0):
        return self.backend.side("system", "question", {}, limit=limit)

    ANSWER = [(0.0, sse({"choices": [{"delta": {"content": '{"about": "something"}'}, "finish_reason": "stop"}]}))]

    def test_a_late_first_word_is_one_request(self):
        """26 December 2026: no word for more than 10 s, three times, and there was no evening. Now it waits, and asks (and pays) once."""
        self.srv.plan = {"header_delay": 1.0, "parts": self.ANSWER}
        self.assertEqual({"about": "something"}, self.ask())
        self.assertEqual(1, self.srv.asked)

    def test_an_overloaded_server_is_asked_again(self):
        self.srv.plan = {"refuse": [503, 429], "parts": self.ANSWER}
        self.assertEqual({"about": "something"}, self.ask())
        self.assertEqual(3, self.srv.asked)

    def test_the_player_reads_that_it_is_overloaded(self):
        self.srv.plan = {"refuse": [503] * 9}
        with self.assertRaises(Err) as x:
            self.ask(limit=1.0)
        self.assertIn("overloaded", str(x.exception))

    def test_a_request_that_waited_too_long_is_not_sent_again(self):
        """It is still being worked on, and billed."""
        real = CL._connect
        CL._connect = lambda *a, **k: real(read_timeout=0.3)
        self.srv.plan = {"header_delay": 1.0, "parts": self.ANSWER}
        with self.assertRaises(Err) as x:
            self.ask()
        self.assertIn("did not answer in time", str(x.exception))
        time.sleep(0.7)             # the first pause before asking again is 0.5 s
        self.assertEqual(1, self.srv.asked)

    def test_the_limit_also_holds_for_an_answer_that_drips(self):
        self.srv.plan = {"parts": [(0.2, sse({"choices": [{"delta": {"content": " "}}]}))] * 20}
        t0 = time.monotonic()
        with self.assertRaises(Err):
            self.ask(limit=0.8)
        self.assertLess(time.monotonic() - t0, 1.5)

    def test_no_credit_is_not_asked_again(self):
        self.srv.plan = {"refuse": [402] * 9}
        with self.assertRaises(Err) as x:
            self.ask()
        self.assertTrue(x.exception.hard)
        self.assertEqual(1, self.srv.asked)

    def test_cancelling_never_waits_for_the_server(self):
        """The guest interrupts: the scene must go on at once, before the first word and in the middle of an answer."""
        for plan in ({"header_delay": 2.0}, {"parts": [(0.0, sse({"choices": [{"delta": {"content": "{"}}]})), (2.0, "")]}):
            self.srv.plan, calls = plan, []
            t = threading.Thread(target=lambda: list(self.backend.generate([{"role": "user", "content": "hi"}], {}, {}, calls.append)), daemon=True)
            t.start()
            time.sleep(0.3)
            t0 = time.monotonic()
            calls[0].close()
            t1 = time.monotonic()
            t.join(1.0)
            self.assertFalse(t.is_alive())
            self.assertLess(t1 - t0, 0.1)
            self.assertLess(time.monotonic() - t0, 0.5)

    def test_the_limit_also_holds_while_connecting(self):
        def slow(*a, **k):
            time.sleep(1.5)
            raise TimeoutError()
        CL._connect = slow
        t0 = time.monotonic()
        with self.assertRaises(Err):
            self.ask(limit=0.3)
        self.assertLess(time.monotonic() - t0, 1.0)

    def test_a_stale_connection_is_replaced_without_a_word(self):
        """The spare one was closed by the server in the meantime."""
        self.srv.plan = {"parts": self.ANSWER}
        dead = CL._connect()
        dead.sock.shutdown(2)
        self.backend.spare = (dead, time.monotonic())
        self.assertEqual({"about": "something"}, self.ask())

    def test_a_slow_key_check_does_not_stop_the_evening(self):
        """No answer in time says nothing about the key; "wrong key" and "no network" do stop it."""
        old = CL.check_key
        try:
            CL.check_key = lambda key: (False, "DeepSeek could not be reached (TimeoutError)", None)
            self.backend.start()
            for said, hard in (("DeepSeek does not accept the API key", True), ("DeepSeek could not be reached (gaierror)", False)):
                CL.check_key = lambda key: (False, said, hard)
                with self.assertRaises(Err):
                    self.backend.start()
            CL.check_key = lambda key: (False, "DeepSeek could not be reached (TimeoutError)", None)
            self.backend.cfg = dict(self.backend.cfg, standIn="auto")       # "let the next best take over": he does not wait
            with self.assertRaises(Err):
                self.backend.start()
        finally:
            CL.check_key = old


if __name__ == "__main__":
    unittest.main(verbosity=2)
