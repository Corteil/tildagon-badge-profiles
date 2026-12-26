"""Everything on the badge, on a card: the apps with their files, the settings and the profiles. No badge imports.

Each is a folder, backups/<the badge's number>-<n>, that counts once its list.json is there, which is
written last. Only then is the one before removed. The Wi-Fi details are in it only if there is a passphrase.
"""

import os

from .badge import WIFI, Twice
from .files import copy, copy_file, crc, exists, folder_for, folders, make, read, remove, size, walk, write
from .installer import LITTLE_ROOM, remove_file
from .secret import lock, unlock

VERSION = 1
DAMAGED = "Backup is damaged"


class Backup:
    def __init__(self, installer):
        self.i, self.b = installer, installer.badge

    def home(self):
        place = self.b.a_card()
        if not place:
            raise ValueError("Reinsert the SD card")
        return self.i.home_of(place) + "/backups"

    def there(self):
        """{the badge's number: folder} of the newest whole one of each badge."""
        out = {}
        if self.b.a_card():
            for n in folders(self.home()):
                number, _, count = n.rpartition("-")
                if number and count.isdigit() and exists(self.home() + "/" + n + "/list.json"):
                    if number not in out or int(count) > int(out[number].rpartition("-")[2]):
                        out[number] = n
        return out

    def wifi(self):
        """The Wi-Fi details that there are: the badge's and each profile's."""
        got = {"settings": self.b.pick(self.b.all_settings(), "wifi"), "profiles": {}}
        for name, p in self.b.load()["profiles"].items():
            if p.get("wifi"):
                got["profiles"][name] = p["wifi"]
        return got

    def has_wifi(self):
        got = self.wifi()
        return bool(got["settings"].get("wifi_ssid") or got["profiles"])

    # ---- making one ------------------------------------------------------

    def make(self, words):
        """words: the passphrase, or None to leave the Wi-Fi details out."""
        i, b = self.i, self.b
        i.sure = True
        secret = None
        if words is not None:
            i.doing = "Encrypting"
            secret = yield from lock(words, self.wifi())
        i.doing = "Checking files"
        yield 0
        places = b.places()
        take = []
        for a in sorted(places):
            here = [p for p in places[a] if p in ("apps", "off")]
            if len(here) > 1:
                raise Twice(a, here)
            if here:
                take.append((a, here[0]))
        home = self.home()
        make(home)
        old = [n for n in folders(home) if n.rpartition("-")[0] == b.number]
        n = 1 + max([int(o.rpartition("-")[2]) for o in old if o.rpartition("-")[2].isdigit()] + [0])
        for o in old:
            if not exists(home + "/" + o + "/list.json"):  # cut short
                remove(home + "/" + o)
        sizes = [size(b.path(p) + "/" + a, 32768)[1] for a, p in take]
        i.room(sizes + [65536], home[:-23])
        to = "%s/%s-%d" % (home, b.number, n)
        os.mkdir(to)
        os.mkdir(to + "/apps")
        apps = {}
        for a, place in take:
            i.doing = "Backing up"
            i.about = b.info(a, place)[0]
            yield None
            at = b.path(place) + "/" + a
            yield from copy(at, to + "/apps/" + a)
            files = {}
            for p in walk(to + "/apps/" + a):
                files[p] = None if p[-1] == "/" else [os.stat(to + "/apps/" + a + "/" + p)[6], crc(to + "/apps/" + a + "/" + p)]
                yield 0
            name, version = b.info(a, place)
            apps[a] = {"name": name, "version": version, "place": place, "files": files}
        settings = {k: v for k, v in b.all_settings().items() if k not in WIFI}
        profiles = b.load()["profiles"]
        for p in profiles.values():
            p["wifi"] = None
        write(to + "/list.json", {"version": VERSION, "apps": apps, "settings": settings, "profiles": profiles, "wifi": secret})
        i.doing = "Removing the old one"
        yield None
        for o in old:
            remove_file(home + "/" + o + "/list.json")
            remove(home + "/" + o)

    # ---- putting it back -------------------------------------------------

    def read(self, folder):
        try:
            got = read(self.home() + "/" + folder + "/list.json")
            if got["version"] > VERSION:
                raise ValueError("Made by a newer version")
            for a, app in got["apps"].items():
                if "/" in a or a in ("", ".", "..") or app["place"] not in ("apps", "off"):
                    raise KeyError
                for p in app["files"]:
                    if [n for n in p.rstrip("/").split("/") if n in ("", ".", "..")]:
                        raise KeyError
            got["settings"].items(), got["profiles"].items(), got["wifi"]
            return got
        except (KeyError, TypeError, AttributeError):
            raise ValueError(DAMAGED)

    def open_wifi(self, got, words):
        self.i.sure = True
        self.i.doing = "Decrypting"
        return (yield from unlock(words, got["wifi"]))

    def put_app(self, folder, got, a):
        """One app as it was, in place of what is there. Gives whether that was needed."""
        i, b, app = self.i, self.b, got["apps"][a]
        i.sure = True
        i.doing = "Checking files"
        yield None
        places = b.places().get(a, [])
        if len(places) > 1:
            raise Twice(a, places)
        place = places[0] if places else app["place"]
        if a == b.me:
            return False
        files = app["files"]
        if places:
            now, at = {}, b.path(place) + "/" + a
            for p in walk(at):
                now[p] = None if p[-1] == "/" else [os.stat(at + "/" + p)[6], crc(at + "/" + p)]
                yield 0
            if now == files:
                return False
        at, to = self.home() + "/" + folder + "/apps/" + a, i.new + "/" + a
        remove(i.new)
        i.room([f[0] for f in files.values() if f], b.root, LITTLE_ROOM)
        i.doing = "Restoring"
        make(b.home)
        make(i.new)
        os.mkdir(to)
        for p, was in files.items():
            folder_for(to, p)
            if was:
                if not exists(at + "/" + p):
                    raise ValueError(DAMAGED)
                yield from copy_file(at + "/" + p, to + "/" + p)
                if [os.stat(to + "/" + p)[6], crc(to + "/" + p)] != was:
                    raise ValueError(DAMAGED)
        if place == "off":
            make(b.off)
        i.sure = False
        write(i.journal, {"folder": a, "place": place, "kept": None})
        yield from i.finish()
        i.sure = True
        return True

    def put_settings(self, got, wifi):
        """The profiles, beside any others there are, and the settings. Gives whether a setting changed."""
        i, b = self.i, self.b
        i.sure = False
        i.doing = "Restoring settings"
        yield None
        data = b.load()
        for name, p in got["profiles"].items():
            p["wifi"] = wifi["profiles"].get(name) if wifi else None
            data["profiles"][name] = p
        b.save(data)
        values = dict(got["settings"])
        if wifi:
            values.update({k: wifi["settings"].get(k) for k in WIFI})
        plan = b.plan(data["current"], b.loaded(), values)
        if not plan["values"]:
            return False
        b.begin(plan)  # as a change of profile is: it can be undone
        yield from b.steps()
        return True
