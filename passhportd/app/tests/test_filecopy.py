# -*-coding:Utf-8 -*-
"""Files copied with passhweb: always in the log"""
import json
from datetime import datetime, timedelta

import pytest

import config
from app import db, views
from app.models_mod.logentry import FileCopy, Logentry
from app.views_mod import filecopy, retention
from .test_sessions import connect, listed  # noqa: F401 (fixture)


@pytest.fixture
def copy(client, connect):
    client.post("/target/adduser", data={"username": "alice",
                                         "targetname": "web"})
    number = connect("alice", "web", datetime.now().strftime("%Y%m%dT%H%M%S"))

    def post(**data):
        return client.post("/logentry/file", data=dict({
            "way": "upload", "path": "/tmp/\u00e9 <x>", "size": "12",
            "pid": "42", "user": "alice", "target": "web",
            "ip": "192.0.2.1"}, **data))
    post.number = number
    return post


def test_copy(client, copy, caplog):
    assert copy(path="/a\nFILE fake").status_code == 200
    assert copy(size="99999999999").status_code == 200
    assert "FILE upload user=alice target=web ip=192.0.2.1 size=12 " \
           "path=/a?FILE fake" in caplog.text
    session = listed(client)["sessions"][0]
    assert session["id"] == copy.number
    assert [(f["way"], f["path"], f["size"]) for f in session["files"]] == [
        ("upload", "/a\nFILE fake", 12),
        ("upload", "/tmp/\u00e9 <x>", 99999999999)]


def test_refused(client, copy):
    for data in ({"way": "x"}, {"path": ""}, {"pid": "x"}, {"size": "-1"},
                 {"pid": "43"}):
        assert copy(**data).status_code == 417
    for data in ({"user": "nobody"}, {"target": "db_1"}, {"user": "bob"}):
        assert copy(**data).status_code == 403
    # The access is removed while the page is open
    client.post("/target/rmuser", data={"username": "alice",
                                        "targetname": "web"})
    assert copy().status_code == 403
    client.post("/target/adduser", data={"username": "alice",
                                         "targetname": "web"})
    assert copy().status_code == 200
    Logentry.query.one().endsessiondate = "20990101T000000"
    db.session.commit()
    assert copy().status_code == 417
    assert FileCopy.query.count() == 1


def test_direct_download(client, copy, monkeypatch):
    class Popen(object):
        def __init__(self, args, **kw):
            self.stdout = iter([b"data"])
    monkeypatch.setattr(views.subprocess, "Popen", Popen)
    form = {"target": "web", "filename": "/etc/x"}
    assert client.post("/download", data=form).data == b"data" # API
    assert FileCopy.query.count() == 0
    r = client.post("/download", data=dict(form, user="alice", ip="::1"))
    assert r.data == b"data"
    entry = Logentry.query.order_by(Logentry.id.desc()).first()
    session = [s for s in listed(client)["sessions"] if s["id"] == entry.id][0]
    assert session["user"] == "alice" and session["target"] == "web" and \
        not session["open"] and session["files"][0]["path"] == "/etc/x"
    assert client.post("/download", data=dict(form, user="nobody")
                       ).status_code == 417


def test_many_files(client, copy, monkeypatch):
    monkeypatch.setattr(filecopy, "MAX_SHOWN", 2)
    for _ in range(3):
        copy()
    session = listed(client)["sessions"][0]
    assert session["files_count"] == 3 and len(session["files"]) == 2


def test_direct_download_alert(client, copy, monkeypatch):
    """First use of a target, by a download too"""
    class Popen(object):
        def __init__(self, args, **kw):
            self.stdout = iter([b"data"])
    monkeypatch.setattr(views.subprocess, "Popen", Popen)
    sent = []
    monkeypatch.setattr(filecopy.alert, "check", lambda u, t, date, ip:
                        (u.name, t.name, ip, Logentry.query.count()))
    monkeypatch.setattr(filecopy.alert, "send", sent.append)
    client.post("/download", data={"target": "web", "filename": "/x",
                                   "user": "alice", "ip": "::1"})
    assert sent == [("alice", "web", "::1", 1)]


def test_retention(client, copy, connect, monkeypatch):
    copy()
    entry = Logentry.query.get(copy.number)
    entry.endsessiondate = entry.connectiondate
    db.session.commit()
    monkeypatch.setattr(config, "LOG_RETENTION_DAYS", 10)
    monkeypatch.setattr(retention, "now",
                        lambda: datetime.now() + timedelta(days=11))
    retention.delete_old() # last connection: kept, without its files
    assert Logentry.query.count() == 1 and FileCopy.query.count() == 0
