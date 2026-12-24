"""Badge Profiles: which apps are on the badge, and its settings, as named sets to change between."""

import time

import machine
import settings
from app import App
from app_components.dialog import TextDialog
from events.input import BUTTON_TYPES, ButtonDownEvent, ButtonUpEvent
from system.eventbus import eventbus

from .badge import Badge

PAUSE, GAP = 500, 600  # ms: as the app opens, C and F are ignored until they have been up for PAUSE
HELD = 1000  # ms: with no C or F for this long, its release was missed
SHOWN, STEP, TOP = 5, 23, -48  # the rows on the screen at once, and where they go
LONGEST = 18  # letters in a profile's name

WHITE, GREY, BLUE = (0.92, 0.92, 0.92), (0.6, 0.6, 0.6), (0.65, 0.8, 1.0)
GREEN, AMBER, RED = (0.3, 1, 0.4), (1, 0.75, 0.2), (1, 0.4, 0.3)
WRONG = (OSError, ValueError, KeyError, TypeError, AttributeError, MemoryError)


class Row:
    def __init__(self, text, do=None, right="", colour=WHITE):
        self.text, self.do, self.right, self.colour = text, do, right, colour


class ProfilesApp(App):
    def __init__(self):
        super().__init__()
        self.badge = Badge(settings, __file__.split("/")[-2])
        self.stack = []        # the pages gone through to get here: (how to make it, the row picked)
        self.make = self.main  # makes the page: title, rows and hint
        self.title, self.rows, self.hint, self.picked = "", [], "", 0
        self.error = self.said = ""
        self.dialog = self.named = None
        self.work = None       # "wait", "drawn", then it is done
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
        if self.work == "drawn":
            self.work = None
            self.switch()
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
            twice = self.badge.twice()  # one was installed again meanwhile: it could go neither way
            self.make = (lambda: self.which(twice[0])) if twice else self.cut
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
        return "Badge Profiles", rows, "C: choose   F: leave"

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
        loaded, stored = b.loaded(), b.stored()
        ticked = set(b.load()["profiles"][name]["apps"] if name else loaded)
        every = [(b.info(a)[0], a, a not in loaded and a not in stored)
                 for a in set(loaded) | set(stored) | ticked]
        every.sort(key=lambda a: (a[0].lower(), a[1]))

        def tick(a):
            if a in ticked:
                ticked.remove(a)
            else:
                ticked.add(a)
            self.refresh()

        def page():
            rows = [Row(label, lambda a=a: tick(a), "gone" if gone and a in ticked else "yes" if a in ticked else "no",
                        AMBER if gone else GREEN if a in ticked else GREY) for label, a, gone in every]
            rows.append(Row("Save" if name else "Do it", done, colour=BLUE))
            return "%d of %d apps" % (len(ticked), len(every)), rows, "C: yes or no   F: leave it"

        def done():
            if name is None:
                return self.review(b.load()["current"], sorted(ticked), {})
            data = b.load()
            data["profiles"][name]["apps"] = sorted(ticked)
            b.save(data)
            self.back()
            self.said = "Saved. Switch to use it" if name == data["current"] else "Saved"

        self.go(page)

    # ---- switching -------------------------------------------------------

    def switch_to(self, name):
        p = self.badge.load()["profiles"][name]
        self.review(name, p["apps"], self.badge.values(p))

    def put_back(self):
        before = self.badge.load()["before"]
        self.review(before["name"], before["apps"], before["values"])

    def review(self, name, apps, values):
        """What will change, before it does."""
        b = self.badge
        twice = b.twice()
        if twice:
            return self.go(lambda: self.which(twice[0]))
        plan = b.plan(name, apps, values)
        if not (plan["load"] or plan["unload"] or plan["values"]):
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
            self.work = "wait"

        rows = [Row("Do it and restart", yes, colour=GREEN)]
        for what, right, colour in (("missing", "gone", RED), ("load", "load", WHITE), ("unload", "unload", GREY)):
            rows += [Row(b.info(a)[0], None, right, colour) for a in plan[what]]
        rows += [Row(k.replace("_", " "), None, "set", BLUE) for k in sorted(plan["values"])]
        self.go(lambda: ("What will change", rows, "C: do it   F: back"))

    def which(self, folder):
        """An app that was unloaded, then installed again."""
        def keep(stored):
            spare = self.badge.keep(folder, stored)
            if self.stack:
                self.back()
            else:
                self.home()
            self.said = "Other: " + spare.rsplit("/", 1)[-1]

        name = self.badge.info(folder)[0]
        return "Here twice: keep", [
            Row("Loaded one", lambda: keep(False), self.badge.info(folder, False)[1]),
            Row("Unloaded one", lambda: keep(True), self.badge.info(folder, True)[1]),
        ], name

    def cut(self):
        def undo():
            self.badge.undo()
            self.work = "wait"

        def finish():
            self.work = "wait"

        return "Switch cut short", [Row("Finish it", finish, colour=GREEN), Row("Undo it", undo, colour=AMBER)], \
            "C: choose   F: leave"

    def switch(self):
        try:
            self.badge.finish()
        except WRONG as e:
            self.home()
            self.error = str(e) or type(e).__name__
            return
        machine.reset()  # nothing of an unloaded app may stay running

    # ---- drawing ---------------------------------------------------------

    def draw(self, ctx):
        ctx.save()
        ctx.rgb(0, 0, 0).rectangle(-120, -120, 240, 240).fill()
        ctx.text_baseline = ctx.MIDDLE
        if self.dialog:
            self.dialog.draw(ctx)
        elif self.work:
            self.words(ctx, "Switching...", -10, 24, WHITE)
            self.words(ctx, "The badge will restart", 20, 15, GREY)
            self.work = "drawn"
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
