"""Store the DeepSeek API key for Facade Remastered, encrypted by Windows for this user account.

    python set_key.py KEYFILE     reads the key from a file (first line), checks it with DeepSeek, stores it
    python set_key.py -           the same, from standard input
    python set_key.py --status    says whether a key is stored and works
    python set_key.py --forget    deletes the stored key
The key itself is never printed.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from facadellm import cloud


def main():
    a = sys.argv[1] if len(sys.argv) > 1 else "--status"
    if a == "--forget":
        if os.path.exists(cloud.key_file()):
            os.remove(cloud.key_file())
        print("forgotten")
        return 0
    if a == "--status":
        k = cloud.load_key()
        ok, why = cloud.check_key(k)[:2] if k else (False, "no key is stored")
        print(why)
        return 0 if ok else 1
    if a == "-":
        text = sys.stdin.read()
    else:
        with open(a, encoding="utf-8-sig") as f:
            text = f.read()
    k = (text.strip().splitlines() or [""])[0].strip()
    ok, why = cloud.check_key(k)[:2]
    if not ok:
        print("not stored: " + why)
        return 1
    cloud.save_key(k)
    print("stored; " + why)
    return 0


if __name__ == "__main__":
    sys.exit(main())
