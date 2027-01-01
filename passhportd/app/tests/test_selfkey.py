# -*-coding:Utf-8 -*-
"""The users add and remove their own SSH keys"""
import pytest

import config
from app import db
from app.models_mod.user import User
from app.views_mod import utilities as utils
from app.views_mod.mfa import mfa
from .test_keyage import create, security_key

FIELDS = {"ssh_connection": "192.0.2.10 50000 192.0.2.1 22", "pid": "42",
          "node": "n1"}


@pytest.fixture(autouse=True)
def enabled(monkeypatch):
    monkeypatch.setattr(config, "SSH_KEY_SELF_SERVICE", True)


def h(sshkey):
    return utils.sshkey_good_format(sshkey)


def post(client, action, name="alice", **data):
    data.update(FIELDS, name=name)
    r = client.post("/internal/user/selfkey/" + action, data=data)
    return r.status_code, r.data.decode()


def names(client):
    return [(k["sshkeyhash"], k["new"])
            for k in client.get("/internal/user/selfkey/list/alice").json["keys"]]


def set_method(method):
    User.query.filter_by(name="alice").first().mfa_method = method
    db.session.commit()


def test_replace_a_key(client, key, authorized_keys):
    old, new = key(), key()
    create(client, "alice", old)
    assert post(client, "add", sshkey=new)[0] == 200
    line = authorized_keys().splitlines()[-1]
    assert line.startswith('restrict,pty,command="')
    assert " alice new-key " + h(new) + '" ssh-ed25519 ' in line
    assert names(client) == [(h(old), False), (h(new), True)]

    # Never used: the old key can't be removed, the new one can
    code, text = post(client, "remove", sshkeyhash=h(old))
    assert code == 409 and "log in once" in text
    assert old in authorized_keys()

    assert post(client, "used", sshkeyhash=h(new))[0] == 200
    assert authorized_keys().splitlines()[-1] == \
           utils.authorized_keys_line("alice", new).strip()
    assert post(client, "used", sshkeyhash=h(new))[0] == 417
    assert post(client, "remove", sshkeyhash=h(old))[0] == 200
    assert old not in authorized_keys()
    assert names(client) == [(h(new), False)]
    assert post(client, "remove", sshkeyhash=h(new))[0] == 417 # the last one


def test_new_key_lines_follow_the_user(client, key, authorized_keys):
    old, new = key(), key()
    create(client, "alice", old)
    create(client, "alice2", key())
    post(client, "add", sshkey=new)
    assert post(client, "remove", sshkeyhash=h(new))[0] == 200
    assert new not in authorized_keys()
    post(client, "add", sshkey=new)
    assert utils.remove_user_lines("alice") == 2
    assert " alice2" in authorized_keys()


def test_wrong_keys(client, key, authorized_keys):
    create(client, "alice", key())
    taken = key()
    create(client, "bob", taken)
    before = authorized_keys()
    for sshkey in ("", "hello", "ssh-ed25519", 'from="*" ' + key(),
                   key() + "\n" + key(), taken):
        assert post(client, "add", sshkey=sshkey)[0] == 417, sshkey
    assert post(client, "remove", sshkeyhash=h(taken))[0] == 417
    assert post(client, "used", sshkeyhash=h(taken))[0] == 417
    assert authorized_keys() == before


def test_not_enabled(client, key, monkeypatch):
    create(client, "alice", key())
    monkeypatch.setattr(config, "SSH_KEY_SELF_SERVICE", False)
    assert post(client, "add", sshkey=key())[0] == 403
    assert post(client, "remove", sshkeyhash="x")[0] == 403
    assert client.get("/internal/user/selfkey/list/alice").json["enabled"] is False


def test_second_factor(client, key, monkeypatch):
    create(client, "alice", key())
    set_method("choice")
    assert post(client, "add", sshkey=key())[0] == 403
    set_method("totp")
    assert post(client, "add", sshkey=key())[0] == 403
    u = User.query.filter_by(name="alice").first()
    mfa.new_session(u, (FIELDS["ssh_connection"], "192.0.2.10", 42, "n1"))
    db.session.commit()
    assert post(client, "add", sshkey=key())[0] == 200


@pytest.mark.parametrize("method", ["none", "totp"])
def test_classic_key_is_not_disabled_for_the_other_users(client, key, method):
    create(client, "alice", key())
    set_method(method)
    u = User.query.filter_by(name="alice").first()
    mfa.new_session(u, (FIELDS["ssh_connection"], "192.0.2.10", 42, "n1"))
    db.session.commit()
    status, text = post(client, "add", sshkey=key())
    assert status == 200 and "security key" not in text


def test_security_key_users(client, key, monkeypatch, authorized_keys):
    create(client, "alice", security_key())
    set_method("fido2")
    monkeypatch.setattr(config, "FIDO2_GRACE_MINUTES", 0)
    assert post(client, "add", sshkey=key())[0] == 417
    monkeypatch.setattr(config, "FIDO2_GRACE_MINUTES", 60)
    classic, first = key(), names(client)[0][0]
    assert "disabled" in post(client, "add", sshkey=classic)[1]
    assert 'expiry-time="20000101"' in authorized_keys().splitlines()[-1]
    # Grace time already open: a new classic key works at once
    u = User.query.filter_by(name="alice").first()
    mfa.new_session(u, (FIELDS["ssh_connection"], "192.0.2.10", 42, "n1"))
    db.session.commit()
    assert post(client, "add", sshkey=key())[0] == 200
    assert 'from="192.0.2.10",expiry-time="20' in authorized_keys()
    assert 'expiry-time="20000101"' not in authorized_keys()
    # A classic key doesn't replace the security key
    assert post(client, "remove", sshkeyhash=first)[0] == 417
    spare = security_key()
    assert post(client, "add", sshkey=spare)[0] == 200
    assert "verify-required" in authorized_keys().splitlines()[-1]
    assert post(client, "remove", sshkeyhash=first)[0] == 409
    assert post(client, "used", sshkeyhash=h(spare))[0] == 200
    assert post(client, "remove", sshkeyhash=first)[0] == 200
