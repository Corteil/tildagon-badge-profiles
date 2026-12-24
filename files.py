"""Files and folders: what badge.py needs that os doesn't have. No badge imports."""

import json
import os

ENOENT = 2
CHUNK = 4096


def exists(path):
    try:
        os.stat(path)
        return True
    except OSError as e:
        if e.args[0] != ENOENT:
            raise
        return False


def is_folder(path):
    return bool(os.stat(path)[0] & 0x4000)


def make(path):
    if not exists(path):
        os.mkdir(path)


def folders(path):
    if not exists(path):
        return []
    return sorted(n for n in os.listdir(path) if n[0] != "." and n != "__pycache__" and is_folder(path + "/" + n))


def read(path, otherwise=None):
    """A JSON file. One that is there but makes no sense is an error, so that it isn't written over."""
    if not exists(path):
        return otherwise
    with open(path) as f:
        try:
            return json.load(f)
        except ValueError:
            raise ValueError(path.rsplit("/", 1)[-1] + " is damaged")


def write(path, what):
    """All of it or none: a new file, then renamed over the old one."""
    with open(path + ".new", "w") as f:
        json.dump(what, f)
    os.rename(path + ".new", path)


def remove(path):
    """A folder and all in it, if it is there."""
    if not exists(path):
        return
    for n in os.listdir(path):
        p = path + "/" + n
        if is_folder(p):
            remove(p)
        else:
            os.remove(p)
    os.rmdir(path)


def size(path, block):
    """(bytes of the files, room they take on a disk with blocks that big)"""
    total, room = 0, 2 * block  # LittleFS takes two blocks for a folder
    for n in os.listdir(path):
        p = path + "/" + n
        s = os.stat(p)
        if s[0] & 0x4000:
            a, b = size(p, block)
        else:
            a, b = s[6], -(-s[6] // block) * block
        total += a
        room += b
    return total, room


def disk(path):
    """(block size, bytes free)"""
    s = os.statvfs(path)
    return s[1], s[1] * s[3]


def copy(a, b):
    """Copy a folder, reading each file back to compare. Yields the bytes done, now and then."""
    os.mkdir(b)
    for n in sorted(os.listdir(a)):
        x, y = a + "/" + n, b + "/" + n
        if is_folder(x):
            yield from copy(x, y)
            continue
        with open(x, "rb") as f, open(y, "wb") as g:
            while True:
                got = f.read(CHUNK)
                if not got:
                    break
                g.write(got)
                yield len(got)
        if not same_file(x, y):
            raise OSError("%s was not copied well" % n)
        yield 0


def same_file(a, b):
    with open(a, "rb") as f, open(b, "rb") as g:
        while True:
            x = f.read(CHUNK)
            if x != g.read(CHUNK):
                return False
            if not x:
                return True


def same(a, b):
    """Whether two folders have the same in them."""
    names = sorted(os.listdir(a))
    if names != sorted(os.listdir(b)):
        return False
    for n in names:
        x, y = a + "/" + n, b + "/" + n
        if is_folder(x) != is_folder(y) or not (same if is_folder(x) else same_file)(x, y):
            return False
    return True
