"""Puts the finished parts into one program: payload (our files), payload.json (their SHA-256), Facade-Remastered-Setup.exe, SHA256SUMS.txt.
Called by build.ps1. Everything that differs from build to build (times, random ids) is set to fixed values, so that the same sources and tools
give the same files.

  python util/make_release.py payload <built> <out>        payload.zip and payload.json from the sources and the folder <built>
  python util/make_release.py paths <installation>        are all files there that the launcher, the game and the AI helper open?
  python util/make_release.py fix <file.exe>               fixed values instead of time and random id in a compiled .NET program
  python util/make_release.py sums <folder>                SHA256SUMS.txt
"""
import glob
import gzip
import hashlib
import io
import json
import os
import re
import struct
import sys
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TEXT = ('.md', '.txt', '.json', '.jsonl', '.py', '.cmd')


def read(path):
    with open(path, 'rb') as f:
        return f.read()


def text(path):
    """Line ends as in the repository, whatever git made of them on this computer."""
    b = read(path)
    return b.replace(b'\r\n', b'\n') if path.lower().endswith(TEXT) else b


def files(built):
    """-> {'group/path in the installation': bytes}"""
    out = {}

    def add(group, to, path, crlf=False):
        if not os.path.isfile(path):
            sys.exit('make_release: missing ' + path)
        b = text(path)
        out[group + '/' + to] = b.replace(b'\n', b'\r\n') if crlf else b

    def tree(group, to, pattern):
        base = pattern.split('*')[0].rstrip('/\\')
        found = [p for p in sorted(glob.glob(os.path.join(ROOT, pattern), recursive=True)) if os.path.isfile(p) and '__pycache__' not in p]
        if not found:
            sys.exit('make_release: nothing at ' + pattern)
        for p in found:
            add(group, to + '/' + os.path.relpath(p, os.path.join(ROOT, base)).replace('\\', '/'), p)

    b = built.replace('\\', '/')
    llm = 'util/mod/llm/'
    add('core', 'Facade Remastered.exe', b + '/launcher.exe')
    add('core', 'util/mod/FacadeOverlayHelper.exe', b + '/overlay.exe')
    add('core', 'README.txt', os.path.join(ROOT, 'README.txt'), True)
    add('core', 'LICENSE.txt', os.path.join(ROOT, 'LICENSE'), True)
    add('core', 'THIRD-PARTY-NOTICES.txt', os.path.join(ROOT, 'THIRD-PARTY-NOTICES.md'), True)
    for p in sorted(glob.glob(b + '/java/facade/**/*.class', recursive=True)):
        add('core', 'util/mod/' + os.path.relpath(p, b + '/java').replace('\\', '/'), p)
    add('core', 'util/j2re1.4.2_06/classes/java/lang/StringBuilder.class', b + '/java/boot/java/lang/StringBuilder.class')
    add('core', 'util/build_slots.py', os.path.join(ROOT, 'util', 'build_slots.py'))
    add('core', llm + 'facade_llm.py', os.path.join(ROOT, 'src', 'llm', 'facade_llm.py'))
    tree('core', llm + 'facadellm', 'src/llm/facadellm/*.py')
    tree('core', llm + 'prompts', 'src/llm/prompts/*')
    tree('core', llm + 'data/story_cards', 'src/llm/data/story_cards/*.json')
    add('core', llm + 'data/story_cards/LICENSE.txt', os.path.join(ROOT, 'src', 'llm', 'data', 'story_cards', 'LICENSE.txt'))
    add('core', llm + 'data/local_models.json', os.path.join(ROOT, 'src', 'llm', 'data', 'local_models.json'))
    for n in ('build_corpus', 'class_consts', 'extract_constants', 'set_key'):
        add('core', llm + 'tools/' + n + '.py', os.path.join(ROOT, 'src', 'llm', 'tools', n + '.py'))
    tree('core', llm + 'voice', 'src/llm/voice/*.py')
    for kind in ('*.wav', '*.txt'):      # the speaker files for Qwen (.npz) are derived from Breeze clips: not passed on until that is clear
        tree('core', llm + 'voice/voices', 'src/llm/voice/voices/' + kind)
    add('picture', 'util/sources/facade/DINPUT8.dll', b + '/display/DINPUT8.dll')
    for p in sorted(glob.glob(b + '/runtime/*.dll')):
        add('runtime', llm + 'voice/venv/Scripts/' + os.path.basename(p), p)
    for name, group, to in (('breeze', 'breeze-engine', 'voice/breeze'), ('qwen-cuda', 'qwen-cuda', 'voice/bin'), ('qwen-cpu', 'qwen-cpu', 'voice/bin')):
        got = [p for p in sorted(glob.glob('%s/engines/%s/*' % (b, name))) if os.path.isfile(p)]
        if not got:
            print('make_release: WITHOUT ' + name)
        for p in got:
            add(group, llm + to + '/' + os.path.basename(p), p)
    return out


# ---------------------------------------------------------------------------------------------- is everything there that the programs open?
# made by the installer, from downloads or from the player's game
INSTALLER = ('util/setup/setup.exe', 'util/setup/installed.json', 'util/mod/llm/venv/Scripts/python.exe', 'util/mod/llm/venv/Scripts/pythonw.exe', 'util/mod/llm/voice/venv/Scripts/python.exe',
             'util/mod/llm/data/slots.json', 'util/mod/llm/data/datypes.json', 'util/mod/llm/data/lines.jsonl', 'util/mod/slots-silence.txt', 'util/mod/facademod.properties')
# made by the player, the launcher or the game; the programs do without them
LATER = ('util/mod/launcher.properties', 'util/mod/facademod.safe-mode', 'util/mod/facademod.debug', 'util/mod/debug-cmd.txt', 'util/mod/debug-cmd.done', 'util/mod/scripts', 'logs/last_context.json', 'logs/stageplays.json', 'logs/ollama-started.txt',
         'util/mod/llm/tmp/evening.json', 'util/mod/llm/tmp/evening.txt', 'util/mod/llm/tmp/recent_stories.json')
# only for developers: the launcher uses them when there is no util/setup/setup.exe
DEVELOPERS = ('util/build_display.ps1', 'util/build_helper.ps1', 'util/build_llm.ps1', 'util/build_mod.ps1', 'util/build_voice.ps1', 'util/own_sounds.ps1', 'src/llm/facadellm/config.py')
# parts that a build without voices, or an installation without them, does not have
VOICES = ('util/mod/llm/voice/breeze/breeze-server.exe', 'util/mod/llm/voice/bin/qwen.dll', 'util/mod/llm/voice/bin/cublas64_13.dll', 'util/mod/llm/voice/bin/cublasLt64_13.dll', 'util/mod/llm/voice/venv/Scripts/python.exe')
# programs of Windows and of others
FOREIGN = ('explorer.exe', 'cmd.exe', 'powershell.exe', 'icacls.exe', 'taskkill.exe', 'nvidia-smi.exe', 'claude.exe', 'ollama.exe', 'ollama app.exe', 'llama-server.exe', 'ggml-cuda.dll', 'notepad.exe', 'manifest.json', 'model_needs.json', 'settings.json')
KIND = re.compile(r'[\w-][\w. -]*\.(py|exe|dll|jsonl?|md|npz|txt|properties|onnx|bin|gguf|ps1)$', re.I)


def used():
    """-> [(path, where)]: every file that the sources name in a string. A path that starts with util/ counts from the installation, others from any folder."""
    out = []

    def add(path, src, line):
        path = re.sub(r'/+', '/', path.replace('\\', '/')).strip('/')
        base = path.rsplit('/', 1)[-1]
        if re.search(r'[%*{}<>"|:]', path) or base.lower() in FOREIGN:
            return
        if path.startswith('util/') and re.fullmatch(r'[\w ./+-]+', path) or KIND.fullmatch(base):
            out.append((path, '%s:%d' % (os.path.relpath(src, ROOT).replace('\\', '/'), line)))

    def lines(pattern):
        for p in sorted(glob.glob(os.path.join(ROOT, pattern))):
            for i, l in enumerate(text(p).decode('utf-8-sig').splitlines(), 1):
                yield p, i, l
    for p, i, l in lines('src/launcher/*.cs'):
        if 'DllImport' in l or l.lstrip().startswith('//') or os.path.basename(p) == 'Screens.cs':          # made-up data for the review pictures
            continue
        for m in re.finditer(r'@"([^"]*)"|"((?:[^"\\]|\\.)*)"', l.split(' // ')[0]):
            s = m.group(1) if m.group(1) is not None else m.group(2).replace('\\\\', '\\')
            if re.fullmatch(r'[\w .\\/+-]+', s) and not re.search(r'[a-z] [a-z]+ [a-z]', s):       # a name, not a sentence
                add(s, p, i)
    for p, i, l in lines('src/facade/*.java'):
        l = re.sub(r'^\s*(\*|//).*', '', l)
        for m in re.finditer(r'"[^"]*"(?:\s*\+\s*(?:sep|File\.separator)\s*\+\s*"[^"]*")*', l):
            parts = re.findall(r'"([^"]*)"', m.group(0))
            s = '/'.join(parts)
            if parts[0] == '..':               # from the folder the game runs in
                s = os.path.normpath('util/sources/facade/' + s).replace('\\', '/')
            if re.fullmatch(r'[\w ./+-]+', s) and ' ' not in s:
                add(s, p, i)
    for pattern in ('src/llm/facade_llm.py', 'src/llm/facadellm/*.py', 'src/llm/voice/*.py'):
        for p, i, l in lines(pattern):
            for m in re.finditer(r'"([\w-]+\.md)"', l):
                add(m.group(1), p, i)
            for m in re.finditer(r'os\.path\.join\(((?:[^()]|\([^()]*\))*)\)', l):
                t = re.search(r'((?:,\s*"[^"]*"\s*)+)$', m.group(1))
                if t:
                    add('/'.join(re.findall(r'"([^"]*)"', t.group(1))), p, i)
    return out


def missing(known):
    """Which of the used files are not among the known ones."""
    whole = {k.replace('\\', '/').lower() for k in known}
    whole |= {'/'.join(k.split('/')[:n]) for k in list(whole) for n in range(1, k.count('/') + 1)}      # the folders as well
    tails = {'/'.join(k.split('/')[n:]) for k in whole for n in range(k.count('/') + 1)}
    return sorted({'%s  (%s)' % (path, where) for path, where in used() if path.lower() not in (whole if path.startswith('util/') else tails)})


def downloads():
    with open(os.path.join(ROOT, 'src', 'setup', 'downloads.json'), encoding='utf-8') as f:
        j = json.load(f)
    return ['util/mod/llm/voice/models/' + d['url'].rsplit('/', 1)[1] for g in ('kokoro', 'qwen', 'qwenLarge', 'breeze') for d in j[g]]


def paths(folder):
    here = [os.path.relpath(os.path.join(d, n), folder) for d, _, fs in os.walk(folder) for n in fs]
    gone = missing(here + list(LATER + DEVELOPERS + VOICES) + downloads())
    for m in gone:
        print('missing: ' + m)
    print('paths: %d places in the sources, %d files missing in the installation' % (len(used()), len(gone)))
    sys.exit(1 if gone else 0)


MODEL = re.compile(r'\.(gguf|ggml|onnx|safetensors|pt|pth|ckpt|bin|h5|tflite|pb|mlmodel)$', re.I)
ENGINE = re.compile(r'^(breeze-engine|qwen-cuda|qwen-cpu)/.*/(breeze-server\.exe|qwen\.dll|ggml[\w-]*\.dll)$')
LARGE = 20 * 1000 * 1000


def models(f):
    """The installer never brings a model: the player has one already, or decides to download one. -> what looks like one."""
    bad = []
    for n in sorted(f):
        b = f[n]
        if MODEL.search(n):
            bad.append(n + ': a model file')
        elif b[:4] in (b'GGUF', b'lmgg', b'tjgg') or b[8:10] == b'{"' and struct.unpack_from('<Q', b)[0] < len(b) or b[:2] == b'PK' and b'/data.pkl' in b[:4096]:
            bad.append(n + ': a model by its content')
        elif len(b) > LARGE and not ENGINE.match(n):
            bad.append('%s: %.0f MB, and not one of the named programs' % (n, len(b) / 1e6))
    return bad


def payload(built, out):
    f = files(built)
    bad = models(f)
    if bad:
        sys.exit('make_release: no models in the installer:\n  ' + '\n  '.join(bad))
    with open(os.path.join(ROOT, 'src', 'setup', 'game-files.txt'), encoding='utf-8') as g:
        game = [l.rstrip('\n').split(' ', 2)[2] for l in g if l.count(' ') > 1]
    gone = missing([n.split('/', 1)[1] for n in f] + game + list(INSTALLER + LATER + DEVELOPERS + VOICES) + downloads())
    if gone:
        sys.exit('make_release: these files are used, but neither in the payload nor made by the installer:\n  ' + '\n  '.join(gone))
    os.makedirs(out, exist_ok=True)
    with zipfile.ZipFile(os.path.join(out, 'payload.zip'), 'w', zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        for name in sorted(f):
            i = zipfile.ZipInfo(name, (2026, 1, 1, 0, 0, 0))
            i.compress_type, i.create_system, i.external_attr = zipfile.ZIP_DEFLATED, 0, 0
            z.writestr(i, f[name])
    with open(os.path.join(out, 'payload.json'), 'w', encoding='utf-8', newline='\n') as j:
        json.dump({'files': [[n, hashlib.sha256(f[n]).hexdigest(), len(f[n])] for n in sorted(f)]}, j, separators=(',', ':'))
    b = io.BytesIO()
    with gzip.GzipFile('', 'wb', 9, b, mtime=0) as g:
        g.write(text(os.path.join(ROOT, 'src', 'setup', 'game-files.txt')))
    with open(os.path.join(out, 'game-files.gz'), 'wb') as g:
        g.write(b.getvalue())
    print('payload: %d files, %.1f MB, packed %.1f MB' % (len(f), sum(map(len, f.values())) / 1e6, os.path.getsize(os.path.join(out, 'payload.zip')) / 1e6))


def fix(path):
    """The C# compiler of Windows writes the time and a random module id into every program. Both become a value made from the content."""
    d = bytearray(read(path))
    pe = struct.unpack_from('<I', d, 0x3c)[0]
    opt = pe + 24
    dirs = opt + (96 if struct.unpack_from('<H', d, opt)[0] == 0x10b else 112)
    first = opt + struct.unpack_from('<H', d, pe + 20)[0]
    sections = [struct.unpack_from('<IIII', d, first + 40 * i + 8) for i in range(struct.unpack_from('<H', d, pe + 6)[0])]

    def at(rva):
        for size, va, raw, ptr in sections:
            if va <= rva < va + max(size, raw):
                return ptr + rva - va
        raise ValueError('bad address')
    clr = at(struct.unpack_from('<I', d, dirs + 14 * 8)[0])
    meta = at(struct.unpack_from('<I', d, clr + 8)[0])
    p = meta + 16 + struct.unpack_from('<I', d, meta + 12)[0]
    n = struct.unpack_from('<H', d, p + 2)[0]
    p += 4
    guid = None
    for _ in range(n):
        off = struct.unpack_from('<I', d, p)[0]
        end = d.index(0, p + 8)
        if d[p + 8:end] == b'#GUID':
            guid = meta + off
        p = p + 8 + (end - p - 8 + 4) // 4 * 4
    old = bytes(d[guid:guid + 16])
    a, b, c = struct.unpack_from('<IHH', old)
    name = ('%08X-%04X-%04X-%s-%s' % (a, b, c, old[8:10].hex().upper(), old[10:].hex().upper())).encode()
    struct.pack_into('<I', d, pe + 8, 0)
    struct.pack_into('<I', d, opt + 64, 0)
    d[guid:guid + 16] = bytes(16)
    spots = [m.start() for m in re.finditer(re.escape(name), bytes(d))]
    for s in spots:
        d[s:s + 36] = b'0' * 36
    new = hashlib.sha256(d).digest()[:16]
    a, b, c = struct.unpack_from('<IHH', new)
    d[guid:guid + 16] = new
    for s in spots:
        d[s:s + 36] = ('%08X-%04X-%04X-%s-%s' % (a, b, c, new[8:10].hex().upper(), new[10:].hex().upper())).encode()
    struct.pack_into('<I', d, pe + 8, 0x69558780)        # 2025-12-31 20:26:56, any fixed time will do
    with open(path, 'wb') as f:
        f.write(d)


def sums(folder):
    names = sorted(n for n in os.listdir(folder) if n != 'SHA256SUMS.txt')
    with open(os.path.join(folder, 'SHA256SUMS.txt'), 'w', encoding='ascii', newline='\n') as f:
        for n in names:
            f.write('%s  %s\n' % (hashlib.sha256(read(os.path.join(folder, n))).hexdigest(), n))
            print(n, '%.1f MB' % (os.path.getsize(os.path.join(folder, n)) / 1e6))


if __name__ == '__main__':
    {'payload': payload, 'paths': paths, 'fix': fix, 'sums': sums}[sys.argv[1]](*sys.argv[2:])
