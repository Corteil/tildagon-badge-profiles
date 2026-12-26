"""The slow part of PBKDF2 for the badge, in viper: SHA-256 with nothing allocated.

On a badge with many apps, making one small object takes 0.2 to 0.4 ms, and hashlib makes some for each
hash: 20000 rounds took 55 s. secret.py checks this against hashlib each time, and does without it on a computer.
"""

import struct
from array import array

import micropython

K = array("I", b"".join(struct.pack("I", int(k, 16)) for k in (
    "428a2f98 71374491 b5c0fbcf e9b5dba5 3956c25b 59f111f1 923f82a4 ab1c5ed5 d807aa98 12835b01 243185be 550c7dc3 "
    "72be5d74 80deb1fe 9bdc06a7 c19bf174 e49b69c1 efbe4786 0fc19dc6 240ca1cc 2de92c6f 4a7484aa 5cb0a9dc 76f988da "
    "983e5152 a831c66d b00327c8 bf597fc7 c6e00bf3 d5a79147 06ca6351 14292967 27b70a85 2e1b2138 4d2c6dfc 53380d13 "
    "650a7354 766a0abb 81c2c92e 92722c85 a2bfe8a1 a81a664b c24b8b70 c76c51a3 d192e819 d6990624 f40e3585 106aa070 "
    "19a4c116 1e376c08 2748774c 34b0bcb5 391c0cb3 4ed8aa4a 5b9cca4f 682e6ff3 748f82ee 78a5636f 84c87814 8cc70208 "
    "90befffa a4506ceb bef9a3f7 c67178f2").split()))
START = "6a09e667bb67ae853c6ef372a54ff53a510e527f9b05688c1f83d9ab5be0cd19"


@micropython.viper
def compress(st: ptr32, w: ptr32, k: ptr32, out: ptr32):
    """One block of SHA-256. w: its 16 words, and room for 48 more."""
    i = 16
    while i < 64:
        x = uint(w[i - 15])
        y = uint(w[i - 2])
        w[i] = w[i - 16] + ((x >> 7 | x << 25) ^ (x >> 18 | x << 14) ^ (x >> 3)) + w[i - 7] + (
            (y >> 17 | y << 15) ^ (y >> 19 | y << 13) ^ (y >> 10))
        i += 1
    a = uint(st[0])
    b = uint(st[1])
    c = uint(st[2])
    d = uint(st[3])
    e = uint(st[4])
    f = uint(st[5])
    g = uint(st[6])
    h = uint(st[7])
    i = 0
    while i < 64:
        t = h + ((e >> 6 | e << 26) ^ (e >> 11 | e << 21) ^ (e >> 25 | e << 7)) + (g ^ (e & (f ^ g))) + k[i] + w[i]
        m = ((a >> 2 | a << 30) ^ (a >> 13 | a << 19) ^ (a >> 22 | a << 10)) + ((a & b) | (c & (a | b)))
        h = g
        g = f
        f = e
        e = d + t
        d = c
        c = b
        b = a
        a = t + m
        i += 1
    out[0] = st[0] + a
    out[1] = st[1] + b
    out[2] = st[2] + c
    out[3] = st[3] + d
    out[4] = st[4] + e
    out[5] = st[5] + f
    out[6] = st[6] + g
    out[7] = st[7] + h


@micropython.viper
def second(w: ptr32, u: ptr32):
    """The second block of an HMAC's hash: 32 bytes after a block of 64, and the end that SHA-256 adds."""
    i = 0
    while i < 8:
        w[i] = u[i]
        i += 1
    one = 1
    w[8] = one << 31
    i = 9
    while i < 15:
        w[i] = 0
        i += 1
    w[15] = 768


@micropython.viper
def mix(out: ptr32, u: ptr32):
    i = 0
    while i < 8:
        out[i] = out[i] ^ u[i]
        i += 1


def words(data):
    return array("I", struct.unpack(">%dI" % (len(data) // 4), data))


class Rounds:
    """u -> HMAC(key, u), again and again. a, b: the key's two pads; u: the first one."""

    def __init__(self, a, b, u):
        self.w = array("I", bytes(256))
        self.a, self.b = self.pad(a), self.pad(b)
        self.u, self.v = words(u), array("I", bytes(32))
        self.out = words(u)

    def pad(self, block):
        for n, x in enumerate(words(block)):
            self.w[n] = x
        got = array("I", bytes(32))
        compress(words(bytes(int(START[n:n + 2], 16) for n in range(0, 64, 2))), self.w, K, got)
        return got

    def go(self, times):
        w, a, b, u, v, out, k = self.w, self.a, self.b, self.u, self.v, self.out, K
        for _ in range(times):
            second(w, u)
            compress(a, w, k, v)
            second(w, v)
            compress(b, w, k, u)
            mix(out, u)

    def last(self):
        return struct.pack(">8I", *self.u)

    def digest(self):
        return struct.pack(">8I", *self.out)
