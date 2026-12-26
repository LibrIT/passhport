# -*-coding:Utf-8 -*-
"""Retention of the connections and of the session files"""
import os
from datetime import datetime, timedelta

import pytest

import config
from app import db
from app.models import User_Log, Target_Log, User_Extaccess, Target_Extaccess
from app.models_mod.exttargetaccess import Exttargetaccess
from app.models_mod.logentry import Logentry
from app.models_mod.target import Target
from app.models_mod.user import User
from app.views_mod import alert, retention

NOW = datetime(2026, 12, 26, 10, 0, 0)


@pytest.fixture
def connect(client, key, tmp_path, monkeypatch):
    """Session of a user, with its files: return its first file"""
    monkeypatch.setattr(config, "LOG_RETENTION_DAYS", 365)
    monkeypatch.setattr(config, "NODE_NAME", "node_1")
    monkeypatch.setattr(retention, "now", lambda: NOW)
    monkeypatch.setattr(retention, "in_background", lambda f, *args: None)
    for name in ("alice", "bob"):
        client.post("/user/create", data={"name": name, "sshkey": key(),
                                          "comment": ""})
    for name in ("web", "db"):
        client.post("/target/create", data={
            "name": name, "hostname": name + ".lab", "targettype": "ssh",
            "login": "root", "port": "22", "sshoptions": "", "comment": "",
            "changepwd": "", "sessiondur": "0"})

    def run(user, target, days, node="node_1", ended=True, files=("",)):
        date = NOW - timedelta(days=days)
        path = tmp_path / "logs" / date.strftime("%Y/%m/%d")
        path.mkdir(parents=True, exist_ok=True)
        text = date.strftime("%Y%m%dT%H%M%S")
        name = "-".join((node, text, target, user))
        for suffix in files:
            (path / (name + suffix)).write_text("session")
        r = client.post("/logentry/create", data={
            "connectiondate": text, "connectioncmd": "ssh root@" + target,
            "pid": "42", "logfilepath": str(path) + "/", "logfilename": name,
            "user": user, "target": target})
        assert r.status_code == 200, r.data
        if ended:
            Logentry.query.order_by(Logentry.id.desc()).first() \
                .setenddate(text)
            db.session.commit()
        return path / name
    return run


def left():
    """Days since the connections of the database"""
    return [(NOW - datetime.strptime(e.connectiondate, "%Y%m%dT%H%M%S")).days
            for e in Logentry.query.order_by(Logentry.id)]


def test_old_ones_are_deleted(connect, tmp_path, caplog):
    old = connect("alice", "web", 500, files=retention.SUFFIXES)
    unknown = connect("alice", "web", 366).parent / "notes.txt"
    unknown.write_text("not from PaSSHport")
    recent = connect("alice", "web", 364)
    assert retention.delete_old() == (2, 6)
    assert left() == [364] and recent.exists()
    assert not old.parent.exists() # empty directory of the day
    assert os.listdir(unknown.parent) == ["notes.txt"]
    assert User_Log.query.count() == Target_Log.query.count() == 1
    assert "2 connections and 6 session files deleted" in caplog.text
    assert retention.delete_old() == (0, 0)


def test_last_connections_stay_without_file(connect, client):
    files = [connect("alice", "web", 800), connect("alice", "web", 700),
             connect("alice", "db", 600), connect("bob", "web", 500)]
    assert retention.delete_old() == (1, 4)
    assert left() == [700, 600, 500]
    assert not any(f.exists() for f in files)
    assert set((e.logfilepath, e.logfilename, e.connectioncmd)
               for e in Logentry.query) == {("", "", "")}
    # The pages which list them
    for url in ("/logentry/list", "/api/dashboard/user/alice"):
        assert client.get(url).status_code == 200
    # Replaced by a new connection
    connect("alice", "web", 1)
    assert retention.delete_old() == (1, 0)
    assert left() == [600, 500, 1]


def test_no_false_alert(connect, monkeypatch):
    monkeypatch.setattr(config, "ALERTS", True)
    connect("alice", "web", 800)
    connect("alice", "db", 700)
    retention.delete_old()

    def unusual(target):
        return alert.check(User.query.filter_by(name="alice").first(),
                           Target.query.filter_by(name=target).first(),
                           NOW.strftime("%Y%m%dT%H%M%S"))
    subject, lines = unusual("web")
    assert subject == "alice is back after 700 days"
    assert "never" not in " ".join(lines)


def test_deleted_accounts_disappear(connect, client):
    connect("bob", "web", 500)
    connect("bob", "db", 10)
    connect("alice", "db", 400)
    client.get("/user/delete/bob")
    client.get("/target/delete/db")
    assert retention.delete_old() == (1, 2)
    # alice still exists: when they last came is known
    assert left() == [10, 400]


def test_open_session(connect):
    f = connect("alice", "web", 400, ended=False)
    connect("alice", "web", 1)
    assert retention.delete_old() == (0, 0)
    assert f.exists()


def test_other_nodes(connect):
    """Each node deletes its own files, "_" is not a wildcard"""
    other = connect("alice", "web", 380, node="node-1")
    renamed = connect("alice", "web", 400, node="old")
    connect("alice", "web", 1)
    assert retention.delete_old() == (1, 1)
    assert other.exists() and not renamed.exists()


def test_file_which_cannot_be_deleted(connect, monkeypatch, caplog):
    connect("alice", "web", 400)
    connect("alice", "web", 1)
    remove = os.remove

    def refused(path):
        raise PermissionError("refused: " + path)
    monkeypatch.setattr(os, "remove", refused)
    assert retention.delete_old() == (0, 0)
    assert "refused" in caplog.text and "1 errors" in caplog.text
    monkeypatch.setattr(os, "remove", remove)
    assert retention.delete_old() == (1, 1)


@pytest.mark.parametrize("path, name", [
    ("", "passhportd.ini"), (None, "x"), ("relative/", "x"), ("/", ""),
    ("/etc", "../etc/passwd")])
def test_only_absolute_and_known_names(monkeypatch, path, name):
    monkeypatch.setattr(os, "remove", lambda p: pytest.fail(p))
    assert retention.delete_files(path, name) == 0


def test_many(connect, monkeypatch):
    monkeypatch.setattr(retention, "BATCH", 3)
    for i in range(10):
        connect("alice", "web", 500 - i)
    assert retention.delete_old() == (9, 10)
    assert left() == [491]


def test_external_accesses(connect):
    for days in (400, 10):
        ext = Exttargetaccess(
            startdate=str(NOW - timedelta(days=days)),
            stopdate=str(NOW - timedelta(days=days)), userip="192.0.2.1",
            proxy_ip="192.0.2.2", proxy_pid=0, proxy_port=1)
        ext.addtarget(Target.query.first())
        ext.adduser(User.query.first())
        db.session.add(ext)
    db.session.commit()
    retention.delete_old()
    assert Exttargetaccess.query.count() == 1
    assert User_Extaccess.query.count() == Target_Extaccess.query.count() == 1


def test_once_a_day(connect, monkeypatch):
    started = []
    monkeypatch.setattr(retention, "in_background",
                        lambda f, *args: started.append(f))
    connect("alice", "web", 2)
    connect("alice", "web", 1)
    assert started == [retention.run]
    monkeypatch.setattr(config, "NODE_NAME", "node_2")
    connect("alice", "web", 0)
    assert len(started) == 2


def test_disabled(connect, monkeypatch):
    started = []
    monkeypatch.setattr(retention, "in_background",
                        lambda f, *args: started.append(f))
    for days in (0, -1):
        monkeypatch.setattr(config, "LOG_RETENTION_DAYS", days)
        connect("alice", "web", 900)
    assert started == []
