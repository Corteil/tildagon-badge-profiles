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
module("machine", reset=lambda: resets.append(1), unique_id=lambda: b"\x01\x02")
if sys.implementation.name != "micropython":
    module("vfs", mount=lambda: [])
module("app", App=App)
module("app_components")
module("app_components.dialog", TextDialog=Dialog)
module("events")
module("events.input", BUTTON_TYPES=TYPES, ButtonDownEvent=1, ButtonUpEvent=2)
module("system")
module("system.eventbus", eventbus=bus)
package = module("badge_profiles")
package.__path__ = [HERE + "/.."] if sys.implementation.name != "micropython" else HERE + "/.."
from badge_profiles import app as app_module, badge as badge_module, files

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
    return badge_module.Badge(s, "me", root, lambda: card_in, "0102")


card_in = []  # the cards that are in: their paths


def insert(name="sdcard"):
    if not files.exists(ROOT + "/" + name):
        os.mkdir(ROOT + "/" + name)
    card_in.append(ROOT + "/" + name)
    return ROOT + "/" + name


def fresh():
    del card_in[:]
    try:
        os.mkdir(ROOT)
    except OSError:
        pass
    wipe(ROOT)
    return stock(ROOT)


def whole(b, root):
    """Every app is there once, with all its files."""
    for a in APPS:
        at = [b.path(p) for p in b.places().get(a, [])]
        assert len(at) == 1, (a, at)
        assert get("%s/%s/files/mine.txt" % (at[0], a)) == "mine, " + a
        assert get("%s/%s/app.py" % (at[0], a)) == "# " + a
    assert files.exists(root + "/apps/me/app.py")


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
    plan = b.plan("x", [], {})
    put(ROOT + "/apps_off/serial_link/app.py", "# older")
    try:
        b.plan("x", [], {})
        assert False
    except badge_module.Twice as e:
        assert e.places == ["apps", "off"] and e.folder == "serial_link"
    assert b.plan("x", sorted(APPS), {})["moves"] == []  # no matter if it stays as it is
    b.begin(plan)
    try:
        b.finish()
        assert False
    except badge_module.Twice:
        pass
    assert get(ROOT + "/apps_off/serial_link/app.py") == "# older"  # neither was written over
    b.keep("serial_link", "apps", ["apps", "off"])
    b.finish()
    whole(b, ROOT)
    put(ROOT + "/apps/serial_link/app.py", "# newer")
    b.keep("serial_link", "off", ["apps", "off"])
    whole(b, ROOT)
    assert sorted(os.listdir(ROOT + "/badge_profiles/spare")) == ["serial_link-1", "serial_link-2"]


# ---- an SD card ----------------------------------------------------------

def test_to_a_card_and_back():
    b = fresh()
    card = insert()
    put(ROOT + "/apps/ace_commander/big.bin", "x" * 9000)
    plan = flip(b)
    to = plan["moves"][0][2]
    assert plan["moves"] == [["ace_commander", "apps", to], ["tildagon_text", "apps", to]] and to[:5] == "card:"
    b.begin(plan)
    n = sum(b.steps())
    assert n == plan["bytes"] > 9000
    whole(b, ROOT)
    assert files.folders(card + "/badge_profiles/apps") == ["ace_commander", "tildagon_text"]
    assert not b.busy(to) and not files.folders(b.off) and not files.exists(card + "/badge_profiles/busy.json")
    backup = get(card + "/badge_profiles/backup-0102.json")
    assert "Sam" in backup and "secret" not in backup and "home" not in backup
    # Without the card the badge knows where they are
    before = b.load()["before"]
    del card_in[:]
    plan = b.plan(before["name"], before["apps"], before["values"])
    assert plan["away"] == ["ace_commander", "tildagon_text"] and not plan["missing"]
    assert b.info("ace_commander")[0] == "ace commander"
    insert("sdcard_1")  # another card
    assert b.plan(before["name"], before["apps"], before["values"])["away"]
    os.rename(ROOT + "/sdcard", ROOT + "/sdcard_2_3")  # and ours in the other slot
    insert("sdcard_2_3")
    b.begin(b.plan(before["name"], before["apps"], before["values"]))
    b.finish()
    whole(b, ROOT)
    assert b.loaded() == sorted(APPS) and not b.load()["away"]
    assert files.folders(ROOT + "/sdcard_2_3/badge_profiles/apps") == []
    assert len(get(ROOT + "/apps/ace_commander/big.bin")) == 9000


def test_no_wifi_in_a_backup():
    b = fresh()
    card = insert()
    data = b.load()
    data["profiles"]["all"] = b.capture(True)
    b.save(data)
    b.begin(b.plan("x", [], {"wifi_password": "another"}))
    b.finish()
    b.begin(b.plan("y", [], {"name": "Alex"}))
    assert b.cut_short()["values"] == {"name": "Alex"}
    text = get(card + "/badge_profiles/backup-0102.json")
    assert "secret" not in text and "another" not in text and '"all"' in text
    assert b.load()["profiles"]["all"]["wifi"]["wifi_password"] == "secret"  # only the backup's


def test_the_badge_not_the_card():
    b = fresh()
    card = insert()
    data = b.load()
    data["to"] = "badge"
    b.save(data)
    b.begin(b.plan("x", [], {}))
    b.finish()
    assert len(files.folders(b.off)) == 3 and not files.exists(card + "/badge_profiles")
    plan = b.plan_to_card()
    assert len(plan["moves"]) == 3 and plan["before"]["apps"] == sorted(APPS)
    b.begin(plan)
    b.finish()
    whole(b, ROOT)
    assert files.folders(b.off) == [] and len(files.folders(card + "/badge_profiles/apps")) == 3
    before = b.load()["before"]  # still from the switch
    b.begin(b.plan(None, before["apps"], {}))
    b.finish()
    whole(b, ROOT)
    assert b.loaded() == sorted(APPS)


def test_room():
    b = fresh()
    insert()
    real = badge_module.disk
    room = {ROOT: 100000, card_in[0]: 100000}
    badge_module.disk = lambda path: (4096, room[path])
    try:
        assert b.plan("x", [], {})
        room[card_in[0]] = 50000
        try:
            b.plan("x", [], {})
            assert False
        except ValueError as e:
            assert "card" in str(e)
        room[card_in[0]] = 100000
        b.begin(b.plan("x", ["tildagon_text"], {}))
        b.finish()
        room[ROOT] = 70000
        assert b.plan("x", ["serial_link"], {})  # one goes as the other comes
        try:
            b.plan("x", list(APPS), {})
            assert False
        except ValueError as e:
            assert "Badge needs" in str(e)
    finally:
        badge_module.disk = real


def test_a_copy_that_goes_wrong():
    b = fresh()
    card = insert()
    real = files.same_file
    files.same_file = lambda x, y: False
    b.begin(flip(b))
    try:
        b.finish()
        assert False
    except OSError as e:
        assert "not copied well" in str(e)
    finally:
        files.same_file = real
    assert b.loaded() == sorted(APPS)  # still there, all of them
    assert b.places()["ace_commander"] == ["apps"]  # what is on the card isn't trusted
    b.undo()
    b.finish()
    whole(b, ROOT)
    assert b.loaded() == sorted(APPS) and files.folders(card + "/badge_profiles/apps") == []


def test_the_card_is_pulled_out():
    for after, stuck in ((1, False), (3, False), (5, True), (12, True)):
        b = fresh()
        card = insert()
        b.begin(flip(b))
        steps = b.steps()
        for _ in range(after):
            next(steps)
        steps.close()
        whole_so_far = len(b.loaded())
        del card_in[:]
        for do in (b.finish, b.undo) if whole_so_far < 3 else (b.finish,):
            try:
                do()
                assert False, after
            except ValueError as e:
                assert "card back in" in str(e)
        if whole_so_far == 3:  # nothing is only on the card: it can be undone without
            b.undo()
            b.finish()
            assert b.loaded() == sorted(APPS) and not b.cut_short()
            whole(b, ROOT)
        insert()
        if b.cut_short():
            b.finish()
            assert b.loaded() == ["serial_link"]
            whole(b, ROOT)


def test_loading_and_the_card_is_pulled_out():
    b = fresh()
    insert()
    b.begin(flip(b))
    b.finish()
    b.begin(b.plan("all", sorted(APPS), {}))
    steps = b.steps()
    for _ in range(8):
        next(steps)
    steps.close()
    assert len(b.loaded()) == 2
    del card_in[:]
    b.undo()
    b.finish()
    assert b.loaded() == ["serial_link"] and not b.cut_short()


def test_twice_with_a_card():
    b = fresh()
    card = insert()
    b.begin(flip(b))
    b.finish()
    put(ROOT + "/apps/tildagon_text/app.py", "# from the store")
    try:
        b.plan("x", [], {})
        assert False
    except badge_module.Twice as e:
        places = e.places
    assert places[0] == "apps" and places[1][:5] == "card:"
    b.keep("tildagon_text", places[1], places)
    whole(b, ROOT)
    put(ROOT + "/apps/tildagon_text/app.py", "# from the store")
    b.keep("tildagon_text", "apps", places)
    assert files.folders(card + "/badge_profiles/spare") == ["tildagon_text-1"]


def test_the_pages_with_a_card():
    b = fresh()
    a = opened(b)
    assert (a.rows[-1].text, a.rows[-1].right) == ("Unload to", "badge, no card")
    choose(a, "Load, unload apps")
    choose(a, "serial link")
    choose(a, "Do it")
    choose(a, "Do it and restart")
    wait(a, 50)
    insert()
    a = opened(b)
    assert [(r.text, r.right) for r in a.rows[-2:]] == [("Unload to", "SD card"), ("Unloaded to card", "")]
    del resets[:]
    choose(a, "Unloaded to card")
    assert a.rows[1].right == "to card"
    choose(a, "Do it")
    assert "The badge will restart" not in drawn(a)
    wait(a, 50)
    assert not resets and a.said == "Done" and a.rows[-1].text == "Unload to"
    choose(a, "Unload to")
    assert a.rows[-1].right == "badge"
    del card_in[:]
    choose(a, "Put it back")
    assert a.title == "Put its card in" and (a.rows[0].text, a.rows[0].right) == ("serial link", "card out")
    tap(a, "CONFIRM", "CANCEL")
    insert()
    choose(a, "Put it back")
    a.badge.steps = lambda real=b.steps: slowly(real())
    choose(a, "Do it and restart")
    wait(a, 100)
    assert [w for w in drawn(a) if w.startswith("Copied")] and not resets
    for _ in range(40):
        wait(a, 50)
        drawn(a)
        if resets:
            break
    assert resets and b.loaded() == sorted(APPS)
    whole(b, ROOT)


def slowly(steps):
    for n in steps:
        clock.now += 60
        yield n + 2000


# ---- cutting the power ---------------------------------------------------

class Cut(Exception):
    pass


power = [None]  # writes left


class Disk:
    """A flash chip or an SD card in memory. The power goes after so many writes to either."""

    def __init__(self, data, block):
        self.data, self.block = data, block
        self.dead = False  # after a cut: MicroPython still tries to close files it had open

    def readblocks(self, n, buf, offset=0):
        if self.dead:
            return 5
        at = n * self.block + offset
        buf[:] = self.data[at:at + len(buf)]

    def use(self, at, what):
        """Flash may be cut off half way through a write; a card's sector is all or nothing."""
        many = len(what)
        if power[0] is not None:
            power[0] -= 1
            if power[0] < 0:
                self.dead = True
                raise Cut
            if power[0] == 0:
                many = many // 2 if self.block == 4096 else many
        self.data[at:at + many] = bytes(what)[:many]
        if power[0] == 0:
            self.dead = True
            raise Cut

    def writeblocks(self, n, buf, offset=0):
        if self.dead:
            return 5
        self.use(n * self.block + offset, buf)

    def ioctl(self, op, arg):
        if self.dead:
            return 5
        if op == 4:
            return len(self.data) // self.block
        if op == 5:
            return self.block
        if op == 6 and self.block == 4096:
            self.use(arg * self.block, b"\xff" * self.block)
        return 0


class Bench:
    """A badge and a card that can be switched off part way."""
    ROOT, CARD = "/cut", "/sdcard"

    def __init__(self, vfs, card):
        self.vfs = vfs
        power[0] = None
        self.flash, self.sd = bytearray(b"\xff" * (4096 * 96)), bytearray(512 * 1024) if card else None
        vfs.VfsLfs2.mkfs(Disk(self.flash, 4096))
        if card:
            vfs.VfsFat.mkfs(Disk(self.sd, 512))

    def on(self):
        power[0] = None
        self.disks = [Disk(self.flash, 4096)]
        self.vfs.mount(self.vfs.VfsLfs2(self.disks[0]), self.ROOT)
        if self.sd:
            self.disks.append(Disk(self.sd, 512))
            self.vfs.mount(self.vfs.VfsFat(self.disks[1]), self.CARD)
        return badge_module.Badge(Settings(self.ROOT + "/settings.json"), "me", self.ROOT,
                                  lambda: [self.CARD] if self.sd else [])

    def off(self):
        for d in self.disks:
            d.dead = True
        for path in (self.CARD, self.ROOT) if self.sd else (self.ROOT,):
            try:
                self.vfs.umount(path)
            except (Cut, OSError):
                pass

    def cut(self, left, do):
        """Whether the power went before it was done."""
        b = self.on()
        power[0] = left
        try:
            do(b)
            return False
        except (Cut, OSError) as e:  # closing a file once the power is off
            if not [d for d in self.disks if d.dead]:
                raise e
            return True
        finally:
            self.off()

    def image(self, to=None):
        if to is None:
            return bytes(self.flash), bytes(self.sd or b"")
        self.flash[:] = to[0]
        if self.sd:
            self.sd[:] = to[1]


def undone(b):
    b.undo()
    b.finish()


def cut_everywhere(bench, plan, old, new):
    """old, new: what is loaded, and the name set, before and after."""
    start = bench.image()

    def go(b):
        b.begin(plan)
        b.finish()

    def look(b, done=False):
        """The state a badge starts in after a cut; whether there is a switch to finish."""
        waiting = b.cut_short()
        assert not (done and waiting)
        if waiting:
            b.settle()
        for a in APPS:
            at = [b.path(p) for p in b.places().get(a, [])]
            assert at and (len(at) == 1 or waiting and bench.sd), (a, at)
            for p in at:  # every one that is shown is whole
                assert get("%s/%s/files/mine.txt" % (p, a)) == "mine, " + a
                assert get("%s/%s/app.py" % (p, a)) == "# " + a
        got = json.loads(get(bench.ROOT + "/settings.json"))
        assert got["wifi_password"] == "secret" and got["name"] in ("Sam", "Bench")
        b.load()
        if not waiting:
            assert (b.loaded(), got["name"]) in (old, new)
            assert not files.exists(b.home + "/part/x")
        return bool(waiting)

    n = cuts = resumed = 0
    while True:
        n += 1
        for how in ("finish", "undo"):
            bench.image(start)
            if not bench.cut(n, go):
                return n, cuts, resumed
            cuts += 1
            b = bench.on()
            waiting = look(b)
            bench.off()
            if not waiting:
                continue
            resumed += 1
            # and the power goes again while that is put right, sooner or later
            for again in (n * 7 % 23 + 1, n * 5 % 61 + 1):
                if not bench.cut(again, badge_module.Badge.finish if how == "finish" else undone):
                    break
                b = bench.on()
                waiting = look(b)
                bench.off()
                if not waiting:
                    break
                if how == "undo":
                    how = "finish"  # it has been turned round, or not yet: either way it is written down
            b = bench.on()
            if b.cut_short():
                b.finish()
            look(b, True)
            bench.off()


def test_the_power_cut_at_every_write():
    try:
        import vfs
        vfs.VfsLfs2
    except (ImportError, AttributeError):
        print("(only on MicroPython)")
        return
    all_, one = (sorted(APPS), "Sam"), (["serial_link"], "Bench")
    for card in (False, True):
        bench = Bench(vfs, card)
        bench.on()
        stock(bench.ROOT)
        bench.off()
        b = bench.on()
        plan = flip(b)
        bench.off()
        print("unloading%s: %d writes, power cut %d times, %d left to finish or undo" % (
            (" to a card" if card else "",) + cut_everywhere(bench, plan, all_, one)))
        b = bench.on()
        assert b.loaded() == one[0]
        before = b.load()["before"]
        plan = b.plan(before["name"], before["apps"], before["values"])
        bench.off()
        assert len(plan["load"]) == 2
        print("loading%s: %d writes, power cut %d times, %d left to finish or undo" % (
            (" from a card" if card else "",) + cut_everywhere(bench, plan, one, all_)))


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
    a.badge = b
    a.update(0)
    wait(a, 700)
    drawn(a)
    return a


def test_the_pages():
    a = opened(fresh())
    del resets[:]
    assert [r.text for r in a.rows] == ["Save as a new one", "Load, unload apps", "Unload to"]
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
    assert not resets and {"Switching...", "The badge will restart"} <= set(drawn(a))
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
    choose(a, "Finish it")
    wait(a, 50)
    assert a.title == "Here twice: keep" and b.cut_short()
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
    choose(a, "Load, unload apps")
    choose(a, "serial link")
    choose(a, "Do it")
    assert a.title == "Here twice: keep"
    choose(a, "Loaded one")
    assert a.title == "2 of 3 apps" and a.said == "The other is in spare"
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
    insert()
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
