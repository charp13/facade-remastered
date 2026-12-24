"""Writes src/setup/game-files.txt from an unmodified, installed copy of Facade 1.1: SHA-256, size and path of every file the mod needs.

Only facts about the files go into the list, nothing of their content. The spoken lines (Sounds/grace, Sounds/trip) get "-" instead of a hash:
the game's setup unpacks them on every computer anew.

  python util/make_game_list.py "C:/Program Files (x86)/Facade"
"""
import hashlib
import os
import re
import sys

root = sys.argv[1]
out = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'src', 'setup', 'game-files.txt')
packed = 0
lines = []
for d, ds, fs in os.walk(os.path.join(root, 'util')):
    ds.sort()
    for f in sorted(fs):
        p = os.path.join(d, f)
        rel = os.path.relpath(p, root)
        if f.lower().endswith(('.lnk', '.spk')) or f.lower().startswith(('speex', 'dummy')) or f.lower() == 'thumbs.db' or '\\eventlogs\\' in rel:
            continue
        if re.match(r'util\\sources\\facade\\Sounds\\(grace|trip)\\\d\d\\\d{5}\.wav$', rel):
            h = '-'
        else:
            with open(p, 'rb') as s:
                h = hashlib.sha256(s.read()).hexdigest()
        lines.append('%s %d %s\n' % (h, os.path.getsize(p), rel))
with open(out, 'w', encoding='utf-8', newline='\n') as f:
    f.writelines(lines)
print(len(lines), 'files,', sum(l.startswith('-') for l in lines), 'of them speech')
