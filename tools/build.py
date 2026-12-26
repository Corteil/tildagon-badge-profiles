#!/usr/bin/env python3
"""Compile Badge Profiles for the badge, to take less than half the room: build/badge_profiles.

    python3 tools/build.py [--small] [--mpy-cross PATH]

It takes the mpy-cross of the badge's own MicroPython (1.28): MPY_CROSS, --mpy-cross, or the one on the
path. --small is for a release: errors then have no line numbers. On the badge, remove the .py files of
an uncompiled copy, as MicroPython would run those instead."""
import argparse
import os
import shutil
import subprocess

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(HERE, "build", "badge_profiles")
CODE = ("app", "backup", "badge", "fast", "files", "installer", "secret", "store")
AS_IS = ("__init__.py", "metadata.json", "tildagon.toml", "LICENSE")


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--small", action="store_true")
    ap.add_argument("--mpy-cross", default=os.environ.get("MPY_CROSS", "mpy-cross"))
    a = ap.parse_args()
    says = subprocess.run([a.mpy_cross, "--version"], capture_output=True, text=True, check=True).stdout.strip()
    if "mpy v6" not in says:
        raise SystemExit("The badge needs mpy v6, and this makes: " + says)
    shutil.rmtree(OUT, ignore_errors=True)
    os.makedirs(OUT)
    for n in CODE:
        subprocess.run([a.mpy_cross, "-march=xtensawin"] + ["-O3"] * a.small + ["-s", n + ".py", "-o", os.path.join(OUT, n + ".mpy"),
                       os.path.join(HERE, n + ".py")], check=True)
    for n in AS_IS:
        shutil.copy(os.path.join(HERE, n), OUT)
    print("%s: %d KB, with %s" % (OUT, sum(os.path.getsize(os.path.join(OUT, n)) for n in os.listdir(OUT)) // 1024, says))


if __name__ == "__main__":
    main()
