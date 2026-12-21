# -*-coding:Utf-8 -*-
"""Security fixes of docs/dev/security-audit.md (passhportd side)"""
import pytest

from app import db, views
from app.models_mod import logentry, target
from app.views_mod.target import target as target_views
from app.views_mod.user import user as user_views


@pytest.fixture
def web01(client):
    r = client.post("/target/create", data={
        "name": "web01", "hostname": "10.0.0.5", "targettype": "ssh",
        "login": "root", "port": "22", "sshoptions": "-o Opt=1",
        "comment": "", "changepwd": "False"})
    assert r.status_code == 200, r.data
    return target.Target.query.filter_by(name="web01").first()


@pytest.fixture
def calls(monkeypatch):
    """Record subprocess calls of the download endpoints (no ssh run)"""
    recorded = []

    def check_output(args, **kw):
        recorded.append(args)
        return b"1\n"

    class Popen(object):
        def __init__(self, args, **kw):
            recorded.append(args)
            self.stdout = iter([b"data"])

    monkeypatch.setattr(views.subprocess, "check_output", check_output)
    monkeypatch.setattr(views.subprocess, "Popen", Popen)
    return recorded


# S4: file download (passhweb) -------------------------------------------

def test_download_quotes_file_name(client, web01, calls):
    r = client.post("/prepdownload", data={"target": "web01",
                    "filename": "/tmp/x; touch /tmp/pwned"})
    assert r.status_code == 200
    assert calls[0] == ["ssh", "-p22", "-o", "Opt=1", "--", "root@10.0.0.5",
                        "test -f '/tmp/x; touch /tmp/pwned' && echo 1"]
    r = client.post("/download", data={"target": "web01",
                    "filename": "/etc/$(id)"})
    assert calls[1][-1] == "cat -- '/etc/$(id)'"


@pytest.mark.parametrize("player", [
    "-oProxyCommand=touch /tmp/pwned",
    "-oProxyCommand=id",
    "host;id",
    "a b",
])
def test_download_refuses_bad_player(client, web01, calls, player):
    for url in ("/prepdownload", "/download"):
        r = client.post(url, data={"target": "web01", "filename": "/f",
                                   "player": player})
        assert r.status_code == 417
    assert calls == []


def test_download_refuses_key_path_traversal(client, calls):
    client.post("/target/create", data={
        "name": "..@x", "hostname": "h", "targettype": "ssh", "login": "",
        "port": "", "sshoptions": "", "comment": "", "changepwd": "False"})
    r = client.post("/download", data={"target": "..@x", "filename": "/f",
                                       "player": "jcd01"})
    assert r.status_code == 417
    assert calls == []


def test_download_player(client, calls):
    client.post("/target/create", data={
        "name": "alice@x", "hostname": "h", "targettype": "ssh", "login": "",
        "port": "", "sshoptions": "", "comment": "", "changepwd": "False"})
    r = client.post("/download", data={"target": "alice@x", "filename": "/f",
                                       "player": "jcd01@10.1.1.1"})
    assert r.status_code == 200
    assert calls[0] == ["ssh", "-oBatchMode=yes", "-i",
                        "/home/passhport/players_keys/alice/.ssh/alice",
                        "--", "jcd01@10.1.1.1", "cat -- /f"]


def test_download_refuses_newline(client, web01, calls):
    r = client.post("/download", data={"target": "web01",
                                       "filename": "/f\nid"})
    assert r.status_code == 417


# S8: only processes of open sessions can be killed -------------------------

def test_disconnect_refuses_unknown_pid(client, monkeypatch):
    killed = []
    monkeypatch.setattr(views.psutil, "Process",
                        lambda pid: killed.append(pid))
    r = client.get("/connection/ssh/disconnect/1")
    assert killed == []
    assert b"no open session" in r.data or b"no logentry" in r.data


def test_disconnect_open_session(client, monkeypatch):
    import config
    entry = logentry.Logentry(pid=4242, connectiondate="20260101T000000",
                              connectioncmd="ssh",
                              logfilepath="/tmp/",
                              logfilename=config.NODE_NAME + "-x")
    db.session.add(entry)
    db.session.commit()
    killed = []

    class Proc(object):
        def __init__(self, pid):
            killed.append(pid)

        def children(self):
            return []

        def kill(self):
            pass

    monkeypatch.setattr(views.psutil, "Process", Proc)
    client.get("/connection/ssh/disconnect/4242")
    assert killed == [4242]


# S9: root password change ---------------------------------------------------

def test_changepass_password_not_on_command_line(app, web01, monkeypatch):
    seen = {}

    class Done(object):
        stdout = "changed"

    def run(args, **kw):
        seen["args"], seen["input"] = args, kw.get("input")
        return Done()

    monkeypatch.setattr(target.subprocess, "run", run)
    web01.changepwd = True
    web01.hostname = "h; touch /tmp/pwned"
    web01.changepass("20260101T000000")
    password = seen["input"].strip().split(":", 1)[1]
    assert len(password) == 16
    assert all(password not in a for a in seen["args"])
    assert seen["input"] == "root:" + password + "\n"
    assert "h; touch /tmp/pwned" in seen["args"]          # one argument
    assert seen["args"][-1] == "chpasswd && echo -n changed"


def test_generatepass_uses_secrets(app, web01, monkeypatch):
    monkeypatch.setattr(target.secrets, "choice", lambda seq: seq[0])
    monkeypatch.setattr(target.secrets, "randbelow", lambda n: 7)
    pw = web01.generatepass()
    assert sorted(pw) == sorted("aA7" * 5 + "a")


# S10: target access check without shell -------------------------------------

def test_checkaccess_without_shell(client, web01, monkeypatch):
    seen = []
    monkeypatch.setattr(target_views.subprocess, "call",
                        lambda args, **kw: seen.append(args) or 0)
    web01.hostname = "10.0.0.5;touch /tmp/pwned"
    db.session.commit()
    r = client.get("/target/checkaccess/web01")
    assert b"OK" in r.data
    assert seen[0][:4] == ["ssh", "-p22", "-o", "Opt=1"]
    assert "root@10.0.0.5;touch /tmp/pwned" in seen[0]
    assert seen[0][-1] == "echo OK"


# S11: LDAP passwords never in clear -------------------------------------------

def test_ldap_starttls_before_bind(monkeypatch):
    import config
    monkeypatch.setattr(config, "LDAPTLS", "starttls")
    assert user_views.ldap_auto_bind() == user_views.AUTO_BIND_TLS_BEFORE_BIND
    monkeypatch.setattr(config, "LDAPTLS", "ldaps")
    assert user_views.ldap_auto_bind() == user_views.AUTO_BIND_NO_TLS
