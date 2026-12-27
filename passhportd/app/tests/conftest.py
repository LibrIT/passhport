# -*-coding:Utf-8 -*-
"""pytest fixtures for passhportd (configuration: see passhportd/conftest.py)"""
import base64
import os
import struct

import pytest

import config
from app import app as flask_app, db


@pytest.fixture
def app(tmp_path, monkeypatch):
    """Fresh database and empty authorized_keys file for each test"""
    monkeypatch.setattr(config, "SSH_KEY_FILE",
                        str(tmp_path / "authorized_keys"))
    (tmp_path / "authorized_keys").write_text("")
    flask_app.config["TESTING"] = True
    with flask_app.app_context():
        db.drop_all()
        db.create_all()
        yield flask_app
        db.session.remove()


@pytest.fixture
def client(app):
    return app.test_client()


@pytest.fixture
def authorized_keys(app):
    """Return a function reading the authorized_keys file"""
    def read():
        with open(config.SSH_KEY_FILE, encoding="utf8") as f:
            return f.read()
    return read


def _ssh_string(data):
    return struct.pack(">I", len(data)) + data


def make_key(keytype="ssh-ed25519", comment="test@passhport"):
    """Return a random, well formed public key of this type"""
    blob = _ssh_string(keytype.encode()) + _ssh_string(os.urandom(32))
    if keytype.startswith("sk-"):
        blob = blob + _ssh_string(b"ssh:") # FIDO application
    return keytype + " " + base64.b64encode(blob).decode() + " " + comment


@pytest.fixture
def key():
    """Return a factory of public keys: key(), key("sk-ssh-ed25519@openssh.com")"""
    return make_key


def key_path(name, sshkey):
    """Address of this SSH key, or of the one with this hash, in the API"""
    from app.views_mod import utilities, v1
    return "/api/v1/users/" + name + "/keys/" + v1.key_id(
        utilities.sshkey_good_format(sshkey) or sshkey)
