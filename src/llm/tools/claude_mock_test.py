"""Offline check of the Claude request path: runs the deployed sidecar with provider=claude against a local mock of
POST /v1/messages (ANTHROPIC_BASE_URL=http://127.0.0.1:<port>, a dummy ANTHROPIC_API_KEY for this child process
only). Nothing leaves the machine and nothing is billed. Verifies the request body the official SDK sends
(model, effort, json_schema format, cache_control, server-side fallback beta, no sampling params / prefill) and that
responses, refusals and max_tokens stops map to the right protocol lines.

    python src/llm/tools/claude_mock_test.py
"""
import json
import os
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from sidecar_client import Sidecar  # noqa: E402

SEEN = []
RESULTS = []


def check(name, cond, detail=""):
    RESULTS.append(bool(cond))
    print("[%s] %s%s" % ("PASS" if cond else "FAIL", name, (" - " + detail) if detail else ""), flush=True)


def fake_output(body):
    user = body["messages"][0]["content"]
    schema = body["output_config"]["format"]["schema"]
    req = schema.get("required", [])
    if "das" in req:
        return {"das": [{"type": "Advice", "addressee": "none", "param1": "explAdv:therapy", "param2": None,
                         "param3": None}], "offscript": False, "confidence": 0.9, "addressee": "none",
                "gist": "Player suggests therapy."}
    if "k" in req:
        return {"k": 0, "mood": "happy", "strength": 2}
    if "speaker" in req:
        return {"speaker": "trip", "text": "Kids? Heh, no, not yet. You look thirsty!", "mood": "happy",
                "strength": 1, "endsTurn": True}
    return {"weights": [{"id": 17, "w": 2.5}, {"id": 999, "w": 3.0}], "note": "Player favors Grace; keep it light."}


class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_POST(self):
        n = int(self.headers.get("content-length", 0))
        body = json.loads(self.rfile.read(n))
        SEEN.append({"path": self.path, "headers": dict(self.headers), "body": body})
        user = body["messages"][0]["content"]
        stop = "end_turn"
        if "REFUSE" in user:
            stop = "refusal"
        elif "CUTOFF" in user:
            stop = "max_tokens"
        text = json.dumps(fake_output(body))
        msg = {"id": "msg_mock", "type": "message", "role": "assistant", "model": body["model"],
               "content": [{"type": "text", "text": text if stop == "end_turn" else "{"}],
               "stop_reason": stop, "stop_sequence": None,
               "usage": {"input_tokens": 50, "output_tokens": 20, "cache_creation_input_tokens": 6000,
                         "cache_read_input_tokens": 0}}
        data = json.dumps(msg).encode()
        self.send_response(200)
        self.send_header("content-type", "application/json")
        self.send_header("request-id", "req_mock")
        self.send_header("content-length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


def main():
    srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    env = dict(os.environ)
    for k in ("ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_PROFILE"):
        env.pop(k, None)
    env["ANTHROPIC_API_KEY"] = "sk-ant-mock-not-a-real-key"
    env["ANTHROPIC_BASE_URL"] = "http://127.0.0.1:%d" % srv.server_address[1]
    sc = Sidecar(env=env)
    try:
        sc.wait(lambda l: l.startswith("READY"), 30)
        sc.send("CONFIG", 0, {"provider": "claude", "tts": {"volume": 40}})
        sc.wait(lambda l: l.startswith("OK"), 10)
        sc.send("STATUS")
        _, st = sc.wait(lambda l: l.startswith("STATUS"), 5)
        check("auth=ok with ANTHROPIC_API_KEY set", st and "auth=ok" in st, st)

        sc.send("NLU", 1, {"text": "you should see a therapist", "tension": 1.0, "deadline_ms": 5000})
        out = [l for _, l in sc.collect(1, 10)]
        print("   ", out)
        check("NLU -> DA 1 25 -1 113 -1 -1", "DA 1 25 -1 113 -1 -1" in out)
        check("NLU END ok", any(l.startswith("END 1 ok") for l in out))
        b = SEEN[-1]["body"]
        h = {k.lower(): v for k, v in SEEN[-1]["headers"].items()}
        check("model claude-opus-5-5", b.get("model") == "claude-opus-5-5", b.get("model"))
        check("effort low", b.get("output_config", {}).get("effort") == "low")
        check("json_schema format", b["output_config"]["format"]["type"] == "json_schema")
        check("system cache_control ephemeral", b["system"][0].get("cache_control") == {"type": "ephemeral"})
        check("server-side fallback beta + fallbacks=default",
              "server-side-fallback-2026-07-01" in h.get("anthropic-beta", "") and b.get("fallbacks") == "default",
              h.get("anthropic-beta"))
        check("no temperature/top_p/thinking/prefill", not any(k in b for k in ("temperature", "top_p", "top_k",
                                                                                "thinking")) and
              b["messages"][-1]["role"] == "user")
        check("SDK retries disabled (one request)", len(SEEN) == 1, "%d requests" % len(SEEN))
        sys_prompt = b["system"][0]["text"]

        sc.send("NLU", 2, {"text": "Grace is right", "tension": 2.0, "deadline_ms": 5000})
        sc.collect(2, 10)
        check("system prompt byte-stable across requests", SEEN[-1]["body"]["system"][0]["text"] == sys_prompt)

        sc.send("NLU", 3, {"text": "REFUSE this", "deadline_ms": 5000})
        out = [l for _, l in sc.collect(3, 10)]
        check("refusal -> END fallback refusal", any(l.startswith("END 3 fallback refusal") for l in out), str(out))
        sc.send("NLU", 4, {"text": "CUTOFF this", "deadline_ms": 5000})
        out = [l for _, l in sc.collect(4, 10)]
        check("max_tokens -> END fallback invalid", any(l.startswith("END 4 fallback invalid") for l in out), str(out))

        sc.send("ANSWER", 5, {"mode": "recorded", "text": "Can you make me a drink, Trip?", "tension": 1.0})
        out = [l for _, l in sc.collect(5, 10)]
        print("   ", out)
        check("ANSWER recorded -> LINE + END ok", any(l.startswith("LINE 5 ") for l in out) and
              any(l.startswith("END 5 ok") for l in out))
        sc.send("ANSWER", 6, {"mode": "generated", "text": "do you have kids?", "tension": 1.0})
        out = [l for _, l in sc.collect(6, 15, until=("MOUTH", "END"))]
        print("   ", [o[:100] for o in out])
        check("ANSWER generated -> SAY 6 1 ...", any(l.startswith("SAY 6 1 1 1 ") for l in out))
        sc.send("CANCEL", 6)
        sc.send("CONFIG", 0, {"models": {"director": "claude-haiku-5-5"}})
        sc.wait(lambda l: l.startswith("OK"), 5)
        sc.send("BEAT", 7, {"candidates": [{"id": 17, "name": "AA_T1", "title": "decorating"}], "tension": 1.0})
        out = [l for _, l in sc.collect(7, 10)]
        print("   ", out)
        check("BEAT -> WEIGHT 7 17 2.50 (unknown id dropped) + NOTE", "WEIGHT 7 17 2.50" in out and
              not any("999" in l for l in out) and any(l.startswith("NOTE 7 ") for l in out))
        b = SEEN[-1]["body"]
        h = {k.lower(): v for k, v in SEEN[-1]["headers"].items()}
        check("haiku: thinking disabled, effort medium, no fallbacks param",
              b.get("thinking") == {"type": "disabled"} and b["output_config"]["effort"] == "medium" and
              "fallbacks" not in b and "server-side-fallback" not in h.get("anthropic-beta", ""),
              json.dumps({k: b.get(k) for k in ("model", "thinking")}))
    finally:
        sc.close()
        srv.shutdown()
    check("grammar", not sc.bad, str(sc.bad[:3]))
    check("stderr empty", not "".join(sc.stderr).strip())
    print("%d checks, %d failed" % (len(RESULTS), RESULTS.count(False)))
    return 0 if all(RESULTS) else 1


if __name__ == "__main__":
    sys.exit(main())
