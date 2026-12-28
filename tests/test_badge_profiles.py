"""python3 tests/test_badge_profiles.py, or micropython: with stand-ins for the badge.

On MicroPython it also cuts the power at every write of a switch, on the badge's own kind of
filesystem (LittleFS, on a disk in memory). The EINVAL lines it prints are files that were open then.
"""

import binascii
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
    def __init__(self, name, group="System", parent=None):
        self.name, self.group, self.parent = name, group, parent

    def __contains__(self, other):
        return other is self or self.parent is not None and other in self.parent

    def find_parent_in_group(self, group):
        return self if self.group == group else self.parent and self.parent.find_parent_in_group(group)


class Event:
    def __init__(self, button):
        self.button = button


class App:
    """The names that the firmware's App has. Its scheduler calls run(), which calls update()."""
    gone = False

    def __init__(self):
        self.overlays = []

    def run(self, render_update):
        pass

    def draw_overlays(self, ctx):
        pass

    def background_task(self):
        pass

    def background_update(self, delta):
        pass

    def terminate(self, restore_pattern=False):
        pass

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

    def time(self):
        return 800000000 + self.now // 1000 + self.skipped

    skipped = 0  # s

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
    import gzip
    module("deflate", GZIP=0, DeflateIO=lambda f, how: gzip.GzipFile(fileobj=f))
module("wifi", status=lambda: online[0], connect=lambda: None)
online = [True]
module("app", App=App)
module("app_components")
module("app_components.dialog", TextDialog=Dialog)
module("events")
module("events.input", BUTTON_TYPES=TYPES, ButtonDownEvent=1, ButtonUpEvent=2)
module("system")
module("system.eventbus", eventbus=bus)
scheduler = Module()
scheduler.apps = []
module("system.scheduler", scheduler=scheduler)
package = module("badge_profiles")
package.__path__ = [HERE + "/.."] if sys.implementation.name != "micropython" else HERE + "/.."
from badge_profiles import app as app_module, badge as badge_module, backup as backup_module, files, installer as installer_module, \
    secret, store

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


def test_free_space():
    """Folders that statvfs counts twice are not a reason to refuse. Only on MicroPython, with LittleFS."""
    try:
        import vfs
        vfs.VfsLfs2
    except (ImportError, AttributeError):
        return
    bench = Bench(vfs, False)
    b = bench.on()
    try:
        block, free = files.disk(bench.ROOT)
        assert b.uncounted(block) == 0  # nothing there yet
        for n in range(10):
            put("%s/apps/a%d/inner/app.py" % (bench.ROOT, n), "x")
        block, free = files.disk(bench.ROOT)
        assert b.twice and b.uncounted(block) == 21 * 2 * block, b.uncounted(block)
        assert os.listdir(bench.ROOT) == ["apps"]
        # Another disk's folders are not the badge's
        b.mounts = lambda: ["/", bench.ROOT + "/apps/a1"]
        assert b.uncounted(block) == 19 * 2 * block
        b.mounts = lambda: ["/"]
        # What there is room for in truth
        true, wrote = (free + b.uncounted(block)) // block, 0
        try:
            with open(bench.ROOT + "/fill", "wb") as f:
                while True:
                    f.write(bytes(block))
                    wrote += 1
        except OSError:
            pass
        assert free // block < true - 40 and true - 3 <= wrote <= true, (free // block, true, wrote)
    finally:
        bench.off()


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
        assert "copy failed" in str(e)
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
                assert "Reinsert" in str(e)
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
    choose(a, "Apps")
    assert (a.rows[-1].text, a.rows[-1].right) == ("Unload to", "badge, no card")
    from_apps(a, "Load or unload")
    choose(a, "serial link")
    choose(a, "Save")
    choose(a, "Apply and restart")
    wait(a, 50)
    insert()
    a = opened(b)
    choose(a, "Apps")
    assert [(r.text, r.right) for r in a.rows[-2:]] == [("Unload to", "SD card"), ("Move to SD card", "")]
    del resets[:]
    choose(a, "Move to SD card")
    assert a.rows[1].right == "to card"
    choose(a, "Apply")
    assert "The badge will restart" not in drawn(a)
    wait(a, 50)
    assert not resets and a.said == "Done" and a.title == "Badge Profiles"
    choose(a, "Apps")
    assert a.rows[-1].text == "Unload to"  # nothing left on the badge to move
    choose(a, "Unload to")
    assert a.rows[-1].right == "badge"
    tap(a, "CANCEL")
    del card_in[:]
    choose(a, "Undo last change")
    assert a.title == "Insert SD card" and (a.rows[0].text, a.rows[0].right) == ("serial link", "no card")
    tap(a, "CONFIRM", "CANCEL")
    insert()
    choose(a, "Undo last change")
    a.badge.steps = lambda real=b.steps: slowly(real())
    choose(a, "Apply and restart")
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


# ---- the app store ----------------------------------------------------------

def tar_gz(release, what, top="owner-title-0123456/"):
    """A .tar.gz as git makes them, not compressed."""
    tar = b""

    def add(name, kind, data=b""):
        head = bytearray(512)
        before = ""
        if len(name) > 100:
            cut = name.rindex("/", 0, 150)
            before, name = name[:cut], name[cut + 1:]
        for at, field in ((0, name), (100, "0000664"), (124, "%011o" % len(data)), (156, kind), (257, "ustar"),
                          (263, "00"), (345, before)):
            head[at:at + len(field)] = field.encode()
        return bytes(head) + data + bytes(-len(data) % 512)

    text = " comment=%s\n" % release
    tar += add("pax_global_header", "g", ("%d%s" % (len(text) + 2, text)).encode())
    tar += add(top, "5")
    for path in sorted(what):
        data = what[path].encode()
        if len(path) > 200:
            long = " path=%s%s\n" % (top, path)
            tar += add("x", "x", ("%d%s" % (len(long) + 3, long)).encode())
            path = path[:50]
        tar += add(top + path, "0", data)
    tar += bytes(1024)
    out = b"\x1f\x8b\x08\x00\x00\x00\x00\x00\x00\x03"
    for at in range(0, len(tar), 60000):
        part = tar[at:at + 60000]
        n = len(part)
        out += bytes([at + 60000 >= len(tar), n & 255, n >> 8, ~n & 255, ~n >> 8 & 255]) + part
    return out + (binascii.crc32(tar) & 0xffffffff).to_bytes(4, "little") + len(tar).to_bytes(4, "little")


class Download:
    def __init__(self, data):
        self.data = data

    def read(self, n):
        clock.now += 30
        got, self.data = self.data[:n], self.data[n:]
        return got

    def close(self):
        shelf["open"] -= 1


shelf = {"open": 0}  # what the store has, by URL


def shop(url):
    if url not in shelf:
        raise ValueError("The store said 404")
    shelf["open"] += 1
    shelf["asked"] = shelf.get("asked", 0) + 1
    return Download(shelf[url])


def release(title, version, what, number="a"):
    """Put a release in the store; gives its entry."""
    number = number * 40
    url = "https://store/%s-%s" % (title, number)
    shelf[url] = tar_gz(number, what)
    return {"id": {"owner": "Some-one", "title": title, "releaseHash": number}, "tarballUrl": url,
            "manifest": {"app": {"name": title, "category": "Games"}, "metadata": {"version": version}}}


def in_store(*items):
    shelf[store.INDEX] = json.dumps({"items": list(items) + [{"id": {}}, None]}).encode()
    return store.index(shelf[store.INDEX], [("%s_%s" % (i["id"]["owner"], i["id"]["title"])).replace("-", "_")
                                            for i in items])


ONE = {"app.py": "one", "lib/a.py": "a one", "old.py": "was in one", "levels.json": "[1]", "options.json": "{}",
       "tildagon.toml": "toml", "art/x.txt": "x" * 9000}
TWO = {"app.py": "two", "lib/a.mpy": "a two", "levels.json": "[1, 2]", "options.json": '{"new": 0}',
       "tildagon.toml": "toml", "art/x.txt": "x" * 9000, "deep/er/new.txt": "new"}
GAME = "Some_one_game"


def as_the_store_does(root, item, what, folder=GAME):
    for path in what:
        if path != "tildagon.toml":
            put("%s/apps/%s/%s" % (root, folder, path), what[path])
    put("%s/apps/%s/tildagon.json" % (root, folder), json.dumps(item["manifest"]))
    put("%s/apps/%s/metadata.json" % (root, folder), json.dumps(
        {"name": "game", "hidden": False, "version": item["manifest"]["metadata"]["version"]}))


def tree(path):
    return {p: get(path + "/" + p) for p in files.walk(path) if p[-1] != "/"}


def has(path, what):
    """The app's folder has just these files, besides the store's and this app's own."""
    got = {k: v for k, v in tree(path).items() if k not in installer_module.STORES}
    what = {k: v for k, v in what.items() if k != "tildagon.toml"}
    assert got == what, (sorted(got), sorted(what), [k for k in got if got[k] != what.get(k)])


def mixed(what, *others):
    out = dict(what)
    for o in others:
        out.update(o)
    return out


def fails(do, says):
    try:
        for _ in do:
            pass
    except (ValueError, OSError) as e:
        assert says in str(e), e
        return
    assert False, "no error: " + says


def through(steps):
    for _ in steps:
        pass


def test_versions():
    newer = store.newer
    assert newer("1.10", "1.9") and newer("v1.0.1", "1.0") and newer("2", "1.9.9") and newer("1.0", "?")
    assert not newer("1.0.0", "1.0") and not newer("1.9", "1.10") and not newer("beta", "beta")


def test_what_the_store_sends():
    item = release("game", "1", {"app.py": "x", "d" * 60 + "/" + "e" * 60 + ".txt": "long", "f" * 230: "longer"})
    data = shelf[item["tarballUrl"]]
    got = store.look(data, "a" * 40)
    assert sorted(len(p) for p in got) == [6, 125, 230] and got["app.py"] == [1, binascii.crc32(b"x")]
    for wrong in (data[:-600], data[:-1], data[:400], data[:900] + b"?" + data[901:], b"<html>", b""):
        fails((store.look(w, "a" * 40) for w in (wrong,)), "damaged")
    fails((store.look(w, "b" * 40) for w in (data,)), "Wrong version")
    assert store.look(data, "v1.0") == got  # from Codeberg: a tag, not a commit
    for path in ("../evil.py", "a/../../b", "/etc", "./app.py"):
        fails((store.look(w, "a" * 40) for w in (tar_gz("a" * 40, {"app.py": "", path: ""}),)), "damaged")
    fails((store.look(w, "a" * 40) for w in (tar_gz("a" * 40, {"main.py": ""}),)), "No app")
    fails((store.index(w, []) for w in (b"<html>",)), "damaged")
    background = release("sky", "1", ONE)
    background["manifest"]["app"]["category"] = ["Background"]
    assert not in_store(background)


def shop_with(b=None):
    """The game as the store put it there, version 1, with files of the user's."""
    b = b or fresh()
    one = release("game", "1.9", ONE)
    as_the_store_does(b.root, one, ONE)
    put(b.root + "/apps/" + GAME + "/save/me.json", "mine")
    return b, installer_module.Installer(b, shop), in_store(one)[GAME]


def test_update_with_no_list():
    """Installed by the store, and the store has a newer one: nobody knows whose the changed files are."""
    b, i, _ = shop_with()
    two = in_store(release("game", "1.10", TWO, "b"))[GAME]
    assert i.state(GAME, two) == "update"
    through(i.update(GAME, two))
    at = ROOT + "/apps/" + GAME
    # old.py may be the user's; lib/a.py would run instead of lib/a.mpy
    has(at, mixed(TWO, {"save/me.json": "mine", "old.py": "was in one"}))
    assert tree(ROOT + "/badge_profiles/aside/" + GAME + "-1") == {
        "lib/a.py": "a one", "levels.json": "[1]", "options.json": "{}"}
    assert i.aside == 3 and i.state(GAME, two) == "latest" and b.info(GAME) == ("game", "1.10")
    assert json.loads(get(at + "/metadata.json"))["hidden"] is False and "app" in json.loads(get(at + "/tildagon.json"))
    assert not files.exists(i.new) and not files.exists(b.home + "/gone") and not i.cut_short() and not shelf["open"]
    whole(b, ROOT)


def test_update_with_a_list():
    b, i, one = shop_with()
    through(i.update(GAME, one))  # the same version again: that says what is whose
    at = ROOT + "/apps/" + GAME
    has(at, mixed(ONE, {"save/me.json": "mine"}))
    assert i.aside == 0
    put(at + "/options.json", '{"mine": 1}')
    put(at + "/lib/a.py", "my own go at it")
    put(at + "/mine.py", "my script")
    two = in_store(release("game", "1.10", TWO, "b"))[GAME]
    through(i.update(GAME, two))
    # What the first release had and the second hasn't is gone; what the user changed is not
    has(at, mixed(TWO, {"save/me.json": "mine", "options.json": '{"mine": 1}', "mine.py": "my script"}))
    assert tree(ROOT + "/badge_profiles/aside/" + GAME + "-1") == {
        "lib/a.py": "my own go at it", "options.json.new": '{"new": 0}'}
    # The author changes something and not the version
    three = in_store(release("game", "1.10", TWO, "c"))[GAME]
    assert i.state(GAME, three) == "update"
    # The store installs over it: the list isn't true any more
    as_the_store_does(ROOT, release("game", "1.8", ONE), ONE)
    assert i.record(at) is None


def test_delete_and_reinstall():
    for card in (False, True):
        b, i, one = shop_with()
        if card:
            insert()
        at = ROOT + "/apps/" + GAME
        put(at + "/options.json", '{"mine": 1}')
        os.mkdir(at + "/empty")
        through(i.delete(GAME, one))
        assert not files.exists(at) and i.state(GAME, one) == "gone" and GAME in i.wanted()
        assert b.info(GAME)[0] == "game"
        place, name = i.kept(GAME)
        kept = i.home_of(place) + "/kept/" + name
        assert (place != "off") == card and tree(kept) == {"save/me.json": "mine", "options.json": '{"mine": 1}'}
        plan = b.plan("x", sorted(APPS) + [GAME], {})
        assert plan["missing"] == [GAME] and not plan["away"]
        two = in_store(release("game", "1.10", TWO, "b"))[GAME]
        if card:
            was = card_in[:]
            del card_in[:]
            fails(i.update(GAME, two), "Reinsert")
            assert not files.exists(at)
            through(i.update(GAME, two, True))
            has(at, TWO)
            assert i.kept(GAME)  # they can still go back in
            card_in.extend(was)
        through(i.update(GAME, two))
        assert files.exists(at + "/empty")
        os.rmdir(at + "/empty")
        has(at, mixed(TWO, {"save/me.json": "mine", "options.json": '{"mine": 1}'}))
        assert not i.kept(GAME) and not files.exists(kept) and not files.exists(kept + ".json")
        whole(b, ROOT)


def test_deleted_twice():
    """The store put it back meanwhile, so the kept files never went in."""
    b, i, one = shop_with()
    through(i.delete(GAME, one))
    as_the_store_does(ROOT, release("game", "1.9", ONE), ONE)
    put(ROOT + "/apps/" + GAME + "/save/two.json", "also mine")
    put(ROOT + "/apps/" + GAME + "/save/me.json", "newer")
    through(i.delete(GAME, one))
    through(i.update(GAME, one))
    has(ROOT + "/apps/" + GAME, mixed(ONE, {"save/me.json": "newer", "save/two.json": "also mine"}))
    assert tree(ROOT + "/badge_profiles/aside/" + GAME + "-1") == {"save/me.json": "mine"}
    assert os.listdir(ROOT + "/badge_profiles/kept") == []


def test_update_an_unloaded_app():
    for card in (False, True):
        b, i, one = shop_with()
        if card:
            insert()
        b.begin(b.plan("x", [], {}))
        b.finish()
        place = b.places()[GAME][0]
        assert (place != "off") == card
        two = in_store(release("game", "1.10", TWO, "b"))[GAME]
        through(i.update(GAME, two))
        assert b.places()[GAME] == [place]
        has(b.path(place) + "/" + GAME, mixed(TWO, {"save/me.json": "mine", "old.py": "was in one"}))
        through(i.delete(GAME, two))
        assert GAME not in b.places() and GAME not in b.load().get("away", {})
        whole(b, ROOT)


def test_a_bad_update_changes_nothing():
    b, i, _ = shop_with()
    at = ROOT + "/apps/" + GAME
    was = tree(at)
    entry = release("game", "1.10", TWO, "b")
    two = in_store(entry)[GAME]
    url, good = entry["tarballUrl"], shelf[entry["tarballUrl"]]
    shelf[url] = good[:5000]
    fails(i.update(GAME, two), "damaged")
    del shelf[url]
    fails(i.update(GAME, two), "404")
    shelf[url] = good
    real, installer_module.disk = installer_module.disk, lambda path: (4096, 60000)
    try:
        fails(i.update(GAME, two), "Badge needs")
    finally:
        installer_module.disk = real
    real, installer_module.crc = installer_module.crc, lambda path: 1
    try:
        fails(i.update(GAME, two), "write failed")
    finally:
        installer_module.crc = real
    n = 0
    for _ in i.update(GAME, two):  # stopped at every step
        assert i.sure or i.cut_short() or b.info(GAME)[1] == "1.10"
    through(i.update(GAME, two))
    assert not shelf["open"]
    b, i, _ = shop_with()
    while True:
        steps = i.update(GAME, two)
        for _ in range(n):
            next(steps, None)
        if not i.sure:
            break
        steps.close()
        assert tree(at) == was and not i.cut_short(), n
        n += 1
    assert n > 10


def test_the_store_pages():
    b, _, _ = shop_with()
    a = opened(b)
    del resets[:]
    real, app_module.get = app_module.get, shop
    try:
        online[0] = False
        from_apps(a, "Update apps")
        assert "Connecting to Wi-Fi" in drawn(a) and "F: stop" in drawn(a)
        for _ in range(30):
            wait(a, 50)
        tap(a, "CANCEL")
        assert not a.work and a.error == "Stopped" and a.title == "Apps"
        from_apps(a, "Update apps")
        for _ in range(600):
            wait(a, 50)
            drawn(a)
        assert not a.work and a.error == "No Wi-Fi"

        def refuses():
            raise OSError("Wifi Internal State Error")

        connect, app_module.wifi.connect = app_module.wifi.connect, refuses  # the badge is already trying
        try:
            from_apps(a, "Update apps")
            wait(a, 50)
            assert a.work and "Connecting to Wi-Fi" in drawn(a)
            tap(a, "CANCEL")
            assert not a.work and a.error == "Stopped" and a.title == "Apps"
            from_apps(a, "Update apps")
            for _ in range(600):
                wait(a, 50)
                drawn(a)
            assert not a.work and a.error == "No Wi-Fi", a.error
            from_apps(a, "Update apps")
            wait(a, 50)
            online[0] = True  # it gets there by itself
            for _ in range(20):
                wait(a, 50)
                drawn(a)
            assert "Wi-Fi" not in a.error, a.error
            if a.work:
                tap(a, "CANCEL")
        finally:
            app_module.wifi.connect = connect
        a = opened(b)
        online[0] = True
        two, tool = release("game", "1.10", TWO, "b"), release("tool", "1", ONE, "d")
        as_the_store_does(ROOT, release("tool", "0.9", ONE), ONE, "Some_one_tool")
        in_store(two, tool, release("other", "1", ONE))

        def until_done():
            for _ in range(400):
                wait(a, 50)
                drawn(a)
                if not a.work:
                    return
            assert False

        from_apps(a, "Update apps")
        until_done()
        choose(a, "Refresh list")  # the list was saved before tool was there
        until_done()
        assert a.title == "2 to update" and [(r.text, r.right) for r in a.rows] == [
            ("Refresh list", ""), ("Update all", "2"), ("game", "update"), ("tool", "update")], a.rows
        choose(a, "game")
        assert (a.hint, a.rows[0].text, a.rows[0].right) == ("Installed: 1.9", "Update to", "1.10")
        tap(a, "CANCEL")
        assert not resets
        choose(a, "Update all")
        wait(a, 50)
        assert "game" in drawn(a)
        until_done()
        assert len(resets) == 1 and b.info(GAME)[1] == "1.10" and b.info("Some_one_tool")[1] == "1"
        a = opened(b)
        assert a.said == "3 files set aside" and "note" not in b.load(), (a.said, a.error, a.title)
        from_apps(a, "Update apps")
        assert not a.work and a.title == "Saved list"  # at once, and it doesn't say what it can't know
        choose(a, "Refresh list")
        until_done()
        assert a.title == "All up to date" and a.said == "List refreshed"
        choose(a, "game")
        assert [r.text for r in a.rows] == ["Reinstall"]
        tap(a, "CANCEL", "CANCEL")
        from_apps(a, "Delete apps")
        until_done()
        assert a.title == "Delete an app" and [(r.text, r.right) for r in a.rows] == [
            ("game", "1.10"), ("tool", "1"), ("Refresh list", "")]
        choose(a, "game")
        assert a.title == "Delete game?"
        tap(a, "CANCEL")
        assert a.title == "Delete an app" and GAME in b.places()
        choose(a, "game")
        choose(a, "Yes")
        until_done()
        assert len(resets) == 2 and GAME not in b.places()
        a = opened(b)
        assert a.said == "Deleted, your files kept"
        from_apps(a, "Delete apps")
        until_done()
        assert [r.text for r in a.rows] == ["tool", "Refresh list"]  # it can't be deleted twice
        tap(a, "CANCEL")
        online[0] = False
        from_apps(a, "Update apps")
        assert not a.work
        choose(a, "game")
        assert [r.text for r in a.rows] == ["Install", "Restores your files"]
        choose(a, "Install")
        for _ in range(600):
            wait(a, 50)
            drawn(a)
        assert a.error == "No Wi-Fi" and GAME not in b.places()
        online[0] = True
        # The store may have changed since the list was saved
        in_store(tool)
        choose(a, "Install")
        until_done()
        assert a.error == "No longer in the store" and GAME not in b.places(), a.error
        in_store(two, tool)
        a = opened(b)
        from_apps(a, "Update apps")
        if "game" not in [r.text for r in a.rows]:
            choose(a, "Refresh list")
            until_done()
        choose(a, "game")
        choose(a, "Install")
        until_done()
        assert get(ROOT + "/apps/" + GAME + "/save/me.json") == "mine"
        # One goes well and the next doesn't: the badge still has to restart
        in_store(release("game", "1.11", TWO, "e"), release("tool", "2", ONE, "e"))
        del shelf["https://store/tool-" + "e" * 40]
        a = opened(b)
        from_apps(a, "Update apps")
        choose(a, "Refresh list")
        until_done()
        choose(a, "Update all")
        n = len(resets)
        until_done()
        assert a.title == "Some apps updated" and "404" in a.error and len(resets) == n
        choose(a, "Restart the badge")
        assert len(resets) == n + 1
        # The power goes as the new one takes its place
        put(b.home + "/new/" + GAME + "/app.py", "newest")
        files.write(b.home + "/put.json", {"folder": GAME, "place": "apps", "kept": None})
        a = opened(b)
        assert a.title == "Update interrupted"
        choose(a, "Continue")
        until_done()
        assert get(ROOT + "/apps/" + GAME + "/app.py") == "newest" and len(resets) == n + 2
        # Or on its way to a card that is lost
        put(b.home + "/new/" + GAME + "/app.py", "newer still")
        files.write(b.home + "/put.json", {"folder": GAME, "place": "card:lost", "kept": None})
        a = opened(b)
        choose(a, "Keep on the badge")
        assert get(ROOT + "/apps_off/" + GAME + "/app.py") == "newer still" and a.title == "Badge Profiles"
    finally:
        app_module.get = real
        online[0] = True


def test_the_saved_list():
    """Deleting shows the store's list from the last time, and asks the store only if it has to."""
    b, i, _ = shop_with()
    as_the_store_does(ROOT, release("tool", "1", ONE, "d"), ONE, "Some_one_tool")
    in_store(release("game", "1.10", TWO, "b"), release("tool", "1", ONE, "d"))
    real, app_module.get = app_module.get, shop
    del resets[:]

    def until_done(a):
        for _ in range(700):
            wait(a, 50)
            drawn(a)
            if not a.work:
                return
        assert False

    try:
        online[0] = True
        a = opened(b)
        from_apps(a, "Delete apps")  # no list yet
        assert a.work
        until_done(a)
        assert a.title == "Delete an app" and sorted(i.saved_store()) == [GAME, "Some_one_tool"]
        assert "manifest" not in files.read(i.list)[GAME]
        # The game is updated from here, so it has a list of its files; the tool has none
        through(i.update(GAME, in_store(release("game", "1.10", TWO, "b"), release("tool", "1", ONE, "d"))[GAME]))
        online[0] = False
        asked = shelf["asked"]
        a = opened(b)
        from_apps(a, "Delete apps")
        assert not a.work and [(r.text, r.right) for r in a.rows] == [
            ("game", "1.10"), ("tool", "1"), ("Refresh list", "")]
        choose(a, "tool")
        choose(a, "Yes")
        until_done(a)
        assert a.error == "No Wi-Fi" and "Some_one_tool" in b.places() and not resets
        tap(a, "CANCEL")
        assert a.title == "Delete an app"
        choose(a, "Refresh list")
        until_done(a)
        assert a.error == "No Wi-Fi" and len(a.rows) == 3 and len(i.saved_store()) == 2  # the old one stays
        choose(a, "game")
        choose(a, "Yes")
        until_done(a)
        assert GAME not in b.places() and len(resets) == 1 and shelf["asked"] == asked  # with no Wi-Fi
        a = opened(b)
        assert a.said == "Deleted, your files kept"
        # The tool's saved entry is out of date: what the store has now is what counts
        old = files.read(i.list)
        old["Some_one_tool"].update({"url": "https://store/gone", "hash": "0" * 40})
        files.write(i.list, old)
        put(ROOT + "/apps/Some_one_tool/mine.txt", "mine")
        online[0] = True
        a = opened(b)
        from_apps(a, "Delete apps")
        choose(a, "tool")
        choose(a, "Yes")
        until_done(a)
        assert "Some_one_tool" not in b.places() and i.kept("Some_one_tool") and len(resets) == 2, a.error
        kept = i.kept("Some_one_tool")
        assert tree(i.home_of(kept[0]) + "/kept/" + kept[1]) == {"mine.txt": "mine"}
        a = opened(b)
        from_apps(a, "Delete apps")
        assert a.title == "Nothing to delete" and [r.text for r in a.rows] == ["Refresh list"]
        choose(a, "Refresh list")
        until_done(a)
        assert a.said == "List refreshed" and not a.error
        # A damaged list, or none that can be written, is no more than one that isn't there
        for bad in ("{", "[]", "null", '{"a": 1}', '{"a": {"name": "x"}}', '{"a": {"name": 1, "version": "1", "url": "", "hash": ""}}'):
            put(i.list, bad)
            assert i.saved_store() == {}, bad
        a = opened(b)
        from_apps(a, "Delete apps")
        assert a.work
        until_done(a)
        assert not a.error and i.saved_store()
        put(i.list, "{")
        write, installer_module.write = installer_module.write, full
        try:
            i.save_store(in_store(release("game", "1.10", TWO, "b")))
        finally:
            installer_module.write = write
    finally:
        app_module.get = real
        online[0] = True


def full(path, what):
    raise OSError(28)


def test_the_library():
    """What is downloaded with a card in stays on it, the newest only, and installs with no Wi-Fi."""
    b, i, _ = shop_with()
    at = insert() + "/badge_profiles/library"
    two = release("game", "1.10", TWO, "b")
    items = in_store(two)
    assert i.library() == {}
    through(i.update(GAME, items[GAME]))
    assert sorted(os.listdir(at)) == [GAME + ".json", GAME + ".tgz"] and not i.unsaved
    assert i.library()[GAME]["version"] == "1.10" and i.library()[GAME]["saved"]
    assert "saved" not in files.read(at + "/" + GAME + ".json")
    asked = shelf["asked"]
    through(i.update(GAME, items[GAME]))  # the same release again: from the card
    assert shelf["asked"] == asked
    # A newer one takes its place
    three = in_store(release("game", "1.11", ONE, "c"))
    through(i.add(GAME, three[GAME]))
    assert b.info(GAME)[1] == "1.10" and i.library()[GAME]["version"] == "1.11"
    assert len(os.listdir(at)) == 2 and not shelf["open"]
    # Stopped at any step, the library has the old one, the new one, or none, but never half of one
    n = 0
    while True:
        through(i.add(GAME, three[GAME]))
        steps = i.add(GAME, in_store(two)[GAME])
        ended = False
        for _ in range(n):
            if next(steps, "end") == "end":
                ended = True
                break
        steps.close()
        got = i.library().get(GAME)
        if got:
            through(i.from_library(GAME, got))
        if ended:
            assert got["version"] == "1.10"
            break
        n += 1
    assert n > 3
    # Damaged: the store's is used instead, or it says so if it was to come from the card
    good = open(at + "/" + GAME + ".tgz", "rb").read()
    with open(at + "/" + GAME + ".tgz", "wb") as f:
        f.write(good[:-20])
    item = i.library()[GAME]
    before = tree(ROOT + "/apps/" + GAME)
    fails(i.update(GAME, item), "Saved copy is damaged")
    assert tree(ROOT + "/apps/" + GAME) == before
    asked = shelf["asked"]
    through(i.update(GAME, in_store(two)[GAME]))
    assert shelf["asked"] == asked + 1
    # Full, or the card fails: it is installed all the same, and the old copy is still there
    real = installer_module.disk
    installer_module.disk = lambda path: (4096, 4096 if path == card_in[0] else 10000000)
    try:
        through(i.update(GAME, three[GAME] if files.exists(at) and in_store(release("game", "1.11", ONE, "c")) else None))
    finally:
        installer_module.disk = real
    assert b.info(GAME)[1] == "1.11" and i.unsaved == "SD card full" and i.library()[GAME]["version"] == "1.10"
    i.unsaved = ""
    write, installer_module.write = installer_module.write, lambda path, what: full(path, what) if "library" in path else write(path, what)
    try:
        through(i.update(GAME, in_store(release("game", "1.12", TWO, "e"))[GAME]))
    finally:
        installer_module.write = write
    assert b.info(GAME)[1] == "1.12" and i.unsaved == "SD card error" and GAME not in i.library()
    for bad in ("{", "[]", "{}", '{"name": "x", "version": "1", "url": "", "hash": "", "manifest": 1}'):
        put(at + "/" + GAME + ".json", bad)
        assert i.library() == {}, bad


def test_the_store_does_not_answer():
    """One request that times out is tried again; two are enough."""
    url = "https://store/slow"
    shelf[url] = b"x" * 9000
    asked = []

    class Breaks(Download):
        def read(self, n):
            raise OSError(116)

    def get(way):
        def one(u):
            asked.append(u)
            if way[len(asked) - 1] == "wait":
                raise OSError(116)
            if way[len(asked) - 1] == "half":
                shelf["open"] += 1
                return Breaks(shelf[u])
            return shop(u)
        return one

    def all_of(steps):
        while True:
            try:
                next(steps)
            except StopIteration as e:
                return e.value

    for way in (("ok",), ("wait", "ok"), ("half", "ok")):
        del asked[:]
        assert all_of(store.fetch(get(way), url)) == shelf[url] and len(asked) == len(way)
    for way in (("wait", "wait"), ("half", "half"), ("wait", "half")):
        del asked[:]
        fails(store.fetch(get(way), url), "Store not answering")
        assert len(asked) == 2
    del asked[:]
    fails(store.fetch(shop, "https://store/none"), "404")  # an answer, if not a good one
    assert not shelf["open"]


def test_the_library_pages():
    b, i, _ = shop_with()
    a = opened(b)
    choose(a, "Apps")
    assert "Library" not in [r.text for r in a.rows]  # no card
    insert()
    as_the_store_does(ROOT, release("tool", "1", ONE, "d"), ONE, "Some_one_tool")
    in_store(release("game", "1.10", TWO, "b"), release("tool", "1", ONE, "d"))
    real, app_module.get = app_module.get, shop
    del resets[:]

    def until_done():
        for _ in range(700):
            wait(a, 50)
            drawn(a)
            if not a.work:
                return
        assert False

    try:
        online[0] = True
        a = opened(b)
        from_apps(a, "Library")
        assert [r.text for r in a.rows] == ["Add apps"]
        choose(a, "Add apps")
        until_done()
        assert a.title == "Add to library" and [(r.text, r.right) for r in a.rows] == [
            ("Refresh list", ""), ("Add all", "2"), ("game", "add"), ("tool", "add")]
        tap(a, "CANCEL")
        choose(a, "Add apps")  # now from the saved list, which has all it needs to ask for the rest
        assert not a.work and a.title == "Add to library"
        choose(a, "tool")
        until_done()
        assert a.said == "Saved to SD card" and [r.text for r in a.rows] == ["Refresh list", "game"]
        choose(a, "game")
        until_done()
        assert a.title == "All in library" and [r.text for r in a.rows] == ["Refresh list"] and not resets
        tap(a, "CANCEL")
        assert a.title == "Library" and [(r.text, r.right) for r in a.rows] == [
            ("game", "1.10"), ("tool", "1"), ("Add apps", "")]
        assert b.info(GAME)[1] == "1.9"  # nothing on the badge has changed
        # The rest with no Wi-Fi and no store
        online[0] = False
        asked = shelf["asked"]
        choose(a, "tool")
        assert a.rows[0].text == "Reinstall"
        tap(a, "CANCEL")
        choose(a, "game")
        assert (a.rows[0].text, a.rows[0].right, a.hint) == ("Update to", "1.10", "Installed: 1.9")
        choose(a, "Update to")
        until_done()
        assert b.info(GAME)[1] == "1.10" and len(resets) == 1 and shelf["asked"] == asked
        assert get(ROOT + "/apps/" + GAME + "/save/me.json") == "mine"
        put(ROOT + "/apps/" + GAME + "/metadata.json", '{"name": "game", "version": "2"}')
        a = opened(b)
        from_apps(a, "Library")
        choose(a, "game")
        assert a.rows[0].text == "Go back to"
        # On a badge that has never had it
        files.remove(ROOT + "/apps/" + GAME)
        a = opened(b)
        from_apps(a, "Library")
        choose(a, "game")
        assert a.rows[0].text == "Install"
        choose(a, "Install")
        until_done()
        assert b.info(GAME)[1] == "1.10" and shelf["asked"] == asked
        a = opened(b)
        from_apps(a, "Library")
        choose(a, "tool")
        choose(a, "Remove from card")
        assert a.rows[1].text == "App stays on badge" and a.hint == "C: yes   F: back"
        choose(a, "Yes")
        assert a.title == "Library" and a.said == "Removed from card" and "Some_one_tool" in b.places()
        assert [r.text for r in a.rows] == ["game", "Add apps"]
        choose(a, "game")
        del card_in[:]  # pulled out
        choose(a, "Reinstall")
        until_done()
        assert a.error == "Reinsert the SD card" and b.info(GAME)[1] == "1.10", (a.title, a.error)
    finally:
        app_module.get = real
        online[0] = True


# ---- the backup ----------------------------------------------------------

def aes(key, mode, iv):
    """The badge's cryptolib.aes, from the cryptography package."""
    from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
    assert mode == 2 and len(key) == 32
    c = Cipher(algorithms.AES(key), modes.CBC(iv))

    class Aes:
        encrypt = lambda self, d: (lambda e: e.update(bytes(d)) + e.finalize())(c.encryptor())
        decrypt = lambda self, d: (lambda e: e.update(bytes(d)) + e.finalize())(c.decryptor())
    return Aes()


if sys.implementation.name != "micropython":
    module("cryptolib", aes=aes)
WORDS = "correct horse 1"


def value(steps):
    """What a generator returns, once it has done it all."""
    while True:
        try:
            next(steps)
        except StopIteration as e:
            return e.value


def quick(do):
    """A test with a passphrase that isn't stretched as much, to be quick."""
    real, secret.ROUNDS = secret.ROUNDS, 200
    try:
        do()
    finally:
        secret.ROUNDS = real


def test_the_passphrase():
    if sys.implementation.name == "micropython":
        return print("(not on MicroPython)")
    import hashlib
    import hmac
    for key in (b"", b"k" * 64, b"k" * 65):
        assert secret.hmac(key, b"data") == hmac.new(key, b"data", "sha256").digest()
    for words in (WORDS, "h\u00e9llo w\u00f6rld", "x" * 80):
        assert value(secret.stretch(words, b"salt" * 4, 321)) == hashlib.pbkdf2_hmac("sha256", words.encode(), b"salt" * 4, 321)

    # fast.py is for the badge; what uses it is tried here with a stand-in, right and wrong
    class Rounds:
        off = 0

        def __init__(self, a, b, u):
            self.a, self.b, self.u, self.out = a, b, u, int.from_bytes(u, "big")

        def go(self, times):
            for _ in range(times):
                self.u = secret.sha(self.b + secret.sha(self.a + self.u))
                self.u = bytes([self.u[0] ^ self.off]) + self.u[1:]
                self.out ^= int.from_bytes(self.u, "big")

        last = lambda self: self.u
        digest = lambda self: self.out.to_bytes(32, "big")

    module("badge_profiles.fast", Rounds=Rounds)
    try:
        for Rounds.off in (0, 1):
            for n in (1, 2, 100, 101, 350):
                assert value(secret.stretch(WORDS, b"salt", n)) == hashlib.pbkdf2_hmac("sha256", WORDS.encode(), b"salt", n), n
    finally:
        del sys.modules["badge_profiles.fast"], package.fast

    def do():
        for what in ({}, {"a": "x" * 9}, {"wifi_password": "p\u00e4ss" * 30}):
            box = value(secret.lock(WORDS, what))
            assert value(secret.unlock(WORDS, box)) == what and "pass" not in json.dumps(box)
            assert value(secret.lock(WORDS, what))["data"] != box["data"]  # never the same twice
            fails(secret.unlock(WORDS + "x", box), "Wrong passphrase")
            for k in ("salt", "iv", "data"):
                bad = dict(box)
                bad[k] = ("0" if bad[k][0] != "0" else "1") + bad[k][1:]
                fails(secret.unlock(WORDS, bad), "Wrong passphrase")
            for k, v in (("data", "zz"), ("data", ""), ("data", None), ("rounds", 10 ** 9), ("rounds", "1"), ("iv", "00")):
                bad = dict(box)
                bad[k] = v
                fails(secret.unlock(WORDS, bad), "damaged")
        fails(secret.lock("short", {}), "8 letters")
    quick(do)


def has_text(path, text):
    for p in files.walk(path):
        if p[-1] != "/":
            with open(path + "/" + p, "rb") as f:
                if text.encode() in f.read():
                    return True
    return False


def test_a_backup():
    if sys.implementation.name == "micropython":
        return print("(not on MicroPython)")
    quick(a_backup)


def a_backup():
    b = fresh()
    card = insert()
    at = card + "/badge_profiles/backups"
    i = installer_module.Installer(b, shop)
    k = backup_module.Backup(i)
    os.mkdir(ROOT + "/apps/serial_link/empty")
    flip(b)
    data = b.load()
    data["profiles"]["home"] = b.capture(True, True)
    b.save(data)
    files.make(ROOT + "/apps_off")
    os.rename(ROOT + "/apps/tildagon_text", ROOT + "/apps_off/tildagon_text")
    was, off = tree(ROOT + "/apps"), tree(ROOT + "/apps_off")
    settings = files.read(ROOT + "/settings.json")
    assert k.has_wifi() and k.there() == {}
    through(k.make(WORDS))
    assert k.there() == {"0102": "0102-1"} and tree(ROOT + "/apps") == was
    assert not has_text(card, "secret") and not has_text(card, "wifi_ssid") and has_text(card, "Sam")
    # Another takes its place, but one that is stopped does not
    through(k.make(WORDS))
    assert os.listdir(at) == ["0102-2"]
    n = 0
    while True:
        steps = k.make(None)
        if [1 for _ in range(n) if next(steps, "end") == "end"]:
            break
        steps.close()
        there = k.there()["0102"]
        assert k.read(there)["apps"].keys() == {"ace_commander", "serial_link", "tildagon_text"}
        n += 7
    assert n > 30 and k.read(k.there()["0102"])["wifi"] is None
    through(k.make(WORDS))
    assert len(os.listdir(at)) == 1

    # A badge that has lost everything but this app
    folder = k.there()["0102"]
    for p in ("/apps/ace_commander", "/apps/serial_link", "/apps_off", "/badge_profiles"):
        files.remove(ROOT + p)
    put(ROOT + "/settings.json", '{"name": "New", "new_app": 1}')
    b.settings.load()
    got = k.read(folder)
    fails(k.open_wifi(got, "the wrong words"), "Wrong passphrase")
    wifi = value(k.open_wifi(got, WORDS))
    for a in got["apps"]:
        assert value(k.put_app(folder, got, a))
        assert not value(k.put_app(folder, got, a))  # no need the second time
    assert tree(ROOT + "/apps") == was and tree(ROOT + "/apps_off") == off
    assert files.exists(ROOT + "/apps/serial_link/empty")
    assert value(k.put_settings(got, wifi))
    now = files.read(ROOT + "/settings.json")
    assert now.pop("new_app") == 1 and now == settings, now
    assert b.load()["profiles"]["home"]["wifi"]["wifi_password"] == "secret"
    # Without the passphrase: the Wi-Fi of the badge stays, and a profile has none
    put(ROOT + "/settings.json", '{"name": "New", "wifi_ssid": "other", "wifi_password": "else"}')
    b.settings.load()
    through(k.put_settings(k.read(folder), None))
    now = files.read(ROOT + "/settings.json")
    assert (now["name"], now["wifi_ssid"], now["wifi_password"]) == ("Sam", "other", "else")
    assert b.load()["profiles"]["home"]["wifi"] is None
    # One app, that has changed since; stopped at any step it is the one or the other
    app = ROOT + "/apps/serial_link"
    n = 0
    while True:
        put(app + "/files/mine.txt", "newer")
        put(app + "/more.txt", "more")
        steps = k.put_app(folder, k.read(folder), "serial_link")
        if [1 for _ in range(n) if next(steps, "end") == "end"]:
            break
        steps.close()
        if i.cut_short():
            through(i.finish())
        assert get(app + "/files/mine.txt") in ("newer", "mine, serial_link")
        n += 1
    assert n > 5 and not files.exists(app + "/more.txt") and not i.cut_short()
    # Damaged: what is on the badge stays
    put(app + "/files/mine.txt", "newer")
    put(at + "/" + folder + "/apps/serial_link/app.py", "# serial_lynk")
    fails(k.put_app(folder, k.read(folder), "serial_link"), "damaged")
    assert get(app + "/files/mine.txt") == "newer" and get(app + "/app.py") == "# serial_link"
    os.remove(at + "/" + folder + "/apps/serial_link/app.py")
    fails(k.put_app(folder, k.read(folder), "serial_link"), "damaged")
    good = files.read(at + "/" + folder + "/list.json")
    for change in (lambda g: g.pop("apps"), lambda g: g["apps"].update({"../x": g["apps"]["serial_link"]}),
                   lambda g: g["apps"]["serial_link"]["files"].update({"../../x.py": [1, 1]}),
                   lambda g: g["apps"]["serial_link"].update({"place": "../"}), lambda g: g.update({"settings": 1})):
        bad = json.loads(json.dumps(good))
        change(bad)
        files.write(at + "/" + folder + "/list.json", bad)
        try:
            k.read(folder)
            assert False, bad
        except ValueError as e:
            assert "damaged" in str(e), e
    # No room on the card
    files.write(at + "/" + folder + "/list.json", good)
    real, installer_module.disk = installer_module.disk, lambda path: (4096, 4096)
    try:
        fails(k.make(None), "Card needs")
    finally:
        installer_module.disk = real
    assert k.there() == {"0102": folder}
    del card_in[:]
    assert k.there() == {}


def test_the_backup_pages():
    if sys.implementation.name == "micropython":
        return print("(not on MicroPython)")
    quick(backup_pages)


def backup_pages():
    b = fresh()
    a = opened(b)
    assert "Backup" not in [r.text for r in a.rows]  # no card
    card = insert()
    del resets[:]
    a = opened(b)

    def until_done():
        for _ in range(900):
            wait(a, 50)
            drawn(a)
            if not a.work:
                return
        assert False

    choose(a, "Backup")
    assert [r.text for r in a.rows] == ["Start back up"]
    choose(a, "Start back up")
    drawn(a)
    choose(a, "Encrypt it")
    typed(a, "short")
    assert a.error == "Use 8 letters or more" and not a.work, a.error
    drawn(a)
    choose(a, "Encrypt it")
    typed(a, WORDS)
    until_done()
    assert a.said == "Backed up to SD card" and not resets and not has_text(card, "secret"), a.error
    was = tree(ROOT + "/apps")
    put(ROOT + "/apps/serial_link/files/mine.txt", "newer")
    os.rename(card + "/badge_profiles/backups/0102-1", card + "/badge_profiles/backups/abcdef99-3")
    choose(a, "Backup")
    assert [r.text for r in a.rows] == ["Start back up", "Restore badge abcdef"]
    choose(a, "Restore badge abcdef")
    drawn(a)
    assert [r.text for r in a.rows][:3] == ["Everything", "Settings, profiles", "ace commander"]
    choose(a, "serial link")
    drawn(a)
    choose(a, "Yes")
    until_done()
    assert tree(ROOT + "/apps") == was and len(resets) == 1, a.error
    a = opened(b)
    assert a.said == "Restored"
    b.settings.set("wifi_password", "changed")
    b.settings.set("name", "Someone")
    b.settings.save()
    files.remove(ROOT + "/apps/tildagon_text")
    choose(a, "Backup")
    choose(a, "Restore badge abcdef")
    choose(a, "Everything")
    choose(a, "Yes")
    drawn(a)
    choose(a, "Type passphrase")
    typed(a, "not the words")
    until_done()
    assert a.error == "Wrong passphrase" and len(resets) == 1 and "tildagon_text" not in b.places()
    choose(a, "Type passphrase")
    typed(a, WORDS)
    until_done()
    now = files.read(ROOT + "/settings.json")
    assert (now["name"], now["wifi_password"]) == ("Sam", "secret") and len(resets) == 2, (a.error, now)
    assert tree(ROOT + "/apps") == was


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

    def __init__(self, vfs, card, blocks=96):
        self.vfs = vfs
        power[0] = None
        self.flash, self.sd = bytearray(b"\xff" * (4096 * blocks)), bytearray(512 * 1024) if card else None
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


def test_the_power_cut_in_an_update():
    try:
        import vfs
        vfs.VfsLfs2
    except (ImportError, AttributeError):
        print("(only on MicroPython)")
        return
    small = {k: v[:600] for k, v in TWO.items()}
    two = in_store(release("game", "1.10", small, "b"))[GAME]
    mine = {"save/me.json": "mine", "old.py": "was in one"}
    for card in (False, True):
        bench = Bench(vfs, card, 160)
        b = bench.on()
        stock(bench.ROOT)
        shop_with(b)
        bench.off()
        b = bench.on()
        if card:  # it is there, unloaded
            b.begin(b.plan("x", [a for a in APPS], {}))
            b.finish()
        place = b.places()[GAME][0]
        was = tree(b.path(place) + "/" + GAME)
        bench.off()

        def look(b, done):
            """The old one or the new one is there, whole, unless a new copy is waiting to take its place."""
            i = installer_module.Installer(b, shop)
            job = i.cut_short()
            if job:
                assert not done
                b.settle()
                has(i.new + "/" + GAME, mixed(small, mine)) if files.exists(i.new + "/" + GAME) else None
            at = b.places().get(GAME, [])
            assert at or job and files.exists(i.new + "/" + GAME)
            for p in at:
                if b.info(GAME, p)[1] == "1.10":
                    has(b.path(p) + "/" + GAME, mixed(small, mine))
                else:
                    assert tree(b.path(p) + "/" + GAME) == was
            for a in APPS:
                assert get("%s/apps/%s/files/mine.txt" % (bench.ROOT, a)) == "mine, " + a
            return job

        def update(b):
            through(installer_module.Installer(b, shop).update(GAME, two))

        def finish(b):
            through(installer_module.Installer(b, shop).finish())

        start = bench.image()
        n = resumed = 0
        while True:
            n += 1
            bench.image(start)
            shelf["open"] = 0
            if not bench.cut(n, update):
                break
            b = bench.on()
            job = look(b, False)
            bench.off()
            if job:
                resumed += 1
                for again in (n * 7 % 23 + 1, n * 5 % 61 + 1):
                    if not bench.cut(again, finish):
                        break
                    b = bench.on()
                    job = look(b, False)
                    bench.off()
                    if not job:
                        break
                if job:
                    b = bench.on()
                    if installer_module.Installer(b, shop).cut_short():
                        finish(b)
                    bench.off()
            else:
                b = bench.on()
                update(b)  # and it can be done again
                bench.off()
            b = bench.on()
            look(b, True)
            assert b.info(GAME)[1] == "1.10", n
            bench.off()
        print("update%s: power cut at %d writes, %d left to finish" % (" on a card" if card else "", n - 1, resumed))

        bench.image(start)
        b = bench.on()
        update(b)
        bench.off()
        start = bench.image()
        n = 0
        while True:
            n += 1
            bench.image(start)
            if not bench.cut(n, lambda b: through(installer_module.Installer(b, shop).delete(GAME, two))):
                break
            b = bench.on()
            b.load()
            b.settle()
            i = installer_module.Installer(b, shop)
            if GAME in b.places():
                has(b.path(b.places()[GAME][0]) + "/" + GAME, mixed(small, mine))
            else:
                place, name = i.kept(GAME)
                assert tree(i.home_of(place) + "/kept/" + name) == mine
            through(i.update(GAME, two))  # either way it can be had again, with the user's files
            has(b.path(b.places()[GAME][0]) + "/" + GAME, mixed(small, mine))
            bench.off()
        print("delete%s: power cut at %d writes" % (" on a card" if card else "", n - 1))
    shelf["open"] = 0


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
    if not a.dialog and not a.work and a.title != "Update interrupted":  # which has a folder's name there
        ctx.font_size = 20
        if a.title.endswith("?"):  # the app's own words, but for "Delete <app>?"
            assert a.fit(ctx, a.title, 150) == a.title or a.title.startswith("Delete "), "cut off: " + a.title
        if a.hint.startswith("C: yes"):
            ctx.font_size = 16
            assert a.fit(ctx, a.rows[1].text, 178) == a.rows[1].text, "cut off: " + a.rows[1].text
        ctx.font_size = 13
        assert a.fit(ctx, a.hint, 130) == a.hint, "cut off: " + a.hint
        ctx.font_size = 14
        assert a.fit(ctx, a.said, 170) == a.said, "cut off: " + a.said
    return ctx.words


def choose(a, text):
    """Go down to a row, and press C."""
    rows = [r.text for r in a.rows]
    while a.picked != rows.index(text):
        tap(a, "DOWN")
    tap(a, "CONFIRM")


def from_apps(a, text):
    """The same in the page of what can be done with the apps."""
    if a.title == "Badge Profiles":
        choose(a, "Apps")
    choose(a, text)


def typed(a, text):
    a.dialog._result = text
    wait(a, 700)


def opened(b):
    a = app_module.ProfilesApp()
    a.badge = b
    a.installer = installer_module.Installer(b, shop)
    a.update(0)
    wait(a, 700)
    drawn(a)
    return a


def test_the_firmware_can_run_it():
    """0.3.0 had a run() of its own, so it stopped as soon as it was opened on a badge."""
    for name in ("run", "draw_overlays", "background_task", "background_update", "terminate", "minimise"):
        assert getattr(app_module.ProfilesApp, name) is getattr(App, name), name
    assert opened(fresh()).overlays == []


def test_a_slow_badge():
    """A page that takes seconds to make isn't the app having been away, nor a held C another press."""
    b = fresh()
    a = opened(b)
    made, real = [], b.load

    def load():
        made.append(1)
        clock.now += 3500
        return real()

    b.load = load
    a.home()
    n = len(made)
    for _ in range(5):
        a.update(50)
        clock.now += 50
    assert len(made) == n, "it makes the page again and again"
    wait(a, 700)
    places = b.places

    def slow():
        clock.now += 3500
        return places()

    b.places = slow
    b.load = real
    choose(a, "Apps")
    assert a.rows[a.picked].text == "Load or unload"
    a._down(Event(TYPES["CONFIRM"]))
    page = a.title
    assert page not in ("Badge Profiles", "Apps")
    was = [r.right for r in a.rows]
    for _ in range(10):  # the badge goes on sending it while it is held
        a._down(Event(TYPES["CONFIRM"]))
        a.update(50)
        clock.now += 50
    assert (a.title, [r.right for r in a.rows]) == (page, was)
    a._up(Event(TYPES["CONFIRM"]))


def test_the_pages():
    a = opened(fresh())
    del resets[:]
    assert [r.text for r in a.rows] == ["New profile", "Apps"]
    choose(a, "Apps")
    assert [r.text for r in a.rows] == ["Load or unload", "Update apps", "Delete apps", "Unload to"]
    tap(a, "CANCEL")
    assert a.title == "Badge Profiles" and a.rows[a.picked].text == "Apps"
    choose(a, "New profile")
    typed(a, "")
    assert a.said == "Saved" and [(r.text, r.right) for r in a.rows][0] == ("Profile 1", "in use")
    choose(a, "New profile")
    typed(a, "Work" + "x" * 40)
    choose(a, "Workxxxxxxxxxxxxxx")
    choose(a, "Rename")
    typed(a, "Work")
    assert [(r.text, r.right) for r in a.rows][:2] == [("Profile 1", ""), ("Work", "in use")]
    choose(a, "Work")
    choose(a, "Choose apps")
    assert a.title == "3 of 3 apps" and "me" not in [r.text for r in a.rows]
    choose(a, "ace commander")
    choose(a, "tildagon text")
    choose(a, "Save")
    assert a.title == "Work" and a.said == "Saved, not applied yet"
    tap(a, "CANCEL")
    assert (a.rows[1].text, a.rows[1].right) == ("Work", "changed")
    choose(a, "Work")
    choose(a, "Activate")
    assert [(r.text, r.right) for r in a.rows[1:]] == [("ace commander", "unload"), ("tildagon text", "unload")]
    assert not a.badge.cut_short()
    tap(a, "UP", "UP", "UP")
    choose(a, "Apply and restart")
    assert not resets and {"Applying...", "The badge will restart"} <= set(drawn(a))
    wait(a, 50)
    assert resets == [1] and a.badge.loaded() == ["serial_link"]
    whole(a.badge, ROOT)
    a = opened(a.badge)
    assert (a.rows[1].text, a.rows[1].right) == ("Work", "in use")
    choose(a, "Undo last change")
    choose(a, "Apply and restart")
    wait(a, 50)
    assert len(resets) == 2 and a.badge.loaded() == sorted(APPS)
    a = opened(a.badge)
    from_apps(a, "Load or unload")
    choose(a, "Save")
    assert a.said == "No changes needed"
    choose(a, "serial link")
    choose(a, "Save")
    assert [r.text for r in a.rows[1:]] == ["serial link"]
    tap(a, "CANCEL")
    assert a.title == "2 of 3 apps"
    tap(a, "CANCEL")
    assert a.title == "Apps"
    tap(a, "CANCEL", "CANCEL")
    assert a.gone and a.badge.loaded() == sorted(APPS)


def test_what_else_a_profile_may_keep():
    a = opened(fresh())
    choose(a, "New profile")
    typed(a, "Work")
    choose(a, "Work")
    choose(a, "Wi-Fi")
    choose(a, "App settings")
    p = a.badge.load()["profiles"]["Work"]
    assert p["wifi"]["wifi_password"] == "secret" and p["app_settings"] == {"serial_link_port": 2}
    choose(a, "Wi-Fi")
    a.badge.settings.set("name", "Alex")
    choose(a, "Overwrite")
    assert a.title == "Overwrite it?"
    choose(a, "Yes")
    p = a.badge.load()["profiles"]["Work"]
    assert p["wifi"] is None and p["app_settings"] and p["settings"]["name"] == "Alex" and a.title == "Work"
    choose(a, "Delete profile")
    tap(a, "CANCEL")
    choose(a, "Delete profile")
    choose(a, "Yes")
    assert a.badge.load()["profiles"] == {} and a.title == "Badge Profiles" and not a.stack
    whole(a.badge, ROOT)


def test_names():
    a = opened(fresh())
    for name in ("One", "Two"):
        choose(a, "New profile")
        typed(a, name)
    choose(a, "New profile")
    typed(a, "One")
    assert a.error == "Name already taken"
    choose(a, "New profile")
    typed(a, False)
    assert len(a.badge.load()["profiles"]) == 2 and not a.dialog
    choose(a, "Two")
    choose(a, "Rename")
    typed(a, "One")
    assert a.error == "Name already taken" and a.title == "Two"


def test_a_missing_app():
    a = opened(fresh())
    choose(a, "New profile")
    typed(a, "Work")
    wipe(ROOT + "/apps/serial_link")
    os.rmdir(ROOT + "/apps/serial_link")
    choose(a, "Work")
    choose(a, "Choose apps")
    assert ("serial_link", "missing") in [(r.text, r.right) for r in a.rows]
    tap(a, "CANCEL")
    choose(a, "Activate")
    assert a.said == "1 missing, no changes"
    a.badge.settings.set("name", "Alex")
    choose(a, "Activate")
    assert [(r.text, r.right) for r in a.rows[1:]] == [("serial_link", "missing"), ("name", "set")]


def test_a_switch_that_was_cut_short():
    for how, want in (("Continue", ["serial_link"]), ("Undo", sorted(APPS))):
        b = fresh()
        b.begin(flip(b))
        os.mkdir(ROOT + "/apps_off")
        os.rename(ROOT + "/apps/tildagon_text", ROOT + "/apps_off/tildagon_text")  # and the power went
        a = opened(b)
        assert a.title == "Change interrupted"
        del resets[:]
        choose(a, how)
        wait(a, 50)
        assert resets and b.loaded() == want and not b.cut_short()
        whole(b, ROOT)
        assert json.loads(get(ROOT + "/settings.json"))["name"] == ("Bench" if how == "Continue" else "Sam")


def test_cut_short_and_installed_again():
    b = fresh()
    b.begin(flip(b))
    os.mkdir(ROOT + "/apps_off")
    os.rename(ROOT + "/apps/tildagon_text", ROOT + "/apps_off/tildagon_text")
    put(ROOT + "/apps/tildagon_text/app.py", "# from the store")
    a = opened(b)
    choose(a, "Continue")
    wait(a, 50)
    assert a.title == "Found twice. Keep:" and b.cut_short()
    choose(a, "Unloaded copy")
    assert a.title == "Change interrupted"
    choose(a, "Undo")
    wait(a, 50)
    whole(b, ROOT)
    assert b.loaded() == sorted(APPS)


def test_twice_before_a_switch():
    b = fresh()
    a = opened(b)
    choose(a, "New profile")
    typed(a, "Work")
    put(ROOT + "/apps_off/serial_link/app.py", "# older")
    a.badge.settings.set("name", "Alex")
    from_apps(a, "Load or unload")
    choose(a, "serial link")
    choose(a, "Save")
    assert a.title == "Found twice. Keep:"
    choose(a, "Loaded copy")
    assert a.title == "2 of 3 apps" and a.said == "Other copy set aside"
    whole(b, ROOT)


def test_a_switch_that_fails():
    b = fresh()
    a = opened(b)
    from_apps(a, "Load or unload")
    choose(a, "serial link")
    choose(a, "Save")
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
        choose(a, "Apply and restart")
        wait(a, 50)
    finally:
        badge_module.os = real
    assert resets == before and a.title == "Change interrupted" and a.error
    choose(a, "Undo")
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
    from_apps(a, "Load or unload")
    a._down(Event(TYPES["CONFIRM"]))
    was = a.rows[0].right
    for _ in range(9):
        wait(a, 300)
        a._down(Event(TYPES["CONFIRM"]))
    assert a.rows[0].right == was != "on"
    for _ in range(9):
        a._down(Event(TYPES["CANCEL"]))
        wait(a, 300)
    assert not a.gone and a.title == "Apps"  # one page back, not two


def test_the_list_once_a_day():
    b, i, _ = shop_with()
    real, app_module.get = app_module.get, shop
    two, tool = release("game", "1.10", TWO, "b"), release("tool", "1", ONE, "d")
    a = opened(b)

    def until_done():
        for _ in range(900):
            wait(a, 50)
            drawn(a)
            if not a.work:
                return
        assert False

    def opens(text, asks):
        """Open a page; whether the store was asked."""
        n = shelf["asked"]
        from_apps(a, text)
        assert bool(a.work) == asks, text
        until_done()
        assert (shelf["asked"] > n) == asks, text
        title, said, error = a.title, a.said, a.error
        tap(a, "CANCEL")
        return title, said, error

    try:
        online[0] = True
        in_store(two)
        opens("Update apps", True)  # there was none
        opens("Update apps", False)
        clock.skipped += 23 * 3600
        opens("Update apps", False)
        clock.skipped += 2 * 3600
        opens("Delete apps", False)  # that needs no new one
        online[0] = False
        assert opens("Update apps", False)[2] == ""  # at once, with no waiting for Wi-Fi
        online[0] = True
        assert opens("Update apps", True) == ("1 to update", "List refreshed", "")
        opens("Update apps", False)
        a = opened(b)
        opens("Update apps", False)  # also after a restart
        # The store fails: the saved list, and it isn't tried again and again
        clock.skipped += 25 * 3600

        def fails_(url):
            shelf["asked"] += 1
            raise OSError(116, "ETIMEDOUT")

        app_module.get = a.installer.get = fails_
        assert opens("Update apps", True) == ("1 to update", "", "Store not answering")
        opens("Update apps", False)
        app_module.get = a.installer.get = shop
        opens("Update apps", False)
        clock.skipped += 3601
        opens("Update apps", True)
        # The badge doesn't know the time yet, and then it does
        clock.skipped -= 800000000
        opens("Update apps", True)
        opens("Update apps", False)
        clock.skipped += 800000000
        opens("Update apps", True)
        opens("Update apps", False)
        for bad in ("", "{", "null", '"x"', "[1]"):
            put(i.asked, bad)
            assert i.is_old(clock.time()), bad
    finally:
        clock.skipped = 0
        app_module.get = real
        online[0] = True


def test_a_button_that_was_never_let_go():
    """The badge can miss that, and then repeats the button for ever."""
    b = fresh()
    insert()
    for stuck, other in (("C", "F"), ("JOYFIRE", "C")):
        a = opened(b)
        choose(a, "Backup")
        wait(a, 1000)
        a.go(lambda: ("Page", [app_module.Row("Go", lambda: a.go(lambda: ("Next", [], "")))], ""))
        a.paused = clock.now  # as after typing, or something slow
        held = Event(Button(stuck, "Board", TYPES["CONFIRM"]))

        def repeat(n):
            for _ in range(n):
                wait(a, 250)
                a._down(held)

        a._down(held)
        repeat(9)
        assert a.title == "Page"  # it isn't pressed again and again
        e = Event(Button(other, "Board", TYPES["CANCEL" if other == "F" else "CONFIRM"]))
        a._down(e)
        a._up(e)
        assert a.title == ("Backup" if other == "F" else "Next"), a.title
        repeat(9)
        a._up(held)  # pressed again and let go, which works
        assert not a.down


def test_c_and_f_on_a_keyboard():
    a = opened(fresh())
    insert()
    a = opened(a.badge)
    while a.rows[a.picked].text != "Backup":
        keys(a, "DOWN")
    keys(a, "C")
    assert a.title == "Backup"
    keys(a, "F")
    assert a.title == "Badge Profiles" and not a.gone
    # The key that opens the typing isn't typed, however long it is held; after that it is a letter
    while a.rows[a.picked].text != "New profile":
        keys(a, "DOWN")
    c = Event(Button("C", "Keyboard"))
    a._down(c)
    for _ in range(9):
        wait(a, 300)
        a._down(c)
    assert isinstance(a.dialog, app_module.Typing) and a.dialog.text == ""
    a._up(c)
    keys(a, "C", "C", "F")
    assert a.dialog.text == "ccf"


class KeyboardApp:
    """The Keyboard Hexpansion's."""


def keys(a, *names):
    parents = {"ENTER": "CONFIRM", "ESCAPE": "CANCEL", "LEFT": "LEFT", "RIGHT": "RIGHT", "DOWN": "DOWN", "UP": "UP"}
    for name in names:
        e = Event(Button(name, "Keyboard", TYPES.get(parents.get(name))))
        a._down(e)
        a._up(e)
        wait(a, 50)
        drawn(a)


def test_a_name_from_a_keyboard():
    a = opened(fresh())
    choose(a, "New profile")
    assert isinstance(a.dialog, Dialog) and a.dialog.title == "Profile name"  # none fitted: the wheel of letters
    typed(a, False)
    scheduler.apps.append(KeyboardApp())
    try:
        assert a.rows[a.picked].text == "New profile"
        a._down(Event(TYPES["CONFIRM"]))
        assert isinstance(a.dialog, app_module.Typing)
        assert "Profile name" in drawn(a) and "Profile 1" in drawn(a)
        for _ in range(9):  # C is still held from opening it
            wait(a, 300)
            a._down(Event(TYPES["CONFIRM"]))
        assert a.dialog and not a.badge.load()["profiles"]
        a._up(Event(TYPES["CONFIRM"]))
        keys(a, "SHIFT", "C", "A", "X", "BACKSPACE", "M", "P", "SPACE", "2", "LEFT", "LEFT", "!", "RIGHT", "UP", "TAB")
        assert (a.dialog.text, a.dialog.at) == ("Camp! 2", 6) and a.rows[a.picked].text == "New profile"
        keys(a, "ENTER")
        wait(a, 700)
        assert not a.dialog and list(a.badge.load()["profiles"]) == ["Camp! 2"] and a.said == "Saved"
        # Rename has the name in it, F or Esc leaves it as it was, and there is a longest
        choose(a, "Camp! 2")
        choose(a, "Rename")
        assert a.dialog.text == "Camp! 2" and a.dialog.title == "New name"
        keys(a, *["SHIFT", "W"] * 30)
        assert a.dialog.text == "Camp! 2" + "W" * 11
        keys(a, "ESCAPE")
        wait(a, 700)
        assert not a.dialog and a.title == "Camp! 2"
        choose(a, "Rename")
        tap(a, "CANCEL")
        wait(a, 700)
        assert not a.dialog and a.title == "Camp! 2"
    finally:
        del scheduler.apps[:]
    # Any other keyboard counts from its first key
    a = opened(fresh())
    keys(a, "DOWN", "UP", "ENTER")
    assert isinstance(a.dialog, app_module.Typing)
    wait(a, 700)
    keys(a, "ENTER")  # with nothing typed
    wait(a, 700)
    assert list(a.badge.load()["profiles"]) == ["Profile 1"]


def test_long_names():
    b = fresh()
    put(ROOT + "/apps/long/metadata.json", json.dumps({"name": "W" * 60, "version": "1"}))
    put(ROOT + "/apps/odd/metadata.json", "[1]")
    for n in range(12):
        put("%s/apps/app%d/app.py" % (ROOT, n), "")
    a = opened(b)
    insert()
    from_apps(a, "Load or unload")
    for _ in range(20):
        tap(a, "DOWN")


def two_cards(b=None):
    """A badge with two cards in, called RED and BLUE, neither of them chosen."""
    b = b or fresh()
    red, blue = insert("sdcard_1"), insert("sdcard_2")
    app_module.card_title = lambda path: {red: "RED (1)", blue: "BLUE (2)"}[path]
    return b, red, blue


def unload(a, *names):
    from_apps(a, "Load or unload")
    for n in names:
        choose(a, n)
    choose(a, "Save")


def finished(a):
    for _ in range(300):
        wait(a, 50)
        drawn(a)
        if not a.work:
            return
    assert False


def test_two_cards_ask_which():
    b, red, blue = two_cards()
    try:
        b.a_card()
        assert False
    except badge_module.WhichCard:
        pass
    assert os.listdir(red) == os.listdir(blue) == []  # nothing is written before there is an answer
    b.use_card(blue)
    assert b.a_card() == b.number_of(blue) and b.chosen() == blue and os.listdir(red) == []
    b.begin(b.plan("x", ["serial_link", "tildagon_text"], {}))
    b.finish()
    whole(b, ROOT)
    assert files.folders(blue + "/badge_profiles/apps") == ["ace_commander"] and not files.exists(red + "/badge_profiles/apps")
    # The card is known by its number, in any port
    os.rename(red, ROOT + "/x")
    os.rename(blue, red)
    os.rename(ROOT + "/x", blue)
    assert b.chosen() == red and b.a_card() == b.number_of(red)
    # Another in its place isn't taken for it, nor the one that was the other
    card_in.remove(red)
    third = insert("sdcard_3")
    assert b.chosen() is None and os.listdir(third) == []
    # With one card in there is nothing to ask
    del card_in[:]
    insert("sdcard_3")
    assert b.a_card() == b.number_of(third) and b.load()["card"] != b.a_card()


def test_loads_from_either_card():
    b, red, blue = two_cards()
    b.use_card(red)
    b.begin(b.plan("x", ["serial_link", "tildagon_text"], {}))
    b.finish()
    b.use_card(blue)
    b.begin(b.plan("x", ["ace_commander", "tildagon_text"], {}))
    b.finish()
    assert files.folders(red + "/badge_profiles/apps") == [] and b.loaded() == ["ace_commander", "tildagon_text"]
    b.begin(b.plan("x", sorted(APPS), {}))
    b.finish()
    whole(b, ROOT)
    assert b.loaded() == sorted(APPS)


def test_a_copied_card():
    b, red, blue = two_cards()
    n = b.number_of(red)
    put(blue + "/badge_profiles/card.json", get(red + "/badge_profiles/card.json"))
    for path in (blue, red):
        try:
            b.use_card(path)
            assert path == red and b.a_card() == n
        except ValueError as e:
            assert path == blue and "Copy" in str(e)


def test_the_pages_with_two_cards():
    b, red, blue = two_cards()
    a = opened(b)
    choose(a, "Apps")
    assert [(r.text, r.right) for r in a.rows if r.text in ("SD card", "Library")] == [("Library", ""), ("SD card", "choose")]
    unload(a, "serial link")
    assert a.title == "Select card" and [(r.text, r.right) for r in a.rows] == [("RED (1)", ""), ("BLUE (2)", "")]
    tap(a, "CANCEL")
    assert a.title.endswith("apps") and "card" not in b.load()
    choose(a, "Save")
    choose(a, "BLUE (2)")
    assert a.title == "Changes" and (a.rows[1].text, a.rows[1].right) == ("Unload to", "BLUE (2)")
    del resets[:]
    choose(a, "Apply and restart")
    finished(a)
    assert resets and files.folders(blue + "/badge_profiles/apps") == ["serial_link"] and b.using is None
    whole(b, ROOT)
    # It isn't asked again; and it can be changed
    a = opened(b)
    choose(a, "Apps")
    choose(a, "SD card")
    assert [(r.text, r.right) for r in a.rows] == [("RED (1)", ""), ("BLUE (2)", "in use")]
    choose(a, "RED (1)")
    assert a.title == "Apps" and [r.right for r in a.rows if r.text == "SD card"] == ["RED (1)"]
    # The backups are those of the card in use
    tap(a, "CANCEL")
    choose(a, "Backup")
    assert a.title == "Backup" and a.rows[-1].text == "SD card"


def test_library_and_backup_ask_first():
    for page in ("Library", "Backup"):
        b, red, blue = two_cards()
        a = opened(b)
        if page == "Library":
            choose(a, "Apps")
        choose(a, page)
        assert a.title == "Select card", a.title
        choose(a, "RED (1)")
        assert a.title == page and not a.error
        tap(a, "CANCEL")
        assert a.title in ("Apps", "Badge Profiles")


def test_the_card_in_use_is_pulled_out():
    """Of two, during the work: it stops, and never goes on with the other."""
    b, red, blue = two_cards()
    b.use_card(blue)
    a = opened(b)
    unload(a, "serial link", "ace commander")
    a.badge.steps = lambda real=b.steps: slowly(real())
    choose(a, "Apply and restart")
    wait(a, 100)
    assert a.work and b.using == b.number_of(blue)
    card_in.remove(blue)
    del resets[:]
    finished(a)
    assert "Reinsert" in a.error and not resets and b.using is None
    assert not files.exists(red + "/badge_profiles/apps")
    assert a.title == "Change interrupted"
    card_in.append(blue)
    a = opened(b)
    choose(a, "Continue")
    finished(a)
    whole(b, ROOT)
    assert files.folders(blue + "/badge_profiles/apps") == ["ace_commander", "serial_link"]
    # An install that finds its card gone
    b.using = b.number_of(blue)
    card_in.remove(blue)
    try:
        b.a_card()
        assert False
    except ValueError as e:
        assert "Reinsert" in str(e) and not isinstance(e, badge_module.WhichCard)
    b.using = None


def with_needed():
    b = fresh()
    data = b.load()
    data["profiles"]["Dev"] = b.capture()  # from before they were there
    data["current"] = "Dev"
    b.save(data)
    for folder, name in (("dev_remote", "Dev Remote"), ("Corteil_home", "Home Sweet Home")):
        put("%s/apps/%s/app.py" % (ROOT, folder), "")
        put("%s/apps/%s/metadata.json" % (ROOT, folder), json.dumps({"name": name, "version": "1"}))
    return b


def test_warns_before_unloading_what_is_needed():
    b = with_needed()
    a = opened(b)
    choose(a, "Dev")
    choose(a, "Activate")
    assert a.title == "Keep the apps?" and a.picked == 0 and a.rows[0].text == "Keep, add to profile"
    assert sorted(r.text for r in a.rows[2:]) == ["Dev Remote", "Home Sweet Home"]
    tap(a, "CANCEL")
    assert a.title == "Dev" and len(b.load()["profiles"]["Dev"]["apps"]) == 3
    choose(a, "Activate")
    choose(a, "Keep, add to profile")
    assert a.title == "Dev" and a.said == "No changes needed" and len(b.loaded()) == 5
    assert b.load()["profiles"]["Dev"]["apps"] == b.loaded()
    choose(a, "Activate")
    assert a.title == "Dev"  # not asked again


def test_what_is_needed_can_be_unloaded():
    b = with_needed()
    a = opened(b)
    choose(a, "Dev")
    choose(a, "Activate")
    choose(a, "Unload")
    assert a.title == "Changes" and len(a.rows) == 3
    choose(a, "Apply and restart")
    finished(a)
    assert b.loaded() == sorted(APPS)
    # Ticked off by hand: no question
    b = with_needed()
    a = opened(b)
    unload(a, "Dev Remote")
    assert a.title == "Changes"


def test_b_saves():
    b = fresh()
    data = b.load()
    data["profiles"]["Dev"] = b.capture()
    b.save(data)
    a = opened(b)
    tap(a, "RIGHT")
    assert a.title == "Badge Profiles" and not a.error  # nothing to save here
    choose(a, "Dev")
    choose(a, "Choose apps")
    assert "B: save" in drawn(a)
    choose(a, "serial link")
    tap(a, "RIGHT")
    assert a.title == "Dev" and a.said == "Saved" and "B: save" not in drawn(a)
    assert b.load()["profiles"]["Dev"]["apps"] == ["ace_commander", "tildagon_text"]
    tap(a, "RIGHT")
    assert a.title == "Dev"
    tap(a, "CANCEL")
    for key in ("B", "CLOUD", "F5"):
        from_apps(a, "Load or unload")
        choose(a, "serial link")
        wait(a, 100)
        keys(a, key)
        assert a.title == "Changes" and len(a.rows) == 2, key
        tap(a, "CANCEL", "CANCEL", "CANCEL")
        assert a.title == "Badge Profiles"
    # Held, it isn't pressed again on the next page
    from_apps(a, "Load or unload")
    choose(a, "serial link")
    for _ in range(6):
        a._down(Event(TYPES["RIGHT"]))
        wait(a, 200)
    assert a.title == "Changes" and len(a.stack) == 3


def test_undo_warns_too():
    b = with_needed()
    data = b.load()
    data["before"] = {"name": "Dev", "apps": ["serial_link", "Corteil_home"], "values": {}}
    b.save(data)
    a = opened(b)
    choose(a, "Undo last change")
    assert a.title == "Keep this app?" and [r.text for r in a.rows] == ["Keep", "Unload", "Dev Remote"]
    choose(a, "Keep")
    assert a.title == "Changes" and sorted(r.text for r in a.rows[1:]) == ["ace commander", "tildagon text"]
    assert len(b.load()["profiles"]["Dev"]["apps"]) == 3  # the profile stays as it was


def test_the_warning_then_which_card():
    b, red, blue = two_cards(with_needed())
    a = opened(b)
    choose(a, "Dev")
    choose(a, "Activate")
    choose(a, "Unload")
    assert a.title == "Select card"
    choose(a, "RED (1)")
    assert a.title == "Changes"
    tap(a, "CANCEL")
    assert a.title == "Dev"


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
