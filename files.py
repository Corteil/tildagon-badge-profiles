"""Files and folders: what badge.py needs that os doesn't have. No badge imports."""

import binascii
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


def inside(path):
    """[(name, whether it is a folder, size)]. A stat of each would take the badge a tenth of a second."""
    if hasattr(os, "ilistdir"):
        # Not every kind of disk gives the size
        return [(e[0], bool(e[1] & 0x4000), e[3] if len(e) > 3 else os.stat(path + "/" + e[0])[6])
                for e in os.ilistdir(path or "/")]
    got = [(n, os.stat(path + "/" + n)) for n in os.listdir(path or "/")]
    return [(n, bool(s[0] & 0x4000), s[6]) for n, s in got]


def make(path):
    if not exists(path):
        os.mkdir(path)


def folders(path):
    if not exists(path):
        return []
    return sorted(n for n, folder, _ in inside(path) if folder and n[0] != "." and n != "__pycache__")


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
    for n, folder, there in inside(path):
        if folder:
            a, b = size(path + "/" + n, block)
        else:
            a, b = there, -(-there // block) * block
        total += a
        room += b
    return total, room


def disk(path):
    """(block size, bytes free)"""
    s = os.statvfs(path)
    return s[1], s[1] * s[3]


def folders_in(path, skip=()):
    """How many folders are in path, at any depth. skip: other disks, that only show up there."""
    n = 0
    for name, folder, _ in inside(path):
        p = path + "/" + name
        if folder and p not in skip:
            n += 1 + folders_in(p, skip)
    return n


def copy(a, b):
    """Copy a folder, reading each file back to compare. Yields the bytes done, now and then."""
    os.mkdir(b)
    for n in sorted(os.listdir(a)):
        x, y = a + "/" + n, b + "/" + n
        if is_folder(x):
            yield from copy(x, y)
            continue
        yield from copy_file(x, y)


def copy_file(x, y):
    with open(x, "rb") as f, open(y, "wb") as g:
        while True:
            got = f.read(CHUNK)
            if not got:
                break
            g.write(got)
            yield len(got)
    if not same_file(x, y):
        raise OSError("%s was not copied well" % x.rsplit("/", 1)[-1])
    yield 0


def crc(path):
    got = 0
    with open(path, "rb") as f:
        while True:
            piece = f.read(CHUNK)
            if not piece:
                return got & 0xffffffff
            got = binascii.crc32(piece, got)


def walk(path, under=""):
    """Every file in a folder, as paths from there. A folder with nothing in it is "its/path/"."""
    names = sorted(e for e in inside(path) if e[0] != "__pycache__")
    if under and not names:
        yield under
    for n, folder, _ in names:
        if folder:
            yield from walk(path + "/" + n, under + n + "/")
        else:
            yield under + n


def folder_for(path, file):
    """Make the folders in path that a file needs."""
    for part in file.split("/")[:-1]:
        path += "/" + part
        make(path)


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
