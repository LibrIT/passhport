# -*-coding:Utf-8 -*-
"""Screens shown before a remote desktop, without RDP"""
import ctypes.util
import os
import struct
import sys
from datetime import datetime

import pytest

pytest.importorskip("PIL")
if not ctypes.util.find_library("xkbcommon"):
    pytest.skip("libxkbcommon is missing", allow_module_level=True)
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                ".."))
import screen  # noqa: E402

LOOK = {"notice": "Recorded.", "contact": "it@example.org", "logo": "",
        "where": "test · bastion", "web_login": "ssh -t x passh-login",
        "website": "https://bastion"}
SERVERS = [("win01", "ERP", "20261231T091200"), ("win02", "", "")] + [
    ("web%02d" % i, "Intranet", "") for i in range(60)]


class Desk(object):
    """What passhportd would answer"""
    phone, servers, target = True, SERVERS, ""
    check, opened = ("ok", ""), None

    def __init__(self, **more):
        self.asked = []
        for name, value in more.items():
            setattr(self, name, value)

    def home(self):
        return {"name": "lea", "target": self.target, "targets": [
            {"name": n, "hostname": n + ".lan", "port": 3389, "comment": c,
             "last": last} for n, c, last in self.servers]}

    def enter(self, ticket):
        self.asked.append(("enter", ticket))
        return (self.home(), "") if ticket == "t-good" else (None, "Too old.")

    def check_password(self, name, password):
        self.asked.append(("password", name, password))
        return self.check if password == "good" else ("no", "Wrong.")

    def has_phone(self, name):
        return self.phone

    def login(self, name, password, code):
        self.asked.append(("login", name, password, code))
        return (self.home(), "") if code == "123456" else (None, "Bad code.")

    def open(self, target):
        self.asked.append(("open", target))
        return (self.opened, "") if self.opened else (None, "No answer.")


def show(known="-", size=(1280, 800, 100), layout=0x40c, **desk):
    sent, d = [], Desk(**desk)
    s = screen.Screen(d, sent.append, LOOK, *size, layout, known)
    s.sent = sent
    return s, d


def text(s, t):
    for c in t:
        s.type(c)


def press(s, *codes, flags=0):
    for c in codes:
        s.key(flags, c)
        s.key(flags | 0x8000, c)


ENTER, TAB, BACK, DOWN = 0x1c, 0x0f, 0x0e, 0x50


def test_password_then_code_then_server():
    s, d = show(opened="a" * 32)
    text(s, "lea")
    press(s, ENTER)
    text(s, "nope")
    press(s, ENTER)
    assert s.step == "login" and s.error == "Wrong." and s.focus == "password"
    text(s, "good")
    press(s, ENTER)
    assert s.step == "code"
    text(s, "111111")
    assert s.step == "code" and s.error == "Bad code."
    text(s, "123456") # the last digit sends the code
    assert s.step == "targets" and s.password == ""
    text(s, "win02")
    press(s, ENTER)
    assert d.asked[-1] == ("open", "win02") and s.done
    assert s.sent[-1] == b"G" + b"a" * 32


def test_password_never_drawn():
    s, _ = show()
    text(s, "lea")
    press(s, TAB)
    screen.stamp.cache_clear()
    text(s, "secret")
    first = s.shown.copy()
    s.values["password"] = "xxxxxx"
    s.draw()
    assert screen.ImageChops.difference(first, s.shown).getbbox() is None


def test_ticket():
    s, d = show("t-good")
    assert s.step == "targets" and len(s.found()) == len(SERVERS)
    s, d = show("t-old")
    assert s.step == "login" and s.error == "Too old."
    s, d = show("t-good", target="win02", opened="b" * 32)
    assert s.done and d.asked[-1] == ("open", "win02")
    s, d = show("t-good", servers=SERVERS[:1], opened="b" * 32)
    assert s.done and d.asked[-1] == ("open", "win01")
    s, d = show("t-good", servers=[])
    assert s.step == "closed" and "any remote desktop" in s.why


def test_name_given_by_the_client():
    assert show("CORP\\lea")[0].values["name"] == "lea"
    for nothing in ("-", "PaSSHport"):
        assert show(nothing)[0].values["name"] == ""


def test_closed():
    s, _ = show(check=("closed", "Your account ended."))
    text(s, "lea")
    press(s, ENTER)
    text(s, "good")
    press(s, ENTER)
    assert s.step == "closed" and s.why == "Your account ended."


def test_code_of_web_login_is_not_sent_alone():
    s, d = show(phone=False)
    s.name = "lea"
    s.go("login")
    text(s, "good")
    press(s, ENTER)
    text(s, "234567")
    assert d.asked[-1][0] == "password" # Enter is needed
    s.values["code"] = "123456"
    press(s, ENTER)
    assert s.step == "targets"


def test_website_for_who_has_no_ssh_key(monkeypatch):
    drawn = []
    write = screen.Screen.text
    monkeypatch.setattr(screen.Screen, "text", lambda self, x, y, t, *a, **k:
                        drawn.append(t) or write(self, x, y, t, *a, **k))
    for phone, website, shown in ((False, "https://bastion", True),
                                  (True, "https://bastion", False),
                                  (False, "", False)):
        monkeypatch.setitem(LOOK, "website", website)
        s, _ = show(phone=phone)
        s.name, s.phone = "lea", phone
        drawn.clear()
        s.go("code")
        assert ("No SSH key?" in " ".join(drawn)) is shown


def test_search_and_list():
    s, d = show("t-good")
    text(s, "intra web0")
    assert [t["name"] for t in s.found()] == ["web%02d" % i for i in range(10)]
    press(s, BACK, BACK, BACK, BACK, BACK)
    assert len(s.found()) == 60
    press(s, DOWN, DOWN, flags=0x100)
    assert s.row == 2
    for _ in range(40):
        s.mouse(0x200 | 0x100 | 0x88, 900, 500)
    assert s.row == 59 and s.top <= 59 < s.top + s.rows
    press(s, 0x47, flags=0x100) # Home
    assert s.row == 0 and s.top == 0
    press(s, 0x01) # Escape: the whole list
    assert len(s.found()) == len(SERVERS)
    place = next(b for b, action, value in s.places if value == 1 and
                 action == "open")
    s.mouse(0x9000, place[0] + 5, place[1] + 5)
    assert d.asked[-1] == ("open", "win02") and s.error == "No answer."


def test_nothing_found():
    s, d = show("t-good")
    text(s, "zzz")
    press(s, ENTER)
    assert d.asked[-1][0] == "enter"


@pytest.mark.parametrize("layout,keys,expected", [
    (0x40c, [0x10, 0x11, 0x2c], "azw"), (0x409, [0x10, 0x11, 0x2c], "qwz"),
    (0x407, [0x15, 0x1a], "zü"), (0x99999, [0x10], "q")])
def test_keyboards(layout, keys, expected):
    k = screen.Keyboard(layout)
    typed = "".join(k.key(0, c) + k.key(0x8000, c) for c in keys)
    assert typed == expected


def test_accents_and_altgr():
    k = screen.Keyboard(0x40c)
    assert k.key(0, 0x1a) == "" and k.key(0x8000, 0x1a) == ""
    assert k.key(0, 0x12) == "ê"
    k.key(0, 0x1a)
    assert k.key(0, 0x39) == "^"
    k.key(0x100, 0x38)
    assert k.key(0, 0x0b) == "@"


@pytest.mark.parametrize("size", [(200, 200, 100), (800, 600, 0),
                                  (1024, 768, 100), (3840, 2160, 200),
                                  (1920, 1080, 500)])
def test_sizes(size):
    s, _ = show("t-good", size)
    assert s.shown.size == size[:2]
    x, y, w, h = struct.unpack("<4H", s.sent[0][1:9])
    assert (x, y, w, h) == (0, 0) + size[:2]
    assert len(s.sent[0]) == 9 + w * h * 4
    s.type("w")
    x, y, w, h = struct.unpack("<4H", s.sent[-1][1:9])
    assert len(s.sent[-1]) == 9 + w * h * 4 and w * h < size[0] * size[1]


def test_logo(tmp_path):
    for name, content in (("a.svg", b"<svg/>"), ("b.png", b"no picture"),
                          ("none.png", None)):
        if content:
            (tmp_path / name).write_bytes(content)
        look = dict(LOOK, logo=str(tmp_path / name))
        assert screen.Screen(Desk(), lambda d: None, look, 1280, 800, 100,
                             0x40c, "-").shown


def test_last_time():
    now = datetime(2026, 12, 31, 12)
    for date, expected in (("20261231T091200", "today 09:12"),
                           ("20261230T235959", "yesterday"),
                           ("20261201T000000", "1 Dec"),
                           ("20250105T000000", "5 Jan 2025"), ("", "")):
        assert screen.last_time(date, now) == expected


def test_the_name_comes_before_the_address():
    s, d = show("t-good", servers=[("old", "was win02", ""),
                                   ("win02-test", "", ""), ("win02", "", "")])
    assert [t["name"] for t in s.found()] == ["old", "win02-test", "win02"]
    text(s, "win02")
    assert [t["name"] for t in s.found()] == ["win02", "win02-test", "old"]
