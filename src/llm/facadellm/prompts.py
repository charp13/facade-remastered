"""System prompts (byte-stable: built once at startup from prompts/*.md + data) and output JSON schemas.

Schemas follow the structured-outputs limits: every property required, additionalProperties false, nullable slots as
enums containing null, no numeric/string/array-size constraints (enforced in Python instead).
"""
import json
import os

MOODS = ["neutral", "happy", "angry", "anxious", "rejected", "impatient"]   # ModMood 0..5
RERANK_SLOTS = 30


def _read(base, name):
    with open(os.path.join(base, "prompts", name), encoding="utf-8") as f:
        return f.read()


def _example_block(ex):
    lines = []
    if ex.get("recent"):
        lines.append("recent: %s" % ex["recent"])
    lines.append("player: %s" % ex["text"])
    lines.append("json: %s" % json.dumps(ex["out"], ensure_ascii=False, separators=(",", ":")))
    return "\n".join(lines)


class Prompts:
    def __init__(self, base, da):
        self.da = da
        bible = _read(base, "character_bible.md").strip()
        examples = []
        with open(os.path.join(base, "prompts", "nlu_examples.jsonl"), encoding="utf-8") as f:
            for ln in f:
                ln = ln.strip()
                if ln:
                    examples.append(json.loads(ln))
        self.n_examples = len(examples)
        self.nlu_system = (_read(base, "nlu_system.md")
                           .replace("{{PARAMS}}", da.params_doc())
                           .replace("{{EXAMPLES}}", "\n\n".join(_example_block(e) for e in examples))).strip()
        self.answer_system = _read(base, "answer_system.md").replace("{{BIBLE}}", bible).strip()
        self.director_system = _read(base, "director_system.md").replace("{{BIBLE}}", bible).strip()
        self.nlu_schema = self._nlu_schema()
        self.rerank_schema = {
            "type": "object", "additionalProperties": False, "required": ["k", "mood", "strength"],
            "properties": {"k": {"enum": [None] + list(range(RERANK_SLOTS))},
                           "mood": {"enum": MOODS}, "strength": {"enum": [0, 1, 2, 3]}}}
        self.generate_schema = {
            "type": "object", "additionalProperties": False,
            "required": ["speaker", "text", "mood", "strength", "endsTurn"],
            "properties": {"speaker": {"enum": ["grace", "trip"]}, "text": {"type": "string"},
                           "mood": {"enum": MOODS}, "strength": {"enum": [0, 1, 2, 3]},
                           "endsTurn": {"type": "boolean"}}}
        self.director_schema = {
            "type": "object", "additionalProperties": False, "required": ["weights", "note"],
            "properties": {"weights": {"type": "array", "items": {
                "type": "object", "additionalProperties": False, "required": ["id", "w"],
                "properties": {"id": {"type": "integer"}, "w": {"type": "number"}}}},
                "note": {"type": "string"}}}

    def _nlu_schema(self):
        da = self.da
        item = {"type": "object", "additionalProperties": False,
                "required": ["type", "addressee", "param1", "param2", "param3"],
                "properties": {
                    "type": {"enum": list(da.nlu_types)},
                    "addressee": {"enum": ["grace", "trip", "none"]},
                    "param1": {"enum": [None] + da.p1_values()},
                    "param2": {"enum": [None] + da.p2_values()},
                    "param3": {"enum": [None] + da.p3_values()}}}
        return {"type": "object", "additionalProperties": False,
                "required": ["das", "offscript", "confidence", "addressee", "gist"],
                "properties": {"das": {"type": "array", "items": item},
                               "offscript": {"type": "boolean"},
                               "confidence": {"type": "number"},
                               "addressee": {"enum": ["grace", "trip", "none"]},
                               "gist": {"type": "string"}}}
