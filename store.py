"""The EMF app store: its list of apps, and unpacking one. No badge imports."""

import binascii
import gc
import io
import json

import deflate

INDEX = "https://apps.badge.emfcamp.org/v1/apps"
BIGGEST = 1500000  # bytes to download at most: it is held in memory
ELSEWHERE = ("Background", "Pattern")  # the store doesn't put these in /apps
DAMAGED = "The download is damaged"


def fetch(get, url):
    """Download into memory. Yields the bytes as they come, and returns them all.

    It tries twice: now and then the network lets one request down."""
    for last in (False, True):
        try:
            return (yield from fetch_once(get, url))
        except OSError:
            if last:
                raise ValueError("Store not answering")
        yield None  # it may have taken a while: time for the screen, and for F


def fetch_once(get, url):
    raw = get(url)
    data = bytearray()
    try:
        while True:
            got = raw.read(4096)
            if not got:
                return data
            data.extend(got)
            if len(data) > BIGGEST:
                raise ValueError("Too big to download")
            yield len(got)
    finally:
        raw.close()


def index(data, wanted):
    """{folder: {name, version, url, hash, manifest}} of the wanted folders that are in the store."""
    try:
        items = json.loads(data)["items"]
    except (ValueError, KeyError, TypeError):
        raise ValueError("The store's list is damaged")
    out = {}
    for item in items:
        try:
            folder = (item["id"]["owner"] + "_" + item["id"]["title"]).replace("-", "_")
            if folder not in wanted:
                continue
            manifest = item["manifest"]
            kind = manifest["app"].get("category")
            if (kind[0] if isinstance(kind, list) and kind else kind) in ELSEWHERE:
                continue
            out[folder] = {"name": manifest["app"]["name"], "version": str(manifest["metadata"]["version"]),
                           "url": item["tarballUrl"], "hash": item["id"]["releaseHash"], "manifest": manifest}
        except (KeyError, TypeError, AttributeError):
            pass  # one bad entry is no reason to lose the rest
    return out


def numbers(version):
    """1.10 and v1.10.0 as something to compare, or None."""
    try:
        got = [int(n) for n in version.lstrip("vV").split(".")]
    except ValueError:
        return None
    while got and not got[-1]:
        got.pop()
    return got


def newer(there, here):
    """Whether the store's version is newer than the one here. If they can't be compared, any other is."""
    a, b = numbers(there), numbers(here)
    if a is None or b is None:
        return there != here
    return a > b


# ---- the .tar.gz ---------------------------------------------------------

def text(field):
    return bytes(field).split(b"\0", 1)[0].decode()


def extra(data):
    """What a pax header says: lines of "<length> key=value"."""
    out = {}
    while data:
        n = int(data.split(b" ", 1)[0])
        if n < 5:
            raise ValueError
        k, v = data[:n].split(b" ", 1)[1].rstrip(b"\n").split(b"=", 1)
        out[k.decode()] = v.decode()
        data = data[n:]
    return out


def members(data, ends=None):
    """(path, size, pieces) of each file, less the folder that they are all in. Take all the pieces."""
    f = deflate.DeflateIO(io.BytesIO(data), deflate.GZIP)
    crc = total = 0

    def read(n):
        nonlocal crc, total
        got = b""
        while len(got) < n:
            more = f.read(n - len(got))
            if not more:
                raise ValueError
            got = got + more if got else more
        crc = binascii.crc32(got, crc)
        total += n
        return got

    def pieces(size):
        for at in range(0, size, 4096):
            yield read(min(4096, size - at))
        if size % 512:
            read(512 - size % 512)

    name = None
    while True:
        head = read(512)
        if not head[0]:
            break
        size = int(text(head[124:136]).strip() or "0", 8)
        kind = head[156:157]
        if kind in b"xgL" and kind != b"":
            if size > 65536:
                raise ValueError
            more = b"".join(pieces(size))
            if kind == b"L":
                name = text(more)
            elif kind == b"x":
                name = extra(more).get("path", name)
            elif ends is not None:
                ends["comment"] = extra(more).get("comment")
            continue
        if name is None:
            name = text(head[:100])
            before = text(head[345:500]) if head[257:262] == b"ustar" else ""
            if before:
                name = before + "/" + name
        path, name = name, None
        if kind in (b"0", b"\0"):
            parts = path.split("/")[1:]
            if not parts or [p for p in parts if p in ("", ".", "..")]:
                raise ValueError
            yield "/".join(parts), size, pieces(size)
        else:  # a folder, or something that the badge doesn't have
            for _ in pieces(size):
                pass
    while True:  # the rest is empty, but it counts for the check
        more = f.read(4096)
        if not more:
            break
        crc = binascii.crc32(more, crc)
        total += len(more)
    if crc & 0xffffffff != int.from_bytes(data[-8:-4], "little") or total != int.from_bytes(data[-4:], "little"):
        raise ValueError


def look(data, release):
    """{path: [size, crc]} of all in it, once it is known to be whole and the release it should be."""
    out, ends = {}, {}
    gc.collect()
    try:
        for path, size, pieces in members(data, ends):
            crc = 0
            for piece in pieces:
                crc = binascii.crc32(piece, crc)
            out[path] = [size, crc & 0xffffffff]
    except (OSError, ValueError, EOFError, IndexError):  # UnicodeError is a ValueError
        raise ValueError(DAMAGED)
    # git writes the commit in it. For a Codeberg app the store gives a tag instead, which can't be compared
    if len(release) == 40 and ends.get("comment", release) != release:
        raise ValueError("Wrong version received")
    if "app.py" not in out and "app.mpy" not in out:
        raise ValueError("No app in the download")
    return out
