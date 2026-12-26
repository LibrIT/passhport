# -*-coding:Utf-8 -*-
"""Distribution of the targets: /etc/os-release, end of support, dashboard"""
import json
from datetime import date

import pytest

from app import db
from app.models_mod.target import Target
from app.views_mod.target import system

DEBIAN = '''PRETTY_NAME="Debian GNU/Linux 12 (bookworm)"
NAME="Debian GNU/Linux"
VERSION_ID="12"
ID=debian
HOME_URL="https://www.debian.org/"
'''


def create(client, name="web", **extra):
    data = {"name": name, "hostname": "web.lan", "targettype": "ssh",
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


@pytest.mark.parametrize("text, expected", [
    (DEBIAN, ("Debian GNU/Linux 12", "debian 12", "")),
    ("NAME=Fedora\nVERSION_ID=42\nID='fedora'\nSUPPORT_END=2026-05-13\r\n",
     ("Fedora 42", "fedora 42", "2026-05-13")),
    ('ID=arch\nPRETTY_NAME="Arch Linux"', ("Arch Linux", "arch", "")),
    ("ID=debian\nSUPPORT_END=soon\nVERSION_ID=\"12\nNAME=\x1b[31mX",
     ("[31mX", "debian", "")),
    ("Invalid command: cat", None), ("", None), ("ID=<script>", None),
    ("ID=" + "a" * 41, None)])
def test_read(text, expected):
    assert system.read(text) == expected


def test_long_values():
    name, release, _ = system.read("ID=x\nNAME=" + "n" * 5000 +
                                   "\nVERSION_ID=" + "1" * 5000)
    assert len(name) <= 150 and len(release) <= 100


@pytest.mark.parametrize("release, end", [
    ("debian 12", "2028-06-30"), ("rocky 9.4", "2032-05-31"),
    ("alpine 3.19.1", "2025-11-01"), ("ubuntu 24.04", "2029-05-31"),
    ("ubuntu 24", ""), ("arch", ""), ("debian 99", ""),
    ("raspbian 11", "2026-08-31"), ("centos 7", "2024-06-30")])
def test_end(release, end):
    assert system.end_of(release) == end
    assert system.end_of(release, "2030-01-01") == "2030-01-01"


def test_dates():
    for versions in system.ENDS.values():
        for end in versions.values():
            date.fromisoformat(end)


def test_state():
    today = date(2026, 12, 27)
    assert [system.state_of(e, today) for e in (
        "2026-12-26", "2026-12-27", "2027-06-24", "2027-06-25", "")] == \
        ["over", "soon", "soon", "", ""]


def test_target(client):
    create(client)
    create(client, "same", login="alice")
    create(client, "port", port="2222")
    create(client, "jump", sshoptions="-J other")
    create(client, "other", hostname="other.lan")
    assert shown(client) == ""
    assert send(client, DEBIAN) == "System: Debian GNU/Linux 12"
    assert "Debian GNU/Linux 12, supported until 2028-06-30 (read on " in \
        shown(client)
    assert shown(client, "same") == shown(client)
    assert shown(client, "port") == shown(client, "jump") == \
        shown(client, "other") == ""
    # A wrong answer doesn't hide what is known
    assert send(client, "% Invalid input") == "System unknown"
    assert shown(client)
    # Upgraded
    send(client, DEBIAN.replace("12", "13"))
    assert "Linux 13" in shown(client)
    assert client.post("/target/system/none", data={}).status_code == 417
    assert client.get("/target/system/web").status_code == 405

    edit = {"name": "web", "new_name": "", "new_hostname": "web.lan",
            "new_targettype": "", "new_login": "", "new_port": "",
            "new_sshoptions": "", "new_comment": "x", "new_changepwd": ""}
    assert client.post("/target/edit", data=edit).status_code == 200
    assert shown(client)
    edit["new_hostname"] = "new.lan"
    assert client.post("/target/edit", data=edit).status_code == 200
    assert shown(client) == "" and shown(client, "same")


def test_dashboard(client):
    for name, text in (
            ("b12", DEBIAN), ("a12", DEBIAN),
            ("old", DEBIAN.replace("12", "9")),
            ("arch", "ID=arch\nNAME=Arch\nPRETTY_NAME=Arch"), ("new", "")):
        create(client, name, hostname=name)
        send(client, text, name)
    create(client, "base", targettype="postgresql", hostname="base")
    d = json.loads(client.get("/api/dashboard/admin").data)
    assert [(s["name"], s["end"], s["targets"]) for s in d["systems"]] == [
        ("Debian GNU/Linux 9", "2022-07-01", ["old"]),
        ("Debian GNU/Linux 12", "2028-06-30", ["a12", "b12"]),
        ("Arch", "", ["arch"])]
    assert d["systems"][0]["state"] == "over"
    assert d["unread_systems"] == 1
