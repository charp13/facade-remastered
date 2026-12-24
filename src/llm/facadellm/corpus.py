"""Recorded-line corpus (data/lines.jsonl, built by tools/build_corpus.py) and BM25 retrieval."""
import json
import logging
import math
import os
import re
from collections import Counter, defaultdict

import numpy as np

log = logging.getLogger("facade-llm")

STOP = set("""a an the and or but if then so of to in on at by for with from as is are was were be been being am i me my
mine you your yours he him his she her hers it its we us our they them their this that these those there here what
which who whom whose when where why how do does did doing have has had having not no yes just very really can could
would should will shall may might must oh uh um well okay ok yeah heh ha hmm ah eh like get got go going gonna wanna
one some any all more most much many too also than now up out about into over again only own same s t don dont im
ive youre thats its it's i'm you're don't can't won't isn't didn't""".split())

_TOK = re.compile(r"[a-z0-9']+")


def stem(w):
    for suf in ("ing", "ed", "es", "s", "ly"):
        if len(w) > len(suf) + 3 and w.endswith(suf):
            return w[: -len(suf)]
    return w


def tokenize(text):
    out = []
    for w in _TOK.findall((text or "").lower()):
        w = w.strip("'")
        if not w or w in STOP or len(w) < 2:
            continue
        out.append(stem(w))
    return out


class Corpus:
    def __init__(self, path):
        self.path = path
        self.lines = []
        self.by_key = {}
        self.loaded = False
        self.usable_idx = []
        if not os.path.isfile(path):
            log.warning("corpus not found: %s (see Status in the launcher)", path)
            return
        with open(path, encoding="utf-8") as f:
            for ln in f:
                try:
                    d = json.loads(ln)
                except ValueError:
                    continue
                d.pop("phonemes", None)
                d.pop("cues", None)
                self.by_key[(d["speaker"], d["scriptId"])] = len(self.lines)
                self.lines.append(d)
        self.loaded = True
        self._build_index()
        log.info("corpus: %d lines, %d usable for retrieval", len(self.lines), len(self.usable_idx))

    def __len__(self):
        return len(self.lines)

    def get(self, speaker, script_id):
        i = self.by_key.get((speaker, script_id))
        return self.lines[i] if i is not None else None

    def find_any(self, script_id, who=None):
        if who in ("grace", "trip"):
            return self.get(who, script_id)
        return self.get("trip", script_id) or self.get("grace", script_id)

    # --- BM25 ---
    def _build_index(self, k1=1.2, b=0.75):
        self.k1, self.b = k1, b
        self.usable_idx = [i for i, l in enumerate(self.lines) if l.get("usable")]
        self.doc_tf = []
        self.postings = defaultdict(list)
        lens = []
        for di, li in enumerate(self.usable_idx):
            l = self.lines[li]
            toks = tokenize(l["text"])
            tf = Counter(toks)
            self.doc_tf.append(tf)
            lens.append(len(toks))
            for t in tf:
                self.postings[t].append(di)
        self.doc_len = np.array(lens, dtype=np.float32) if lens else np.zeros(0, np.float32)
        self.avgdl = float(self.doc_len.mean()) if len(lens) else 1.0
        n = max(1, len(self.usable_idx))
        self.idf = {t: math.log(1 + (n - len(p) + 0.5) / (len(p) + 0.5)) for t, p in self.postings.items()}

    def search(self, query, speakers=("grace", "trip"), max_tier=1, exclude_scripts=(), exclude_texts=(), k=30):
        """Top-k usable lines for the query -> list of line dicts (with 'score')."""
        if not self.usable_idx:
            return []
        q = tokenize(query)
        if not q:
            return []
        scores = np.zeros(len(self.usable_idx), dtype=np.float32)
        norm = self.k1 * (1 - self.b + self.b * self.doc_len / self.avgdl)
        for t in set(q):
            p = self.postings.get(t)
            if not p:
                continue
            idx = np.array(p, dtype=np.int64)
            tf = np.array([self.doc_tf[d][t] for d in p], dtype=np.float32)
            scores[idx] += self.idf[t] * tf * (self.k1 + 1) / (tf + norm[idx])
        order = np.argsort(-scores)
        ex_s = set(exclude_scripts)
        ex_t = set(t.lower() for t in exclude_texts)
        out = []
        for di in order:
            if scores[di] <= 0:
                break
            l = self.lines[self.usable_idx[di]]
            if l["speaker"] not in speakers or l.get("spoilerTier", 1) > max_tier:
                continue
            if (l["speaker"], l["scriptId"]) in ex_s or l["text"].lower() in ex_t:
                continue
            d = dict(l)
            d["score"] = float(scores[di])
            out.append(d)
            if len(out) >= k:
                break
        return out
