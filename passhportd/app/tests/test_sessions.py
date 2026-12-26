# -*-coding:Utf-8 -*-
"""Sessions and their recordings, for the replay in passhweb"""
import json

import pytest

import config
from app.models_mod import apitoken
from app.models_mod.logentry import Logentry
from app.models_mod.user import User
from app import db


@pytest.fixture
def connect(client, key, tmp_path, monkeypatch):
    """Session with its recording: return its id"""
    monkeypatch.setattr(config, "NODE_NAME", "node1")
    for name in ("alice", "bob"):
        client.post("/user/create", data={"name": name, "sshkey": key(),
                                          "comment": ""})
    for name in ("web", "db_1", "dbx1"):
        client.post("/target/create", data={
            "name": name, "hostname": name + ".lab", "targettype": "ssh",
            "login": "root", "port": "22", "sshoptions": "", "comment": "",
            "changepwd": "", "sessiondur": "0"})

    def run(user, target, date, files=("", ".timing"), node="node1", **data):
        name = "-".join((node, date, target, user))
        for suffix in files:
            (tmp_path / (name + suffix)).write_bytes(
                b"content\r\n\xc3\xa9" + suffix.encode())
        r = client.post("/logentry/create", data=dict({
            "connectiondate": date, "connectioncmd": "ssh", "pid": "42",
            "logfilepath": str(tmp_path) + "/", "logfilename": name,
            "user": user, "target": target}, **data))
        assert r.status_code == 200, r.data
        return Logentry.query.order_by(Logentry.id.desc()).first().id
    return run


def listed(client, query=""):
    return json.loads(client.get("/api/session/list" + query).data)


def test_list_and_filters(client, connect):
    a = connect("alice", "web", "20261201T080000")
    b = connect("bob", "db_1", "20261202T235900")
    c = connect("alice", "dbx1", "20261203T000000", files=())

    def ids(query=""):
        return [s["id"] for s in listed(client, query)["sessions"]]
    assert ids() == [c, b, a]
    assert ids("?user=ALI") == [c, a]
    assert ids("?target=db_") == [b] # "_" is not a wildcard
    assert ids("?user=alice&target=web") == [a]
    assert ids("?from=2026-12-02") == [c, b]
    assert ids("?to=2026-12-02") == [b, a]
    assert ids("?from=2026-12-02&to=2026-12-02") == [b]
    assert ids("?from=x&page=-1") == ids("?page=0") == [c, b, a]
    assert ids("?page=2") == [] and ids("?user=nobody") == []
    assert [s["replay"] for s in listed(client)["sessions"]] == \
           [False, True, True]


def test_pages(client, connect, monkeypatch):
    from app.views_mod import sessions
    monkeypatch.setattr(sessions, "PAGE", 2)
    for i in range(5):
        connect("alice", "web", "2026120%dT080000" % (i + 1))
    pages = [listed(client, "?page=%d" % p) for p in (1, 2, 3)]
    assert [len(p["sessions"]) for p in pages] == [2, 2, 1]
    assert [p["more"] for p in pages] == [True, True, False]


def test_deleted_names(client, connect):
    n = connect("bob", "web", "20261201T080000")
    client.get("/user/delete/bob")
    s, = listed(client, "?user=bob")["sessions"]
    assert s["user"] == "bob (deleted)" and not s["user_exists"]
    assert s["target"] == "web" and s["target_exists"] and s["id"] == n


def test_files(client, connect, caplog):
    n = connect("alice", "web", "20261201T080000")
    r = client.get("/api/session/file/%d/output?by=admin%%0Afake" % n)
    assert r.data == b"content\r\n\xc3\xa9"
    assert "SESSION READ %d (alice on web, 20261201T080000) by adminfake" % n \
           in caplog.text
    r = client.get("/api/session/file/%d/timing" % n)
    assert r.data.endswith(b".timing")
    for path in ("%d/other" % n, "999/output"):
        assert client.get("/api/session/file/" + path).status_code == 417
    assert client.get("/api/session/show/999").status_code == 417


def test_without_recording(client, connect):
    here = connect("alice", "web", "20261201T080000", files=("",))
    other = connect("alice", "web", "20261202T080000", files=(), node="n2")
    for n, other_node in ((here, False), (other, True)):
        s = json.loads(client.get("/api/session/show/%d" % n).data)
        assert (s["replay"], s["other_node"]) == (False, other_node)
    # Just opened: nothing in the files yet
    n = connect("alice", "web", "20261203T080000", node="n2")
    e = db.session.get(Logentry, n)
    for suffix in ("", ".timing"):
        open(e.logfilepath + e.logfilename + suffix, "w").close()
    s = json.loads(client.get("/api/session/show/%d" % n).data)
    assert (s["replay"], s["other_node"]) == (False, False)
    # Blanked by the retention
    e = db.session.get(Logentry, here)
    e.logfilepath = e.logfilename = ""
    db.session.commit()
    s = json.loads(client.get("/api/session/show/%d" % here).data)
    assert (s["replay"], s["other_node"]) == (False, False)
    assert client.get("/api/session/file/%d/output" % here
                      ).status_code == 417


@pytest.mark.parametrize("path, name", [
    ("/", "../secret"), ("", "secret"), ("relative/", "secret")])
def test_never_out_of_the_directory(client, connect, tmp_path, monkeypatch,
                                    path, name):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "secret").write_text("x")
    n = connect("alice", "web", "20261201T080000", logfilepath=path,
                logfilename=name)
    assert client.get("/api/session/file/%d/output" % n).status_code == 417


def test_reader_with_a_token(client, connect, monkeypatch, caplog):
    """The owner of the token can't write another name in the log"""
    n = connect("alice", "web", "20261201T080000")
    client.get("/user/togglesuperadmin/bob")
    monkeypatch.setattr(config, "API_AUTH", "token")
    path = "/api/session/file/%d/output?by=alice" % n
    remote = {"REMOTE_ADDR": "192.0.2.10"}
    assert client.get(path, environ_base=remote).status_code == 401
    token = apitoken.new_token(User.query.filter_by(name="bob").first().id,
                               1)
    db.session.add(token[0])
    db.session.commit()
    caplog.clear()
    r = client.get(path, environ_base=remote,
                   headers={"Authorization": "Bearer " + token[1]})
    assert r.status_code == 200
    assert ") by bob" in caplog.text and ") by alice" not in caplog.text


def test_open_sessions_first(client, connect, monkeypatch):
    from app import views
    monkeypatch.setattr(views, "is_pid_running", lambda pid: int(pid) == 42)
    a = connect("alice", "web", "20261201T080000")
    b = connect("bob", "web", "20261202T080000", pid="43") # process gone
    c = connect("bob", "db_1", "20261203T080000", node="n2", pid="44")
    client.get("/user/delete/bob")
    rows = listed(client)["sessions"]
    assert [(s["id"], s["open"], s["pid"]) for s in rows] == \
           [(c, True, None), (a, True, 42), (b, False, None)]
    assert [s["id"] for s in listed(client, "?user=bob")["sessions"]] == [c, b]
