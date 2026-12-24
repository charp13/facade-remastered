"""Writes src/setup/downloads.json: every file the installer fetches, with address, size and SHA-256.

Run it by hand when a version changes, look at the difference, test, commit. The installer never looks for newer versions by itself.
Needs any Python 3 with pip (only to ask PyPI which files belong together; nothing is installed).

  python util/pin_downloads.py
"""
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, 'src', 'setup', 'downloads.json')
PY = '3.13.17'
CUDA = '13.0.2'
AI = ['anthropic==2.20.0', 'numpy==2.5.5', 'pywin32==311']
VOICE = ['numpy==2.5.5']        # Microsoft's C++ runtime comes with the installer, from the Visual Studio of whoever builds it
KOKORO = ['onnxruntime==1.32.0', 'kokoro-onnx==0.6.1', 'phonemizer==3.6.0', 'espeakng-loader==0.2.4']


def get(url):
    with urllib.request.urlopen(urllib.request.Request(url, headers={'User-Agent': 'pin-downloads'}), timeout=60) as r:
        return r.read()


def wheels(reqs, have=()):
    with tempfile.TemporaryDirectory() as t:
        rep = os.path.join(t, 'r.json')
        subprocess.run([sys.executable, '-m', 'pip', 'install', '-q', '--disable-pip-version-check', '--dry-run', '--ignore-installed', '--report', rep,
                        '--python-version', PY[:4], '--platform', 'win_amd64', '--only-binary=:all:', '--target', t, *reqs], check=True)
        with open(rep, encoding='utf-8') as f:
            items = json.load(f)['install']
    out = []
    for i in items:
        m, d = i['metadata'], i['download_info']
        name = d['url'].rsplit('/', 1)[1]
        if any(name == h['url'].rsplit('/', 1)[1] for h in have):
            continue
        info = json.loads(get('https://pypi.org/pypi/%s/%s/json' % (m['name'], m['version'])))
        u = next(u for u in info['urls'] if u['filename'] == name)
        assert u['digests']['sha256'] == d['archive_info']['hashes']['sha256'], name
        out.append({'url': u['url'], 'size': u['size'], 'sha256': u['digests']['sha256']})
    return sorted(out, key=lambda x: x['url'].rsplit('/', 1)[1].lower())


def nvidia():
    base = 'https://developer.download.nvidia.com/compute/cuda/redist'
    man = json.loads(get('%s/redistrib_%s.json' % (base, CUDA)))
    w = man['libcublas']['windows-x86_64']          # cudart64_13.dll is not needed: the engines have the runtime linked in
    return [{'url': base + '/' + w['relative_path'], 'size': int(w['size']), 'sha256': w['sha256']}]


def main():
    # the models are pinned in util/build_voice.ps1 (one place for both ways of installing)
    with open(os.path.join(ROOT, 'util', 'build_voice.ps1'), encoding='utf-8') as f:
        ps = f.read()
    var = dict(re.findall(r"\$(hfb|hf|ko) = '([^']+)'", ps))
    model = {}
    for name, v, file, size, sha in re.findall(r"@\('([^']+)',\s*\"\$(\w+)/([^\"]+)\",\s*(\d+),\s*'([0-9a-f]{64})'\)", ps):
        model[name] = {'url': var[v] + '/' + file, 'size': int(size), 'sha256': sha}
    emb = get('https://www.python.org/ftp/python/%s/python-%s-embed-amd64.zip' % (PY, PY))
    python = {'url': 'https://www.python.org/ftp/python/%s/python-%s-embed-amd64.zip' % (PY, PY), 'size': len(emb), 'sha256': hashlib.sha256(emb).hexdigest()}
    ai, voice = wheels(AI), wheels(VOICE)
    d = {
        'python': PY, 'cudaVersion': CUDA,
        'aiPython': [python] + ai,
        'voicePython': [python] + voice,
        'kokoroPython': wheels(VOICE + KOKORO, voice),
        'cuda': nvidia(),
        'breeze': [model['breeze-tts-2-q8_0.gguf']],
        'qwen': [model['qwen-tokenizer-12hz-Q8_0.gguf'], model['qwen-talker-0.6b-base-Q4_K_M.gguf']],
        'qwenLarge': [model['qwen-talker-1.7b-base-Q4_K_M.gguf']],
        'kokoro': [model['kokoro-v1.0.onnx'], model['voices-v1.0.bin']],
    }
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, 'w', encoding='utf-8', newline='\n') as f:
        f.write('{\n' + ',\n'.join(' %s: %s' % (json.dumps(k), json.dumps(v) if not isinstance(v, list) else '[\n  ' + ',\n  '.join(json.dumps(x) for x in v) + '\n ]') for k, v in d.items()) + '\n}\n')
    for k, v in d.items():
        if isinstance(v, list):
            print('%-13s %2d files %7.1f MB' % (k, len(v), sum(x['size'] for x in v) / 1e6))


if __name__ == '__main__':
    main()
