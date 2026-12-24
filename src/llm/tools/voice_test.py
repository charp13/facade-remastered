"""Checks the neural voices without playing anything (notes/voice.md).

    <voice venv python> src/llm/tools/voice_test.py --selftest          every tier says one line; used by build_voice.ps1
    ... voice_test.py [--engine auto] [--out DIR]                       emotional lines for both characters -> WAV files,
                                                                        latency, speed, silence and clipping checks
    ... voice_test.py --matrix                                          the same sentence in every mood and strength
    ... voice_test.py --play                                            one quiet line through StreamPlayer (audible)
    ... voice_test.py --load                                            latency while the local LLM is generating
Add --measure <python of the evaluation venv> to transcribe and measure the result (voice/tools/measure.py).
Exit code 0 only if all hard checks pass.
"""
import argparse
import json
import os
import subprocess
import sys
import threading
import time
import urllib.request

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
LLM = os.path.dirname(HERE)
ROOT = os.path.dirname(os.path.dirname(LLM))
sys.path[:0] = [LLM, HERE]
from facadellm import config, tts, tts_neural  # noqa: E402
from voice_text_cases import check as check_text  # noqa: E402

LINES = {
    "grace": [
        ("neutral", 1, "Um, there's wine on the counter, if you want some."),
        ("neutral", 1, "I keep moving that painting. Trip says he can't tell the difference."),
        ("happy", 2, "Oh my God, you actually came! It's so good to see you!"),
        ("happy", 1, "(laughs) Okay, that's... that's actually kind of sweet."),
        ("angry", 3, "Don't you dare laugh at me, Trip! Not tonight!"),
        ("angry", 1, "I asked you not to bring that up. I asked you twice."),
        ("anxious", 2, "Wait, what did he tell you? No, seriously, what did he say?"),
        ("anxious", 1, "It's just, I don't know if this is a good time."),
        ("rejected", 3, "I used to paint every day. Every single day. And you never even noticed when I stopped."),
        ("rejected", 1, "Right. No, it's fine. Forget I said anything."),
        ("impatient", 1, "Oh, wonderful. The Italy story. Again."),
        ("impatient", 3, "(sighs) Can we please, for once, just say what we mean?"),
    ],
    "trip": [
        ("neutral", 1, "So, uh, how's work? You still at that place downtown?"),
        ("neutral", 1, "That's a real cocktail shaker, by the way. From the forties."),
        ("happy", 2, "Hey! There you are! Come on in, come on in!"),
        ("happy", 3, "(laughs) No way! You did not just say that!"),
        ("angry", 3, "That is not what happened, Grace, and you know it!"),
        ("angry", 1, "Can we not do this in front of our friend? Please?"),
        ("anxious", 2, "Okay, okay, hold on, let's just, let's all calm down for a second."),
        ("anxious", 1, "Everything's fine. We're fine. Grace is just a little tired."),
        ("rejected", 2, "I worked for all of this. For us. And you hate it."),
        ("rejected", 1, "You think I don't know what people say about me?"),
        ("impatient", 2, "Grace, come on. It's a couch. It's just a couch."),
        ("impatient", 1, "Sure. Fine. Whatever you say, honey."),
    ],
}
MATRIX = {"grace": "You always do this. You walk in here and you act like everything is fine.",
          "trip": "You always do this. You walk in here and you act like everything is fine."}


def live(cfg):
    """The same settings, but streaming."""
    return dict(cfg, tts=dict(cfg["tts"], checkTakes=False))


def cfg_for(engine, **over):
    c, warn = config.normalize(config.deep_merge(config.DEFAULTS, {"tts": dict(over, engine=engine)}))
    if warn:
        print("config:", warn)
    return c


def speak(e, text, who, mood, k, cfg, how=""):
    t0 = time.monotonic()
    first, parts = None, []
    for c in e.synth_stream(text, who, mood, k, live(cfg), None, how):
        first = first or time.monotonic() - t0
        parts.append(c)
    total = time.monotonic() - t0
    x = np.concatenate(parts) if parts else np.zeros(0, np.int16)
    return x, (first or 0) * 1000, total


def problems(x, sr, said):
    bad = []
    f = x.astype(np.float32) / 32768
    if len(x) < sr * 0.25:
        return ["empty"]
    p = tts_neural.take_problem(f, sr, said)
    if p:
        bad.append(p)
    if (np.abs(x) >= 32760).sum() > 3:
        bad.append("clipping")
    n = sr // 100
    db = 20 * np.log10(np.sqrt(np.mean(f[: len(f) // n * n].reshape(-1, n) ** 2, 1)) + 1e-9)
    on = np.nonzero(db > -46)[0]
    if on[0] * 10 > 60:
        bad.append("%d ms leading silence" % (on[0] * 10))
    if (len(db) - on[-1]) * 10 > 300:
        bad.append("%d ms trailing silence" % ((len(db) - on[-1]) * 10))
    if np.abs(f.mean()) > 0.01:
        bad.append("DC offset")
    return bad


def selftest():
    ok_any = False
    import numpy
    n, total = check_text()
    print("text normalisation: %d/%d" % (n, total))
    for tier in ("breeze", "gpu", "gpu-small", "cpu", "kokoro"):
        t = time.monotonic()
        e = tts_neural.NeuralEngine(tier, autostart=None)
        try:
            if not e.warmup(wait=90) or e.status()["tier"] != tier:
                print("%-10s NOT AVAILABLE: %s" % (tier, e.status()["error"] or e.status()["notice"]))
                continue
            load = time.monotonic() - t
            c = cfg_for("auto")
            x, first, sec = speak(e, "Hello, Grace. This is a test.", "trip", "neutral", 1, c)
            bad = problems(x, e.sample_rate, "Hello, Grace. This is a test.")
            print("%-10s ok, loaded in %.1f s, whole line in %d ms (%d ms of audio), %s MB video memory%s" % (
                tier, load, sec * 1000, len(x) / 24, e.status()["vram_mb"], "  PROBLEM: " + ", ".join(bad) if bad else ""))
            ok_any = ok_any or not bad
        finally:
            e.close()
    return 0 if ok_any and n == total else 1


def sample_run(o):
    os.makedirs(o.out, exist_ok=True)
    c = cfg_for(o.engine, **({"grace": o.grace} if o.grace else {}), **({"trip": o.trip} if o.trip else {}))
    e = tts.make_engine(c)
    t = time.monotonic()
    e.warmup(wait=90)
    st = e.status()
    print("engine %s, tier %s, %s, %s MB video memory, ready after %.1f s" % (
        st["engine"], st["tier"], st["device"], st["vram_mb"], time.monotonic() - t))
    print("notice: " + st["notice"])
    man, fails, firsts, rtfs, lines_ms = {"engine": st["engine"], "lines": []}, 0, [], [], []
    jobs = []
    if o.matrix:
        for who, text in MATRIX.items():
            for mood in tts.MOODS:
                for k in ((1,) if mood == "neutral" else (1, 2, 3)):
                    jobs += [(who, mood, k, text)] * o.repeat
    else:
        jobs = [(who, m, k, t) for who, L in LINES.items() for m, k, t in L]
    for i, (who, mood, k, text) in enumerate(jobs):
        said = tts.normalize_speech(text)
        x, first, sec = speak(e, text, who, mood, k, c)
        bad = problems(x, e.sample_rate, said)
        name = "%s_%s_%02d_%s%d.wav" % (st["engine"], who, i, mood, k)
        t1 = time.monotonic()
        dur = e.synth(text, who, c, os.path.join(o.out, name), mood, k)      # the call the game path uses
        ms = (time.monotonic() - t1) * 1000
        lines_ms.append(ms)
        if tts.wav_duration_ms(os.path.join(o.out, name)) != dur:
            bad.append("duration mismatch")
        fails += bool(bad)
        audio = len(x) / e.sample_rate
        firsts.append(first)
        rtfs.append(sec / max(audio, .01))
        man["lines"].append(dict(engine=st["engine"], speaker=who, voice=c["tts"][who], mood=mood, strength=k, text=text,
                                 said=said, file=name, first_ms=round(first), line_ms=round(ms), dur_ms=dur))
        print("%-5s %-9s %d first %4d ms  file %4d ms  audio %4d ms  rtf %.2f  %s%s" % (
            who, mood, k, first, ms, dur, rtfs[-1], text[:46], "   PROBLEM: " + ", ".join(bad) if bad else ""))
    q = lambda a, p: float(np.percentile(a, p))
    print("first chunk p50 %.0f p90 %.0f ms; whole line to WAV p50 %.0f p90 %.0f max %.0f ms; RTF p50 %.3f; %d/%d lines ok" % (
        q(firsts, 50), q(firsts, 90), q(lines_ms, 50), q(lines_ms, 90), max(lines_ms), q(rtfs, 50), len(jobs) - fails, len(jobs)))
    fails += mechanics(e, c)
    e.close()
    json.dump(man, open(os.path.join(o.out, "manifest.json"), "w", encoding="utf-8"), indent=1, ensure_ascii=False)
    if o.measure:
        subprocess.call([o.measure, os.path.join(LLM, "voice", "tools", "measure.py"), o.out])
    return 1 if fails else 0


def mechanics(e, c):
    """Cancel, two streams at once, unspeakable text, mouth levels."""
    bad = []
    ev = threading.Event()
    threading.Timer(0.12, ev.set).start()
    t = time.monotonic()
    n = 0
    long = "This is a very long sentence that nobody would ever want to hear to the end, because it simply goes on and on."
    for ch in e.synth_stream(long, "grace", "neutral", 1, live(c), ev):
        n += len(ch)
    dt = (time.monotonic() - t) * 1000
    x, first, _ = speak(e, "And now this.", "grace", "neutral", 1, c)
    print("cancel at 120 ms: generator ended after %d ms; next line's first chunk after %d ms" % (dt, first))
    if dt > 250 or not len(x):
        bad.append("cancel")
    res = {}
    ths = [threading.Thread(target=lambda w=w: res.update({w: speak(e, "Two of us at the same time.", w, "neutral", 1, c)})) for w in ("grace", "trip")]
    [t.start() for t in ths]
    [t.join() for t in ths]
    if any(len(res[w][0]) < 12000 for w in res) or len(res) != 2:
        bad.append("parallel streams")
    if list(e.synth_stream("(sits down) ...", "trip", "neutral", 1, c)):
        bad.append("spoke a stage direction")
    # mouth: incremental against whole clip
    a, _, _ = speak(e, MATRIX["trip"], "trip", "neutral", 1, c)
    path = os.path.join(tts_neural.voice_dir() or ".", "tmp", "mouth.wav")
    import wave
    with wave.open(path, "wb") as w:
        w.setnchannels(1), w.setsampwidth(2), w.setframerate(e.sample_rate), w.writeframes(a.tobytes())
    whole = tts.mouth_levels(path)
    os.remove(path)
    m = tts.MouthTracker(e.sample_rate)
    inc = []
    for i in range(0, len(a), 1777):
        inc += m.feed(a[i:i + 1777])
    inc += m.finish()
    k = min(len(whole), len(inc))
    r = float(np.corrcoef(whole[:k], inc[:k])[0, 1])
    print("mouth levels: incremental vs whole clip: %d/%d frames, correlation %.2f, mean difference %.1f of 9" % (
        len(inc), len(whole), r, np.abs(np.array(whole[:k]) - inc[:k]).mean()))
    if r < .9 or abs(len(inc) - len(whole)) > 1:
        bad.append("mouth levels")
    print("mechanics: " + ("ok" if not bad else "FAILED: " + ", ".join(bad)))
    return len(bad)


def play(o):
    c = cfg_for(o.engine)
    e = tts.make_engine(c)
    e.warmup(wait=90)
    p = tts.StreamPlayer(e.sample_rate, volume=o.volume, room=o.room, pan=-.2)
    t0 = time.monotonic()
    p.start(lambda: print("audible after %d ms" % ((time.monotonic() - t0) * 1000)),
            lambda s: print("ended (stopped=%s) after %d ms, position %d ms, underruns %d" % (
                s, (time.monotonic() - t0) * 1000, p.position_ms(), p.underruns)))
    n = 0
    for ch in e.synth_stream("Okay, so, this is a quiet test. Can you hear me?", "grace", "neutral", 1, live(c)):
        p.write(ch)
        n += len(ch)
    p.finish()
    p.ended.wait(20)
    print("line was %d ms; %s" % (n / 24, p.error or "no error"))
    e.close()
    return 1 if p.error else 0


def under_load(o):
    """Latency while Ollama is writing text on the same graphics card."""
    c = cfg_for(o.engine)
    model = o.model or c["ollama"]["model"]
    e = tts.make_engine(c)
    e.warmup(wait=90)
    print("alone: " + e.status()["notice"])

    def gen(**kw):
        b = json.dumps(dict(dict(model=model, stream=False, keep_alive="5m", think=False, prompt="Write a long story "
                       "about a dinner party.", options={"num_ctx": 8192, "num_predict": 700}), **kw)).encode()
        return json.load(urllib.request.urlopen(urllib.request.Request(
            c["ollama"]["url"] + "/api/generate", b, {"Content-Type": "application/json"}), timeout=300))
    gen(options={"num_ctx": 8192, "num_predict": 5})
    r0 = gen()
    for label in ("LLM loaded, idle", "LLM generating"):
        th = None
        if label.endswith("generating"):
            th = threading.Thread(target=lambda: res.update(gen()))
            res = {}
            th.start()
            time.sleep(1.0)
        f, w = [], []
        for who in LINES:
            for mood, k, text in LINES[who][:6]:
                x, first, sec = speak(e, text, who, mood, k, c)
                f.append(first), w.append(sec * 1000)
        print("%-18s first chunk p50 %d p90 %d ms, whole line p50 %d p90 %d ms" % (
            label, np.percentile(f, 50), np.percentile(f, 90), np.percentile(w, 50), np.percentile(w, 90)))
        if th:
            th.join()
            tps = lambda r: r["eval_count"] / (r["eval_duration"] / 1e9)
            print("LLM speed: %.0f tokens/s alone, %.0f while the voice was speaking" % (tps(r0), tps(res)))
    print("status: %s MB for the voice" % e.status()["vram_mb"])
    gen(prompt="", keep_alive=0)
    e.close()
    return 0


def main():
    ap = argparse.ArgumentParser()
    for f in ("selftest", "matrix", "play", "load"):
        ap.add_argument("--" + f, action="store_true")
    ap.add_argument("--engine", default="auto")
    ap.add_argument("--grace")
    ap.add_argument("--trip")
    ap.add_argument("--model")
    ap.add_argument("--repeat", type=int, default=2)
    ap.add_argument("--volume", type=int, default=12)
    ap.add_argument("--room", type=float, default=0.0)
    ap.add_argument("--measure")
    ap.add_argument("--out", default=os.path.join(ROOT, "notes", "voice_samples"))
    o = ap.parse_args()
    return selftest() if o.selftest else play(o) if o.play else under_load(o) if o.load else sample_run(o)


if __name__ == "__main__":
    sys.exit(main())
