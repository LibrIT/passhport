# -*-coding:Utf-8 -*-
"""State of the targets: distribution, unreachable ones, dashboard"""
import json
import subprocess
from datetime import datetime

import pytest

import config
from app import db
from app.models_mod.target import Target
from app.views_mod.target import keys, system

DEBIAN = '''PRETTY_NAME="Debian GNU/Linux 12 (bookworm)"
NAME="Debian GNU/Linux"
VERSION_ID="12"
ID=debian
'''


def create(client, name="web", **extra):
    data = {"name": name, "hostname": name + ".lan", "targettype": "ssh",
            "login": "root", "port": "22", "sshoptions": "", "comment": "",
            "changepwd": "", "sessiondur": "0"}
    data.update(extra)
    assert client.post("/target/create", data=data).status_code == 200


def send(client, content, name="web"):
    r = client.post("/target/system/" + name, data={"content": content})
    assert r.status_code == 200, r.data
    return r.data.decode()


def shown(client, name="web"):
    return json.loads(client.get("/api/target/show/" + name).data)[0]["System"]


def state(client):
    return json.loads(client.get("/api/dashboard/admin").data)["targets_state"]


def names(client, which, name=""):
    return [t["name"] for t in json.loads(client.get(
        "/api/targets/state/" + which, query_string={"name": name}
        ).data)["targets"]]


@pytest.mark.parametrize("text, expected", [
    (DEBIAN, "Debian GNU/Linux 12"),
    ("NAME=Fedora\nVERSION_ID=42\r\nID='fedora'", "Fedora 42"),
    ('ID=arch\nPRETTY_NAME="Arch Linux"', "Arch Linux"),
    ("ID=debian\nVERSION_ID=\"12\nNAME=\x1b[31mX", "[31mX"),
    ("ID=x\nNAME=" + "n" * 200 + "\nVERSION_ID=" + "1" * 200,
     "n" * 100 + " " + "1" * 40),
    ("Invalid command: cat", ""), ("", ""), ("ID=<script>", "")])
def test_read(text, expected):
    assert system.read(text) == expected


def test_end_of_a_session(client):
    create(client, hostname="web.lan")
    create(client, "same", hostname="WEB.lan", login="alice")
    create(client, "port", hostname="web.lan", port="2222")
    create(client, "jump", hostname="web.lan", sshoptions="-J other")
    assert shown(client) == ""
    assert send(client, DEBIAN) == "System: Debian GNU/Linux 12"
    assert shown(client).startswith("Debian GNU/Linux 12 (read on ")
    assert shown(client, "same") == shown(client)
    assert shown(client, "port") == shown(client, "jump") == ""
    # A wrong answer doesn't hide what is known
    assert send(client, "% Invalid input") == "System unknown"
    assert shown(client)
    send(client, DEBIAN.replace("12", "13"))
    assert "Linux 13" in shown(client)
    assert client.post("/target/system/none", data={}).status_code == 417

    edit = {"name": "web", "new_name": "", "new_hostname": "web.lan",
            "new_targettype": "", "new_login": "", "new_port": "",
            "new_sshoptions": "", "new_comment": "x", "new_changepwd": ""}
    assert client.post("/target/edit", data=edit).status_code == 200
    assert shown(client)
    edit["new_hostname"] = "new.lan"
    assert client.post("/target/edit", data=edit).status_code == 200
    assert shown(client) == "" and shown(client, "same")


ANSWERS = {
    "new.lan": (0, DEBIAN.replace("12", "13"), ""),
    "new2.lan": (0, DEBIAN.replace("12", "13"), ""),
    "old.lan": (0, DEBIAN.replace("12", "9"), ""),
    "dead.lan": (255, "", "ssh: connect to host dead.lan port 22: "
                          "Connection timed out\r\n"),
    "gone.lan": (255, "", "ssh: Could not resolve hostname gone.lan: Name or "
                          "service not known\r\n"),
    "password.lan": (255, "", "Banner\nroot@password.lan: Permission denied "
                              "(publickey,password).\r\n"),
    "antique.lan": (255, "", "Unable to negotiate with 1.2.3.4 port 22: no "
                             "matching key exchange method found.\r\n"),
    "switch.lan": (1, "% Unknown command\n", ""),
    "behind.lan": (255, "", "channel 0: open failed: connect failed: No route"
                            " to host\nstdio forwarding failed\n"),
    "slow.lan": subprocess.TimeoutExpired("ssh", 15)}


@pytest.fixture
def ssh(tmp_path, monkeypatch):
    """Fake ssh: list of its calls"""
    monkeypatch.setattr(config, "TARGET_KEY_DIR", str(tmp_path / "keys"))
    monkeypatch.setattr(keys, "bastion_keys", lambda: ["/id_ed25519"])
    calls = []

    def run(command, **options):
        calls.append(command)
        answer = ANSWERS[command[-2]]
        if isinstance(answer, Exception):
            raise answer
        return subprocess.CompletedProcess(command, answer[0],
                                           answer[1].encode(),
                                           answer[2].encode())
    monkeypatch.setattr(system.subprocess, "run", run)
    return calls


def test_check(client, ssh):
    for host in ANSWERS:
        create(client, host.split(".")[0])
    create(client, "base", targettype="postgresql")
    before = state(client)
    assert before["total"] == before["unread"] == len(ANSWERS)
    assert before["others"] == 1 and before["check"] is None
    assert system.check_all()

    s = state(client)
    assert (s["down"], s["unknown"], s["unread"]) == (3, 4, 0)
    assert s["systems"] == [{"name": "Debian GNU/Linux 13", "count": 2},
                            {"name": "Debian GNU/Linux 9", "count": 1}]
    assert s["check"]["done"] == s["check"]["total"] == len(ANSWERS)
    assert not s["check"]["running"] and s["check"]["end"]
    assert names(client, "down") == ["behind", "dead", "gone"]
    assert len(names(client, "all")) == len(ANSWERS)
    # Alive: never in the list of the targets to delete
    assert names(client, "unknown") == ["antique", "password", "slow",
                                        "switch"]
    assert names(client, "system", "Debian GNU/Linux 13") == ["new", "new2"]
    assert client.get("/api/targets/state/x").status_code == 417
    down = {t["name"]: t["error"] for t in json.loads(client.get(
        "/api/targets/state/down").data)["targets"]}
    assert down == {"dead": "Connection timed out",
                    "gone": "Name or service not known",
                    "behind": "No route to host"}
    assert "unreachable since" in shown(client, "dead")
    for command in ssh:
        assert "BatchMode=yes" in command and "/id_ed25519" in command
        assert "UserKnownHostsFile=/dev/null" in command
        assert command[-1] == "cat /etc/os-release"

    # Down for a long time: the first date is kept, until it answers
    Target.query.filter_by(name="dead").update(
        {"down_since": datetime(2026, 1, 2)})
    Target.query.filter_by(name="old").update({"down_since": None})
    db.session.commit()
    system.check_all()
    assert "since 2026-01-02" in shown(client, "dead")
    send(client, DEBIAN, "dead")
    assert shown(client, "dead").startswith("Debian")
    assert names(client, "down") == ["behind", "gone"]


def test_known_system(client, ssh, monkeypatch):
    """Refused: still known. Unreachable: only counted once"""
    create(client, "password")
    create(client, "dead")
    send(client, DEBIAN, "password")
    send(client, DEBIAN, "dead")
    system.check_all()
    s = state(client)
    assert (s["down"], s["unknown"], s["total"]) == (1, 0, 2)
    assert s["systems"] == [{"name": "Debian GNU/Linux 12", "count": 1}]
    assert ", was Debian" in shown(client, "dead")


def test_several_logins(client, ssh, key):
    """One server: only one try"""
    for login in ("a", "b", "c", "d"):
        create(client, login, hostname="password.lan", login=login)
        create(client, "dead" + login, hostname="dead.lan", login=login)
        create(client, "new" + login, hostname="new.lan", login=login)
    system.check_all()
    hosts = [command[-2] for command in ssh]
    assert sorted(hosts) == ["dead.lan", "new.lan", "password.lan"]
    s = state(client)
    assert (s["down"], s["unknown"], s["systems"][0]["count"]) == (4, 4, 4)
    # The login used last is the most likely to work
    client.post("/user/create", data={"name": "bob", "sshkey": key(),
                                      "comment": ""})
    client.post("/logentry/create", data={
        "connectiondate": "20261220T100000", "connectioncmd": "ssh",
        "pid": "1", "logfilepath": "/", "logfilename": "f", "user": "bob",
        "target": "c"})
    del ssh[:]
    system.check_all()
    assert ["c"] == [command[command.index("-l") + 1] for command in ssh
                     if command[-2] == "password.lan"]


def test_wrong_options(client, ssh):
    create(client, "new", sshoptions="-o 'x")
    system.check_all()
    assert ssh == [] and names(client, "unknown") == ["new"]


def test_the_least_used_first(client, ssh, key):
    client.post("/user/create", data={"name": "bob", "sshkey": key(),
                                      "comment": ""})
    for name in ("dead", "gone", "behind"):
        create(client, name)
    for name, day in (("behind", "20261220"), ("dead", "20260101")):
        assert client.post("/logentry/create", data={
            "connectiondate": day + "T100000", "connectioncmd": "ssh",
            "pid": "1", "logfilepath": "/", "logfilename": "f",
            "user": "bob", "target": name}).status_code == 200
    system.check_all()
    assert names(client, "down") == ["gone", "dead", "behind"]


def test_deletion(client, ssh, key):
    client.post("/user/create", data={"name": "bob", "sshkey": key(),
                                      "comment": ""})
    for name in ("dead", "gone", "new", "behind"):
        create(client, name)
    client.post("/target/adduser", data={"username": "bob",
                                         "targetname": "dead"})
    system.check_all()
    send(client, DEBIAN, "gone") # answers since the page was opened

    def delete(names):
        return client.post("/api/targets/deletedown", data={
            "names": names, "author": "admin"})
    for wrong in ("", "x", "[1]", "3"):
        assert delete(wrong).status_code == 417
    r = delete(json.dumps(["dead", "gone", "new", "other"]))
    assert json.loads(r.data) == {"deleted": 1, "kept": ["gone", "new"]}
    assert sorted(names(client, "all")) == ["behind", "gone", "new"]
    assert b"dead" not in client.get("/user/show/bob").data


def test_weekly(client, monkeypatch):
    started, now = [], system.time.time()
    monkeypatch.setattr(system.subprocess, "Popen",
                        lambda command, **options: started.append(command))
    # Stopped before the end, then finished
    for days, expected in ((0, 1), (0.01, 1), (0.1, 2), (0.2, 2), (7, 2),
                           (7.3, 3)):
        if days == 0.2:
            p = system.progress()
            p.update(end=p["start"])
            system.save(p, [])
        monkeypatch.setattr(system.time, "time",
                            lambda: now + days * 86400)
        system.weekly()
        assert len(started) == expected, days


def test_button(client, monkeypatch):
    started = []
    monkeypatch.setattr(system.subprocess, "Popen",
                        lambda command, **options: started.append(command))
    for _ in range(2): # the second one is already in progress
        assert client.post("/target/check").status_code == 200
    assert len(started) == 1 and started[0][1].endswith("check_targets.py")
    assert state(client)["check"]["running"]
