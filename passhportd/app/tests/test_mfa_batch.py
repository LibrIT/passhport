# -*-coding:Utf-8 -*-
"""Lot 5: MFA method of several users at once (/mfa/batch)"""
import json

import pytest

from app.models_mod import user
from app.models_mod.mfa import MfaTotp

SK = "sk-ssh-ed25519@openssh.com"


def create(client, name, key, method="none"):
    r = client.post("/user/create", data={"name": name, "sshkey": key,
                                          "comment": "", "mfa_method": method})
    assert r.status_code == 200, r.data


def method(name):
    return user.User.query.filter_by(name=name).first().mfa_method


def batch(client, **data):
    return client.post("/mfa/batch", data=data)


@pytest.fixture
def groups(client, key):
    """ext (bob, carol) contains the subgroup partners (dave)"""
    for name in ("alice", "bob", "carol", "dave"):
        create(client, name, key())
    for g in ("ext", "partners"):
        client.post("/usergroup/create", data={"name": g, "comment": ""})
    for name in ("bob", "carol"):
        client.post("/usergroup/adduser", data={"username": name,
                                                "usergroupname": "ext"})
    client.post("/usergroup/adduser", data={"username": "dave",
                                            "usergroupname": "partners"})
    client.post("/usergroup/addusergroup", data={"subusergroupname": "partners",
                                                 "usergroupname": "ext"})


def test_usergroup_with_subgroups(client, groups):
    r = batch(client, method="choice", usergroup="ext")
    assert r.status_code == 200, r.data
    assert b"OK: 3 user(s) set to choice" in r.data
    assert [method(n) for n in ("alice", "bob", "carol", "dave")] == \
           ["none", "choice", "choice", "choice"]
    # enrollment window opened
    s = json.loads(client.get("/mfa/status/bob").data)
    assert s["state"] == "pending" and s["enroll_before"]


def test_dry_run(client, groups):
    r = batch(client, method="totp", usergroup="ext", names="alice",
              dryrun="1")
    assert b"DRY RUN" in r.data and b"4 user(s) would be set" in r.data
    assert b"alice: none -> totp" in r.data
    assert all(method(n) == "none" for n in ("alice", "bob", "carol", "dave"))


def test_names_and_unchanged(client, groups):
    batch(client, method="totp", names="alice")
    r = batch(client, method="totp", names="alice, bob")
    assert b"OK: 1 user(s)" in r.data and b"Already totp: alice" in r.data
    assert method("bob") == "totp"


def test_unknown_user_applies_nothing(client, groups):
    r = batch(client, method="totp", names="alice ghost")
    assert r.status_code == 417 and b"ghost" in r.data
    assert method("alice") == "none"


def test_errors(client, groups):
    assert batch(client, method="sms", names="alice").status_code == 417
    assert batch(client, method="totp").status_code == 417
    assert batch(client, method="totp", usergroup="nope").status_code == 417


def test_fido2_skips_classic_keys(client, key, authorized_keys):
    create(client, "classic", key())
    sk = key(SK)
    create(client, "haskey", sk)
    r = batch(client, method="fido2", names="classic haskey")
    assert b"OK: 1 user(s)" in r.data
    assert b"Skipped (fido2 needs security keys only): classic" in r.data
    assert method("haskey") == "fido2" and method("classic") == "none"
    assert "verify-required " + sk in authorized_keys()

    # and back: the option is removed
    batch(client, method="none", names="haskey")
    assert "verify-required" not in authorized_keys()


def test_leaving_totp_in_batch_deletes_secrets(client, key, tmp_path,
                                               monkeypatch):
    from cryptography.fernet import Fernet
    import config
    (tmp_path / "mfa.key").write_text(Fernet.generate_key().decode())
    (tmp_path / "mfa.key").chmod(0o600)
    monkeypatch.setattr(config, "TOTP_KEY_FILE", str(tmp_path / "mfa.key"))
    create(client, "alice", key(), "totp")
    client.post("/mfa/totp/enroll/start", data={"name": "alice"})
    assert MfaTotp.query.count() == 1
    batch(client, method="none", names="alice")
    assert MfaTotp.query.count() == 0
