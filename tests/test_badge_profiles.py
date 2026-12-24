"""python3 tests/test_badge_profiles.py, or micropython: with stand-ins for the badge.

On MicroPython it also cuts the power at every write of a switch, on the badge's own kind of
filesystem (LittleFS, on a disk in memory). The EINVAL lines it prints are files that were open then.
"""

import json
import os
import sys

HERE = __file__.rsplit("/", 1)[0] if "/" in __file__ else "."
if HERE[0] != "/":
    HERE = os.getcwd() + "/" + HERE


class Module:
    pass


def module(name, **what):
    m = Module() if sys.implementation.name == "micropython" else type(sys)(name)
    m.__name__ = name
    for k, v in what.items():
        setattr(m, k, v)
    sys.modules[name] = m
    if "." in name:
        setattr(sys.modules[name.rsplit(".", 1)[0]], name.rsplit(".", 1)[1], m)
    return m


# ---- files ---------------------------------------------------------------

def put(path, text):
    at = ""
    for part in path.split("/")[1:-1]:
        at += "/" + part
        try:
            os.mkdir(at)
        except OSError:
            pass
    with open(path, "w") as f:
        f.write(text)


def get(path):
    with open(path) as f:
        return f.read()


def wipe(path):
    for n in os.listdir(path):
        p = path + "/" + n
        if os.stat(p)[0] & 0x4000:
            wipe(p)
            os.rmdir(p)
        else:
            os.remove(p)


class Settings:
    """The firmware's settings.py, word for word but for the path."""

    def __init__(self, path):
        self.path, self.got, self.changed = path, None, False

    def load(self):
        try:
            with open(self.path) as f:
                self.got = json.load(f)
        except Exception:
            self.got = {}
        self.changed = False

    def get(self, k, default=None):
        if self.got is None:
            self.load()
        return self.got.get(k, default)

    def set(self, k, v):
        if self.got is None:
            self.load()
        if v is None:
            self.got.pop(k, None)
        else:
            self.got[k] = v
        self.changed = True

    def save(self):
        if self.got is None:
            self.load()
        if self.changed:
            with open(self.path, "w") as f:
                json.dump(self.got, f)
            self.changed = False


# ---- the badge -----------------------------------------------------------

class Button:
    def __init__(self, name):
        self.name = name

    def __contains__(self, other):
        return other is self


class Event:
    def __init__(self, button):
        self.button = button


class App:
    gone = False

    def minimise(self):
        self.gone = True


class Dialog:
    def __init__(self, title, app):
        self.title, self._result, self.text = title, None, ""

    def draw(self, ctx):
        pass


class Clock:
    now = 10000

    def ticks_ms(self):
        return self.now

    def ticks_add(self, a, b):
        return a + b

    def ticks_diff(self, a, b):
        return a - b


resets = []
TYPES = {n: Button(n) for n in ("CANCEL", "CONFIRM", "UP", "DOWN", "LEFT", "RIGHT")}
bus = Module()
bus.on = lambda *a: None
module("settings")
module("machine", reset=lambda: resets.append(1))
module("app", App=App)
module("app_components")
module("app_components.dialog", TextDialog=Dialog)
module("events")
module("events.input", BUTTON_TYPES=TYPES, ButtonDownEvent=1, ButtonUpEvent=2)
module("system")
module("system.eventbus", eventbus=bus)
package = module("badge_profiles")
package.__path__ = [HERE + "/.."] if sys.implementation.name != "micropython" else HERE + "/.."
from badge_profiles import app as app_module, badge as badge_module

clock = app_module.time = Clock()
ROOT = os.getcwd() + "/tests_tmp"
SET = {"name": "Sam", "pattern": ["cylon", None], "wifi_ssid": "home", "wifi_password": "secret",
       "serial_link_port": 2, "update_channel": "latest"}
APPS = ("ace_commander", "tildagon_text", "serial_link")


def stock(root):
    """A badge with three apps, each with a file of the user's, and this app."""
    for a in APPS:
        put("%s/apps/%s/app.py" % (root, a), "# " + a)
        put("%s/apps/%s/metadata.json" % (root, a), json.dumps({"name": a.replace("_", " "), "version": "1.0"}))
        put("%s/apps/%s/files/mine.txt" % (root, a), "mine, " + a)
    put(root + "/apps/me/app.py", "")
    put(root + "/settings.json", json.dumps(SET))
    s = Settings(root + "/settings.json")
    return badge_module.Badge(s, "me", root)


def fresh():
    try:
        os.mkdir(ROOT)
    except OSError:
        pass
    wipe(ROOT)
    return stock(ROOT)


def whole(b, root):
    """Every app is there once, with all its files."""
    for a in APPS:
        at = [d for d in (b.apps, b.off) if badge_module.exists(d + "/" + a)]
        assert len(at) == 1, (a, at)
        assert get("%s/%s/files/mine.txt" % (at[0], a)) == "mine, " + a
        assert get("%s/%s/app.py" % (at[0], a)) == "# " + a
    assert badge_module.exists(root + "/apps/me/app.py")


def flip(b):
    """Save the badge as "all", then plan a switch to "work": one app, and other settings."""
    data = b.load()
    data["profiles"]["all"] = b.capture()
    data["current"] = "all"
    b.save(data)
    return b.plan("work", ["serial_link"], {"name": "Bench", "pattern": None, "utc_offset": 3600})


def test_a_switch_and_back():
    b = fresh()
    plan = flip(b)
    assert plan["unload"] == ["ace_commander", "tildagon_text"] and not plan["load"] and not plan["missing"]
    b.begin(plan)
    assert b.loaded() == sorted(APPS)  # nothing has moved yet
    b.finish()
    whole(b, ROOT)
    assert b.loaded() == ["serial_link"] and not b.cut_short()
    got = json.loads(get(ROOT + "/settings.json"))
    assert got["name"] == "Bench" and got["utc_offset"] == 3600 and "pattern" not in got
    assert got["wifi_password"] == "secret" and b.settings.get("name") == "Bench"
    assert json.loads(get(ROOT + "/badge_profiles/settings.before.json")) == SET
    before = b.load()["before"]
    b.begin(b.plan(before["name"], before["apps"], before["values"]))
    b.finish()
    whole(b, ROOT)
    assert b.loaded() == sorted(APPS) and json.loads(get(ROOT + "/settings.json")) == SET
    assert b.load()["current"] == "all"


def test_what_a_profile_keeps():
    b = fresh()
    p = b.capture()
    assert p["settings"] == {"name": "Sam", "pattern": ["cylon", None]} and p["wifi"] is p["app_settings"] is None
    assert "me" not in p["apps"] and "wifi_ssid" not in b.values(p) and "serial_link_port" not in b.values(p)
    p = b.capture(True, True)
    assert p["wifi"]["wifi_ssid"] == "home" and p["app_settings"] == {"serial_link_port": 2}
    b.settings.set("wifi_tx_power", 5)  # not saved by whoever set it
    b.settings.set("new_app_score", 99)
    values = b.plan("x", p["apps"], b.values(p))["values"]
    assert values == {"wifi_tx_power": None}, values  # an app the profile has not met keeps its own


def test_damaged_files_are_left_alone():
    b = fresh()
    b.save(b.load())
    for name in ("/badge_profiles/profiles.json", "/settings.json"):
        was = get(ROOT + name)
        put(ROOT + name, '{"half')
        b.settings.got = {}
        try:
            b.load()
            b.capture()
            assert False
        except ValueError as e:
            assert "damaged" in str(e)
        assert get(ROOT + name) == '{"half'
        put(ROOT + name, was)
    put(ROOT + "/badge_profiles/profiles.json", '{"version": 2, "profiles": {}}')
    try:
        b.load()
        assert False
    except ValueError:
        pass


def test_an_app_that_is_there_twice():
    b = fresh()
    put(ROOT + "/apps_off/serial_link/app.py", "# older")
    assert b.twice() == ["serial_link"]
    b.begin(b.plan("x", [], {}))
    try:
        b.finish()
        assert False
    except ValueError:
        pass
    assert get(ROOT + "/apps_off/serial_link/app.py") == "# older"  # neither was written over
    assert b.keep("serial_link", False).endswith("spare/serial_link-1")
    assert not b.twice()
    b.finish()
    whole(b, ROOT)
    put(ROOT + "/apps/serial_link/app.py", "# newer")
    assert b.keep("serial_link", True).endswith("spare/serial_link-1") is False
    whole(b, ROOT)


# ---- cutting the power ---------------------------------------------------

class Cut(Exception):
    pass


class Disk:
    """A flash chip in memory, whose power goes after so many writes, part way through one."""
    SIZE = 4096

    def __init__(self, data=None):
        self.data = data or bytearray(b"\xff" * (self.SIZE * 96))
        self.left = None
        self.dead = False  # after a cut: MicroPython still tries to close files it had open

    def readblocks(self, n, buf, offset=0):
        if self.dead:
            return 5
        at = n * self.SIZE + offset
        buf[:] = self.data[at:at + len(buf)]

    def power(self):
        if self.left is not None:
            self.left -= 1
            if self.left < 0:
                self.dead = True
                raise Cut
            return self.left == 0
        return False

    def writeblocks(self, n, buf, offset=0):
        if self.dead:
            return 5
        last = self.power()
        at = n * self.SIZE + offset
        many = len(buf) // 2 if last else len(buf)
        self.data[at:at + many] = bytes(buf)[:many]

    def ioctl(self, op, arg):
        if self.dead:
            return 5
        if op == 4:
            return len(self.data) // self.SIZE
        if op == 5:
            return self.SIZE
        if op == 6:
            last = self.power()
            many = self.SIZE // 2 if last else self.SIZE
            self.data[arg * self.SIZE:arg * self.SIZE + many] = b"\xff" * many
        return 0


def test_the_power_cut_at_every_write():
    try:
        import vfs
        vfs.VfsLfs2
    except (ImportError, AttributeError):
        print("(only on MicroPython)")
        return
    first = Disk()
    vfs.VfsLfs2.mkfs(first)
    root, disks = "/cut", [first]

    def on():
        disk = Disk(first.data)
        disks[0] = disk
        vfs.mount(vfs.VfsLfs2(disk), root)
        return badge_module.Badge(Settings(root + "/settings.json"), "me", root)

    def off():
        disks[0].dead = True
        try:
            vfs.umount(root)
        except (Cut, OSError):
            pass

    def cut(left, do):
        """Whether the power went before it was done."""
        b = on()
        disks[0].left = left
        try:
            do(b)
            return disks[0].left <= 0
        except (Cut, OSError):  # closing a file once the power is off
            assert disks[0].dead
            return True
        finally:
            off()

    vfs.mount(vfs.VfsLfs2(first), root)
    stock(root)
    b = badge_module.Badge(Settings(root + "/settings.json"), "me", root)
    plan = flip(b)
    vfs.umount(root)
    start = bytes(first.data)
    old, new = sorted(APPS), ["serial_link"]

    def go(b):
        b.begin(plan)
        b.finish()

    def undo(b):
        b.undo()
        b.finish()

    def look(b, again=None):
        """The state a badge starts in after a cut; whether there is a switch to finish."""
        if b.cut_short():
            b.settle()
        whole(b, root)
        got = json.loads(get(root + "/settings.json"))
        assert got["wifi_password"] == "secret" and got["name"] in ("Sam", "Bench")
        b.load()
        if b.cut_short():
            return True
        assert (b.loaded(), got["name"], b.load()["current"]) in ((old, "Sam", "all"), (new, "Bench", "work"))
        return False

    n = cuts = resumed = 0
    while True:
        n += 1
        for how in ("finish", "undo"):
            first.data[:] = start
            if not cut(n, go):
                break
            cuts += 1
            b = on()
            waiting = look(b)
            off()
            if not waiting:
                continue
            resumed += 1
            again = badge_module.Badge.finish if how == "finish" else undo
            # and the power goes again while that is put right, sooner or later
            if cut(n % 7 + 1, again):
                b = on()
                if look(b):
                    b.finish()
            else:
                b = on()
            assert not b.cut_short() and not look(b)
            if how == "finish":
                assert b.loaded() == new and b.load()["current"] == "work"
            off()
        else:
            continue
        break
    print("power cut %d times, %d left to finish or undo" % (cuts, resumed))
    assert cuts > 40 and resumed > 20


# ---- the pages -----------------------------------------------------------

class Ctx:
    CENTER, MIDDLE, LEFT, RIGHT = "center", "middle", "left", "right"

    def __init__(self):
        self.words = []

    def rgb(self, *c):
        assert len(c) == 3 and all(0 <= v <= 1 for v in c)
        return self

    def move_to(self, x, y):
        self.x, self.y = x, y
        return self

    def text_width(self, text):
        return len(text) * self.font_size * 0.5

    def text(self, words):
        wide = self.text_width(words)
        a = {"center": self.x - wide / 2, "left": self.x, "right": self.x - wide}[self.text_align]
        for x in (a, a + wide):
            assert x * x + self.y ** 2 < 120 ** 2, (words, x, self.y)
        self.words.append(words)
        return self

    def __getattr__(self, name):
        return lambda *a: self


def wait(a, ms):
    for _ in range(ms // 50):
        clock.now += 50
        a.update(50)


def tap(a, *names):
    for name in names:
        wait(a, 100)
        a._down(Event(TYPES[name]))
        a._up(Event(TYPES[name]))
        drawn(a)


def drawn(a):
    ctx = Ctx()
    a.draw(ctx)
    return ctx.words


def choose(a, text):
    """Go down to a row, and press C."""
    rows = [r.text for r in a.rows]
    while a.picked != rows.index(text):
        tap(a, "DOWN")
    tap(a, "CONFIRM")


def typed(a, text):
    a.dialog._result = text
    wait(a, 700)


def opened(b):
    a = app_module.ProfilesApp()
    a.badge = badge_module.Badge(b.settings, "me", ROOT)
    a.update(0)
    wait(a, 700)
    drawn(a)
    return a


def test_the_pages():
    a = opened(fresh())
    del resets[:]
    assert [r.text for r in a.rows] == ["Save as a new one", "Load, unload apps"]
    choose(a, "Save as a new one")
    typed(a, "")
    assert a.said == "Saved" and [(r.text, r.right) for r in a.rows][0] == ("Profile 1", "on")
    choose(a, "Save as a new one")
    typed(a, "Work" + "x" * 40)
    choose(a, "Workxxxxxxxxxxxxxx")
    choose(a, "Rename")
    typed(a, "Work")
    assert [(r.text, r.right) for r in a.rows][:2] == [("Profile 1", ""), ("Work", "on")]
    choose(a, "Work")
    choose(a, "Its apps")
    assert a.title == "3 of 3 apps" and "me" not in [r.text for r in a.rows]
    choose(a, "ace commander")
    choose(a, "tildagon text")
    choose(a, "Save")
    assert a.title == "Work" and a.said == "Saved. Switch to use it"
    tap(a, "CANCEL")
    assert (a.rows[1].text, a.rows[1].right) == ("Work", "changed")
    choose(a, "Work")
    choose(a, "Switch to it")
    assert [(r.text, r.right) for r in a.rows[1:]] == [("ace commander", "unload"), ("tildagon text", "unload")]
    assert not a.badge.cut_short()
    tap(a, "UP", "UP", "UP")
    choose(a, "Do it and restart")
    assert not resets and "Switching..." in drawn(a)
    wait(a, 50)
    assert resets == [1] and a.badge.loaded() == ["serial_link"]
    whole(a.badge, ROOT)
    a = opened(a.badge)
    assert (a.rows[1].text, a.rows[1].right) == ("Work", "on")
    choose(a, "Put it back")
    choose(a, "Do it and restart")
    wait(a, 50)
    assert len(resets) == 2 and a.badge.loaded() == sorted(APPS)
    a = opened(a.badge)
    choose(a, "Load, unload apps")
    choose(a, "Do it")
    assert a.said == "Nothing to load or unload"
    choose(a, "serial link")
    choose(a, "Do it")
    assert [r.text for r in a.rows[1:]] == ["serial link"]
    tap(a, "CANCEL")
    assert a.title == "2 of 3 apps"
    tap(a, "CANCEL", "CANCEL")
    assert a.gone and a.badge.loaded() == sorted(APPS)


def test_what_else_a_profile_may_keep():
    a = opened(fresh())
    choose(a, "Save as a new one")
    typed(a, "Work")
    choose(a, "Work")
    choose(a, "Wi-Fi")
    choose(a, "Apps' settings")
    p = a.badge.load()["profiles"]["Work"]
    assert p["wifi"]["wifi_password"] == "secret" and p["app_settings"] == {"serial_link_port": 2}
    choose(a, "Wi-Fi")
    a.badge.settings.set("name", "Alex")
    choose(a, "Save over it")
    assert a.title == "Save over it?"
    choose(a, "Yes")
    p = a.badge.load()["profiles"]["Work"]
    assert p["wifi"] is None and p["app_settings"] and p["settings"]["name"] == "Alex" and a.title == "Work"
    choose(a, "Delete")
    tap(a, "CANCEL")
    choose(a, "Delete")
    choose(a, "Yes")
    assert a.badge.load()["profiles"] == {} and a.title == "Badge Profiles" and not a.stack
    whole(a.badge, ROOT)


def test_names():
    a = opened(fresh())
    for name in ("One", "Two"):
        choose(a, "Save as a new one")
        typed(a, name)
    choose(a, "Save as a new one")
    typed(a, "One")
    assert a.error == "That name is taken"
    choose(a, "Save as a new one")
    typed(a, False)
    assert len(a.badge.load()["profiles"]) == 2 and not a.dialog
    choose(a, "Two")
    choose(a, "Rename")
    typed(a, "One")
    assert a.error == "That name is taken" and a.title == "Two"


def test_a_missing_app():
    a = opened(fresh())
    choose(a, "Save as a new one")
    typed(a, "Work")
    wipe(ROOT + "/apps/serial_link")
    os.rmdir(ROOT + "/apps/serial_link")
    choose(a, "Work")
    choose(a, "Its apps")
    assert ("serial_link", "gone") in [(r.text, r.right) for r in a.rows]
    tap(a, "CANCEL")
    choose(a, "Switch to it")
    assert a.said == "1 gone, no other change"
    a.badge.settings.set("name", "Alex")
    choose(a, "Switch to it")
    assert [(r.text, r.right) for r in a.rows[1:]] == [("serial_link", "gone"), ("name", "set")]


def test_a_switch_that_was_cut_short():
    for how, want in (("Finish it", ["serial_link"]), ("Undo it", sorted(APPS))):
        b = fresh()
        b.begin(flip(b))
        os.mkdir(ROOT + "/apps_off")
        os.rename(ROOT + "/apps/tildagon_text", ROOT + "/apps_off/tildagon_text")  # and the power went
        a = opened(b)
        assert a.title == "Switch cut short"
        del resets[:]
        choose(a, how)
        wait(a, 50)
        assert resets and b.loaded() == want and not b.cut_short()
        whole(b, ROOT)
        assert json.loads(get(ROOT + "/settings.json"))["name"] == ("Bench" if how == "Finish it" else "Sam")


def test_cut_short_and_installed_again():
    b = fresh()
    b.begin(flip(b))
    os.mkdir(ROOT + "/apps_off")
    os.rename(ROOT + "/apps/tildagon_text", ROOT + "/apps_off/tildagon_text")
    put(ROOT + "/apps/tildagon_text/app.py", "# from the store")
    a = opened(b)
    assert a.title == "Here twice: keep"
    choose(a, "Unloaded one")
    assert a.title == "Switch cut short"
    choose(a, "Undo it")
    wait(a, 50)
    whole(b, ROOT)
    assert b.loaded() == sorted(APPS)


def test_twice_before_a_switch():
    b = fresh()
    a = opened(b)
    choose(a, "Save as a new one")
    typed(a, "Work")
    put(ROOT + "/apps_off/serial_link/app.py", "# older")
    a.badge.settings.set("name", "Alex")
    choose(a, "Work")
    choose(a, "Switch to it")
    assert a.title == "Here twice: keep"
    choose(a, "Loaded one")
    assert a.title == "Work" and a.said == "Other: serial_link-1"
    whole(b, ROOT)


def test_a_switch_that_fails():
    b = fresh()
    a = opened(b)
    choose(a, "Load, unload apps")
    choose(a, "serial link")
    choose(a, "Do it")
    real, before = badge_module.os, resets[:]

    class Os:
        def __getattr__(self, name):
            return getattr(real, name)

        def rename(self, x, y):
            if x.endswith("serial_link"):
                raise OSError(5, "EIO")
            real.rename(x, y)

    badge_module.os = Os()
    try:
        choose(a, "Do it and restart")
        wait(a, 50)
    finally:
        badge_module.os = real
    assert resets == before and a.title == "Switch cut short" and a.error
    choose(a, "Undo it")
    wait(a, 50)
    whole(b, ROOT)
    assert b.loaded() == sorted(APPS)


def test_a_held_c_and_f():
    b = fresh()
    a = app_module.ProfilesApp()
    a.badge = b
    for _ in range(20):  # still held from opening the app
        wait(a, 300)
        a._down(Event(TYPES["CONFIRM"]))
    assert not a.dialog
    wait(a, 700)
    choose(a, "Load, unload apps")
    a._down(Event(TYPES["CONFIRM"]))
    was = a.rows[0].right
    for _ in range(9):
        wait(a, 300)
        a._down(Event(TYPES["CONFIRM"]))
    assert a.rows[0].right == was != "yes"
    for _ in range(9):
        a._down(Event(TYPES["CANCEL"]))
        wait(a, 300)
    assert not a.gone and a.title == "Badge Profiles"


def test_long_names():
    b = fresh()
    put(ROOT + "/apps/long/metadata.json", json.dumps({"name": "W" * 60, "version": "1"}))
    put(ROOT + "/apps/odd/metadata.json", "[1]")
    for n in range(12):
        put("%s/apps/app%d/app.py" % (ROOT, n), "")
    a = opened(b)
    choose(a, "Load, unload apps")
    for _ in range(20):
        tap(a, "DOWN")


failed = 0
only = sys.argv[1:]
for name, test in sorted(globals().copy().items()):
    if name.startswith("test_") and (not only or name in only):
        try:
            test()
            print("ok", name)
        except Exception as e:
            failed += 1
            print("FAIL", name)
            if hasattr(sys, "print_exception"):
                sys.print_exception(e)
            else:
                import traceback
                traceback.print_exc()
fresh()
wipe(ROOT)
os.rmdir(ROOT)
print("%d FAILED" % failed if failed else "ALL OK")
sys.exit(1 if failed else 0)
