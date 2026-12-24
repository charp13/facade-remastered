"""ClaudeBackend for real: a normal turn, a hanging session (the race), three answers in a row. Uses a few hundred tokens of the plan."""
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from facadellm import brain, claude_cli as c

SYS = "You write one line of dialogue for a play."
b = c.ClaudeBackend({}, ".", brain.BrainError, brain.VERBS, brain.MOODS)
t = time.monotonic(); b.start(); print("start %.1f s" % (time.monotonic() - t))
b.warm([{"role": "system", "content": SYS}]); time.sleep(3)


def ask(q):
    t0, first, o = time.monotonic(), None, ""
    for x in b.generate([{"role": "system", "content": SYS}, {"role": "user", "content": q}], {}, {}, lambda s: None):
        first = first or time.monotonic() - t0
        o += x
    print("first %.2f s, all %.2f s: %s" % (first or -1, time.monotonic() - t0, o[:90].replace("\n", " ")))


for q in ("She says it rains.", "He asks for the salt.", "Somebody knocks."):
    ask(q); time.sleep(2.5)
real = c._Session.take
stuck = {"n": 0}
def hang(self, err, wait):
    if stuck["n"] == 0:
        stuck["n"], stuck["s"] = 1, self
    if self is stuck.get("s"):
        time.sleep(min(wait, 0.2)); return None
    return real(self, err, wait)
c._Session.take = hang; print("with a hanging session:"); ask("The lights go out."); c._Session.take = real
print("director:", b.side("You are a director.", "Name a colour.", {"type": "object", "properties": {"colour": {"type": "string"}}}))
b.close()
