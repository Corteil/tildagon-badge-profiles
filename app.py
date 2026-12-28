"""Badge Profiles: which apps are on the badge, and its settings, as named sets to change between."""

import time

import machine
import settings
import vfs
import wifi
from app import App
from app_components.dialog import TextDialog
from events.input import BUTTON_TYPES, ButtonDownEvent, ButtonUpEvent
from system.eventbus import eventbus
from system.scheduler import scheduler

from . import sdcards
from .backup import Backup
from .badge import Badge, Twice, WhichCard, on_card
from .installer import Installer
from .secret import SHORTEST
from .store import INDEX, fetch, index, newer

PAUSE, GAP = 500, 600  # ms: as the app opens, C and F are ignored until they have been up for PAUSE
HELD = 1000  # ms: with no C or F for this long, its release was missed
SHOWN, STEP, TOP = 5, 23, -48  # the rows on the screen at once, and where they go
LONGEST = 18  # letters in a profile's name
SLICE = 100  # ms of copying between two looks at the screen
AGAIN = 3600  # s: after the daily look at the store failed, it isn't tried again for this long
WIFI_WAIT, NET_WAIT = 25000, 15  # ms for the Wi-Fi to connect, s for the store to answer

WHITE, GREY, BLUE = (0.92, 0.92, 0.92), (0.6, 0.6, 0.6), (0.65, 0.8, 1.0)
GREEN, AMBER, RED = (0.3, 1, 0.4), (1, 0.75, 0.2), (1, 0.4, 0.3)
WRONG = (OSError, ValueError, KeyError, TypeError, AttributeError, MemoryError)


def cards():
    """Where the SD hexpansion's app has put its cards."""
    return [path for _, path in vfs.mount() if path.startswith("/sdcard")]


def card_title(path):
    """What to call a card: its name, if it has one, and its place."""
    return sdcards.Card(path).title


def get(url):
    """Something to read a download from."""
    from requests import get
    for _ in range(4):
        # It would follow a redirect itself, but then wait for ever if that doesn't answer
        r = get(url, timeout=NET_WAIT, allow_redirects=False)
        if r.status_code == 200:
            return r.raw
        r.close()
        url = r.headers.get("Location")
        if not 300 < r.status_code < 400 or not url:
            break
    raise ValueError("Store error %d" % r.status_code)


class Row:
    def __init__(self, text, do=None, right="", colour=WHITE):
        self.text, self.do, self.right, self.colour = text, do, right, colour


class Typing:
    """Text typed on a keyboard, for where the firmware's TextDialog has its wheel of letters."""

    def __init__(self, title, text, unnamed):
        self.title, self.text, self.unnamed = title, text, unnamed
        self.at = len(text)    # where the cursor is
        self.shift = False
        self._result = None    # as TextDialog has it: the text, or False

    def key(self, button):
        name = button.name
        if BUTTON_TYPES["CANCEL"] in button:
            self._result = False
        elif BUTTON_TYPES["CONFIRM"] in button:
            self._result = self.text
        elif BUTTON_TYPES["LEFT"] in button:
            self.at = max(0, self.at - 1)
        elif BUTTON_TYPES["RIGHT"] in button:
            self.at = min(len(self.text), self.at + 1)
        elif button.find_parent_in_group("Keyboard") is None:
            return
        elif name == "SHIFT":  # the keyboards send it just before a capital
            self.shift = True
            return
        elif name == "BACKSPACE":
            if self.at:
                self.text = self.text[:self.at - 1] + self.text[self.at:]
                self.at -= 1
        elif name == "SPACE" or len(name) == 1:
            letter = " " if name == "SPACE" else name if self.shift else name.lower()
            if len(self.text) < LONGEST:
                self.text = self.text[:self.at] + letter + self.text[self.at:]
                self.at += 1
        self.shift = False

    def draw(self, ctx):
        ctx.text_align = ctx.CENTER
        ctx.font_size = 22
        ctx.rgb(0.8, 0.85, 1.0).move_to(0, -56).text(self.title)
        ctx.rgb(0.16, 0.26, 0.42).rectangle(-104, -20, 208, 40).fill()
        ctx.font_size = 26
        shown = self.text or self.unnamed
        while ctx.font_size > 12 and ctx.text_width(shown) > 192:
            ctx.font_size -= 1
        wide = ctx.text_width(shown)
        ctx.rgb(*(WHITE if self.text else GREY)).move_to(0, 0).text(shown)
        ctx.rgb(*GREEN).rectangle(ctx.text_width(self.text[:self.at]) - wide / 2, -14, 2, 28).fill()
        ctx.font_size = 15
        ctx.rgb(*GREY).move_to(0, 48).text("Enter: OK   Esc: back")


class ProfilesApp(App):
    def __init__(self):
        super().__init__()
        self.badge = Badge(settings, __file__.split("/")[-2], cards=cards, number=machine.unique_id().hex(),
                           mounts=lambda: [path for _, path in vfs.mount()])
        self.installer = Installer(self.badge, get)
        self.store = {}        # the store's apps that matter here, by folder
        self.stack = []        # the pages gone through to get here: (how to make it, the row picked)
        self.make = self.main  # makes the page: title, rows and hint
        self.title, self.rows, self.hint, self.picked = "", [], "", 0
        self.save = None       # what B does on this page, if there is something to save
        self.error = self.said = ""
        self.dialog = self.named = None
        self.work = None       # the steps of a switch or an update, while it is done
        self.tried = None      # when the daily look at the store was last begun
        self.then = None       # what to do after it, if the badge isn't to restart
        self.titles = {}       # what each card that is in is called, by its path
        self.switching = False
        self.restart = self.shown = False
        self.done = self.total = 0  # bytes to copy
        self.keys = False      # whether a key of a keyboard has been pressed
        self.down = {}         # buttons that are down: when the badge last sent it. It repeats a held one
        self.updated = self.paused = time.ticks_add(time.ticks_ms(), -2 * GAP)
        eventbus.on(ButtonDownEvent, self._down, self)
        eventbus.on(ButtonUpEvent, self._up, self)

    # ---- the buttons -----------------------------------------------------

    def update(self, delta):
        now = time.ticks_ms()
        if time.ticks_diff(now, self.updated) > GAP:  # just come to the front
            self.paused, self.down = now, {}
            if not self.dialog and not self.work:
                self.home()
        self.updated = now = time.ticks_ms()  # it may have been slow, which isn't being away
        if self.dialog and self.dialog._result is not None:
            text, self.dialog = self.dialog._result, None
            self.paused = now  # the button that ended it may still be down
            if text is not False:  # F
                text = text.strip()[:LONGEST].strip() or self.unnamed
                self.attempt(lambda: self.named(text))
        if self.work and self.shown:
            self.switch()
            self.updated = time.ticks_ms()  # it may have been slow
        return True

    def _repeated(self, key):
        """Whether a button is still down from before. Each has its own time: the badge can miss that one
        was let go, and then repeats it for ever, which mustn't stop the others."""
        now = time.ticks_ms()
        if time.ticks_diff(now, self.updated) > GAP:
            self.paused = now
        last, wait = self.down.get(key, (None, 0))
        if last is not None and time.ticks_diff(now, last) < wait:
            self.down[key] = now, wait
            return True
        early = time.ticks_diff(now, self.paused) < PAUSE
        self.down[key] = now, PAUSE if early else HELD
        return early

    def _up(self, event):
        self.down.pop(event.button.name, None)

    def _down(self, event):
        key = event.button.name
        for name in ("CANCEL", "CONFIRM", "UP", "DOWN", "RIGHT"):
            if BUTTON_TYPES[name] in event.button:
                break
        else:
            name = None
        if event.button.find_parent_in_group("Keyboard") is not None:
            self.keys = True
            if not self.dialog and not name:
                # As the screen says; and Cloud is save on the Keyboard Hexpansion, as F5 is on others
                name = {"C": "CONFIRM", "F": "CANCEL", "B": "RIGHT", "CLOUD": "RIGHT", "F5": "RIGHT"}.get(key)
        if self.dialog:
            # Not the button or key that opened it, while that is held
            if isinstance(self.dialog, Typing) and not (
                    (name in ("CANCEL", "CONFIRM") or key in self.down) and self._repeated(key)):
                self.dialog.key(event.button)
            return
        if not name:
            return
        if self.work and name == "CANCEL" and not self.switching and self.installer.sure and not self._repeated(key):
            self.work.close()
            self.work = None
            self.stopped("Stopped")
            return
        if self.work:
            return
        if name in ("UP", "DOWN"):
            if self.rows:
                self.picked = (self.picked + (1 if name == "DOWN" else -1)) % len(self.rows)
        elif self._repeated(key):
            return
        elif name == "RIGHT":
            if self.save:
                self.error = self.said = ""
                self.attempt(self.save)
        elif name == "CANCEL":
            self.error = self.said = ""
            if self.stack:
                self.attempt(self.back)
            else:
                self.minimise()
        elif self.rows and self.rows[self.picked].do:
            self.error = self.said = ""
            self.attempt(self.rows[self.picked].do)

    def attempt(self, do):
        """Do it; if it goes wrong say so, as an error from here would stop the app."""
        start = time.ticks_ms()
        try:
            do()
        except Twice as e:
            self.twice(e)
        except WhichCard:  # ask, then do it again
            self.select_card(do)
        except WRONG as e:
            self.error = str(e) or type(e).__name__
        finally:
            now = time.ticks_ms()
            if time.ticks_diff(now, start) > GAP:
                self.paused = now  # a button held all that time isn't pressed again
            self.updated = now

    # ---- moving round the pages ------------------------------------------

    def home(self):
        self.titles = {}  # another card may be in the same place now
        self.stack, self.make, self.picked = [], self.main, 0
        self.attempt(self.start)

    def start(self):
        self.title, self.rows, self.hint = "Badge Profiles", [], "F: leave"
        if self.installer.cut_short():
            self.badge.settle()
            self.make = self.half_put
        elif self.badge.cut_short():
            self.badge.settle()
            self.make = self.cut
        self.refresh()
        data = self.badge.load()
        if data.get("note"):  # from before the badge restarted
            self.said = data.pop("note")
            self.badge.save(data)

    def refresh(self):
        self.save = None
        self.title, self.rows, self.hint = self.make()
        self.picked = min(self.picked, max(0, len(self.rows) - 1))

    def go(self, make):
        was = self.make, self.picked
        self.make, self.picked = make, 0
        try:
            self.refresh()
        except WRONG:
            self.make, self.picked = was
            raise
        self.stack.append(was)

    def back(self):
        self.make, self.picked = self.stack.pop()
        self.refresh()

    def ask(self, title, text, unnamed, then):
        """then is given the name typed, or unnamed if there is none."""
        self.named, self.unnamed = then, unnamed
        if self.keyboard():
            self.dialog = Typing(title, text, unnamed)
        else:
            self.dialog = TextDialog(title, self)
            self.dialog.text = text

    def keyboard(self):
        """Whether there is one: the Keyboard Hexpansion's app runs, or a key has been pressed, on USB maybe."""
        return self.keys or any(type(a).__name__ == "KeyboardApp" for a in scheduler.apps)

    # ---- which SD card ---------------------------------------------------

    def title_of(self, path):
        if path not in self.titles:
            try:
                self.titles[path] = card_title(path)
            except WRONG:
                self.titles[path] = "SD card"
        return self.titles[path]

    def select_card(self, then=None):
        """Which card to write to; then what needed to know."""
        self.titles = {}

        def pick(path):
            self.badge.use_card(path)
            self.back()
            if then:
                self.attempt(then)

        def page():
            used = self.badge.chosen()
            rows = [Row(self.title_of(p), lambda p=p: pick(p), "in use" if p == used else "", GREEN if p == used else WHITE)
                    for p in sorted(self.badge.cards())]
            return "Select card", rows, "C: choose   F: back"

        self.go(page)

    def card_rows(self):
        """A line to change the card, where there is a choice."""
        if len(self.badge.cards()) < 2:
            return []
        used = self.badge.chosen()
        return [Row("SD card", self.select_card, self.title_of(used) if used else "choose", BLUE)]

    # ---- the pages -------------------------------------------------------

    def main(self):
        data = self.badge.load()
        rows = []
        loaded = self.badge.loaded()
        for name in sorted(data["profiles"]):
            right = ""
            if name == data["current"]:
                right = "in use" if sorted(data["profiles"][name]["apps"]) == loaded else "changed"
            rows.append(Row(name, lambda n=name: self.go(lambda: self.profile(n)), right,
                            GREEN if right == "in use" else AMBER if right else WHITE))
        rows.append(Row("New profile", self.save_new, colour=BLUE))
        rows.append(Row("Apps", lambda: self.go(self.apps), colour=BLUE))
        if self.badge.cards():
            rows.append(Row("Backup", lambda: self.go(self.backup_page), colour=BLUE))
        if data["before"]:
            rows.append(Row("Undo last change", self.put_back, colour=BLUE))
        return "Badge Profiles", rows, "C: choose   F: leave"

    def apps(self):
        """What can be done with the apps, without a profile."""
        rows = [Row("Load or unload", lambda: self.pick_apps(None), colour=BLUE),
                Row("Update apps", lambda: self.open_list(self.update_page), colour=BLUE),
                Row("Delete apps", lambda: self.open_list(self.delete_page, False), colour=BLUE)]
        if self.badge.cards():
            count = str(len(self.installer.library())) if self.badge.chosen() else ""
            rows.append(Row("Library", lambda: self.go(self.library), count, BLUE))
        to = self.badge.load().get("to", "card")
        rows.append(Row("Unload to", self.unload_to, "badge" if to == "badge" else "SD card" if self.badge.cards()
                        else "badge, no card", BLUE))
        rows += self.card_rows()
        if self.badge.cards() and "off" in [p for places in self.badge.places().values() for p in places]:
            rows.append(Row("Move to SD card", lambda: self.review(self.badge.plan_to_card()), colour=BLUE))
        return "Apps", rows, "C: choose   F: back"

    def unload_to(self):
        data = self.badge.load()
        data["to"] = "badge" if data.get("to", "card") == "card" else "card"
        self.badge.save(data)
        self.refresh()

    def profile(self, name):
        p = self.badge.load()["profiles"][name]
        on = lambda part: "off" if p.get(part) is None else "on"
        return name, [
            Row("Activate", lambda: self.switch_to(name), colour=GREEN),
            Row("Choose apps", lambda: self.pick_apps(name), str(len(p["apps"]))),
            Row("Wi-Fi", lambda: self.toggle(name, "wifi"), on("wifi")),
            Row("App settings", lambda: self.toggle(name, "app_settings"), on("app_settings")),
            Row("Overwrite", lambda: self.sure("Overwrite it?", "With current setup",
                                                  lambda: self.save_over(name))),
            Row("Rename", lambda: self.ask("New name", name, name, lambda new: self.rename(name, new))),
            Row("Delete profile", lambda: self.sure("Delete profile?", "Apps are not deleted", lambda: self.delete(name)),
                colour=RED),
        ], "C: choose   F: back"

    def sure(self, title, words, yes):
        self.go(lambda: (title, [Row("Yes", yes, colour=RED), Row(words, None, colour=GREY)], "C: yes   F: back"))

    def save_new(self):
        data = self.badge.load()
        n = 1
        while "Profile %d" % n in data["profiles"]:
            n += 1
        self.ask("Profile name", "", "Profile %d" % n, self.save_as)

    def save_as(self, name):
        data = self.badge.load()
        if name in data["profiles"]:
            raise ValueError("Name already taken")
        data["profiles"][name] = self.badge.capture()
        data["current"] = name
        self.badge.save(data)
        self.refresh()
        self.said = "Saved"

    def save_over(self, name):
        data = self.badge.load()
        p = data["profiles"][name]
        data["profiles"][name] = self.badge.capture(p.get("wifi") is not None, p.get("app_settings") is not None)
        data["current"] = name
        self.badge.save(data)
        self.back()
        self.said = "Saved"

    def rename(self, name, new):
        data = self.badge.load()
        if new == name:
            return
        if new in data["profiles"]:
            raise ValueError("Name already taken")
        data["profiles"][new] = data["profiles"].pop(name)
        for d in (data, data["before"]):
            for k in ("current", "name"):
                if d and d.get(k) == name:
                    d[k] = new
        self.badge.save(data)
        self.back()

    def delete(self, name):
        data = self.badge.load()
        del data["profiles"][name]
        for d in (data, data["before"]):
            for k in ("current", "name"):
                if d and d.get(k) == name:
                    d[k] = None
        self.badge.save(data)
        self.stack.pop()  # its own page
        self.back()
        self.said = "Deleted"

    def toggle(self, name, part):
        """Whether a profile keeps the Wi-Fi, or what apps have set: as they are now."""
        data = self.badge.load()
        p = data["profiles"][name]
        p[part] = self.badge.pick(self.badge.all_settings(), part) if p.get(part) is None else None
        self.badge.save(data)
        self.refresh()
        self.said = "Current settings saved" if p[part] is not None else ""

    def pick_apps(self, name):
        """The apps with a tick: a profile's, or (None) those on the badge now."""
        b = self.badge
        places, data = b.places(), b.load()
        ticked = set(data["profiles"][name]["apps"] if name else b.loaded())
        every = [(b.info(a)[0], a, "" if a in places else "no card" if b.is_away(a, data) else "missing")
                 for a in set(places) | ticked]
        every.sort(key=lambda a: (a[0].lower(), a[1]))

        def tick(a):
            if a in ticked:
                ticked.remove(a)
            else:
                ticked.add(a)
            self.refresh()

        def page():
            rows = [Row(label, lambda a=a: tick(a), missing if missing and a in ticked else "on" if a in ticked else "off",
                        AMBER if missing else GREEN if a in ticked else GREY) for label, a, missing in every]
            rows.append(Row("Save", done, colour=BLUE))
            self.save = done
            return "%d of %d apps" % (len(ticked), len(every)), rows, "C: on/off   F: back"

        def done():
            if name is None:
                return self.review(b.plan(b.load()["current"], sorted(ticked), {}))
            data = b.load()
            data["profiles"][name]["apps"] = sorted(ticked)
            b.save(data)
            self.back()
            self.said = "Saved, not applied yet" if name == data["current"] else "Saved"

        self.go(page)

    # ---- the app store ---------------------------------------------------

    def ask_store(self):
        """Get the store's list, and save it. If that fails, the one there was stays."""
        i = self.installer
        i.sure = True
        i.doing = "Connecting to Wi-Fi"
        if not wifi.status():
            try:
                wifi.connect()
            except OSError:  # the badge is still trying since it started, and won't be asked twice
                pass
            start = time.ticks_ms()
            while not wifi.status():
                if time.ticks_diff(time.ticks_ms(), start) > WIFI_WAIT:
                    raise ValueError("No Wi-Fi")
                yield None
        i.doing = "Checking the store"
        yield None  # so that the screen says so
        data = yield from fetch(get, INDEX)
        self.store = index(data, i.wanted())
        i.save_store(self.store)
        i.save_time(int(time.time()))

    def open_store(self, then):
        self.start_work(self.ask_store(), then)
        self.installer.doing = "Connecting to Wi-Fi"

    def open_list(self, page, daily=True):
        """A page of the saved list, if there is one: it opens at once, with no Wi-Fi.
        daily: first ask the store, if that was a day ago and there is Wi-Fi."""
        saved = self.store = self.installer.saved_store()
        if not saved:
            return self.open_store(lambda: self.go(page))
        now = int(time.time())
        if not daily or not wifi.status() or not self.installer.is_old(now) or (
                self.tried is not None and 0 <= now - self.tried < AGAIN):
            return self.go(page)
        self.tried = now
        wrong = []

        def steps():
            try:
                yield from self.ask_store()
            except WRONG as e:  # the saved one will do
                self.store = saved
                wrong.append(str(e) or type(e).__name__)

        def then():
            self.go(page)
            if wrong:
                self.error = wrong[0]
            else:
                self.said = "List refreshed"

        self.start_work(steps(), then)
        self.installer.doing = "Checking the store"

    def ask_again(self, folders):
        """Before a download: the saved list has no manifests, and may be old. The library has its own."""
        if [a for a in folders if "manifest" not in self.store[a]]:
            yield from self.ask_store()
            if [a for a in folders if a not in self.store]:
                raise ValueError("No longer in the store")

    def new_list(self):
        def then():
            self.picked = 0
            self.refresh()
            self.said = "List refreshed"

        self.open_store(then)

    def update_page(self):
        b, i = self.badge, self.installer
        shown = {"update": ("update", AMBER), "latest": ("latest", GREY), "gone": ("deleted", RED)}
        states = {a: i.state(a, item) for a, item in self.store.items()}
        every = sorted((("update", "latest", "gone").index(states[a]), item["name"].lower(), a)
                       for a, item in self.store.items())
        old = [a for _, _, a in every if states[a] == "update"]
        rows = [Row("Update all", lambda: self.install(old), str(len(old)), GREEN)] if len(old) > 1 else []
        for _, _, a in every:
            rows.append(Row(self.store[a]["name"], lambda a=a: self.go(lambda: self.store_app(a)), *shown[states[a]]))
        rows.insert(0, Row("Refresh list", self.new_list, colour=BLUE))
        if not every:
            return "No store apps", rows, "Nothing to update"
        # A saved list can't tell that there is nothing newer
        now = all("manifest" in item for item in self.store.values())
        return "%d to update" % len(old) if old else "All up to date" if now else "Saved list", rows, "C: choose   F: back"

    def delete_page(self):
        """The apps that can be deleted: only what the store has can be told from the user's own files."""
        def ask(a):
            self.sure("Delete %s?" % self.store[a]["name"], "Your files are kept", lambda: self.uninstall(a))

        here = sorted((item["name"].lower(), a) for a, item in self.store.items()
                      if self.installer.state(a, item) != "gone")
        rows = [Row(self.store[a]["name"], lambda a=a: ask(a), self.badge.info(a)[1]) for _, a in here]
        rows.append(Row("Refresh list", self.new_list, colour=BLUE))  # for an app installed since it was saved
        return "Delete an app" if here else "Nothing to delete", rows, "C: choose   F: back"

    # ---- the library on the SD card --------------------------------------

    def library(self):
        """The downloads on the card: they need no Wi-Fi."""
        self.store = self.installer.library()
        every = sorted((item["name"].lower(), a) for a, item in self.store.items())
        rows = [Row(self.store[a]["name"], lambda a=a: self.go(lambda: self.library_app(a)), self.store[a]["version"])
                for _, a in every]
        rows.append(Row("Add apps", lambda: self.open_list(self.add_page), colour=BLUE))
        return "Library", rows, "C: choose   F: back"

    def library_app(self, folder):
        i, item = self.installer, self.store[folder]
        gone, there = i.state(folder, item) == "gone", self.badge.info(folder)[1]
        if gone:
            text, colour = "Install", GREEN
        elif newer(item["version"], there):
            text, colour = "Update to", GREEN
        elif newer(there, item["version"]):
            text, colour = "Go back to", AMBER
        else:
            text, colour = "Reinstall", BLUE
        rows = [Row(text, lambda: self.install([folder]), item["version"], colour)]
        if i.kept(folder):
            rows.append(Row("Restores your files", None, "", GREY))
        rows.append(Row("Remove from card", lambda: self.sure("Remove it?", "App stays on badge" if not gone
                        else "Not on the badge", lambda: self.take_out(folder)), colour=RED))
        return item["name"], rows, "F: back" if gone else "Installed: " + there

    def take_out(self, folder):
        self.installer.unshelve(folder)
        self.stack.pop()  # its own page
        self.back()
        self.said = "Removed from card"

    def add_page(self):
        """The apps whose newest release isn't in the library."""
        have = self.installer.library()
        every = sorted((item["name"].lower(), a) for a, item in self.store.items()
                       if have.get(a, {}).get("hash") != item["hash"])
        rows = [Row("Add all", lambda: self.add([a for _, a in every]), str(len(every)), GREEN)] if len(every) > 1 else []
        rows += [Row(self.store[a]["name"], lambda a=a: self.add([a]), "update" if a in have else "add",
                     AMBER if a in have else WHITE) for _, a in every]
        rows.insert(0, Row("Refresh list", self.new_list, colour=BLUE))
        return "Add to library" if every else "All in library", rows, "C: choose   F: back"

    def add(self, folders):
        i = self.installer

        def steps():
            yield from self.ask_again(folders)
            for a in folders:
                self.about, self.done = self.store[a]["name"], 0
                yield None
                yield from i.add(a, self.store[a])

        def then():
            self.picked = 0
            self.refresh()
            self.said = "Saved to SD card"

        self.start_work(steps(), then)

    def store_app(self, folder):
        i, item = self.installer, self.store[folder]
        state, there = i.state(folder, item), self.badge.info(folder)[1]
        if state == "gone":
            rows = [Row("Install", lambda: self.install([folder]), item["version"], GREEN)]
        else:
            rows = [Row("Update to" if state == "update" else "Reinstall", lambda: self.install([folder]),
                        item["version"], GREEN if state == "update" else BLUE)]
        if i.kept(folder):
            rows.append(Row("Restores your files", None, "", GREY))
        return item["name"], rows, "Installed: " + there if state != "gone" else "F: back"

    def install(self, folders):
        i, b = self.installer, self.badge
        b.a_card()  # asks which, if it has to, before anything is begun
        lost = [a for a in folders if i.kept(a) and i.kept(a)[0] != "off" and i.kept(a)[0] not in b.cards_in()]

        def steps():
            i.aside, i.unsaved = 0, ""
            yield from self.ask_again(folders)
            for a in folders:
                loaded = "off" not in b.places().get(a, ["apps"]) and not on_card(b.places().get(a, ["apps"])[0])
                self.about = self.store[a]["name"]
                self.done = 0
                yield None
                yield from i.update(a, self.store[a], a in lost)
                self.restart = self.restart or loaded
            self.note("%d file%s set aside" % (i.aside, "" if i.aside == 1 else "s") if i.aside
                      else "Installed" + (", " + i.unsaved if i.unsaved else ""))

        def go():
            self.start_work(steps(), self.home)

        if lost:
            return self.go(lambda: ("Card not inserted", [Row("Install anyway", go, colour=AMBER)],
                                    "Your files are on it"))
        go()

    def uninstall(self, folder):
        i = self.installer
        self.badge.a_card()

        def steps():
            i.aside = 0
            item = self.store[folder]
            self.about = item["name"]
            loaded = self.badge.places()[folder][0] == "apps"
            if i.needs_store(folder):  # and what it has now, not what was saved
                yield from self.ask_store()
                item = self.store.get(folder, item)
                self.done = 0
            yield from i.delete(folder, item)
            self.restart = loaded
            self.note("Deleted" + (", your files kept" if i.kept(folder) else ""))

        self.start_work(steps(), self.home)

    def note(self, text):
        """Something to say once the badge has restarted."""
        data = self.badge.load()
        data["note"] = text
        self.badge.save(data)

    # ---- a backup of everything ------------------------------------------

    def backup_page(self):
        rows = [Row("Start back up", self.back_up, colour=GREEN)]
        there = Backup(self.installer).there()
        for number in sorted(there, key=lambda n: (n != self.badge.number, n)):
            rows.append(Row("Restore" if number == self.badge.number else "Restore badge " + number[:6],
                            lambda f=there[number]: self.open_backup(f), colour=BLUE))
        rows += self.card_rows()
        return "Backup", rows, "C: choose   F: back"

    def back_up(self):
        def start(words):
            if words is not None and len(words) < SHORTEST:
                raise ValueError("Use %d letters or more" % SHORTEST)

            def steps():
                yield from Backup(self.installer).make(words)
                self.note("Backed up to SD card")

            self.start_work(steps(), self.home)

        if not Backup(self.installer).has_wifi():
            return start(None)
        self.go(lambda: ("Wi-Fi password", [
            Row("Encrypt it", lambda: self.ask("Passphrase", "", "", start), colour=GREEN),
            Row("Leave it out", lambda: start(None), colour=BLUE)], "C: choose   F: back"))

    def open_backup(self, folder):
        backup = Backup(self.installer)
        got = backup.read(folder)
        names = sorted((app["name"].lower(), a) for a, app in got["apps"].items())

        def page():
            rows = [Row("Everything", lambda: sure("Restore all?", [a for _, a in names], True), str(len(names)), GREEN),
                    Row("Settings, profiles", lambda: sure("Settings back?", [], True), colour=BLUE)]
            return "Restore", rows + [Row(got["apps"][a]["name"], lambda a=a: sure("Restore app?", [a], False),
                                          got["apps"][a]["version"]) for _, a in names], "C: choose   F: back"

        def sure(title, apps, settings):
            self.sure(title, "Newer files are lost", lambda: password(apps, settings))

        def password(apps, settings):
            if not settings or not got["wifi"]:
                return start(apps, settings, None)
            self.go(lambda: ("Wi-Fi password", [
                Row("Type passphrase", lambda: self.ask("Passphrase", "", "", lambda w: start(apps, settings, w)), colour=GREEN),
                Row("Leave Wi-Fi as it is", lambda: start(apps, settings, None), colour=BLUE)], "C: choose   F: back"))

        def start(apps, settings, words):
            def steps():
                wifi = None
                if words is not None:
                    wifi = yield from backup.open_wifi(got, words)
                for a in apps:
                    self.installer.about, self.done = got["apps"][a]["name"], 0
                    if (yield from backup.put_app(folder, got, a)) and self.badge.places()[a][0] == "apps":
                        self.restart = True
                self.installer.about = ""
                if settings and (yield from backup.put_settings(got, wifi)):
                    self.restart = True
                self.note("Restored")

            self.start_work(steps(), self.home)

        self.go(page)

    def half_put(self):
        """The power went as a new copy took its place."""
        i = self.installer
        job = i.cut_short()

        def finish():
            i.sure = False
            self.start_work(i.finish(), self.home, job["place"] == "apps")

        def without():
            i.without_card()
            self.home()

        rows = [Row("Continue", finish, colour=GREEN)]
        if on_card(job["place"]) and job["place"] not in self.badge.cards_in():
            rows = [Row("Insert the SD card", None, colour=AMBER), Row("Keep on the badge", without, colour=BLUE)]
        return "Update interrupted", rows, job["folder"]

    # ---- switching -------------------------------------------------------

    def switch_to(self, name):
        b = self.badge
        p = b.load()["profiles"][name]
        self.careful(p["apps"], lambda apps: self.review(b.plan(name, apps, b.values(p))), name)

    def put_back(self):
        before = self.badge.load()["before"]
        self.careful(before["apps"], lambda apps: self.review(self.badge.plan(before["name"], apps, before["values"])))

    def careful(self, apps, then, name=None):
        """Ask first, if apps that the badge is hard to use without would be unloaded: a profile from before
        they were installed doesn't have them. then is given the apps to load; name: the profile to add them to."""
        b = self.badge
        lost = b.needed(apps)
        if not lost:
            return then(apps)

        def go_on(keep):
            more = sorted(list(apps) + lost) if keep else apps
            if keep and name:
                data = b.load()
                data["profiles"][name]["apps"] = more
                b.save(data)
            self.back()
            self.attempt(lambda: then(more))

        rows = [Row("Keep, add to profile" if name else "Keep", lambda: go_on(True), colour=GREEN),
                Row("Unload", lambda: go_on(False), colour=AMBER)]
        rows += [Row(b.info(a)[0], None, "", GREY) for a in lost]
        self.go(lambda: ("Keep the apps?" if len(lost) > 1 else "Keep this app?", rows, "C: choose   F: back"))

    def review(self, plan):
        """What will change, before it does."""
        b, name = self.badge, plan["name"]
        if plan["away"]:
            rows = [Row(b.info(a)[0], None, "no card", AMBER) for a in plan["away"]]
            return self.go(lambda: ("Insert SD card", rows, "F: back"))
        if not (plan["moves"] or plan["values"]):
            data = b.load()
            if data["current"] != name:
                data["current"] = name
                b.save(data)
                self.refresh()
            self.said = "No changes needed" if not plan["missing"] else "%d missing, no changes" % len(
                plan["missing"])
            return

        def yes():
            b.begin(plan)
            self.set_to_work(plan["bytes"])

        rows = [Row("Apply and restart" if self.touches(plan) else "Apply", yes, colour=GREEN)]
        to = [y for _, _, y in plan["moves"] if on_card(y)]
        if to and len(b.cards()) > 1:
            rows.append(Row("Unload to", None, self.title_of(b.cards_in()[to[0]]), BLUE))
        rows += [Row(b.info(a)[0], None, "missing", RED) for a in plan["missing"]]
        for a, x, y in plan["moves"]:
            right, colour = ("load", WHITE) if y == "apps" else ("to card" if on_card(y) else "unload", GREY)
            rows.append(Row(b.info(a)[0], None, right, colour))
        rows += [Row(k.replace("_", " "), None, "set", BLUE) for k in sorted(plan["values"])]
        self.go(lambda: ("Changes", rows, "C: apply   F: back"))

    def twice(self, e):
        folder, places = e.folder, e.places
        self.go(lambda: self.which(folder, places))

    def which(self, folder, places):
        """An app that was unloaded, then installed again."""
        def keep(place):
            self.badge.keep(folder, place, places)
            self.back()
            self.said = "Other copy set aside"

        def where(place):
            if len(self.badge.cards()) > 1:
                return "On " + self.title_of(self.badge.cards_in()[place])
            return "Copy on card"

        return "Found twice. Keep:", [
            Row("Loaded copy" if p == "apps" else "Unloaded copy" if p == "off" else where(p),
                lambda p=p: keep(p), self.badge.info(folder, p)[1]) for p in places], self.badge.info(folder)[0]

    def cut(self):
        def undo():
            self.badge.undo()
            self.set_to_work(0)

        return "Change interrupted", [Row("Continue", lambda: self.set_to_work(0), colour=GREEN), Row("Undo", undo, colour=AMBER)], \
            "C: choose   F: leave"

    def touches(self, switch):
        """Whether a switch changes what is running."""
        return bool(switch["values"]) or any("apps" in m for m in switch["moves"])

    def set_to_work(self, total):
        self.start_work(self.badge.steps(), None, self.touches(self.badge.cut_short()), total)

    def start_work(self, steps, then, restart=False, total=0):
        self.badge.using = None
        if len(self.badge.cards()) > 1 and self.badge.chosen():
            self.badge.using = self.badge.a_card()
        self.switching = then is None
        self.work, self.then, self.restart = steps, then, restart
        self.done, self.total, self.shown, self.about = 0, total, False, ""
        self.installer.doing, self.installer.about = "Starting", ""

    def stopped(self, why):
        """It didn't get to the end. Some apps may have been updated before that."""
        self.badge.using = None
        restart = self.restart
        if self.then and not restart and not self.installer.cut_short():
            self.attempt(self.refresh)
        else:
            self.home()
        if restart and not self.switching:
            self.go(lambda: ("Some apps updated", [Row("Restart the badge", machine.reset, colour=GREEN)], ""))
        self.error = why

    def switch(self):
        """Some of the work, so that the screen keeps up."""
        start = time.ticks_ms()
        try:
            while time.ticks_diff(time.ticks_ms(), start) < SLICE:
                n = next(self.work)
                if n is None:
                    self.shown = False
                    break
                self.done += n
        except StopIteration:
            self.work = self.badge.using = None
            if self.restart:
                machine.reset()  # nothing of an unloaded app may stay running
            elif self.then:
                return self.attempt(self.then)
            if not self.then:
                self.home()
                self.said = "Done"
        except WRONG as e:
            self.work = None
            self.stopped("" if isinstance(e, Twice) else str(e) or type(e).__name__)
            if isinstance(e, Twice):
                self.twice(e)

    # ---- drawing ---------------------------------------------------------

    def draw(self, ctx):
        ctx.save()
        ctx.rgb(0, 0, 0).rectangle(-120, -120, 240, 240).fill()
        ctx.text_baseline = ctx.MIDDLE
        if self.dialog:
            self.dialog.draw(ctx)
        elif self.work:
            self.words(ctx, "Applying..." if self.switching else self.installer.doing, -20, 24 if self.switching else 20, WHITE)
            if not self.switching:
                self.words(ctx, self.about or self.installer.about, -50, 16, BLUE, 180)
                if self.done:
                    self.words(ctx, "%d KB" % (self.done // 1024), 8, 16, BLUE)
                if self.installer.sure:
                    self.words(ctx, "F: stop", 93, 13, GREY)
            elif self.done:
                self.words(ctx, "Copied %d KB" % (self.done // 1024) + (
                    " of %d" % (self.total // 1024) if self.total else ""), 8, 16, BLUE)
                self.words(ctx, "Leave the SD card in", 32, 15, AMBER)
            if self.restart:
                self.words(ctx, "The badge will restart", 56, 15, GREY)
            self.shown = True
        else:
            self.draw_page(ctx)
        ctx.restore()

    def draw_page(self, ctx):
        self.words(ctx, self.title, -84, 20, (0.8, 0.85, 1.0), 150)
        first = max(0, min(self.picked - SHOWN // 2, len(self.rows) - SHOWN))
        for n, row in enumerate(self.rows[first:first + SHOWN]):
            y = TOP + n * STEP
            if first + n == self.picked:
                ctx.rgb(0.16, 0.26, 0.42).rectangle(-98, y - 11, 196, 22).fill()
            ctx.font_size = 16
            wide = ctx.text_width(row.right) if row.right else 0
            ctx.text_align = ctx.LEFT
            ctx.rgb(*row.colour).move_to(-92, y).text(self.fit(ctx, row.text, 178 - wide))
            if row.right:
                ctx.text_align = ctx.RIGHT
                ctx.rgb(*row.colour).move_to(92, y).text(row.right)
        for more, y in ((first > 0, -64), (first + SHOWN < len(self.rows), 60)):
            if more:
                ctx.rgb(*GREY).rectangle(-8, y, 16, 2).fill()
        if self.save and not (self.error or self.said):
            self.words(ctx, "B: save", 76, 13, GREY)
        self.words(ctx, self.error or self.said, 74, 14, RED if self.error else GREEN, 170)
        self.words(ctx, self.hint, 93, 13, GREY, 130)

    def fit(self, ctx, text, wide):
        if ctx.text_width(text) <= wide:
            return text
        while text and ctx.text_width(text + "...") > wide:
            text = text[:-1]
        return text + "..."

    def words(self, ctx, text, y, size, colour, wide=200):
        ctx.font_size = size
        ctx.text_align = ctx.CENTER
        ctx.rgb(*colour).move_to(0, y).text(self.fit(ctx, text, wide))


__app_export__ = ProfilesApp
