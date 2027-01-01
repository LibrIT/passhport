# -*-coding:Utf-8 -*-
"""SSH keys of a user in passhweb"""
import pytest

import fake_v1
from test_security import api, client, login  # noqa: F401 (fixtures)


@pytest.fixture
def bob(api):
    api.answers["users/bob"] = user = dict(
        fake_v1.USER, name="bob", mfa_method="fido2", ssh_keys=[
            {"id": "HA-H1_", "type": "sk-ssh-ed25519@openssh.com",
             "comment": "bob@pc", "added": None,
             "added_before": "2026-01-02T00:00:00", "old": False},
            {"id": "H2", "type": "ssh-ed25519", "comment": "<b>laptop</b>",
             "added": "2026-12-22T10:00:00",
             "added_before": None, "old": True}])
    return user


def test_list_of_the_keys(client, api, bob):
    login(client, "admin")
    page = client.get("/edit/user/bob").data.decode()
    # every key is at the same place, the form has none
    assert "SHA256:H2\"" in page and "SHA256:HA+H1/\"" in page
    assert 'name="sshkey"' not in page
    assert "2026-12-22, to change" in page and "before 2026-01-02" in page
    assert "&lt;b&gt;laptop" in page and "<b>laptop" not in page
    assert page.count("disabled, except during the grace time") == 1
    assert page.count('data-hash="') == 2
    assert 'id="sshkeyadd"' in page

    login(client, "bob") # own keys, read only
    page = client.get("/edit/user/bob").data.decode()
    assert "SHA256:H2\"" in page
    assert "sshkeyadd" not in page and "data-hash" not in page
    login(client, "tom") # not the page of somebody else
    assert client.get("/edit/user/bob").status_code == 302


def test_add_and_remove(client, api, bob):
    login(client, "admin")
    r = client.post("/ajax/user/sshkey/add/bob", data={
        "sshkey": " ssh-ed25519 BBBB\n", "comment": "pc", "name": "admin"})
    assert r.status_code == 200
    client.post("/ajax/user/sshkey/remove/bob", data={"sshkeyhash": "H2"})
    assert api == [
        ("POST users/bob/keys", {"ssh_key": "ssh-ed25519 BBBB",
                                 "comment": "pc"}),
        ("DELETE users/bob/keys/H2", None)]
    # Never "DELETE users/bob/keys"
    assert client.post("/ajax/user/sshkey/remove/bob").status_code == 400


def test_errors_are_shown(client, api, bob):
    login(client, "admin")
    api.result = 409, {"error": "ssh_key: already used"}
    r = client.post("/ajax/user/sshkey/add/bob", data={"sshkey": "x"})
    assert r.status_code == 400 and b"already used" in r.data
    api.result = None, {}
    r = client.post("/ajax/user/sshkey/add/bob", data={"sshkey": "x"})
    assert r.status_code == 400 and b"ERROR" in r.data


@pytest.mark.parametrize("user", ["bob", "mgr"])
def test_superadmin_only(client, api, bob, user):
    login(client, user)
    for action in ("add", "remove"):
        assert client.post("/ajax/user/sshkey/%s/bob" % action,
                           data={"sshkey": "x"}).status_code == 403
    login(client, "admin")
    assert client.post("/ajax/user/sshkey/list/bob").status_code == 403
    assert api == []


def test_one_key(client, api, bob):
    bob["ssh_keys"] = bob["ssh_keys"][:1]
    login(client, "admin")
    page = client.get("/edit/user/bob").data.decode()
    # the last key can't be removed
    assert page.count("SHA256:") == 1 and "data-hash" not in page


def test_save_without_key(client, api, bob):
    login(client, "admin")
    client.post("/edit/user/bob", data={"name": "bob", "comment": "c",
                                        "mfa_method": "fido2"})
    assert api[0][0] == "PATCH users/bob" and "ssh_key" not in api[0][1]


def test_creation_asks_a_key(client, api, bob):
    login(client, "admin")
    assert 'name="sshkey"' in client.get("/edit/user").data.decode()
