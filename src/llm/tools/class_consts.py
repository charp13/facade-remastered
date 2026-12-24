"""Reads the `static final int` constants of a compiled Java class: names and values, in the order of the file.

Used by build_corpus.py (names of the dialogue scripts) and extract_constants.py. Only the table of fields is looked at; no
Java tools are needed.
"""
import os
import struct


def read_int_constants(classes, name):
    """-> [(name, value), ...] of all public static final int fields of the class `name` ("a.b.C") below folder `classes`."""
    with open(os.path.join(classes, *name.split(".")) + ".class", "rb") as f:
        d = f.read()
    if d[:4] != b"\xca\xfe\xba\xbe":
        raise ValueError("not a class file: " + name)
    n, p, i = struct.unpack_from(">H", d, 8)[0], 10, 1
    pool = [None] * n
    while i < n:
        t = d[p]
        if t == 1:
            k = struct.unpack_from(">H", d, p + 1)[0]
            pool[i] = d[p + 3:p + 3 + k].decode("utf-8", "replace")
            p += 3 + k
        elif t == 3:
            pool[i] = struct.unpack_from(">i", d, p + 1)[0]
            p += 5
        elif t in (5, 6):
            p += 9
            i += 1
        elif t in (7, 8, 16):
            p += 3
        elif t == 15:
            p += 4
        else:
            p += 5
        i += 1
    p += 6                                                      # access, this class, parent
    p += 2 + 2 * struct.unpack_from(">H", d, p)[0]              # interfaces
    count = struct.unpack_from(">H", d, p)[0]
    p += 2
    out = []
    for _ in range(count):
        access, field, kind, attrs = struct.unpack_from(">4H", d, p)
        p += 8
        value = None
        for _ in range(attrs):
            attr, size = struct.unpack_from(">HI", d, p)
            if pool[attr] == "ConstantValue":
                value = pool[struct.unpack_from(">H", d, p + 6)[0]]
            p += 6 + size
        if access & 0x19 == 0x19 and pool[kind] == "I" and value is not None:   # public static final
            out.append((pool[field], value))
    return out
