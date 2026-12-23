# -*-coding:Utf-8 -*-
"""Live ssh sessions: sessions whose end was never received are closed"""
import json
import os
import time

import psutil

import pytest

import config
from app import views
from app.models_mod import logentry


@pytest.fixture
def objects(client, key):
    r = client.post("/user/create", data={"name": "alice", "sshkey": key(),
                                          "comment": ""})
    assert r.status_code == 200, r.data
    r = client.post("/target/create", data={
        "name": "web01", "hostname": "web01", "targettype": "ssh",
        "login": "root", "port": "22", "sshoptions": "", "comment": "",
        "changepwd": "False"})
    assert r.status_code == 200, r.data


def session(client, tmp_path, pid, node=None, cmd="ssh -t root@web01"):
    """Open a session like the passhport script, with its log file"""
    name = (node or config.NODE_NAME) + "-20261220T100000-PID" + str(pid) + \
           "-web01-alice"
    (tmp_path / name).write_text("log")
    r = client.post("/logentry/create", data={
        "connectiondate": "20261220T100000", "connectioncmd": cmd,
        "pid": str(pid), "logfilepath": str(tmp_path) + "/",
        "logfilename": name, "user": "alice", "target": "web01"})
    assert r.status_code == 200, r.data
    return tmp_path / name


def live_pids(client):
    return sorted(int(s["PID"]) for s in
                  json.loads(client.get("/connection/ssh/current").data))


def test_is_pid_running(monkeypatch):
    # This process is not a PaSSHport session
    assert not views.is_pid_running(os.getpid())
    assert not views.is_pid_running(999999999)
    assert not views.is_pid_running("abc")
    # ...but it is once its command line contains PASSHPORT_PATH
    monkeypatch.setattr(config, "PASSHPORT_PATH", os.path.basename(
                        psutil.Process().cmdline()[0]))
    assert views.is_pid_running(os.getpid())


def test_listing_closes_dead_sessions(client, objects, tmp_path,
                                      monkeypatch):
    alive = {101}
    monkeypatch.setattr(views, "is_pid_running", lambda pid: pid in alive)
    log = session(client, tmp_path, 101)
    dead_log = session(client, tmp_path, 102, cmd="scp -t /tmp")
    old = time.mktime((2026, 12, 20, 10, 42, 7, 0, 0, -1))
    os.utime(str(dead_log), (old, old))
    assert live_pids(client) == [101]
    dead = logentry.Logentry.query.filter_by(pid=102).first()
    # End date: last write of the session log
    assert dead.endsessiondate == "20261220T104207"
    assert logentry.Logentry.query.filter_by(pid=101).first() \
        .endsessiondate is None
    assert log.exists()


def test_other_nodes_untouched(client, objects, tmp_path, monkeypatch):
    """HA: this node can't see the processes of the other nodes"""
    monkeypatch.setattr(views, "is_pid_running", lambda pid: False)
    session(client, tmp_path, 201, node="other-node")
    assert live_pids(client) == [201]


def test_missing_log_file(client, objects, tmp_path, monkeypatch):
    monkeypatch.setattr(views, "is_pid_running", lambda pid: False)
    session(client, tmp_path, 301).unlink()
    assert live_pids(client) == []
    end = logentry.Logentry.query.filter_by(pid=301).first().endsessiondate
    assert end and len(end) == len("20261220T104207")


def test_checkandterminate(client, objects, tmp_path, monkeypatch):
    monkeypatch.setattr(views, "is_pid_running", lambda pid: False)
    session(client, tmp_path, 401)
    assert client.get("/connection/ssh/checkandterminate").status_code == 200
    assert logentry.Logentry.query.filter_by(pid=401).first() \
        .endsessiondate is not None


def test_endsession_closes_the_most_recent(client, objects, tmp_path,
                                           monkeypatch):
    """Same PID (KEEPCONNECT relaunches keep the PID): the last session is
       the one which ends"""
    monkeypatch.setattr(views, "is_pid_running", lambda pid: True)
    session(client, tmp_path, 501)
    session(client, tmp_path, 501)
    first, last = logentry.Logentry.query.filter_by(pid=501).order_by(
                  logentry.Logentry.id).all()
    assert client.get("/connection/ssh/endsession/501").data == b"Done"
    assert last.endsessiondate is not None
    assert first.endsessiondate is None


@pytest.mark.parametrize("deleted", ["user/delete/alice",
                                     "target/delete/web01"])
def test_live_session_of_a_deleted_one(client, objects, tmp_path,
                                       monkeypatch, deleted):
    """Still open: still listed, so that it can be closed"""
    monkeypatch.setattr(views, "is_pid_running", lambda pid: True)
    session(client, tmp_path, 601)
    assert client.get("/" + deleted).status_code == 200
    live = json.loads(client.get("/connection/ssh/current").data)
    assert [s["PID"] for s in live] == ["601"]
    assert "(deleted)" in live[0]["Email"] + live[0]["Target"]


@pytest.mark.parametrize("count", [1, 2])
def test_last_connections(client, objects, tmp_path, count):
    """Every connection, even when there are only a few"""
    for pid in range(count):
        session(client, tmp_path, 700 + pid)
    for path in ("/target/lastlog/web01", "/user/lastlog/alice"):
        assert len(json.loads(client.get(path).data)) == count, path
