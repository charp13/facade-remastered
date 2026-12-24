"""Stand-in for src/llm/voice/voice_worker.py in launcher tests: same protocol, a quiet beep instead of a voice."""
import json
import math
import struct
import sys

out = sys.stdout.buffer


def send(o, data=b""):
    out.write(json.dumps(o).encode() + b"\n" + data)
    out.flush()


if sys.argv[sys.argv.index("--tiers") + 1] == "kokoro":
    send({"t": "failed", "error": "stand-in failure"})
    sys.exit()
send({"t": "loading", "tier": "gpu"})
send({"t": "ready", "engine": "fake", "sample_rate": 24000})
for line in sys.stdin.buffer:
    r = json.loads(line)
    assert r["op"] == "say" and r["voice"] and r["text"]
    for part in range(3):
        b = b"".join(struct.pack("<h", int(3000 * math.sin(i / 9))) for i in range(4000))
        send({"t": "audio", "id": r["id"], "n": len(b)}, b)
    send({"t": "done", "id": r["id"]})
