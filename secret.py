"""Something locked with a passphrase, to keep on a card. No badge imports.

The passphrase is stretched with PBKDF2 (HMAC-SHA256), what is in it is encrypted with AES-256 in CBC
mode, and all of it is signed with HMAC-SHA256, which also shows a wrong passphrase. The passphrase isn't
kept anywhere: without it there is no way back, and a short one can be guessed by a computer.
"""

import binascii
import hashlib
import json
import os

ROUNDS = 40000  # about 10 s on the badge
STEP = 100      # rounds between two looks at the screen
SHORTEST = 8
CBC = 2


def sha(data):
    return hashlib.sha256(data).digest()


def pads(key):
    if len(key) > 64:
        key = sha(key)
    key = key + bytes(64 - len(key))
    return bytes(b ^ 0x36 for b in key), bytes(b ^ 0x5c for b in key)


def hmac(key, data):
    a, b = pads(key)
    return sha(b + sha(a + data))


def quick(a, b, u):
    """fast.py's way of doing the rounds, or None if there is none here, or it isn't right."""
    try:
        from .fast import Rounds
        r = Rounds(a, b, u)
        r.go(1)
        if r.last() == sha(b + sha(a + u)):
            return Rounds(a, b, u)
    except ImportError:  # a computer
        pass
    return None


def stretch(words, salt, rounds):
    """PBKDF2, the first 32 bytes. It takes seconds, so it yields now and then."""
    a, b = pads(words.encode())
    u = sha(b + sha(a + salt + b"\0\0\0\1"))
    r = quick(a, b, u)
    if r:
        left = rounds - 1
        while left:
            r.go(min(left, STEP))
            left -= min(left, STEP)
            yield 0
        return r.digest()
    out = int.from_bytes(u, "big")
    for n in range(1, rounds):
        u = sha(b + sha(a + u))
        out ^= int.from_bytes(u, "big")
        if n % STEP == 0:
            yield 0
    return out.to_bytes(32, "big")


def aes(key, iv):
    from cryptolib import aes
    return aes(key, CBC, iv)


def signed(box):
    return ("%d %s %s %s" % (box["rounds"], box["salt"], box["iv"], box["data"])).encode()


def lock(words, what):
    if len(words) < SHORTEST:
        raise ValueError("Use %d letters or more" % SHORTEST)
    salt, iv = os.urandom(16), os.urandom(16)
    key = yield from stretch(words, salt, ROUNDS)
    data = json.dumps(what).encode()
    pad = 16 - len(data) % 16
    data = aes(hmac(key, b"encrypt"), iv).encrypt(data + bytes([pad]) * pad)
    box = {"rounds": ROUNDS, "salt": salt.hex(), "iv": iv.hex(), "data": bytes(data).hex()}
    box["check"] = hmac(hmac(key, b"check"), signed(box)).hex()
    return box


def unlock(words, box):
    try:
        rounds = box["rounds"]
        salt, iv, data = [binascii.unhexlify(box[k]) for k in ("salt", "iv", "data")]
        if not 0 < rounds <= 10 * ROUNDS or len(iv) != 16 or not data or len(data) % 16:
            raise ValueError
    except (KeyError, TypeError, ValueError):
        raise ValueError("Backup is damaged")
    key = yield from stretch(words, salt, rounds)
    if hmac(hmac(key, b"check"), signed(box)).hex() != box.get("check"):
        raise ValueError("Wrong passphrase")
    data = bytes(aes(hmac(key, b"encrypt"), iv).decrypt(data))
    return json.loads(data[:-data[-1]])
