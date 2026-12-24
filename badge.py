"""What is on the badge, the profiles, and changing from one to another.

No badge imports, so it runs on a computer: see tests/. An app is unloaded by moving its folder
from /apps to /apps_off: nothing in it is touched. A switch is written down first, in switch.json,
and every step of it can be done twice, so one that was cut short can be finished or undone.
"""

import json
import os

ENOENT = 2
VERSION = 1

# The firmware's own settings, which every profile keeps. Not the update channel, developer mode
# or the hexpansion firmware's address: those belong to the badge, not to what it is doing.
BADGE = ("name", "pattern", "pattern_brightness", "pattern_generator_enabled", "pattern_mirror_hexpansions",
         "backleds_emotes", "background", "enable_boot_animation", "utc_offset")
WIFI = ("wifi_ssid", "wifi_password", "wifi_wpa2ent_username", "wifi_connection_timeout", "wifi_tx_power")
NOT_APPS = BADGE + WIFI + ("update_channel", "developer", "hexpansion_firmware_repo")


def exists(path):
    try:
        os.stat(path)
        return True
    except OSError as e:
        if e.args[0] != ENOENT:
            raise
        return False


def make(path):
    if not exists(path):
        os.mkdir(path)


def folders(path):
    if not exists(path):
        return []
    return sorted(n for n in os.listdir(path)
                  if n[0] != "." and n != "__pycache__" and os.stat(path + "/" + n)[0] & 0x4000)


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


class Badge:
    def __init__(self, settings, me, root=""):
        self.settings = settings  # the firmware's module
        self.me = me              # this app's folder, which stays where it is
        self.apps, self.off, self.home = root + "/apps", root + "/apps_off", root + "/badge_profiles"
        self.set_file = root + "/settings.json"

    # ---- the apps --------------------------------------------------------

    def loaded(self):
        return [n for n in folders(self.apps) if n != self.me]

    def stored(self):
        return [n for n in folders(self.off) if n != self.me]

    def info(self, folder, stored=None):
        """(name, version) of an app, from wherever it is, or from /apps_off or /apps."""
        for d in (self.apps, self.off) if stored is None else (self.off if stored else self.apps,):
            try:
                with open(d + "/" + folder + "/metadata.json") as f:
                    got = json.load(f)
                return str(got.get("name") or folder), str(got.get("version") or "?")
            except (OSError, ValueError, AttributeError):
                pass
        return folder, "?"

    def twice(self):
        """Apps in both places: one was unloaded, then installed again."""
        stored = self.stored()
        return [n for n in self.loaded() if n in stored]

    def keep(self, folder, stored):
        """Of an app that is there twice, keep one, and put the other aside: it may have files in it."""
        make(self.home)
        make(self.home + "/spare")
        n = 1
        while exists("%s/spare/%s-%d" % (self.home, folder, n)):
            n += 1
        spare = "%s/spare/%s-%d" % (self.home, folder, n)
        os.rename((self.apps if stored else self.off) + "/" + folder, spare)
        return spare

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
            raise ValueError("Profiles are from a newer app")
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

    # ---- switching -------------------------------------------------------

    def plan(self, name, apps, values):
        """What a switch would do; nothing is changed yet."""
        loaded, stored, now = self.loaded(), self.stored(), self.all_settings()
        return {"name": name,
                "load": [a for a in apps if a in stored and a not in loaded],
                "unload": [a for a in loaded if a not in apps],
                "missing": [a for a in apps if a not in stored and a not in loaded and a != self.me],
                "values": {k: v for k, v in values.items() if now.get(k) != v}}

    def begin(self, plan):
        """Write a switch down. From here it is finished or undone, whatever happens."""
        now = self.all_settings()
        make(self.home)
        write(self.home + "/settings.before.json", now)
        write(self.home + "/switch.json", {
            "name": plan["name"], "load": plan["load"], "unload": plan["unload"], "values": plan["values"],
            "before": {"name": self.load()["current"], "apps": self.loaded(),
                       "values": {k: now.get(k) for k in plan["values"]}}})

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
        write(self.home + "/switch.json", {
            "name": was["before"]["name"], "load": was["unload"], "unload": was["load"],
            "values": was["before"]["values"], "before": self.load()["before"]})

    def finish(self):
        """Do what is written down, or the rest of it."""
        switch = self.cut_short()
        self.settle()
        make(self.off)
        for folder in switch["unload"]:
            self.move(folder, self.apps, self.off)
        for folder in switch["load"]:
            self.move(folder, self.off, self.apps)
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
        self.save(data)
        os.remove(self.home + "/switch.json")

    def move(self, folder, a, b):
        a, b = a + "/" + folder, b + "/" + folder
        if exists(a):
            if exists(b):
                raise ValueError(folder + " is on the badge twice")
            os.rename(a, b)
