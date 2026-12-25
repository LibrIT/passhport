# -*-coding:Utf-8 -*-
"""Old SSH keys: box of the dashboard and reminder of the user"""
import json

import pytest

from app import requests_functions as rf
from test_home import ADMIN, page, paths  # noqa: F401
from test_security import api, client, login  # noqa: F401


@pytest.fixture
def reminder(paths, monkeypatch):
    state, get = {"message": ""}, rf.get
    monkeypatch.setattr(rf, "get", lambda path: json.dumps(state)
                        if path.startswith("api/user/keyreminder/")
                        else get(path))
    return state


def test_box(client, reminder, monkeypatch):
    assert 'id="oldkeys"' not in page(client, "admin")
    monkeypatch.setitem(ADMIN, "old_keys_age", "2 years")
    monkeypatch.setitem(ADMIN, "old_keys", [
        {"user": "bob%d" % i, "key": "<b>pc</b>", "created": "2020-01-01"}
        for i in range(12)])
    text = page(client, "admin")
    assert "SSH keys older than 2 years: 12" in text
    assert "/edit/user/bob0#sshkeys" in text and "<b>pc</b>" not in text
    assert "Then:" in text and "bob11" in text


def test_banner(client, reminder):
    assert 'id="keyreminder"' not in page(client, "bob")
    reminder["message"] = "Your SSH key <i>pc</i> is old."
    text = page(client, "bob")
    assert 'id="keyreminder"' in text and "<i>pc</i>" not in text
    assert "/guides#key" in text


def test_older_passhportd(client, paths, monkeypatch):
    get = rf.get
    monkeypatch.setattr(rf, "get", lambda path: None
                        if path.startswith("api/user/keyreminder/")
                        else get(path))
    assert 'id="keyreminder"' not in page(client, "bob")
