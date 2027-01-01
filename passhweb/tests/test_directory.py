# -*-coding:Utf-8 -*-
"""Users who left the LDAP: what the superadmins see and do"""
import json

import pytest

import fake_v1
from app import requests_functions as rf
from test_security import api, client, login  # noqa: F401

GONE = dict(fake_v1.USER, name="bob", deactivated="2027-01-01T18:00:00",
            deactivated_why="not in the LDAP any more", ended=True,
            ends=None, closed="...")


def test_page_of_the_user(client, api):  # noqa: F811
    api.answers["users/bob"] = GONE
    login(client, "admin")
    page = client.get("/edit/user/bob").data.decode()
    assert "Deactivated, not in the LDAP any more" in page
    assert 'data-gone="keep"' in page and 'data-gone="reactivate"' in page
    # Enabled again by the LDAP only
    api.answers["users/bob"] = dict(GONE,
                                    deactivated_why="disabled in the LDAP")
    page = client.get("/edit/user/bob").data.decode()
    assert 'data-gone="keep"' in page and 'data-gone="reactivate"' not in page


def test_keep_or_reactivate(client, api, monkeypatch):  # noqa: F811
    monkeypatch.setattr(rf, "post", lambda *a, **k: json.dumps(
        {"code": "AAAA-BBBB", "hours": 72}))
    url = "/ajax/user/deactivated/"
    login(client, "bob")
    for action in ("keep", "reactivate"):
        assert client.post(url + action + "/mgr").status_code == 403
    assert client.post("/ajax/directory/confirm").status_code == 403
    assert client.post("/ajax/user/sso/mgr").status_code == 403
    assert not api
    login(client, "admin")
    assert b"AAAA-BBBB" in client.post(url + "keep/bob").data
    assert client.post(url + "reactivate/bob").status_code == 200
    assert client.post(url + "other/bob").status_code == 403
    assert client.post("/ajax/user/sso/bob").status_code == 200
    assert list(api) == [("PATCH users/bob", {"local": True}),
                         ("PATCH users/bob", {"deactivated": False}),
                         ("PATCH users/bob", {"sso": False})]
    api.result = (409, {"error": "refused here"})
    r = client.post(url + "keep/bob")
    assert r.status_code == 400 and b"refused here" in r.data


def test_state():
    assert rf.user_state(GONE) == (
        "no", "Deactivated, not in the LDAP any more")
