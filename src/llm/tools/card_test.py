"""Let a model write a new story (ai.story = fresh) and look at it:  python src/llm/tools/card_test.py --backend claude --idea "..." """
import argparse
import json
import os
import random
import sys
import time

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)
from facadellm import book, brain, config, story  # noqa: E402

ap = argparse.ArgumentParser()
ap.add_argument("--backend", default="claude", help="claude | deepseek | auto")
ap.add_argument("--model", default="")
ap.add_argument("--idea", default="")
ap.add_argument("--script", default="")
ap.add_argument("--opt", action="append")
ap.add_argument("--seed", type=int, default=0)
a = ap.parse_args()
sys.stdout.reconfigure(encoding="utf-8")
c = config.scene(config.normalize(config.deep_merge(config.DEFAULTS, {"options": dict(x.split("=", 1) for x in a.opt or []), "scene": dict(
    {"backend": a.backend}, **({"model": a.model, "claudeModel": a.model, "cloudModel": a.model} if a.model else {}))}))[0])
if not a.model and a.backend == "auto":
    c["model"] = "gemma4:12b"
b, c = brain.open_backend(c, os.environ["TEMP"])
bk, lib, seed = book.Book(BASE, a.script, c["opts"]), story.Library(BASE), a.seed or random.randrange(1 << 20)
try:
    idea = story.clean_idea(a.idea)
    t0 = time.monotonic()
    card = story.write_card(b, BASE, bk, lib.cards, seed, idea)
    print("%s: %.1f s, problems: %s" % (b.name, time.monotonic() - t0, story.validate_card(card) or "none"))
    print(json.dumps({k: card[k] for k in ("title", "teaser", "occasion", "truth", "guest", "grace", "trip", "leaver", "door")}, ensure_ascii=False, indent=1))
    for x in card["secrets"]:
        print("  [%s] %s, %d: %s | says: %s | %s | %s" % (x["id"], x["owner"], x["tier"], x["truth"], x["says"], ", ".join(x["keys"]), ", ".join(x["objects"])))
    print("open:", card["plain"]["tonight"][0])
    print("\n".join("- " + x for x in card["plain"]["beats"]))
finally:
    b.close()
