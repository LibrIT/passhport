# -*-coding:Utf-8 -*-
"""SSH keys of a user in passhweb"""
import json

import pytest

from app import requests_functions as rf
from test_security import api, client, login  # noqa: F401 (fixtures)

USER = {"email": "bob", "sshkeyhash": "HASH1=", "logfilesize": "Default",
        "sshkey": "sk-ssh-ed25519@openssh.com AAAA bob@pc", "comment": "",
        "mfa_method": "fido2", "mfa_state": "", "extra_sshkeyhashes": ["H2="],
        "sshkeys": [{"type": "sk-ssh-ed25519@openssh.com",
                     "sshkeyhash": "HASH1=", "comment": "bob@pc",
                     "created": ""},
                    {"type": "ssh-ed25519", "sshkeyhash": "H2=",
                     "comment": "<b>laptop</b>", "created": "2026-12-22"}]}


@pytest.fixture
def calls(api, monkeypatch):
    """POSTs sent to passhportd; answer: calls.answer"""
    class Calls(list):
        answer = "OK: done"
    result, get = Calls(), rf.get

    def post(path, data, author=None, errors=False):
        result.append((path, data, author))
        return result.answer
    monkeypatch.setattr(rf, "post", post)
    monkeypatch.setattr(rf, "get", lambda path: json.dumps([USER])
                        if path == "api/user/show/bob" else get(path))
    return result


def test_list_of_the_keys(client, calls):
    login(client, "admin")
    page = client.get("/edit/user/bob").data.decode()
    # every key is at the same place, the form has none
    assert "SHA256:H2=" in page and "SHA256:HASH1=" in page
    assert 'name="sshkey"' not in page
    assert "&lt;b&gt;laptop" in page and "<b>laptop" not in page
    assert page.count("disabled, except during the grace time") == 1
    assert page.count('data-hash="') == 2
    assert 'id="sshkeyadd"' in page

    login(client, "bob") # own keys, read only
    page = client.get("/edit/user/bob").data.decode()
    assert "SHA256:H2=" in page
    assert "sshkeyadd" not in page and "data-hash" not in page
    login(client, "tom") # not the page of somebody else
    assert client.get("/edit/user/bob").status_code == 302


def test_older_passhportd(client, calls, monkeypatch):
    old = {k: v for k, v in USER.items() if k != "sshkeys"}
    monkeypatch.setitem(globals(), "USER", old)
    login(client, "admin")
    assert client.get("/edit/user/bob").status_code == 200


def test_add_and_remove(client, calls):
    login(client, "admin")
    r = client.post("/ajax/user/sshkey/add/bob", data={
        "sshkey": " ssh-ed25519 BBBB\n", "comment": "pc", "name": "admin"})
    assert r.status_code == 200
    client.post("/ajax/user/sshkey/remove/bob", data={"sshkeyhash": "H2="})
    assert calls == [
        ("user/sshkey/add", {"name": "bob", "sshkey": "ssh-ed25519 BBBB",
                             "comment": "pc"}, "admin"),
        ("user/sshkey/remove", {"name": "bob", "sshkeyhash": "H2="},
         "admin")]


def test_errors_are_shown(client, calls):
    login(client, "admin")
    calls.answer = "ERROR: This SSHkey is already used "
    r = client.post("/ajax/user/sshkey/add/bob", data={"sshkey": "x"})
    assert r.status_code == 400 and b"already used" in r.data
    calls.answer = None
    r = client.post("/ajax/user/sshkey/add/bob", data={"sshkey": "x"})
    assert r.status_code == 400 and b"ERROR" in r.data


@pytest.mark.parametrize("user", ["bob", "mgr"])
def test_superadmin_only(client, calls, user):
    login(client, user)
    for action in ("add", "remove"):
        assert client.post("/ajax/user/sshkey/%s/bob" % action,
                           data={"sshkey": "x"}).status_code == 403
    login(client, "admin")
    assert client.post("/ajax/user/sshkey/list/bob").status_code == 403
    assert calls == []


def test_one_key(client, calls, monkeypatch):
    monkeypatch.setitem(USER, "sshkeys", USER["sshkeys"][:1])
    login(client, "admin")
    page = client.get("/edit/user/bob").data.decode()
    # the last key can't be removed
    assert page.count("SHA256:") == 1 and "data-hash" not in page


def test_save_without_key(client, calls):
    login(client, "admin")
    client.post("/edit/user/bob", data={"name": "bob", "comment": "c",
                                        "mfa_method": "fido2"})
    path, data, _ = calls[0]
    assert path == "user/edit" and data["new_sshkey"] == ""


def test_creation_asks_a_key(client, calls):
    login(client, "admin")
    assert 'name="sshkey"' in client.get("/edit/user").data.decode()
