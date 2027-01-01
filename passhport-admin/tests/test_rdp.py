# -*-coding:Utf-8 -*-
"""Windows servers in passhport-admin (no network)"""
import io
import sys

import pytest

from test_mfa import parse
from manager import show, target


@pytest.fixture
def typed(monkeypatch):
    def say(text):
        monkeypatch.setattr(sys, "stdin", io.StringIO(text))
    return say


def test_create(typed):
    typed("P@ss word\n")
    opt = parse(["target", "create", "win01", "win01.lan", "--type=rdp",
                 "--login=CORP\\bastion", "--password"])
    assert target.create(opt) == {
        "name": "win01", "hostname": "win01.lan", "type": "rdp",
        "login": "CORP\\bastion", "password": "P@ss word"}
    # A script without the option is never blocked
    opt = parse(["target", "create", "win01", "win01.lan", "--type=rdp"])
    assert "password" not in target.create(opt)


def test_password_changed(typed):
    typed("new\r\n")
    assert target.edit(parse(["target", "edit", "win01", "--password"])) == \
        {"password": "new"}
    assert "password" not in target.edit(
        parse(["target", "edit", "win01", "--newport=3390"]))


def test_asked_twice_on_a_terminal(monkeypatch):
    class Terminal(object):
        isatty = staticmethod(lambda: True)
    answers = ["one", "two", "one", "one"]
    monkeypatch.setattr(sys, "stdin", Terminal())
    monkeypatch.setattr(target.getpass, "getpass", lambda q: answers.pop(0))
    assert target.ask_password() == "one" and not answers


def test_show_never_gives_the_password():
    t = {"name": "win01", "hostname": "h", "type": "rdp", "login": "x",
         "port": 3389, "comment": "", "password_set": True}

    def call(method, *path, query=None):
        return {"targetgroups": []} if path[-1] == "memberof" else \
            t if len(path) == 2 else {"items": []}
    text = "\n".join(show.target(call, "win01"))
    assert "Password: set" in text and "SSH" not in text


def test_forget_certificate():
    assert parse(["target", "forgetcertificate", "win01"])["<name>"] == "win01"
