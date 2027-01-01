# -*-coding:Utf-8 -*-
"""Age of the SSH keys: dates, dashboard and reminders"""
import base64
import os
from datetime import date, datetime, timedelta

import pytest

import config
from app import db
from app.models_mod.targetkey import Setting
from app.models_mod.user import User
from app.views_mod import keyage

from .conftest import key_path


def security_key():
    parts = (b"sk-ssh-ed25519@openssh.com", os.urandom(32), b"ssh:")
    return "sk-ssh-ed25519@openssh.com " + base64.b64encode(b"".join(
        len(p).to_bytes(4, "big") + p for p in parts)).decode()


@pytest.fixture
def mails(monkeypatch):
    sent = []
    monkeypatch.setattr(keyage, "in_background", lambda f, *args: f(*args))
    monkeypatch.setattr(keyage.utils, "notif",
                        lambda msg, subject, *args: sent.append((subject, msg)))
    monkeypatch.setattr(config, "NOTIF_LOG_TYPE", "email")
    monkeypatch.setattr(config, "SSH_KEY_REMINDER", True)
    monkeypatch.setattr(config, "SSH_KEY_MAX_DAYS", 730)
    return sent


def create(client, name, sshkey):
    r = client.post("/api/v1/users", json={"name": name, "ssh_key": sshkey})
    assert r.status_code == 201, r.data


def user(name="alice"):
    return User.query.filter_by(name=name).first()


def set_age(name, days, extra=None):
    created = datetime.now() - timedelta(days=days) if days else None
    if extra is None:
        user(name).sshkey_date = created
    else:
        user(name).extrakeys[extra].created_at = created
    db.session.commit()


def message(client, name="alice"):
    r = client.get("/internal/user/keyreminder/" + name)
    assert r.status_code == 200
    return r.json["message"]


def dashboard(client):
    return client.get("/internal/dashboard/admin").json


def keys_of(client):
    return client.get("/api/v1/users/alice/keys").json["items"]


def test_old_keys(client, key, mails):
    today = date.today().isoformat()
    create(client, "alice", key() + " laptop")
    create(client, "bob", key())
    assert keys_of(client)[0]["added"].startswith(today)
    assert message(client) == "" and mails == []
    assert dashboard(client)["old_keys"] == []

    set_age("alice", 731)
    old = dashboard(client)
    assert [k["user"] for k in old["old_keys"]] == ["alice"]
    assert old["old_keys_age"] == "2 years" and old["unknown_keys"] == 0
    assert "more than 2 years old" in message(client)
    assert keys_of(client)[0]["old"]
    assert message(client, "bob") == ""

    # The spare key is new, then old too
    client.post("/api/v1/users/alice/keys",
        json={"ssh_key": key(), "comment": "desk"})
    assert len(dashboard(client)["old_keys"]) == 1
    set_age("alice", 1000, 0)
    keys = dashboard(client)["old_keys"]
    assert [k["key"] for k in keys][0] == "desk" and len(keys) == 2
    assert message(client).startswith("Your SSH keys desk")


def test_settings(client, key, mails, monkeypatch):
    create(client, "alice", key())
    set_age("alice", 91)
    monkeypatch.setattr(config, "SSH_KEY_MAX_DAYS", 90)
    assert "90 days" in message(client) and len(mails) == 1
    # Reminder off: only the dashboard
    monkeypatch.setattr(config, "SSH_KEY_REMINDER", False)
    assert message(client) == ""
    assert len(dashboard(client)["old_keys"]) == 1
    monkeypatch.setattr(config, "SSH_KEY_MAX_DAYS", 0)
    monkeypatch.setattr(config, "SSH_KEY_REMINDER", True)
    assert message(client) == "" and dashboard(client)["old_keys"] == []


def test_security_keys_are_left_out(client, mails):
    create(client, "alice", security_key())
    set_age("alice", 5000)
    assert message(client) == "" and dashboard(client)["old_keys"] == []


def test_unknown_dates(client, key, mails):
    """Keys added before this version"""
    create(client, "alice", key())
    set_age("alice", None)
    assert dashboard(client)["unknown_keys"] == 1
    since = Setting(name="sshkey_dates_since", value="2020-05-01")
    db.session.add(since)
    db.session.commit()
    # Older than the migration: old for sure two years later
    data = dashboard(client)
    assert data["unknown_keys"] == 0
    assert data["old_keys"][0]["created"] == "before 2020-05-01"
    since.value = date.today().isoformat()
    db.session.commit()
    assert dashboard(client)["unknown_keys"] == 1 and message(client) == ""
    assert keys_of(client)[0]["added"] is None


def test_one_mail_by_month(client, key, mails):
    create(client, "alice", key())
    message(client)
    assert mails == [] # nothing old: the month doesn't start
    set_age("alice", 800)
    for _ in range(3):
        message(client)
    assert len(mails) == 1
    assert mails[0][0] == "[PaSSHport] SSH keys to change: 1"
    assert "- alice: " in mails[0][1]
    s = Setting.query.filter_by(name="sshkey_mail").first()
    s.value = (date.today() - timedelta(days=30)).isoformat()
    db.session.commit()
    message(client)
    message(client)
    assert len(mails) == 2


def edit(client, **data):
    r = client.patch("/api/v1/users/alice", json=data)
    assert r.status_code == 200, r.data


def test_the_date_follows_the_key(client, key, mails):
    first = key()
    create(client, "alice", first)
    set_age("alice", 800)
    old = user().sshkey_date
    edit(client, comment="x", ssh_key=first) # same key
    assert user().sshkey_date == old
    edit(client, ssh_key=key())
    assert user().sshkey_date > old

    # Spare security key, first with fido2, and back when it is removed
    set_age("alice", 800)
    old = user().sshkey_date
    client.post("/api/v1/users/alice/keys", json={"ssh_key": security_key()})
    added = user().extrakeys[0].created_at
    edit(client, mfa_method="fido2")
    assert user().sshkey.startswith("sk-") and user().sshkey_date == added
    assert user().extrakeys[0].created_at == old
    edit(client, mfa_method="none")
    assert client.delete(key_path("alice", user().sshkeyhash)).status_code == 204
    assert user().sshkey_date == old
