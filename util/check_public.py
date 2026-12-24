"""Stops a build when something is in the folder that must not be published: private data, keys, files or dialogue of the game, unexpected files.

  python util/check_public.py <folder> [--author] [--built <payload.zip> <setup.exe> ...] [--lines <lines.jsonl>]

Always: folders like C:\\Users\\<name>, e-mail addresses, keys, files of the game.
--author for whoever publishes: also the bare name of the user and of the computer, anywhere. Not the default, because Will, Mark and Grace are
         ordinary words here.
--built  looks into finished files as well.
--lines  the game's dialogue, decoded on your own computer (util/mod/llm/data/lines.jsonl of an installation): no 6 words in a row may be the same.
"""
import hashlib
import json
import os
import re
import socket
import sys
import zipfile

KINDS = {'.java', '.cs', '.c', '.def', '.rc', '.xaml', '.manifest', '.svg', '.ico', '.py', '.ps1', '.cmd', '.md', '.txt', '.json', '.jsonl', '.yml', '.wav', '.npz', '.png', ''}
BIG = {'src/setup/game-files.txt': 900000}
LIMIT = 600000
MAIL_OK = ('example.com', 'example.org', 'noreply.github.com', 'breeze.blue', 'gmail.com>', 'breezeblue.ai')
KEYS = [r'sk-(?!ant-mock)(?=[A-Za-z_-]{0,40}\d)[A-Za-z0-9_-]{20,}', r'(?<![A-Za-z0-9])sk_[A-Za-z0-9]{24,}', r'gh[pousr]_[A-Za-z0-9]{20,}', r'github_pat_[A-Za-z0-9_]{20,}', r'AIza[A-Za-z0-9_-]{30,}', r'AQAAANCMnd8BFdERjHoA[w]E', r'hf_[A-Za-z0-9]{20,}', r'AKIA[0-9A-Z]{16}', r'-----BEGIN [A-Z ]*PRIVATE KEY', r'xox[baprs]-[A-Za-z0-9-]{10,}', r'eyJ[A-Za-z0-9_-]{20,}\.[A-Za-z0-9_-]{20,}']
HOME_NET = r'(?<![\d.])(?:192\.168|10\.\d{1,3}|172\.(?:1[6-9]|2\d|3[01]))\.\d{1,3}\.\d{1,3}(?![\d.])'
PEOPLE = {'user', 'username', 'public', 'default', 'alex', 'josh', 'you', 'name', 'me'}        # names in examples


def names():
    """Name of whoever builds this and of their computer: neither may be in a published file."""
    out = {os.environ.get('USERNAME', ''), os.path.basename(os.path.expanduser('~')), os.environ.get('COMPUTERNAME', ''), socket.gethostname()}
    return sorted(n for n in out if len(n) > 3 and n.lower() not in ('admin', 'user', 'runner', 'runneradmin', 'administrator'))


def words(s):
    return re.findall(r"[a-z0-9]+(?:'[a-z]+)?", s.lower().replace('\u2019', "'"))


def main():
    a = sys.argv[1:]
    root = os.path.abspath(a.pop(0))
    built, lines, mode, author = [], None, None, '--author' in a
    for x in a:
        if x.startswith('--'):
            mode = x
        elif mode == '--built':
            built.append(x)
        elif mode == '--lines':
            lines = x
    bad = []
    with open(os.path.join(root, 'src', 'setup', 'game-files.txt'), encoding='utf-8') as f:
        game = {l.split(' ', 1)[0] for l in f} - {'-'}
    with open(os.path.join(root, 'src', 'setup', 'patches.json'), encoding='utf-8') as f:
        p = json.load(f)
    game |= {p['engine']['after']} | {c['after'] for c in p['classes']} | set(p['made'].values())
    me = [n.lower() for n in names()]
    own = [s % n for n in me for s in ('\\users\\%s', '/users/%s', '\\users\\\\%s')]        # a folder of the builder, in any spelling
    hide = (me if author else []) + own
    grams = {}
    if lines:
        with open(lines, encoding='utf-8') as f:
            for l in f:
                w = words(json.loads(l)['text'])
                for i in range(len(w) - 5):
                    grams[tuple(w[i:i + 6])] = 1
    count = 0
    for d, ds, fs in os.walk(root):
        rel = os.path.relpath(d, root).replace('\\', '/')
        ds[:] = [x for x in ds if not (rel == '.' and x in ('.git', 'build', 'release'))]
        for n in ds:
            if n == '__pycache__':
                ds.remove(n)          # not published (.gitignore), made by running this very check
        for n in fs:
            r = (rel + '/' + n).lstrip('./') if rel != '.' else n
            path = os.path.join(d, n)
            count += 1
            with open(path, 'rb') as f:
                b = f.read()
            ext = os.path.splitext(n)[1].lower()
            if ext not in KINDS and n not in ('.gitignore', '.gitattributes'):
                bad.append('%s: this kind of file does not belong here' % r)
            if ext in ('.wav', '.npz') and not r.startswith('src/llm/voice/voices/'):
                bad.append('%s: sound outside of src/llm/voice/voices' % r)
            if len(b) > BIG.get(r, LIMIT):
                bad.append('%s: unexpectedly large (%d bytes)' % (r, len(b)))
            if hashlib.sha256(b).hexdigest() in game:
                bad.append('%s: a file of the game' % r)
            if ext in ('.wav', '.npz', '.ico', '.png'):
                for m in hide:
                    if m.encode() in b.lower() or m.encode('utf-16-le') in b.lower():
                        bad.append('%s: contains the name of the builder' % r)
                continue
            try:
                t = b.decode('utf-8-sig')
            except UnicodeDecodeError:
                bad.append('%s: not UTF-8' % r)
                continue
            for i, l in enumerate(t.splitlines(), 1):
                low = l.lower()
                for m in me if author else []:
                    if re.search(r'(?<![a-z])' + re.escape(m) + r'(?![a-z])', low):
                        bad.append('%s:%d: the name of the builder or of the computer' % (r, i))
                for m in re.finditer(r'[\\/]users[\\/]+([^\\/"\'<>%\s]+)', low):
                    if m.group(1) not in PEOPLE or m.group(1) in me and m.group(1) not in ('user', 'username', 'public', 'default'):
                        bad.append('%s:%d: a personal folder' % (r, i))
                for k in KEYS:
                    if re.search(k, l):
                        bad.append('%s:%d: looks like a key' % (r, i))
                if re.search(HOME_NET, l):
                    bad.append('%s:%d: an address in a home network' % (r, i))
                for m in re.findall(r'[\w.+-]+@[\w-]+\.[\w.-]+', l):
                    if not m.lower().endswith(MAIL_OK) and not r.startswith('THIRD-PARTY'):
                        bad.append('%s:%d: an e-mail address' % (r, i))
            if grams and not r.startswith(('LICENSE', 'THIRD-PARTY', 'src/setup/')):
                w, seen = words(t), set()
                for i in range(len(w) - 5):
                    g = tuple(w[i:i + 6])
                    if g in grams and g not in seen:
                        seen.add(g)
                        bad.append('%s: "%s" is also a line of the game' % (r, ' '.join(g)))
    for x in built:
        entries = []
        if x.lower().endswith('.zip'):
            with zipfile.ZipFile(x) as z:
                entries = [(i.filename, z.read(i)) for i in z.infolist()]
        else:
            with open(x, 'rb') as f:
                entries = [(os.path.basename(x), f.read())]
        for n, b in entries:
            count += 1
            low = b.lower()
            if hashlib.sha256(b).hexdigest() in game:
                bad.append('%s: a file of the game' % n)
            for m in hide:
                if m.encode() in low or m.encode('utf-16-le') in low:
                    bad.append('%s: contains the name of the builder or of the computer' % n)
                    break
            for t in (b, b.replace(b'\0', b'')) if len(b) < 4000000 else ():          # also as Windows' two bytes per letter
                if any(re.search(k.encode(), t) for k in KEYS):
                    bad.append('%s: looks like a key' % n)
                    break
    for l in bad:
        print('NOT TO BE PUBLISHED  ' + l)
    print('check_public: %d files, %s' % (count, 'nothing found' if not bad else '%d problems' % len(bad)))
    sys.exit(1 if bad else 0)


if __name__ == '__main__':
    main()
