"""Build the voice slots of Facade Remastered (notes/remaster_spec.md section 2).

The game plays Sounds/<char>/<index//500+1:02d>/<index+1:05d>.wav for a dialogue script with that wav index and moves the
mouth for about 70 ms per phoneme code of the script record. Some scripts have no recording (cut lines and player names).
This tool takes 72 of those per character, gives each its own length by rewriting its phoneme codes in the MOD-OWNED
copy of animation/<char>/<char>Script.sbinary, and lists them in util/mod/llm/data/slots.json.
The codes are sampled from the character's own real lines, so the mouth moves like speech.

Needs util/own_sounds.ps1 to have run. Always starts from the original file, so it can be repeated.
"""
import json
import os
import random
import struct
import sys
import wave

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
GAME = os.path.join(ROOT, 'util', 'sources', 'facade')
OUT = os.path.join(ROOT, 'util', 'mod', 'llm', 'data', 'slots.json')
MS_PER_CODE = 70
COUNT = 72
MIN_CODES, MAX_CODES = 5, 110     # 110 is the longest record in the original files
SEP, DIALOG, END = 199998, 200005, 200007


def owner(name):
    p = os.path.join(GAME, name, '.mod-owned')
    if not os.path.isfile(p):
        sys.exit('build_slots: %s is not mod-owned; run util/own_sounds.ps1 first' % os.path.join(GAME, name))
    with open(p, encoding='utf-8-sig') as f:
        orig = f.readline().strip()
    return os.path.normpath(os.path.join(GAME, name, orig))     # absolute, or relative to the folder (installer)


def inside():
    """Stops when a folder that is written to is only a link to somewhere else, for example to the original game."""
    root = os.path.normcase(os.path.realpath(ROOT))
    for d in [os.path.join('Sounds', c, '%02d' % n) for c in ('grace', 'trip') for n in range(1, 11)] + [os.path.join('animation', c) for c in ('grace', 'trip')] + [os.path.dirname(OUT)]:
        d = os.path.join(GAME, d)          # OUT is absolute and stays as it is
        if os.path.isdir(d) and not os.path.normcase(os.path.realpath(d)).startswith(root + os.sep):
            sys.exit('build_slots: %s is a link to %s. Nothing was changed there; put a real folder in its place.' % (d, os.path.realpath(d)))


def recorded(anim_orig):
    """-> f(rel): was this file recorded in 2005? From the installer's list, else by looking into the original game."""
    try:
        with open(os.path.join(GAME, 'Sounds', '.recorded'), encoding='utf-8') as f:
            known = set(f.read().split())
        return lambda rel: rel in known
    except OSError:
        return lambda rel: os.path.isfile(os.path.join(anim_orig, '..', 'Sounds', rel))


def main():
    inside()
    owner('Sounds')
    anim_orig = owner('animation')
    has = recorded(anim_orig)
    result = {'soundsDir': os.path.join(GAME, 'Sounds').replace('\\', '/'), 'format': '22050 Hz mono s16le'}
    silence = {}
    for ch in ('grace', 'trip'):
        rng = random.Random('facade-' + ch)
        with open(os.path.join(anim_orig, ch, ch + 'Script.sbinary'), 'rb') as f:
            raw = f.read()
        toks = list(struct.unpack('<%di' % (len(raw) // 4), raw))
        recs, cur = [], []
        for t in toks:
            if t == SEP:
                recs.append(cur)
                cur = []
            else:
                cur.append(t)
        tail = cur
        pool, free = [], []
        for n, r in enumerate(recs):
            if len(r) < 12 or r[5] != DIALOG:
                continue
            i = r.index(0, 10)
            codes, wav = r[10:i], r[6]
            rel = '%s/%02d/%05d.wav' % (ch, wav // 500 + 1, wav + 1)
            if has(rel):
                if len(codes) >= 15:
                    pool.append([c for c in codes if 31 <= c <= 60])
            elif wav > 0 and wav // 500 + 1 <= 10 and os.path.isdir(os.path.join(GAME, 'Sounds', ch, '%02d' % (wav // 500 + 1))):
                free.append((n, wav, rel))
        seen, uniq = set(), []
        for f_ in free:
            if f_[1] not in seen:
                seen.add(f_[1])
                uniq.append(f_)
        if len(uniq) < COUNT + 1:
            sys.exit('build_slots: only %d free scripts for %s' % (len(uniq), ch))
        slots = []
        for k, (n, wav, rel) in enumerate(uniq[-COUNT:]):
            want = MIN_CODES + round((MAX_CODES - MIN_CODES) * k / (COUNT - 1))
            codes = []
            while len(codes) < want:
                codes += rng.choice(pool)
            codes = codes[:want]
            r = recs[n]
            sid = r[0]
            # the (time, 0) cue is when the engine counts the script as finished; only until then can a line be aborted
            recs[n] = r[:10] + codes + [0, want * MS_PER_CODE + 250, 0, -1, sid, -1, END]
            slots.append({'script': sid, 'file': rel, 'ms': want * MS_PER_CODE})
        # one extra slot that is always silent: pushing it cuts a line whose script the engine already counts as finished
        n, wav, rel = uniq[-COUNT - 1]
        r = recs[n]
        recs[n] = r[:10] + [57, 0, 100, 0, -1, r[0], -1, END]
        with wave.open(os.path.join(GAME, 'Sounds', rel), 'wb') as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(22050)
            w.writeframes(b'\0\0' * 2205)
        silence[ch] = r[0]
        out = []
        for r in recs:
            out += r + [SEP]
        out += tail
        dst = os.path.join(GAME, 'animation', ch, ch + 'Script.sbinary')
        with open(dst + '.tmp', 'wb') as f:
            f.write(struct.pack('<%di' % len(out), *out))
        os.replace(dst + '.tmp', dst)
        result[ch] = slots
        print('build_slots: %s: %d slots, %d-%d ms, from %d unrecorded scripts' % (ch, len(slots), slots[0]['ms'], slots[-1]['ms'], len(uniq)))
    result['silence'] = silence
    # for the Java side (no JSON parser there)
    with open(os.path.join(ROOT, 'util', 'mod', 'slots-silence.txt'), 'w') as f:
        f.write('%d %d\n' % (silence['grace'], silence['trip']))
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT + '.tmp', 'w', encoding='utf-8') as f:
        json.dump(result, f, indent=0)
    os.replace(OUT + '.tmp', OUT)
    print('build_slots: wrote ' + OUT)


if __name__ == '__main__':
    main()
