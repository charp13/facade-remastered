"""logs/last_context.json: what the models were really told last (notes/settings.md), for the player to look at in the launcher.

The scene hands over the pieces of a prompt; a thread of its own asks the backend what it made of them, puts both together and writes
the file in one step. Only the newest prompt counts, so a slow disk holds nothing up.
"""
import json
import logging
import os
import threading
import time

from .book import Block

log = logging.getLogger("facade-llm")


def fit(blocks, sent):
    """The pieces again, but together exactly what was sent: a backend may have changed or added something at the end."""
    out, pos = [], 0
    blocks = [b for b in blocks if b.text]
    if blocks:
        blocks[0] = blocks[0]._replace(text=blocks[0].text.lstrip())
    for i, b in enumerate(blocks):
        last = i == len(blocks) - 1
        t = sent[pos:] if last else b.text
        if not last and not sent.startswith(t, pos):        # changed here: up to where the next piece begins
            after = [sent.find(x.text[:60], pos) for x in blocks[i + 1:]]
            end = next((j for j in after if j >= 0), len(sent))
            t = sent[pos:end]
        pos += len(t)
        if t:
            out.append(b._replace(text=t))
    if pos < len(sent):
        out.append(Block("more", "More", sent[pos:]))
    return out


class Context:
    def __init__(self, folder):
        self.path = os.path.join(folder, "last_context.json") if folder else None
        self.data = {"when": "", "title": "", "writer": None, "drama": None}
        self.jobs, self.wake, self.closed = {}, threading.Condition(), False
        self.thread = None

    def start(self, title):
        with self.wake:
            self.jobs = {}
            self.data = {"when": "", "title": title, "writer": None, "drama": None}

    def told(self, who, name, backend, system, message, spec):
        """who: writer or drama; system and message: [Block]. Any thread, returns at once."""
        if not self.path:
            return
        with self.wake:
            self.jobs[who] = (name, backend, list(system), list(message), spec)
            if self.thread is None:
                self.thread = threading.Thread(target=self._loop, name="context", daemon=True)
                self.thread.start()
            self.wake.notify()

    def nobody(self, name, about):
        """The drama manager is no model at all."""
        self.told("drama", name, None, [Block("question", "No AI", about)], [], None)

    def _loop(self):
        while True:
            with self.wake:
                while not self.jobs and not self.closed:
                    self.wake.wait()
                if not self.jobs:
                    return
                jobs, self.jobs = self.jobs, {}
                data = self.data
            try:
                for who, x in jobs.items():
                    data[who] = self.entry(*x)
                data["when"] = time.strftime("%Y-%m-%d %H:%M")
                tmp = "%s.%d.tmp" % (self.path, os.getpid())
                with open(tmp, "w", encoding="utf-8") as f:
                    json.dump({k: v for k, v in data.items() if v is not None}, f, ensure_ascii=False, indent=1)
                os.replace(tmp, self.path)
            except Exception as e:
                log.warning("context: %s", e)

    @staticmethod
    def entry(name, backend, system, message, spec):
        s, m = "".join(b.text for b in system).strip(), "".join(b.text for b in message)
        wire = getattr(backend, "wire", None)
        if wire:
            s, m = wire(s, m, spec or {})
        return {"name": name, "blocks": [dict(b._asdict()) for b in fit(system, s) + fit(message, m)]}

    def close(self):
        with self.wake:
            self.closed = True
            self.wake.notify()
        if self.thread:
            self.thread.join(2)
