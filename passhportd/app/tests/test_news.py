# -*-coding:Utf-8 -*-
"""What's new: what each user has done of it, and their theme"""
import json
from datetime import datetime, timedelta

import pytest

from app import db
from app.models_mod.logentry import Logentry
from app.models_mod.target import Target
from app.models_mod.user import User
from app.views_mod import news

from .test_v1 import api  # noqa: F401 (fixture)


@pytest.fixture
def bob(client, api, key):  # noqa: F811
    api("POST", "users", {"name": "bob", "ssh_key": key()})
    api("POST", "targets", {"name": "web", "hostname": "h"})
    api("POST", "targets", {"name": "win", "hostname": "h", "type": "rdp",
                            "login": "w", "password": "p"})

    def call(part="", **data):
        address = "/internal/user/news/bob" + part
        r = client.post(address, data=data) if data else client.get(address)
        text = r.data.decode()
        return json.loads(text) if text.startswith("{") else \
            (r.status_code, text)
    return call


def connect(target, date=None):
    entry = Logentry(pid=1, connectioncmd="", logfilepath="", logfilename="x",
                     connectiondate=(date or datetime.now()).strftime(
                         news.LOG_DATE))
    db.session.add(entry)
    User.query.filter_by(name="bob").one().addlogentry(entry)
    Target.query.filter_by(name=target).one().addlogentry(entry)
    db.session.commit()


def test_nothing_at_first(bob):
    seen = bob()
    assert isinstance(seen.pop("on"), list)
    assert seen == {"connected": False, "types": []}
    assert bob("/menu") == (200, "")


def test_done_and_rank(bob):
    bob(action="done", key="config", rank="2")
    bob(action="done", key="mfa", rank="1")
    seen = bob()
    assert set(seen["done"]) == {"config", "mfa"}
    assert seen["rank"] == 2 # never lost
    for wrong in ("9", "x", "-1", "12"):
        bob(action="done", key="mfa", rank=wrong)
    assert bob()["rank"] == 2


def test_wait_for_the_command(bob):
    bob(action="asked")
    assert bob("/seen") == {"seen": False} # nobody waited for it
    assert User.query.one().progress is None # nothing written for it
    bob(action="wait", key="config")
    assert bob("/seen") == {"seen": False}
    bob(action="asked")
    assert bob("/seen") == {"seen": True}
    bob(action="wait", key="config") # again from the beginning
    assert bob("/seen") == {"seen": False}


def test_wait_for_a_session(bob):
    connect("web", datetime.now() - timedelta(minutes=5))
    bob(action="wait", key="session")
    assert bob("/seen") == {"seen": False}
    connect("win")
    assert bob("/seen") == {"seen": False}
    connect("web")
    assert bob("/seen") == {"seen": True}
    bob(action="wait", key="desktop")
    assert bob("/seen") == {"seen": True} # in the same second
    assert bob()["connected"] is True


def test_the_wait_ends(bob):
    bob(action="wait", key="config")
    u = User.query.one()
    old = datetime.now() - timedelta(hours=2)
    u.progress = json.dumps({"waiting": ["config",
                                         old.strftime(news.LOG_DATE)]})
    db.session.commit()
    bob(action="asked")
    assert bob("/seen") == {"seen": False}


def test_only_what_is_on(bob, tmp_path, monkeypatch):
    sshd = tmp_path / "sshd_config"
    monkeypatch.setattr(news, "SSHD", (str(sshd), str(tmp_path / "*.conf")))
    monkeypatch.setattr(news.config, "DEFAULT_MFA_METHOD", "none")
    monkeypatch.setattr(news, "rescue_key", lambda: None)
    User.query.one().mfa_method = "none"
    db.session.commit()
    assert bob()["on"] == ["names"] # can't be read: nobody knows
    for text, on in (("AcceptEnv LANG LC_*\n", []),
                     ("#AcceptEnv PASSHPORT_TARGET\n", []),
                     ("acceptenv LANG PASSHPORT_TARGET # ok\n", ["names"]),
                     ("AcceptEnv PASSHPORT_*\n", ["names"])):
        sshd.write_text(text)
        assert bob()["on"] == on, text
    sshd.write_text("Port 22\n")
    (tmp_path / "a.conf").write_text("AcceptEnv PASSHPORT_TARGET\n")
    assert bob()["on"] == ["names"]
    User.query.one().mfa_method = "totp"
    db.session.commit()
    assert bob()["on"] == ["names", "mfaused"]
    monkeypatch.setattr(news, "rescue_key", lambda: "ssh-ed25519 AAAA")
    monkeypatch.setattr(news, "rotation_enabled", lambda: False)
    assert "targetkeys" not in bob()["on"]
    monkeypatch.setattr(news, "rotation_enabled", lambda: True)
    assert "targetkeys" in bob()["on"]


def test_theme_of_the_menu(bob):
    bob(action="theme", key="nord")
    assert bob("/menu") == (200, "")
    bob(action="menu", key="on")
    assert bob("/menu") == (200, "nord")
    bob(action="menu", key="off")
    assert bob("/menu") == (200, "")


def test_wrong_values(bob, client):
    for data in ({"action": "done", "key": "<b>"}, {"action": "done"},
                 {"action": "wait", "key": "other"}, {"action": "x"},
                 {"action": "hide", "key": "a," * 200}):
        assert bob(**data)[0] == 417, data
    assert User.query.one().progress is None
    assert client.get("/internal/user/news/nobody").status_code == 417
    assert client.get("/internal/user/news/nobody/menu").data == b""


def test_broken_text_is_forgotten(bob):
    User.query.one().progress = '["'
    db.session.commit()
    assert bob()["types"] == []


def test_only_for_the_user(bob, api, client):  # noqa: F811
    """Neither in the API nor in the pages of the admins"""
    bob(action="done", key="secretword")
    for page in ("users", "users/bob"):
        assert "secretword" not in str(api("GET", page))
    for page in ("users/overview", "dashboard/admin", "dashboard/user/bob"):
        assert b"secretword" not in client.get("/internal/" + page).data
