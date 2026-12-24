"""Badge Profiles: which apps are on the badge, and its settings, as named sets to change between."""

import time

import machine
import settings
import vfs
from app import App
from app_components.dialog import TextDialog
from events.input import BUTTON_TYPES, ButtonDownEvent, ButtonUpEvent
from system.eventbus import eventbus

from .badge import Badge, Twice, on_card

PAUSE, GAP = 500, 600  # ms: as the app opens, C and F are ignored until they have been up for PAUSE
HELD = 1000  # ms: with no C or F for this long, its release was missed
SHOWN, STEP, TOP = 5, 23, -48  # the rows on the screen at once, and where they go
LONGEST = 18  # letters in a profile's name
SLICE = 100  # ms of copying between two looks at the screen

WHITE, GREY, BLUE = (0.92, 0.92, 0.92), (0.6, 0.6, 0.6), (0.65, 0.8, 1.0)
GREEN, AMBER, RED = (0.3, 1, 0.4), (1, 0.75, 0.2), (1, 0.4, 0.3)
WRONG = (OSError, ValueError, KeyError, TypeError, AttributeError, MemoryError)


def cards():
    """Where the SD hexpansion's app has put its cards."""
    return [path for _, path in vfs.mount() if path.startswith("/sdcard")]


class Row:
    def __init__(self, text, do=None, right="", colour=WHITE):
        self.text, self.do, self.right, self.colour = text, do, right, colour


class ProfilesApp(App):
    def __init__(self):
        super().__init__()
        self.badge = Badge(settings, __file__.split("/")[-2], cards=cards, number=machine.unique_id().hex())
        self.stack = []        # the pages gone through to get here: (how to make it, the row picked)
        self.make = self.main  # makes the page: title, rows and hint
        self.title, self.rows, self.hint, self.picked = "", [], "", 0
        self.error = self.said = ""
        self.dialog = self.named = None
        self.work = None       # the steps of a switch, while it is done
        self.restart = self.shown = False
        self.done = self.total = 0  # bytes to copy
        self.down = {}         # C and F while down: when the badge last sent it. It repeats a held button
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
        self.updated = now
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

    def _repeated(self, name):
        now = time.ticks_ms()
        if time.ticks_diff(now, self.updated) > GAP or time.ticks_diff(now, self.paused) < PAUSE:
            self.paused = now
            return True
        last = self.down.get(name)
        self.down[name] = now
        return last is not None and time.ticks_diff(now, last) < HELD

    def _up(self, event):
        for name in ("CANCEL", "CONFIRM"):
            if BUTTON_TYPES[name] in event.button:
                self.down.pop(name, None)

    def _down(self, event):
        for name in ("CANCEL", "CONFIRM", "UP", "DOWN"):
            if BUTTON_TYPES[name] in event.button:
                break
        else:
            return
        if self.dialog or self.work:
            return
        if name in ("UP", "DOWN"):
            if self.rows:
                self.picked = (self.picked + (1 if name == "DOWN" else -1)) % len(self.rows)
        elif self._repeated(name):
            return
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
        try:
            do()
        except Twice as e:
            self.twice(e)
        except WRONG as e:
            self.error = str(e) or type(e).__name__

    # ---- moving round the pages ------------------------------------------

    def home(self):
        self.stack, self.make, self.picked = [], self.main, 0
        self.attempt(self.start)

    def start(self):
        self.title, self.rows, self.hint = "Badge Profiles", [], "F: leave"
        if self.badge.cut_short():
            self.badge.settle()
            self.make = self.cut
        self.refresh()

    def refresh(self):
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
        self.dialog = TextDialog(title, self)
        self.dialog.text = text

    # ---- the pages -------------------------------------------------------

    def main(self):
        data = self.badge.load()
        rows = []
        loaded = self.badge.loaded()
        for name in sorted(data["profiles"]):
            right = ""
            if name == data["current"]:
                right = "on" if sorted(data["profiles"][name]["apps"]) == loaded else "changed"
            rows.append(Row(name, lambda n=name: self.go(lambda: self.profile(n)), right,
                            GREEN if right == "on" else AMBER if right else WHITE))
        rows.append(Row("Save as a new one", self.save_new, colour=BLUE))
        rows.append(Row("Load, unload apps", lambda: self.pick_apps(None), colour=BLUE))
        if data["before"]:
            rows.append(Row("Put it back", self.put_back, colour=BLUE))
        to = data.get("to", "card")
        rows.append(Row("Unload to", self.unload_to, "badge" if to == "badge" else "SD card" if self.badge.cards()
                        else "badge, no card", BLUE))
        if self.badge.cards() and "off" in [p for places in self.badge.places().values() for p in places]:
            rows.append(Row("Unloaded to card", lambda: self.review(self.badge.plan_to_card()), colour=BLUE))
        return "Badge Profiles", rows, "C: choose   F: leave"

    def unload_to(self):
        data = self.badge.load()
        data["to"] = "badge" if data.get("to", "card") == "card" else "card"
        self.badge.save(data)
        self.refresh()

    def profile(self, name):
        p = self.badge.load()["profiles"][name]
        on = lambda part: "off" if p.get(part) is None else "on"
        return name, [
            Row("Switch to it", lambda: self.switch_to(name), colour=GREEN),
            Row("Its apps", lambda: self.pick_apps(name), str(len(p["apps"]))),
            Row("Wi-Fi", lambda: self.toggle(name, "wifi"), on("wifi")),
            Row("Apps' settings", lambda: self.toggle(name, "app_settings"), on("app_settings")),
            Row("Save over it", lambda: self.sure("Save over it?", "with the badge as it is now",
                                                  lambda: self.save_over(name))),
            Row("Rename", lambda: self.ask("New name", name, name, lambda new: self.rename(name, new))),
            Row("Delete", lambda: self.sure("Delete it?", "No app is deleted", lambda: self.delete(name)),
                colour=RED),
        ], "C: choose   F: back"

    def sure(self, title, words, yes):
        self.go(lambda: (title, [Row("Yes", yes, colour=RED)], words))

    def save_new(self):
        data = self.badge.load()
        n = 1
        while "Profile %d" % n in data["profiles"]:
            n += 1
        self.ask("Its name", "", "Profile %d" % n, self.save_as)

    def save_as(self, name):
        data = self.badge.load()
        if name in data["profiles"]:
            raise ValueError("That name is taken")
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
            raise ValueError("That name is taken")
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
        self.said = "Keeps what is set now" if p[part] is not None else ""

    def pick_apps(self, name):
        """The apps with a tick: a profile's, or (None) those on the badge now."""
        b = self.badge
        places, away = b.places(), b.load().get("away", {})
        ticked = set(b.load()["profiles"][name]["apps"] if name else b.loaded())
        every = [(b.info(a)[0], a, "" if a in places else "card out" if a in away else "gone")
                 for a in set(places) | ticked]
        every.sort(key=lambda a: (a[0].lower(), a[1]))

        def tick(a):
            if a in ticked:
                ticked.remove(a)
            else:
                ticked.add(a)
            self.refresh()

        def page():
            rows = [Row(label, lambda a=a: tick(a), missing if missing and a in ticked else "yes" if a in ticked else "no",
                        AMBER if missing else GREEN if a in ticked else GREY) for label, a, missing in every]
            rows.append(Row("Save" if name else "Do it", done, colour=BLUE))
            return "%d of %d apps" % (len(ticked), len(every)), rows, "C: yes or no   F: leave it"

        def done():
            if name is None:
                return self.review(b.plan(b.load()["current"], sorted(ticked), {}))
            data = b.load()
            data["profiles"][name]["apps"] = sorted(ticked)
            b.save(data)
            self.back()
            self.said = "Saved. Switch to use it" if name == data["current"] else "Saved"

        self.go(page)

    # ---- switching -------------------------------------------------------

    def switch_to(self, name):
        p = self.badge.load()["profiles"][name]
        self.review(self.badge.plan(name, p["apps"], self.badge.values(p)))

    def put_back(self):
        before = self.badge.load()["before"]
        self.review(self.badge.plan(before["name"], before["apps"], before["values"]))

    def review(self, plan):
        """What will change, before it does."""
        b, name = self.badge, plan["name"]
        if plan["away"]:
            rows = [Row(b.info(a)[0], None, "card out", AMBER) for a in plan["away"]]
            return self.go(lambda: ("Put its card in", rows, "F: back"))
        if not (plan["moves"] or plan["values"]):
            data = b.load()
            if data["current"] != name:
                data["current"] = name
                b.save(data)
                self.refresh()
            self.said = "Nothing to load or unload" if not plan["missing"] else "%d gone, no other change" % len(
                plan["missing"])
            return

        def yes():
            b.begin(plan)
            self.set_to_work(plan["bytes"])

        rows = [Row("Do it and restart" if self.touches(plan) else "Do it", yes, colour=GREEN)]
        rows += [Row(b.info(a)[0], None, "gone", RED) for a in plan["missing"]]
        for a, x, y in plan["moves"]:
            right, colour = ("load", WHITE) if y == "apps" else ("to card" if on_card(y) else "unload", GREY)
            rows.append(Row(b.info(a)[0], None, right, colour))
        rows += [Row(k.replace("_", " "), None, "set", BLUE) for k in sorted(plan["values"])]
        self.go(lambda: ("What will change", rows, "C: do it   F: back"))

    def twice(self, e):
        folder, places = e.folder, e.places
        self.go(lambda: self.which(folder, places))

    def which(self, folder, places):
        """An app that was unloaded, then installed again."""
        def keep(place):
            self.badge.keep(folder, place, places)
            self.back()
            self.said = "The other is in spare"

        return "Here twice: keep", [
            Row("Loaded one" if p == "apps" else "Unloaded one" if p == "off" else "One on card",
                lambda p=p: keep(p), self.badge.info(folder, p)[1]) for p in places], self.badge.info(folder)[0]

    def cut(self):
        def undo():
            self.badge.undo()
            self.set_to_work(0)

        return "Switch cut short", [Row("Finish it", lambda: self.set_to_work(0), colour=GREEN), Row("Undo it", undo, colour=AMBER)], \
            "C: choose   F: leave"

    def touches(self, switch):
        """Whether a switch changes what is running."""
        return bool(switch["values"]) or any("apps" in m for m in switch["moves"])

    def set_to_work(self, total):
        self.restart = self.touches(self.badge.cut_short())
        self.done, self.total, self.shown = 0, total, False
        self.work = self.badge.steps()

    def switch(self):
        """Some of the switch, so that the screen keeps up."""
        start = time.ticks_ms()
        try:
            while time.ticks_diff(time.ticks_ms(), start) < SLICE:
                self.done += next(self.work)
        except StopIteration:
            self.work = None
            if self.restart:
                machine.reset()  # nothing of an unloaded app may stay running
            self.home()
            self.said = "Done"
        except WRONG as e:
            self.work = None
            self.home()
            if isinstance(e, Twice):
                self.twice(e)
            else:
                self.error = str(e) or type(e).__name__

    # ---- drawing ---------------------------------------------------------

    def draw(self, ctx):
        ctx.save()
        ctx.rgb(0, 0, 0).rectangle(-120, -120, 240, 240).fill()
        ctx.text_baseline = ctx.MIDDLE
        if self.dialog:
            self.dialog.draw(ctx)
        elif self.work:
            self.words(ctx, "Switching...", -20, 24, WHITE)
            if self.done:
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
