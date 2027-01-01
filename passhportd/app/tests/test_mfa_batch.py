# -*-coding:Utf-8 -*-
"""Lot 5: MFA method of several users at once (/mfa/batch)"""
import json

import pytest

from app.models_mod import user
from app.models_mod.mfa import MfaTotp

SK = "sk-ssh-ed25519@openssh.com"


def create(client, name, key, method="none"):
    r = client.post("/api/v1/users",
        json={"name": name, "ssh_key": key, "mfa_method": method})
    assert r.status_code == 201, r.data


def method(name):
    return user.User.query.filter_by(name=name).first().mfa_method


def batch(client, **data):
    return client.patch("/api/v1/users", json=data)


@pytest.fixture
def groups(client, key):
    """ext (bob, carol) contains the subgroup partners (dave)"""
    for name in ("alice", "bob", "carol", "dave"):
        create(client, name, key())
    for g in ("ext", "partners"):
        client.post("/api/v1/usergroups", json={"name": g})
    for name in ("bob", "carol"):
        client.put(f"/api/v1/usergroups/ext/users/{name}")
    client.put("/api/v1/usergroups/partners/users/dave")
    client.put("/api/v1/usergroups/ext/usergroups/partners")


def test_usergroup_with_subgroups(client, groups):
    r = batch(client, mfa_method="choice", usergroup="ext")
    assert r.status_code == 200, r.data
    assert len(r.json["changed"]) == 3
    assert [method(n) for n in ("alice", "bob", "carol", "dave")] == \
           ["none", "choice", "choice", "choice"]
    # enrollment window opened
    s = json.loads(client.get("/internal/mfa/status/bob").data)
    assert s["state"] == "pending" and s["enroll_before"]


def test_dry_run(client, groups):
    r = batch(client, mfa_method="totp", usergroup="ext", names=["alice"],
              dry_run=True)
    assert len(r.json["changed"]) == 4
    assert r.json["changed"][0] == {"name": "alice", "from": "none"}
    assert all(method(n) == "none" for n in ("alice", "bob", "carol", "dave"))


def test_names_and_unchanged(client, groups):
    batch(client, mfa_method="totp", names=["alice"])
    r = batch(client, mfa_method="totp", names=["alice", "bob"])
    assert [u["name"] for u in r.json["changed"]] == ["bob"]
    assert r.json["unchanged"] == ["alice"]
    assert method("bob") == "totp"


def test_unknown_user_applies_nothing(client, groups):
    r = batch(client, mfa_method="totp", names=["alice", "ghost"])
    assert r.status_code == 404 and b"ghost" in r.data
    assert method("alice") == "none"


def test_errors(client, groups):
    assert batch(client, mfa_method="sms", names=["alice"]).status_code == 422
    assert batch(client, mfa_method="totp").status_code == 422
    assert batch(client, mfa_method="totp", usergroup="nope").status_code == 404


def test_fido2_skips_classic_keys(client, key, authorized_keys):
    create(client, "classic", key())
    sk = key(SK)
    create(client, "haskey", sk)
    r = batch(client, mfa_method="fido2", names=["classic", "haskey"])
    assert len(r.json["changed"]) == 1
    assert r.json["no_security_key"] == ["classic"]
    assert method("haskey") == "fido2" and method("classic") == "none"
    assert "verify-required " + sk in authorized_keys()

    # and back: the option is removed
    batch(client, mfa_method="none", names=["haskey"])
    assert "verify-required" not in authorized_keys()


def test_leaving_totp_in_batch_deletes_secrets(client, key, tmp_path,
                                               monkeypatch):
    from cryptography.fernet import Fernet
    import config
    (tmp_path / "mfa.key").write_text(Fernet.generate_key().decode())
    (tmp_path / "mfa.key").chmod(0o600)
    monkeypatch.setattr(config, "TOTP_KEY_FILE", str(tmp_path / "mfa.key"))
    create(client, "alice", key(), "totp")
    client.post("/internal/mfa/totp/enroll/start", data={"name": "alice"})
    assert MfaTotp.query.count() == 1
    batch(client, mfa_method="none", names=["alice"])
    assert MfaTotp.query.count() == 0
