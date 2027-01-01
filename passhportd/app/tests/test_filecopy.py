# -*-coding:Utf-8 -*-
"""Files copied with passhweb: always in the log"""
from datetime import datetime, timedelta

import os

import pytest

import config
from app import db, views
from app.models_mod.logentry import FileCopy, Logentry
from app.views_mod import filecopy, retention
from .test_sessions import connect, listed  # noqa: F401 (fixture)


@pytest.fixture
def copy(client, connect):
    client.put("/api/v1/targets/web/users/alice")
    number = connect("alice", "web", datetime.now().strftime("%Y%m%dT%H%M%S"))

    def post(**data):
        return client.post("/internal/logentry/file", data=dict({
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
    client.delete("/api/v1/targets/web/users/alice")
    assert copy().status_code == 403
    client.put("/api/v1/targets/web/users/alice")
    assert copy().status_code == 200
    Logentry.query.one().endsessiondate = "20990101T000000"
    db.session.commit()
    assert copy().status_code == 417
    assert FileCopy.query.count() == 1


@pytest.fixture
def target(monkeypatch):
    """The command for the target runs here: target("printf data")"""
    real, started = views.subprocess.Popen, []

    def answers(command=None):
        def popen(args, **kw):
            started.append(real(["sh", "-c", command or args[-1]], **kw))
            return started[-1]
        monkeypatch.setattr(views.subprocess, "Popen", popen)
        return started
    yield answers
    assert filecopy.busy == [] and all(p.poll() is not None for p in started)


def test_direct_download(client, copy, target):
    target("printf data")
    form = {"target": "web", "filename": "/etc/x"}
    assert client.post("/internal/download", data=form).data == b"data" # API
    assert FileCopy.query.count() == 0
    r = client.post("/internal/download", data=dict(form, user="alice", ip="::1"))
    assert r.data == b"data"
    entry = Logentry.query.order_by(Logentry.id.desc()).first()
    session = [s for s in listed(client)["sessions"] if s["id"] == entry.id][0]
    assert session["user"] == "alice" and session["target"] == "web" and \
        not session["open"] and session["files"][0]["path"] == "/etc/x"
    assert client.post("/internal/download", data=dict(form, user="nobody")
                       ).status_code == 417


def test_many_files(client, copy, monkeypatch):
    monkeypatch.setattr(filecopy, "MAX_SHOWN", 2)
    for _ in range(3):
        copy()
    session = listed(client)["sessions"][0]
    assert session["files_count"] == 3 and len(session["files"]) == 2


def ask(client, name, user="alice"):
    return client.post("/internal/download", data={
        "target": "web", "filename": str(name), "user": user, "ip": "::1"})


def test_only_files(client, copy, target, tmp_path):
    target()
    for name, text in (("full", b"x" * 200000), ("empty", b"")):
        (tmp_path / name).write_bytes(text)
        r = ask(client, tmp_path / name)
        assert r.status_code == 200 and r.data == text
    os.mkfifo(tmp_path / "fifo")
    for name in (tmp_path / "fifo", tmp_path, tmp_path / "no", "/dev/zero"):
        assert ask(client, name).status_code == 404


def test_the_browser_leaves(client, copy, target):
    target("printf start; exec sleep 60")
    ask(client, "/x").close()


def test_a_target_which_says_nothing(client, copy, target, monkeypatch):
    monkeypatch.setattr(filecopy, "SILENCE", 0.3)
    target("sleep 60")
    assert ask(client, "/x").status_code == 404
    target("printf start; exec sleep 60") # a part is not the file
    with pytest.raises(OSError):
        ask(client, "/x").data
    target("printf start; exit 1")
    with pytest.raises(OSError):
        ask(client, "/x").data


def test_places_left_for_the_logins(client, copy, target):
    target("printf data")
    assert filecopy.take_place("alice")
    assert ask(client, "/x").status_code == 503 # one each
    assert filecopy.take_place("carol")
    assert ask(client, "/x", "").status_code == 503
    assert client.post("/internal/prepdownload", data={
        "target": "web", "filename": "/x"}).status_code == 503
    filecopy.leave_place("carol")
    filecopy.leave_place("alice")
    assert ask(client, "/x").data == b"data"


def test_direct_download_alert(client, copy, target, monkeypatch):
    """First use of a target, by a download too"""
    target("printf data")
    sent = []
    monkeypatch.setattr(filecopy.alert, "check", lambda u, t, date, ip:
                        (u.name, t.name, ip, Logentry.query.count()))
    monkeypatch.setattr(filecopy.alert, "send", sent.append)
    client.post("/internal/download", data={"target": "web", "filename": "/x",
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
