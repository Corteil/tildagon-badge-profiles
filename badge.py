"""What is on the badge, the profiles, and changing from one to another.

No badge imports, so it runs on a computer: see tests/. An app is unloaded by moving its folder
from /apps: to an SD card if one is in, or to /apps_off. Places are named "apps", "off" and
"card:" with the card's number.

A switch is written down first, in switch.json, and every step of it can be done twice, so one that
was cut short can be finished or undone. On the badge a folder is renamed, which LittleFS does in
one go. To or from a card it is copied and compared, that is written down ("copied"), and only then
is the first one deleted. A card has busy.json while a folder on it is not to be trusted: it is
partly copied or partly deleted, and the whole one is on the badge.
"""

import json
import os

from .files import copy, disk, exists, folders, folders_in, make, read, remove, same, size, write

VERSION = 1
SPARE_ROOM = 65536  # bytes to leave free on the badge

# The firmware's own settings, which every profile keeps. Not the update channel, developer mode
# or the hexpansion firmware's address: those belong to the badge, not to what it is doing.
BADGE = ("name", "pattern", "pattern_brightness", "pattern_generator_enabled", "pattern_mirror_hexpansions",
         "backleds_emotes", "background", "enable_boot_animation", "utc_offset")
WIFI = ("wifi_ssid", "wifi_password", "wifi_wpa2ent_username", "wifi_connection_timeout", "wifi_tx_power")
# By name, as the folder depends on how it was installed. Without them the badge is hard to use or to update.
NEEDED = ("Dev Remote", "Home Sweet Home")
NOT_APPS = BADGE + WIFI + ("update_channel", "developer", "hexpansion_firmware_repo")


class Twice(ValueError):
    """An app is in two places, and they are not the same."""

    def __init__(self, folder, places):
        super().__init__(folder + " is there twice")
        self.folder, self.places = folder, places


class WhichCard(ValueError):
    """More than one card is in, and none of them has been chosen."""

    def __init__(self):
        super().__init__("Choose an SD card")


def on_card(place):
    return place.startswith("card:")


class Badge:
    def __init__(self, settings, me, root="", cards=lambda: (), number="badge", mounts=lambda: ()):
        self.settings = settings  # the firmware's module
        self.me = me              # this app's folder, which stays where it is
        self.cards = cards        # gives the paths of the cards that are in
        self.mounts = mounts      # gives the paths of every disk
        self.using = None         # the card of the work being done, when there are others in
        self.twice = None         # whether free space counts each folder twice, once that is known
        self.number = number      # this badge's own, for its files on a card
        self.root = root
        self.apps, self.off, self.home = root + "/apps", root + "/apps_off", root + "/badge_profiles"
        self.set_file = root + "/settings.json"

    # ---- the badge's free space ------------------------------------------

    def uncounted(self, block):
        """Bytes that are free on the badge though os.statvfs says they are not.

        A folder takes two blocks of LittleFS, but MicroPython's statvfs counts them twice, so a badge
        with 48 folders seems to have 384 KB less than it has. An empty folder shows whether it does.
        """
        path = self.root + "/badge_profiles.try"
        if self.twice is None:
            try:
                if exists(path):  # the power went the last time
                    os.rmdir(path)
                free = os.statvfs(self.root or "/")[3]
                os.mkdir(path)
                try:
                    self.twice = free - os.statvfs(self.root or "/")[3] == 4
                finally:
                    os.rmdir(path)
            except OSError:  # no room even for that
                return 0
        return 2 * block * folders_in(self.root, self.mounts()) if self.twice else 0

    # ---- cards -----------------------------------------------------------

    def cards_in(self):
        """{place: path} of the cards that this app has used."""
        out = {}
        for path in self.cards():
            try:
                number = read(path + "/badge_profiles/card.json")
            except (OSError, ValueError):
                continue
            if isinstance(number, str):
                out.setdefault("card:" + number, path)
        return out

    def a_card(self):
        """The place of the card to write to, or None. With several in, the one that was chosen: WhichCard
        if that isn't one of them."""
        if self.using:
            self.path(self.using)  # or it was taken out: never go on with another
            return self.using
        paths = sorted(self.cards())
        if len(paths) < 2:
            return self.number_of(paths[0]) if paths else None
        place = self.load().get("card")
        if place not in self.cards_in():
            raise WhichCard()
        return place

    def chosen(self):
        """The path of the card that a_card() would give, or None."""
        paths = sorted(self.cards())
        return self.cards_in().get(self.load().get("card")) if len(paths) > 1 else paths[0] if paths else None

    def use_card(self, path):
        place = self.number_of(path)
        data = self.load()
        data["card"] = place
        self.save(data)

    def number_of(self, path):
        """A card's place. It is given a number the first time."""
        try:
            number = read(path + "/badge_profiles/card.json")
        except ValueError:
            number = None
        if not isinstance(number, str):
            make(path + "/badge_profiles")
            number = os.urandom(4).hex()
            with open(path + "/badge_profiles/card.json", "w") as f:
                json.dump(number, f)
        if self.cards_in().get("card:" + number) != path:
            raise ValueError("Copy of another card")
        return "card:" + number

    def needed(self, apps):
        """The loaded apps that would be missed, if just these were loaded."""
        return [a for a in self.loaded() if a not in apps and self.info(a, "apps")[0] in NEEDED]

    def path(self, place):
        if place == "apps":
            return self.apps
        if place == "off":
            return self.off
        path = self.cards_in().get(place)
        if path is None:
            raise ValueError("Reinsert the SD card")
        return path + "/badge_profiles/apps"

    def busy(self, place):
        """The folder on a card that is not to be trusted, or None."""
        try:
            return read(self.path(place)[:-4] + "busy.json")
        except ValueError:
            return None  # cut off as it was written: nothing had begun

    def set_busy(self, place, folder):
        path, was = self.path(place)[:-4] + "busy.json", self.busy(place)
        if was == folder and was is not None:
            return  # not even written again: cut off, it would say nothing
        if folder is not None:
            if was:  # left by a switch that was cut short; its badge has the whole of it
                remove(self.path(place) + "/" + was)
            with open(path, "w") as f:
                json.dump(folder, f)
        elif exists(path):
            os.remove(path)

    # ---- the apps --------------------------------------------------------

    def places(self):
        """{folder: where it is}, "apps" first."""
        out = {}
        for place in ["apps", "off"] + sorted(self.cards_in()):
            busy = self.busy(place) if on_card(place) else None
            for n in folders(self.path(place)):
                if n not in (self.me, busy):
                    out.setdefault(n, []).append(place)
        return out

    def loaded(self):
        return [n for n in folders(self.apps) if n != self.me]

    def info(self, folder, place=None):
        """(name, version) of an app, from wherever it is."""
        for p in [place] if place else ["apps", "off"] + sorted(self.cards_in()):
            try:
                with open(self.path(p) + "/" + folder + "/metadata.json") as f:
                    got = json.load(f)
                return str(got.get("name") or folder), str(got.get("version") or "?")
            except (OSError, ValueError, AttributeError):
                pass
        data = self.load()
        was = data.get("away", {}).get(folder) or data.get("deleted", {}).get(folder)
        return (was["name"] if was and not place else folder), "?"

    def keep(self, folder, place, places):
        """Of an app that is there twice, keep one, and put the others aside: they may have files in them."""
        for p in places:
            if p == place:
                continue
            at = self.path(p)
            home = at[:-4] if on_card(p) else self.home + "/"
            make(home[:-1])
            make(home + "spare")
            n = 1
            while exists("%sspare/%s-%d" % (home, folder, n)):
                n += 1
            os.rename(at + "/" + folder, "%sspare/%s-%d" % (home, folder, n))

    # ---- the settings ----------------------------------------------------

    def all_settings(self):
        self.settings.save()  # what apps have set and not saved yet
        got = read(self.set_file, {})
        if not isinstance(got, dict):
            raise ValueError("settings.json is damaged")
        return got

    # ---- the profiles ----------------------------------------------------

    def load(self):
        got = read(self.home + "/profiles.json")
        if got is None:
            got = {"version": VERSION, "current": None, "profiles": {}, "before": None}
        if not isinstance(got, dict) or "profiles" not in got:
            raise ValueError("profiles.json is damaged")
        if got.get("version") != VERSION:
            raise ValueError("Made by a newer version")
        return got

    def save(self, data):
        make(self.home)
        write(self.home + "/profiles.json", data)

    def capture(self, wifi=False, app_settings=False):
        """A profile of the badge as it is now."""
        got = self.all_settings()
        return {"apps": self.loaded(), "settings": self.pick(got, "settings"),
                "wifi": self.pick(got, "wifi") if wifi else None,
                "app_settings": self.pick(got, "app_settings") if app_settings else None}

    def pick(self, got, part):
        if part == "app_settings":
            return {k: v for k, v in got.items() if k not in NOT_APPS}
        return {k: got[k] for k in (WIFI if part == "wifi" else BADGE) if k in got}

    def values(self, profile):
        """The settings a profile makes: None for one that goes back to the firmware's own."""
        out = {k: profile["settings"].get(k) for k in BADGE}
        if profile.get("wifi") is not None:
            out.update({k: profile["wifi"].get(k) for k in WIFI})
        # Only those it has: an app that is new since then keeps its own
        out.update(profile.get("app_settings") or {})
        return out

    # ---- planning --------------------------------------------------------

    def unload_to(self):
        """Where an app goes when it is unloaded."""
        return (self.load().get("to", "card") == "card" and self.a_card()) or "off"

    def is_away(self, folder, data):
        """Whether an app is on a card that isn't in."""
        there = data.get("away", {}).get(folder)
        return bool(there) and there["card"] not in self.cards_in()

    def plan(self, name, apps, values):
        """What a switch would do; nothing is changed yet."""
        places, now, data = self.places(), self.all_settings(), self.load()
        loaded = [a for a in sorted(places) if places[a][0] == "apps"]
        load = [a for a in apps if a in places and a not in loaded]
        unload = [a for a in loaded if a not in apps]
        for a in unload + load:
            if len(places[a]) > 1:
                raise Twice(a, places[a])
        gone = [a for a in apps if a not in places and a != self.me]
        away = [a for a in gone if self.is_away(a, data)]
        to = self.unload_to() if unload else "off"
        before = {"name": data["current"], "apps": loaded, "values": {}}
        return self.finish_plan({
            "name": name, "load": load, "unload": unload, "away": away,
            "missing": [a for a in gone if a not in away],
            "values": {k: v for k, v in values.items() if now.get(k) != v},
            "moves": [[a, "apps", to] for a in unload] + [[a, places[a][0], "apps"] for a in load],
            "before": before}, now)

    def plan_to_card(self):
        """Move the unloaded apps that are on the badge to the card."""
        places, data = self.places(), self.load()
        to = self.a_card()
        if not to:
            raise ValueError("No SD card inserted")
        move = [a for a in sorted(places) if places[a][0] == "off"]
        for a in move:
            if len(places[a]) > 1:
                raise Twice(a, places[a])
        return self.finish_plan({"name": data["current"], "load": [], "unload": [], "away": [], "missing": [],
                                 "values": {}, "moves": [[a, "off", to] for a in move], "before": data["before"]},
                                self.all_settings())

    def finish_plan(self, plan, now):
        values = {k: now.get(k) for k in plan["values"]}
        if plan["values"] or plan["load"] or plan["unload"]:
            plan["before"]["values"] = values
        plan["old"] = {"name": self.load()["current"], "values": values}
        self.weigh(plan)
        return plan

    def weigh(self, plan):
        """Whether it fits; and how many bytes there are to copy."""
        plan["bytes"] = 0
        block, free = disk(self.root or "/")
        card = {}  # place: room needed
        needed = freed = 0
        for folder, a, b in plan["moves"]:
            if not (on_card(a) or on_card(b)):
                continue
            there = b if on_card(b) else a
            total = size(self.path(a) + "/" + folder, 1)[0]
            plan["bytes"] += total
            if on_card(b):
                card[there] = card.get(there, 0) + size(self.path(a) + "/" + folder, disk(self.path(there)[:-20])[0])[1]
                freed += size(self.path(a) + "/" + folder, block)[1]
            else:
                needed += size(self.path(a) + "/" + folder, block)[1]
        for place, room in card.items():
            if room > disk(self.path(place)[:-20])[1]:
                raise ValueError("Not enough space on card")
        short = needed - freed + SPARE_ROOM - free
        if needed and short > 0:
            short -= self.uncounted(block)
        if needed and short > 0:
            raise ValueError("Badge needs %d KB more" % (short // 1024 + 1))

    # ---- switching -------------------------------------------------------

    def begin(self, plan):
        """Write a switch down. From here it is finished or undone, whatever happens."""
        now = self.all_settings()
        make(self.home)
        write(self.home + "/settings.before.json", now)
        self.back_up(now)
        self.set_switch({k: plan[k] for k in ("name", "moves", "values", "before", "old")}, [])

    def set_switch(self, switch, copied):
        switch["copied"] = copied
        write(self.home + "/switch.json", switch)

    def back_up(self, now):
        """The settings and profiles, without any Wi-Fi, to a card this app uses."""
        data = self.load()
        for p in data["profiles"].values():
            p["wifi"] = None
        if data["before"]:
            data["before"]["values"] = {k: v for k, v in data["before"]["values"].items() if k not in WIFI}
        for path in self.cards_in().values():
            with open("%s/badge_profiles/backup-%s.json" % (path, self.number), "w") as f:
                json.dump({"settings": {k: v for k, v in now.items() if k not in WIFI}, "profiles": data}, f)

    def cut_short(self):
        return read(self.home + "/switch.json")

    def settle(self):
        """Before looking round after a switch was cut short. If the power goes while LittleFS moves
        a folder, the one next to it can't be seen until something is written; then it is back."""
        write(self.home + "/settle.json", 0)
        os.remove(self.home + "/settle.json")

    def undo(self):
        """Turn a switch that was cut short round; then finish() it."""
        was = self.cut_short()
        self.settle()
        cards = self.cards_in()
        moves, copied = [], []
        for folder, a, b in reversed(was["moves"]):
            card = a if on_card(a) else b if on_card(b) else None
            if card and card not in cards:
                # It can be undone without the card if nothing is only there
                if on_card(b):
                    if not exists(self.path(a) + "/" + folder):
                        raise ValueError("Reinsert the SD card")
                elif exists(self.path(b) + "/" + folder):
                    moves.append([folder, b, "off"])
                continue
            moves.append([folder, b, a])
            if card and folder not in was["copied"]:
                copied.append(folder)  # where it came from is whole: the copy only has to go
        self.set_switch({"name": was["old"]["name"], "moves": moves, "values": was["old"]["values"],
                         "before": self.load()["before"], "old": {"name": was["name"], "values": was["values"]}},
                        copied)

    def finish(self):
        for _ in self.steps():
            pass

    def steps(self):
        """Do what is written down, or the rest of it. Yields the bytes copied, as they are."""
        switch = self.cut_short()
        self.settle()
        make(self.off)
        for folder, a, b in switch["moves"]:
            if on_card(a) or on_card(b):
                yield from self.move_by_card(switch, folder, a, b)
            else:
                x, y = self.path(a) + "/" + folder, self.path(b) + "/" + folder
                if exists(x):
                    if exists(y):
                        raise Twice(folder, [a, b])
                    os.rename(x, y)
        for n in ("part", "gone"):
            remove(self.home + "/" + n)
        if switch["values"]:
            now = self.all_settings()
            for k, v in switch["values"].items():
                if v is None:
                    now.pop(k, None)
                else:
                    now[k] = v
            write(self.set_file, now)  # the firmware's own way could be cut off half written
            self.settings.load()
        data = self.load()
        data["current"], data["before"] = switch["name"], switch["before"]
        away = data.setdefault("away", {})
        for folder, a, b in switch["moves"]:
            away.pop(folder, None)
            if on_card(b):
                away[folder] = {"card": b, "name": self.info(folder, b)[0]}
        self.save(data)
        os.remove(self.home + "/switch.json")

    def move_by_card(self, switch, folder, a, b):
        x, y = self.path(a) + "/" + folder, self.path(b) + "/" + folder
        copied = switch["copied"]
        if folder not in copied or not exists(y):  # it can go again if the app was deleted meanwhile
            if not exists(x) or on_card(a) and self.busy(a) == folder:
                return
            if on_card(b):
                if exists(y) and self.busy(b) != folder:
                    if not same(x, y):
                        raise Twice(folder, [a, b])
                else:
                    make(self.path(b))
                    self.set_busy(b, folder)
                    remove(y)
                    yield from copy(x, y)
            elif exists(y):
                if not same(x, y):
                    raise Twice(folder, [a, b])
            else:
                part = self.home + "/part"
                remove(part)
                os.mkdir(part)
                yield from copy(x, part + "/" + folder)
                os.rename(part + "/" + folder, y)
            if folder not in copied:
                copied.append(folder)
            self.set_switch(switch, copied)
        if on_card(b):
            if self.busy(b) == folder:
                self.set_busy(b, None)
            if exists(x):
                if not same(x, y):  # installed again since it was copied
                    raise Twice(folder, [a, b])
                make(self.home + "/gone")
                remove(self.home + "/gone/" + folder)
                os.rename(x, self.home + "/gone/" + folder)
                remove(self.home + "/gone/" + folder)
        elif exists(x):
            self.set_busy(a, folder)
            remove(x)
            self.set_busy(a, None)
        elif self.busy(a) == folder:
            self.set_busy(a, None)
