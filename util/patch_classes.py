"""Points single names in the game's own Java classes at the mod's classes (list: src/setup/patches.json, "classes").

Reads util/classes (the game's originals, never changed) and writes util/mod (first on the class path). Two kinds:
  "class": [old, new]                 the one constant that names class `old` names `new` instead
  "call":  [class, method, type, new] the one call to class.method is made to `new`.method instead
Each only adds an entry or two at the end of the class's table of names; no code changes. Every file has a SHA-256 before and
after: anything unexpected is refused. The installer does the same in C# (src/setup/Patches.cs).

  python util/patch_classes.py            write all
  python util/patch_classes.py --check    only check the files in util/mod
  python util/patch_classes.py --hashes   print the SHA-256 of the results (for a new entry in patches.json)
"""
import hashlib
import json
import os
import struct
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def pool(data):
    """-> ([None, (tag, offset, value), ...], end offset)"""
    if data[:4] != b'\xca\xfe\xba\xbe':
        raise ValueError('not a class file')
    n, p, i = struct.unpack_from('>H', data, 8)[0], 10, 1
    out = [None] * n
    while i < n:
        t = data[p]
        if t == 1:
            k = struct.unpack_from('>H', data, p + 1)[0]
            out[i] = (t, p, bytes(data[p + 3:p + 3 + k]))
            p += 3 + k
        elif t in (7, 8):
            out[i] = (t, p, struct.unpack_from('>H', data, p + 1)[0])
            p += 3
        elif t in (3, 4, 9, 10, 11, 12):
            out[i] = (t, p, struct.unpack_from('>HH', data, p + 1))
            p += 5
        elif t in (5, 6):
            out[i] = (t, p, None)
            p += 9
            i += 1
        else:
            raise ValueError('unknown constant %d' % t)
        i += 1
    return out, p


def one(hits, what):
    if len(hits) != 1:
        raise ValueError('%d places instead of one for %s' % (len(hits), what))
    return hits[0]


def patch(data, spec):
    c, end = pool(data)
    n = len(c)
    out = bytearray(data)

    def name(i):
        return c[c[i][2]][2].decode('ascii', 'replace')
    if 'class' in spec:
        old, new = spec['class']
        at = one([e for e in c if e and e[0] == 7 and c[e[2]][2] == old.encode()], old)
        add = [new]
        struct.pack_into('>H', out, at[1] + 1, n)
    else:
        cls, meth, typ, new = spec['call']
        hits = []
        for e in c:
            if e and e[0] == 10 and name(e[2][0]) == cls:
                nt = c[e[2][1]][2]
                if (c[nt[0]][2], c[nt[1]][2]) == (meth.encode(), typ.encode()):
                    hits.append(e)
        at = one(hits, cls + '.' + meth)
        add = [new, n]
        struct.pack_into('>H', out, at[1] + 1, n + 1)
    extra = b''.join(b'\7' + struct.pack('>H', a) if isinstance(a, int) else b'\1' + struct.pack('>H', len(a)) + a.encode() for a in add)
    out[end:end] = extra
    struct.pack_into('>H', out, 8, n + len(add))
    return bytes(out)


def main():
    with open(os.path.join(ROOT, 'src', 'setup', 'patches.json'), encoding='utf-8') as f:
        specs = json.load(f)['classes']
    bad = 0
    for s in specs:
        src, dst = (os.path.join(ROOT, *s[k].split('/')) for k in ('in', 'out'))
        with open(src, 'rb') as f:
            data = f.read()
        if hashlib.sha256(data).hexdigest() != s['before']:
            sys.exit('patch_classes: %s is not the original file' % src)
        res = patch(data, s)
        h = hashlib.sha256(res).hexdigest()
        if '--hashes' in sys.argv:
            print(h, s['out'])
            continue
        if h != s['after']:
            sys.exit('patch_classes: unexpected result for ' + s['out'])
        if '--check' in sys.argv:
            ok = os.path.isfile(dst) and open(dst, 'rb').read() == res
            bad += not ok
            print('ok     ' if ok else 'WRONG  ', s['out'])
            continue
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        with open(dst + '.tmp', 'wb') as f:
            f.write(res)
        os.replace(dst + '.tmp', dst)
        print('patch_classes: ' + s['out'])
    sys.exit(1 if bad else 0)


if __name__ == '__main__':
    main()
