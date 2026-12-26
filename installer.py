"""Updating, deleting and reinstalling apps, with the user's files kept. No badge imports.

A new copy of the app is built beside the old one, in /badge_profiles/new, with the user's files in
it. Until it is whole and checked nothing else has changed. Then put.json is written, and the new
copy takes the old one's place: from there it is always finished, never undone, as the new copy has
all that matters of the old one.

Which files are the user's: each app installed from here has a list of the files it came with, in
RECORD. What isn't in it, or has changed, is the user's. An app from the store itself has no list, but
if its version is the one in the store now, what is in the store is the list. Otherwise nobody can say
whose a file is if it is in both and differs: the new one is used and the old one is put in "aside".
"""

import json
import os

from .badge import Twice, on_card
from .files import copy, copy_file, crc, disk, exists, folder_for, make, read, remove, size, walk, write
from .store import fetch, look, members, newer

RECORD = ".badge_profiles.json"
STORES = ("metadata.json", "tildagon.toml", "tildagon.json", RECORD)  # the store and this app write or remove these
LISTED = ("name", "version", "url", "hash")  # of an app, in the saved list
LITTLE_ROOM = 16384


def remove_file(path):
    try:
        os.remove(path)
    except OSError:
        pass


def is_code(path):
    return path.endswith(".py") or path.endswith(".mpy")


def twin(path):
    """a.py for a.mpy, and the other way: MicroPython would run the .py, new or old."""
    return path[:-4] + ".py" if path.endswith(".mpy") else path[:-3] + ".mpy" if path.endswith(".py") else None


def whose(path, old, was, new):
    """What becomes of a file: "app" (it goes), "keep" (it stays where it is) or "aside".

    old: the file's [size, crc]; was: the list it came with, or None if that isn't known; new: the
    release that is to take its place."""
    if path in STORES or new.get(path) == old:
        return "app"
    if was is not None:
        if was.get(path) == old:
            return "app"
        if is_code(path) and (path in was or path in new or twin(path) in new):
            return "aside"
        return "keep"
    if path in new:
        return "app" if is_code(path) else "aside"
    return "aside" if twin(path) in new else "keep"


class Installer:
    def __init__(self, badge, get):
        self.badge = badge
        self.get = get      # gives something to read() and close() for a URL
        self.doing = ""     # for the screen
        self.aside = 0      # files put aside
        self.sure = True    # whether it can still be stopped with nothing changed
        self.new = badge.home + "/new"
        self.journal = badge.home + "/put.json"
        self.list = badge.home + "/store.json"

    # ---- what there is ---------------------------------------------------

    def wanted(self):
        """The folders to look for in the store: all that are or were on the badge, or are in a profile."""
        data = self.badge.load()
        out = set(self.badge.places()) | set(data.get("deleted", {}))
        for p in data["profiles"].values():
            out |= set(p["apps"])
        return out - set(data.get("away", {})) | set(self.badge.places())

    def version(self, path):
        try:
            return str(read(path + "/metadata.json", {}).get("version", "?"))
        except (ValueError, AttributeError):
            return "?"

    def record(self, path):
        """What was written down when it was installed, if that is still what is there."""
        try:
            got = read(path + "/" + RECORD)
        except ValueError:
            return None
        return got if isinstance(got, dict) and got.get("version") == self.version(path) else None

    def state(self, folder, item):
        """"update", "latest" or "gone"."""
        places = self.badge.places().get(folder)
        if not places:
            return "gone"
        path = self.badge.path(places[0]) + "/" + folder
        record = self.record(path)
        if record:
            return "latest" if record["hash"] == item["hash"] else "update"
        return "update" if newer(item["version"], self.version(path)) else "latest"

    def kept(self, folder):
        """[place, name] of the user's files from when it was deleted, or None."""
        return self.badge.load().get("deleted", {}).get(folder, {}).get("kept")

    def home_of(self, place):
        """The folder that "kept" and "aside" are in."""
        return self.badge.path(place)[:-5] if on_card(place) else self.badge.home

    def was(self, path, item, new):
        record = self.record(path)
        if record:
            return record["files"]
        return new if self.version(path) == item["version"] else None

    # ---- the store's list, saved -----------------------------------------

    def save_store(self, store):
        """What the store said, to show without asking it again. All but the manifests: only an update needs those."""
        out = {a: {k: item[k] for k in LISTED} for a, item in store.items()}
        try:
            if out != self.saved_store():
                make(self.badge.home)
                write(self.list, out)
        except OSError:
            remove_file(self.list + ".new")  # no room: it is asked again the next time

    def saved_store(self):
        """The list as it was the last time, or {}."""
        try:
            got = read(self.list, {})
            return {a: item for a, item in got.items() if not [k for k in LISTED if not isinstance(item[k], str)]}
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            return {}

    def needs_store(self, folder):
        """Whether deleting it takes a download, to know which files are the user's."""
        places = self.badge.places()[folder]
        return len(places) == 1 and not self.record(self.badge.path(places[0]) + "/" + folder)

    # ---- sorting out -----------------------------------------------------

    def sources(self, folder, path, was, leave=False):
        """Where the user's files may be: the app, and what was kept from the time before."""
        out = [(path, was)] if path else []
        kept = self.kept(folder)
        if kept and not leave:
            at = self.home_of(kept[0]) + "/kept/" + kept[1]
            if exists(at + ".json"):
                out.append((at, {}))
        return out

    def sort(self, sources, new):
        """({path: where it is} to keep, [(where, path)] to put aside, [path] of the release to put aside)"""
        keep, aside, beaten = {}, [], []
        self.doing = "Checking files"
        for at, was in sources:
            for p in walk(at):
                if p[-1] == "/":  # an empty folder
                    keep.setdefault(p, at)
                    continue
                old = [os.stat(at + "/" + p)[6], crc(at + "/" + p)]
                yield 0
                what = whose(p, old, was, new)
                if what == "aside" or what == "keep" and p in keep:
                    aside.append((at, p))
                elif what == "keep":
                    keep[p] = at
                    if p in new and (was is None or was.get(p) != new[p]):
                        beaten.append(p)
        return keep, aside, beaten

    def room(self, sizes, path, extra=0):
        """Whether files of these sizes fit on the disk that path is on."""
        block, free = disk(path or "/")
        need = sum(-(-n // block) * block for n in sizes) + 2 * block * 4 + extra
        if need > free and path == self.badge.root:
            free += self.badge.uncounted(block)
        if need > free:
            raise ValueError("%s needs %d KB more" % (
                "Badge" if path == self.badge.root else "Card", (need - free) // 1024 + 1))

    def put_aside(self, folder, aside, beaten=(), data=None):
        if not (aside or beaten):
            return
        self.doing = "Setting files aside"
        home = self.home_of(self.badge.a_card() or "off")
        make(home)
        make(home + "/aside")
        n = 1
        while exists("%s/aside/%s-%d" % (home, folder, n)):
            n += 1
        to = "%s/aside/%s-%d" % (home, folder, n)
        os.mkdir(to)
        for at, p in aside:
            q = p
            while exists(to + "/" + q):
                q += ".2"
            folder_for(to, q)
            yield from copy_file(at + "/" + p, to + "/" + q)
        if beaten:
            for p, _, pieces in members(data):
                if p in beaten:
                    folder_for(to, p + ".new")
                    with open(to + "/" + p + ".new", "wb") as f:
                        for piece in pieces:
                            f.write(piece)
                else:
                    for _ in pieces:
                        pass
                yield 0
        self.aside += len(aside) + len(beaten)

    # ---- update, and install again ---------------------------------------

    def download(self, item):
        self.doing = "Downloading"
        data = yield from fetch(self.get, item["url"])
        self.doing = "Checking"
        yield 0
        return data, look(data, item["hash"])

    def update(self, folder, item, leave=False):
        """Bring an app up to the store's release, or install it. leave: without the files that were kept."""
        b = self.badge
        self.sure = True
        places = b.places().get(folder, [])
        if len(places) > 1:
            raise Twice(folder, places)
        place = places[0] if places else "apps"
        path = b.path(place) + "/" + folder if places else None
        data, new = yield from self.download(item)
        sources = self.sources(folder, path, self.was(path, item, new) if path else None, leave)
        keep, aside, beaten = yield from self.sort(sources, new)
        to = self.new + "/" + folder
        remove(self.new)
        sizes = [n for n, _ in new.values()] + [os.stat(at + "/" + p)[6] for p, at in keep.items() if p[-1] != "/"]
        also = [] if b.a_card() else [os.stat(at + "/" + p)[6] for at, p in aside] + [new[p][0] for p in beaten]
        self.room(sizes + also + [4096] * 3, b.root, LITTLE_ROOM)  # the old copy's room comes back after it
        yield from self.put_aside(folder, aside, beaten, data)
        self.doing = "Installing"
        make(b.home)
        make(self.new)
        os.mkdir(to)
        for p, n, pieces in members(data):
            if p in keep or p in ("tildagon.toml", "metadata.json"):
                for _ in pieces:
                    pass
                continue
            folder_for(to, p)
            with open(to + "/" + p, "wb") as f:
                for piece in pieces:
                    f.write(piece)
                    yield len(piece)
            if crc(to + "/" + p) != new[p][1]:
                raise OSError("%s: write failed" % p)
        for p, at in keep.items():
            folder_for(to, p)
            if p[-1] != "/":
                yield from copy_file(at + "/" + p, to + "/" + p)
        if "tildagon.json" not in new:
            write(to + "/tildagon.json", item["manifest"])
        write(to + "/metadata.json", {"name": item["name"], "hidden": False, "version": item["version"]})
        write(to + "/" + RECORD, {"version": item["version"], "hash": item["hash"], "files": new})
        if on_card(place):
            self.room([-size(path, 1)[0]] + sizes, b.path(place)[:-20])
        self.sure = False
        write(self.journal, {"folder": folder, "place": place, "kept": None if leave else self.kept(folder)})
        yield from self.finish()

    def cut_short(self):
        """{folder, place, kept} of a new copy that has not taken its place yet, or None."""
        return read(self.journal)

    def finish(self):
        b, job = self.badge, self.cut_short()
        folder, place = job["folder"], job["place"]
        self.doing = "Installing"
        b.settle()
        x, y = self.new + "/" + folder, b.path(place) + "/" + folder
        if on_card(place):
            if exists(x):
                make(b.path(place))
                b.set_busy(place, folder)  # the whole one is on the badge
                remove(y)
                yield from copy(x, y)
                b.set_busy(place, None)
        elif exists(x):
            if exists(y):
                self.throw_away(y)
            os.rename(x, y)
        self.no_longer_deleted(folder, place, job["kept"])
        os.remove(self.journal)
        remove(self.new)
        remove(b.home + "/gone")

    def without_card(self):
        """The card is lost: what was to go on it stays on the badge, unloaded."""
        b, folder = self.badge, self.cut_short()["folder"]
        b.settle()
        make(b.off)
        x, y = self.new + "/" + folder, b.off + "/" + folder
        if exists(x):
            if exists(y):
                b.keep(folder, "apps", ["off"])
            os.rename(x, y)
        self.no_longer_deleted(folder, "off", None)
        os.remove(self.journal)

    def throw_away(self, path):
        """In one go, as far as the badge's apps are concerned."""
        gone = self.badge.home + "/gone"
        make(self.badge.home)
        remove(gone)
        make(gone)
        os.rename(path, gone + "/it")

    def no_longer_deleted(self, folder, place, kept):
        data = self.badge.load()
        if not on_card(place):
            data.get("away", {}).pop(folder, None)
        if kept or not data.get("deleted", {}).get(folder, {}).get("kept"):
            data.get("deleted", {}).pop(folder, None)
        self.badge.save(data)
        self.drop(kept)

    def drop(self, kept):
        """The user's files are back in the app. Without its .json what was kept counts for nothing."""
        if kept and (not on_card(kept[0]) or kept[0] in self.badge.cards_in()):
            at = self.home_of(kept[0]) + "/kept/" + kept[1]
            if exists(at + ".json"):
                os.remove(at + ".json")
            remove(at)

    # ---- delete ----------------------------------------------------------

    def delete(self, folder, item):
        """Delete an app, but for the user's files: those go to a card if one is in."""
        b = self.badge
        self.sure = True
        places = b.places()[folder]
        if len(places) > 1:
            raise Twice(folder, places)
        place = places[0]
        path = b.path(place) + "/" + folder
        name = b.info(folder)[0]
        record = self.record(path)
        if record:
            new = record["files"]
        else:
            _, new = yield from self.download(item)
        old_kept = self.kept(folder)
        if old_kept:
            self.home_of(old_kept[0])  # or its card has to go in
        keep, aside, _ = yield from self.sort(self.sources(folder, path, self.was(path, item, new)), new)
        to = b.a_card() or "off"
        home = self.home_of(to)
        make(home)
        self.room([os.stat(at + "/" + p)[6] for p, at in list(keep.items()) + [(p, at) for at, p in aside]
                   if p[-1] != "/"], home[:-15], LITTLE_ROOM if to == "off" else 0)
        yield from self.put_aside(folder, aside)
        kept = None
        if keep:
            self.doing = "Keeping your files"
            make(home + "/kept")
            n = 1
            while exists("%s/kept/%s-%d.json" % (home, folder, n)):
                n += 1
            kept = [to, "%s-%d" % (folder, n)]
            at = home + "/kept/" + kept[1]
            remove(at)
            os.mkdir(at)
            for p, was in keep.items():
                folder_for(at, p)
                if p[-1] != "/":
                    yield from copy_file(was + "/" + p, at + "/" + p)
            with open(at + ".json", "w") as f:
                json.dump({"name": name, "files": len(keep)}, f)
        self.doing = "Deleting"
        self.sure = False
        data = b.load()
        data.setdefault("deleted", {})[folder] = {"name": name, "kept": kept}
        data.get("away", {}).pop(folder, None)
        b.save(data)
        if on_card(place):
            b.set_busy(place, folder)
            remove(path)
            b.set_busy(place, None)
        else:
            self.throw_away(path)
            remove(b.home + "/gone")
        self.drop(old_kept)
