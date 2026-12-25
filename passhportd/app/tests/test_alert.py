# -*-coding:Utf-8 -*-
"""Alerts for the unusual connections"""
import pytest

import config
from app.models_mod.logentry import Logentry
from app.views_mod import alert


@pytest.fixture
def mails(monkeypatch):
    sent = []
    monkeypatch.setattr(alert, "in_background", lambda f, *args: f(*args))
    monkeypatch.setattr(alert.utils, "notif",
                        lambda msg, subject, *args: sent.append((subject, msg)))
    monkeypatch.setattr(config, "ALERTS", True)
    monkeypatch.setattr(config, "ALERT_UNUSED_DAYS", 90)
    return sent


@pytest.fixture
def connect(client, key, mails):
    """Connection of a user: return the new mails"""
    for name in ("alice", "bob"):
        assert client.post("/user/create", data={
            "name": name, "comment": "", "sshkey": key()}).status_code == 200
    for name in ("web", "db"):
        assert client.post("/target/create", data={
            "name": name, "hostname": name + ".lab", "targettype": "ssh",
            "login": "root", "port": "22", "sshoptions": "", "comment": "",
            "changepwd": "", "sessiondur": "0"}).status_code == 200

    def run(user, target, day, **data):
        del mails[:]
        r = client.post("/logentry/create", data=dict({
            "connectiondate": day + "T101500", "connectioncmd": "ssh",
            "pid": "42", "logfilepath": "/", "logfilename": "f",
            "user": user, "target": target}, **data))
        assert r.status_code == 200, r.data
        return list(mails)
    return run


def test_first_connections(connect):
    (subject, text), = connect("alice", "web", "20260101",
                               ip="192.0.2.10")
    assert subject == "[PaSSHport] first connection of alice"
    assert "alice connected to web (web.lab) on 2026-01-01 at 10:15, " + \
           "from 192.0.2.10." in text
    assert connect("alice", "web", "20260102") == []
    (subject, text), = connect("alice", "db", "20260103")
    assert subject == "[PaSSHport] first connection of alice to db"
    assert "never used this target" in text and ", from" not in text
    assert connect("alice", "db", "20260104") == []
    # Somebody else
    assert len(connect("bob", "web", "20260104")) == 1


def test_back_after_a_long_time(connect, monkeypatch):
    connect("alice", "web", "20260101")
    connect("bob", "web", "20260325")
    assert connect("alice", "web", "20260331") == [] # 89 days
    (subject, text), = connect("alice", "web", "20260629") # 90 days
    assert subject == "[PaSSHport] alice is back after 90 days"
    assert "Previous connection: 2026-03-31, to web." in text
    # Both: one mail
    (subject, text), = connect("alice", "db", "20261229")
    assert "is back after 183 days" in subject
    assert "never used this target" in text
    monkeypatch.setattr(config, "ALERT_UNUSED_DAYS", 0)
    assert connect("alice", "db", "20300101") == []


def test_disabled(connect, monkeypatch):
    monkeypatch.setattr(config, "ALERTS", False)
    assert connect("alice", "web", "20260101") == []


def test_deleted_target(client, connect):
    connect("alice", "db", "20260101")
    assert client.get("/target/delete/db").status_code == 200
    (subject, text), = connect("alice", "web", "20260901")
    assert "Previous connection: 2026-01-01." in text


@pytest.mark.parametrize("date", ["yesterday", "2026"])
def test_a_problem_never_prevents_a_connection(connect, date):
    assert connect("alice", "web", date) == []
    assert Logentry.query.count() == 1
    assert connect("alice", "web", "20260101") == []
    assert Logentry.query.count() == 2


def test_mail_is_ascii(connect):
    (subject, text), = connect("alice", "web", "20260101",
                               ip="192.0.2.1\nBcc: x@y.z")
    assert "\nBcc" not in text and "from 192.0.2.1Bcc:xyz" not in subject
    assert (subject + text).isascii()
