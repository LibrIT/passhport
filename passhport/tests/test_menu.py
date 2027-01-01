# -*-coding:Utf-8 -*-
"""Menu of the servers: what is found, what is shown, what the keys do"""
import ast
import configparser
import importlib.util
import json
import os
import re
import sys
import time
from datetime import datetime, timedelta
from urllib.parse import quote

import pytest

menu = pytest.importorskip("ui_utils.menu") # termios: not on Windows
NOW = datetime(2027, 1, 15, 12)
TERM = {"TERM": "xterm-256color", "COLORTERM": "truecolor"}
CODE = re.compile(r"\033\[[0-9;?]*[A-Za-z]")


def servers():
    def ago(**delta):
        return NOW - timedelta(**delta)
    return [menu.Server(1, "web-prod-01", "10.0.0.1", "Shop", ["prod"],
                        ago(minutes=5)),
            menu.Server(2, "prod-db", "10.0.0.2", "Orders", ["prod"]),
            menu.Server(3, "PROD-erp", "erp.example.com", "", []),
            menu.Server(12, "srv0412", "10.0.3.4", "Accounts", ["prod"],
                        ago(days=3)),
            menu.Server(13, "srv0413", "10.0.3.12", "", [], None,
                        NOW + timedelta(days=2)),
            menu.Server(14, "web-dev-01", "10.1.0.1", "Café", ["dev"])]


def a_menu(**options):
    return menu.Menu("lea", servers(), environ=TERM, now=NOW, **options)


def rows(m, width=100, height=24):
    return [CODE.sub("", line) for line in m.frame(width, height)[0]]


def press(m, *keys):
    m.frame(100, 24)
    return [m.key(k) for k in keys][-1]


def names(query):
    return [s.name for s in menu.search(servers(), query)]


def test_search():
    assert names("prod") == ["prod-db", "PROD-erp", "web-prod-01", "srv0412"]
    assert names("prod 0412") == ["srv0412"] # by its group
    assert names("dev web") == ["web-dev-01"] # in any order
    assert names("café") == ["web-dev-01"] and names("erp.ex") == ["PROD-erp"]
    assert names("nothing") == []


def test_exact_first():
    """Number, name or address, then Enter: as with the former menu"""
    assert names("12")[0] == "srv0412" # its number, not 10.0.3.12
    assert names("SRV0413")[0] == "srv0413"
    assert names("10.0.0.2")[0] == "prod-db"


def test_tab():
    def tab(query):
        return menu.complete(servers(), query)
    assert tab("srv") == "srv041" and tab("web-d") == "web-dev-01"
    assert tab("prod-e") == "PROD-erp" # capitals don't matter
    assert tab("x") == "x" and tab("") == ""


def test_first_screen():
    shown = rows(a_menu(groups=["admins"]))
    assert shown[0].split() == ["lea", "admins", "6", "servers"]
    assert shown[-2].startswith(" > ") and "Esc leave" in shown[-1]
    assert "web-prod-01" in shown[-4] and "❯" in shown[-4]
    assert "5 min ago" in shown[-4] and "srv0412" in shown[-5]
    assert "LAST USED" in shown[-6]
    assert "ends in 2 days" in "".join(shown)


@pytest.mark.parametrize("width, height", [(200, 50), (80, 24), (50, 12),
                                           (20, 8)])
@pytest.mark.parametrize("keys", ["", "prod", "srv0421", "/theme\r"])
def test_every_line_has_the_width(width, height, keys):
    m = a_menu(notes=["Session expired. " * 12])
    press(m, "x", "\x15", *keys)
    shown = rows(m, width, height)
    assert len(shown) == height
    assert {menu.size(line) for line in shown} == {width}


def test_keys():
    m = a_menu()
    assert press(m, "\r") and m.result.name == "web-prod-01" # the last one
    assert press(a_menu(), "up", "up", "down") is False
    m = a_menu()
    assert press(m, *"srv0413\r") and m.result.name == "srv0413"
    m = a_menu()
    assert press(m, "x", "esc") is False and m.query == ""
    assert press(m, "esc") is True and m.result is None
    for key in ("\x03", "\x04"):
        m = a_menu()
        assert press(m, key) is True and m.result is None
    m = a_menu()
    press(m, *"prod db", "\x17")
    assert m.query == "prod "


def test_a_typing_error_opens_nothing():
    m = a_menu()
    assert press(m, *"srv0421\r") is False
    assert "Close names" in "".join(rows(m))
    assert press(m, "up", "\r") is True and m.result.name.startswith("srv041")
    m = a_menu()
    assert press(m, *"zzzzzz\r") is False


def test_theme():
    saved = []
    unlocked, locked = menu.themes_of(1)
    m = a_menu(unlocked=unlocked, locked=locked, save=saved.append)
    press(m, *"/th\t\r")
    shown = "".join(rows(m))
    assert "rank Gold" in shown and "Colours of the terminal" in shown
    press(m, "down", "esc")
    assert m.theme == "" and not saved
    press(m, *"/theme\r", "end", "\r")
    assert m.theme == "nord" and saved == ["nord"] # the others are locked
    assert "48;2;46;52;64" in "".join(m.frame(80, 24)[0])


def test_secret(monkeypatch):
    saved, drawn = [], []
    monkeypatch.setattr(menu.time, "sleep", lambda seconds: None)
    m = a_menu(unlocked=["light"], save=saved.append)
    m.write = drawn.append
    press(m, *menu.SECRET)
    assert m.query == "ba" and not saved # only in the list of the themes
    press(m, "\x15", *"/theme\r")
    assert "Phosphor" not in "".join(rows(m))
    press(m, *menu.SECRET)
    assert saved == ["phosphor"] and drawn and m.themes is None
    press(m, *"/theme\r")
    assert "Phosphor" in "".join(rows(m))


def test_ranks():
    assert menu.themes_of(0)[0] == ["light", "dark"]
    assert menu.themes_of(4) == (list(menu.THEMES), {})
    assert menu.themes_of(None) == (list(menu.THEMES), {})


def test_colours_only_if_wanted():
    def codes(**environ):
        m = a_menu(theme=environ.pop("theme", ""))
        m.environ = environ
        return "".join(m.frame(80, 24)[0])
    assert not re.search("[34]8;", codes(**TERM))
    assert not re.search("[34]8;", codes(theme="nord", NO_COLOR="1", **TERM))
    assert "48;5;" in codes(theme="nord", TERM="xterm")
    assert not re.search("[34]8;", codes(theme="unknown", **TERM))


def test_a_comment_cannot_drive_the_terminal():
    s = menu.Server(1, "a", "h", "x\033[2J\r\n\x9b1m", ["g\007"])
    m = menu.Menu("lea\033c", [s], environ=TERM, now=NOW,
                  notes=["Old\033[31m key\nsecond line"], groups=["\033"])
    text = CODE.sub("", "".join(m.frame(80, 24)[0]))
    assert text.isprintable() and "second line" in text


def test_possible():
    assert menu.possible({"TERM": "xterm"}, True)
    assert menu.possible({"TERM": "xterm", "LANG": "fr_FR.UTF-8"}, True)
    for environ, tty in (({"TERM": "xterm"}, False), ({}, True),
                         ({"TERM": "dumb"}, True),
                         ({"TERM": "xterm", "LC_ALL": "fr_FR.ISO-8859-1"},
                          True)):
        assert not menu.possible(environ, tty)


def test_from_answer():
    target = {"id": 7, "name": "web", "hostname": "h", "comment": "",
              "groups": [], "last": "20270114T120000", "expires": ""}
    s, = menu.from_answer({"targets": [target]})
    assert (s.number, s.key, s.address, s.end) == ("7", "web", "h", None)
    assert menu.ago(s.last, NOW) == "yesterday"
    assert menu.from_answer({"targets": [target]}, True)[0].number == "1"


def test_an_unreadable_date():
    target = {"id": 7, "name": "web", "hostname": "h", "comment": "",
              "groups": [], "last": "2027-01-14", "expires": ""}
    assert menu.from_answer({"targets": [target]})[0].last is None


def test_long_comments():
    """A screen of them is drawn at each key"""
    start = time.time()
    for _ in range(200):
        assert menu.size(menu.fit("long " * 100, 80)) == 80
    assert time.time() - start < 1
    assert menu.fit("日本語", 4) == "日… " and menu.fit("abc", 3) == "abc"


def script(answer, **names):
    """choose() of the script passhport, which can't be imported"""
    path = os.path.join(os.path.dirname(__file__), "..", "passhport")
    with open(path, encoding="utf-8") as f:
        tree = ast.parse(f.read())
    tree.body = [n for n in tree.body
                 if getattr(n, "name", "") in ("choose", "web_ranks")]
    calls = []

    def api_call(method, url, data=None):
        calls.append((method, url, data))
        return answer if method == "GET" else (200, "OK")
    tty = type("Tty", (), {"isatty": lambda self: True})()
    space = dict({"menu": menu, "json": json, "configparser": configparser,
                  "quote": quote, "api_call": api_call, "print": print,
                  "sys": type("Sys", (), {"stdin": tty, "stdout": tty}),
                  "os": type("Os", (), {"environ": {"TERM": "xterm"}}),
                  "UNIQ_TARGETS_ID": True}, **names)
    exec(compile(tree, path, "exec"), space)
    return space["choose"], calls


ANSWER = {"targets": [{"id": 7, "name": "web", "hostname": "h", "groups": [],
                       "comment": "", "last": "", "expires": ""}],
          "groups": [], "rank": 0, "done": [], "theme": ""}


def test_choose(monkeypatch):
    monkeypatch.setattr(menu.Menu, "run", lambda self: self)
    choose, calls = script((200, json.dumps(ANSWER)))
    m = choose("lea/x", ["note"])
    assert m.servers[0].key == "web" and m.notes == ["note"]
    assert calls[0][1] == "user/menu/lea%2Fx"
    m.save("nord")
    m.save("")
    assert [c[2] for c in calls[1:]] == [
        {"action": "theme", "key": "nord"}, {"action": "menu", "key": "on"},
        {"action": "menu", "key": "off"}]


def test_choose_the_former_list():
    """Older passhportd, strange answer, no server"""
    for answer in ((404, "Not found"), (200, "<html>"), (200, "{}"),
                   (200, json.dumps(dict(ANSWER, targets=[])))):
        assert script(answer)[0]("lea", []) is False


def test_choose_after_a_failed_connection(monkeypatch):
    monkeypatch.setattr(menu.Menu, "run", lambda self: "menu")
    asked = []
    for status, count in ("255", 1), ("0", 0), ("130", 0):
        del asked[:]
        environ = {"TERM": "xterm", "PASSHPORT_BACK": status}
        choose, _ = script((200, json.dumps(ANSWER)), input=asked.append,
                           os=type("Os", (), {"environ": environ}))
        assert choose("lea", []) == "menu" and len(asked) == count


def test_same_themes_as_passhweb():
    path = os.path.join(os.path.dirname(__file__), "..", "..", "passhweb",
                        "app", "news.py")
    spec = importlib.util.spec_from_file_location("news", path)
    news = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(news)
    assert menu.RANKS == news.RANKS
    assert [(n, t, r, c.split()[0]) for n, t, r, c in news.THEMES] == \
        [(n, t[0], t[1], t[2].split()[0]) for n, t in menu.THEMES.items()]


def contrast(one, other):
    def light(c):
        parts = [int(c[i:i + 2], 16) / 255 for i in (1, 3, 5)]
        return sum(w * (p / 12.92 if p <= .03928 else
                        ((p + .055) / 1.055) ** 2.4)
                   for p, w in zip(parts, (.2126, .7152, .0722)))
    low, high = sorted((light(one), light(other)))
    return (high + .05) / (low + .05)


@pytest.mark.parametrize("theme", menu.ALL)
def test_a_theme_can_be_read(theme):
    page, ink, soft, main, tint, _, warn = menu.ALL[theme][2].split()
    for behind in (page, tint):
        for text in (ink, soft, main, warn):
            assert contrast(text, behind) >= 4.5, (text, behind)


CHILD = """
import sys, termios
sys.path[:0] = %r
from tests import test_menu
before = termios.tcgetattr(0)
found = test_menu.a_menu().run()
print("FOUND", found.name, termios.tcgetattr(0) == before, flush=True)
"""


def test_in_a_terminal():
    """The real one: accents and arrows in pieces, and a terminal given back
       as it was"""
    import pty
    import select
    top = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
    code = CHILD.replace("from tests import", "import") % [
        top, os.path.dirname(os.path.abspath(__file__))]
    pid, fd = pty.fork()
    if not pid:
        os.execv(sys.executable, [sys.executable, "-c", code])
    text = b""
    parts = [b"caf", b"\xc3", b"\xa9", b"\x1b", b"[A", b"\r"]
    end = time.time() + 20
    while time.time() < end and b"FOUND" not in text:
        if select.select([fd], [], [], .03)[0]:
            try:
                text += os.read(fd, 65536)
            except OSError: # it is over
                break
        elif parts and b"\033[?1049h" in text:
            os.write(fd, parts.pop(0))
    os.close(fd)
    os.waitpid(pid, 0)
    assert b"FOUND web-dev-01 True" in text
    assert text.index(b"\033[?1049h") < text.index(b"\033[?1049l")
