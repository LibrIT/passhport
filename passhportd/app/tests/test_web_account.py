# -*-coding:Utf-8 -*-
"""Accounts without SSH key: they only use passhweb, with a phone"""
import json

import pytest

import config
from app import db
from app.models_mod import user
from app.models_mod.mfa import MfaTotp, WebCode
from app.views_mod.mfa import web

from .test_mfa_totp import (SK, clock, code, create,  # noqa: F401
                            enrolled, mfakey, post, status)

IP = "192.0.2.10"


def account(client, name="alice", **extra):
    return client.post("/user/create", data=dict(
        {"name": name, "sshkey": "", "comment": "", "web": "1"}, **extra))


def invite(client, name="alice"):
    r = post(client, "/mfa/web/invite", name)
    assert r.status_code == 200, r.data
    return json.loads(r.data)["code"]


def start(client, value, name="alice", ip=IP):
    return post(client, "/mfa/web/enroll/start", name, code=value,
                client_ip=ip)


def confirm(client, value, phone, name="alice"):
    return post(client, "/mfa/web/enroll/confirm", name, code=value,
                phone_code=phone, client_ip=IP)


def verify(client, value, name="alice"):
    return post(client, "/mfa/web/verify", name, code=value, client_ip=IP)


def ready(client, name="alice"):
    """Account whose phone is enrolled, return the secret"""
    assert account(client, name).status_code == 200
    value = invite(client, name)
    secret = json.loads(start(client, value, name).data)["secret"]
    assert confirm(client, value, code(secret, -1), name).status_code == 200
    return secret


def alice():
    db.session.expire_all()
    return user.User.query.filter_by(name="alice").first()


def key_action(client, action, **data):
    return client.post("/user/sshkey/" + action, data=dict(
        {"name": "alice"}, **data))


def test_never_by_mistake(client):
    for data in ({"web": ""}, {"web": "0"}):
        assert account(client, **data).status_code == 417
    assert client.post("/user/create", data={
        "name": "alice", "sshkey": "", "comment": ""}).status_code == 417


def test_create(client, key, authorized_keys):
    # Whatever the method asked: a phone is the only second factor
    assert account(client, mfa_method="none").status_code == 200
    assert account(client, "bob").status_code == 200 # hashes are unique
    assert authorized_keys() == ""
    s = status(client, "alice")
    assert s["web"] and s["method"] == "choice" and s["state"] == "pending"
    create(client, "carol", key(), "none")
    assert not status(client, "carol")["web"]
    # Every page and command which shows the keys
    shown = client.get("/user/show/alice").data.decode()
    assert "none (passhweb only)" in shown
    data = json.loads(client.get("/api/user/show/alice").data)
    data = data[0] if isinstance(data, list) else data
    assert data["sshkeys"] == [] and data["sshkeyhash"] == ""
    assert client.get("/user/sshkey/list/alice").status_code == 200
    assert client.get("/user/generate/sshkeyhash").status_code == 200
    assert "alice" not in client.get("/user/generate/authorized_keys"
                                     ).data.decode()
    d = json.loads(client.get("/api/dashboard/user/alice").data)
    assert d["keys"] == 0
    assert client.get("/api/dashboard/admin").status_code == 200


def test_first_login(client, mfakey):
    account(client)
    value = invite(client)
    # The code only opens the page of the phone
    assert verify(client, value).status_code == 403
    first = json.loads(start(client, value).data)
    assert first["qr"].startswith("<") and "<script" not in first["qr"]
    # Page loaded again, wrong digits: still the same QR code
    assert confirm(client, value, "000000").status_code == 403
    assert json.loads(start(client, value).data)["secret"] == first["secret"]
    assert confirm(client, value, code(first["secret"], -1)
                   ).status_code == 200
    # Used once, and the phone is enough afterwards
    assert start(client, value).status_code == 403
    assert WebCode.query.count() == 0
    assert verify(client, code(first["secret"])).status_code == 200
    assert status(client, "alice")["state"] == "enrolled"


def test_wrong_code(client, mfakey):
    account(client)
    value = invite(client)
    assert start(client, "AAAA-AAAA").status_code == 403
    assert start(client, "").status_code == 403
    assert confirm(client, "AAAA-AAAA", "000000").status_code == 403
    assert MfaTotp.query.count() == 0
    account(client, "bob")
    assert start(client, value, "bob").status_code == 403
    for _ in range(web.MAX_FAILURES):
        start(client, "AAAA-AAAA")
    r = start(client, value)
    assert r.status_code == 403 and b"too many" in r.data
    assert start(client, value, ip="192.0.2.99").status_code == 200


def test_code_expires(client, mfakey, clock):
    account(client)
    value = invite(client)
    clock.shift(hours=config.TOTP_ENROLL_HOURS, minutes=1)
    assert start(client, value).status_code == 403
    assert start(client, invite(client)).status_code == 200


def test_without_enroll_deadline(client, monkeypatch, mfakey):
    monkeypatch.setattr(config, "TOTP_ENROLL_HOURS", 0)
    account(client)
    r = json.loads(post(client, "/mfa/web/invite", "alice").data)
    assert r["hours"] == web.INVITE_HOURS


def test_new_phone(client, mfakey):
    """New code: the previous phone and the previous code are refused"""
    secret = ready(client)
    first, second = invite(client), invite(client)
    assert verify(client, code(secret)).status_code == 403
    assert start(client, first).status_code == 403
    new = json.loads(start(client, second).data)["secret"]
    assert new != secret


@pytest.mark.parametrize("method", ["none", "totp", "choice"])
def test_no_code_for_an_ssh_user(client, key, method, mfakey):
    create(client, "alice", key(), method)
    assert post(client, "/mfa/web/invite", "alice").status_code == 403
    assert start(client, "AAAA-AAAA").status_code == 403


def test_ssh_opened(client, key, authorized_keys, mfakey):
    secret = ready(client)
    k = key()
    assert key_action(client, "add", sshkey=k).status_code == 200
    assert authorized_keys().count("\n") == 1 and k in authorized_keys()
    u = alice()
    assert u.sshkey == k and not u.extrakeys
    assert u.show_mfa_method() == "totp" # phone kept, for SSH too
    assert verify(client, code(secret)).status_code == 200


def test_ssh_opened_before_the_first_login(client, key, mfakey):
    """The code of the admin must not become a web-login code"""
    account(client)
    value = invite(client)
    key_action(client, "add", sshkey=key())
    assert verify(client, value).status_code == 403
    assert start(client, value).status_code == 403


@pytest.mark.parametrize("method, keytype, state", [
    ("none", "ssh-ed25519", "pending"), ("choice", "ssh-ed25519", "pending"),
    ("fido2", SK, "pending")])
def test_ssh_closed(client, key, authorized_keys, method, keytype, state):
    create(client, "alice", key(keytype), method)
    keyhash = alice().sshkeyhash
    assert key_action(client, "remove", sshkeyhash=keyhash).status_code == 417
    assert key_action(client, "remove", sshkeyhash=keyhash,
                      web="1").status_code == 200
    assert authorized_keys() == ""
    s = status(client, "alice")
    assert s["web"] and s["method"] == "choice" and s["state"] == state
    # Nothing is open until an admin gives a code
    assert start(client, "").status_code == 403
    assert WebCode.query.count() == 0


def test_ssh_closed_keeps_the_phone(client, key, mfakey):
    secret = enrolled(client, key)
    key_action(client, "remove", sshkeyhash=alice().sshkeyhash, web="1")
    assert status(client, "alice")["state"] == "enrolled"
    assert verify(client, code(secret)).status_code == 200


def test_remove_one_of_two_keys(client, key, authorized_keys):
    """web=1 doesn't change the other cases"""
    create(client, "alice", key(), "none")
    second = key()
    key_action(client, "add", sshkey=second)
    key_action(client, "remove", sshkeyhash=alice().sshkeyhash, web="1")
    assert alice().sshkey == second and not alice().extrakeys
    assert status(client, "alice")["method"] == "none"
    # Security key of a fido2 user who also has a classic key: refused
    client.post("/user/create", data={"name": "bob", "sshkey": key(SK),
                "comment": "", "mfa_method": "fido2"})
    client.post("/user/sshkey/add", data={"name": "bob", "sshkey": key()})
    bob = user.User.query.filter_by(name="bob").first()
    assert client.post("/user/sshkey/remove", data={
        "name": "bob", "sshkeyhash": bob.sshkeyhash, "web": "1"
        }).status_code == 417


def test_edit(client, key, authorized_keys):
    account(client)
    form = {"name": "alice", "new_name": "", "new_sshkey": "",
            "new_comment": ""}

    def edit(**data):
        return client.post("/user/edit", data=dict(form, **data)).status_code
    assert edit(new_mfa_method="none") == edit(new_mfa_method="fido2") == 417
    assert edit(new_sshkey=key()) == 417
    assert edit(new_name="alice2", new_comment="x") == 200
    assert authorized_keys() == ""
    r = client.post("/mfa/batch", data={"method": "none", "names": "alice2"})
    assert b"(no SSH key): alice2" in r.data
    assert status(client, "alice2")["method"] == "choice"
    assert client.get("/user/delete/alice2").status_code == 200


def test_not_an_old_key(client, monkeypatch):
    from app.models_mod import keyage as model
    from app.views_mod import keyage
    monkeypatch.setattr(config, "SSH_KEY_MAX_DAYS", 730)
    account(client)
    alice().sshkey_date = None
    db.session.commit()
    assert keyage.old_keys() == ([], 0)


def test_unlock_opens_passhweb(client, mfakey):
    secret = ready(client)
    for _ in range(config.TOTP_MAX_FAILURES):
        verify(client, "000000")
    assert verify(client, code(secret)).status_code == 403
    assert post(client, "/mfa/totp/unlock", "alice").status_code == 200
    assert verify(client, code(secret)).status_code == 200


def test_web_login_never_invites(client):
    """SSH connection still open when the last key was removed"""
    account(client)
    r = post(client, "/mfa/web/code", "alice", node="n", pid="1",
             ssh_connection="192.0.2.10 1 192.0.2.1 22")
    assert r.status_code == 403 and WebCode.query.count() == 0
