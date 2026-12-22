# -*-coding:Utf-8 -*-
"""MFA in passhweb: method of a user, reset/unlock, usergroup batch
(passhportd replaced by the fake of test_expiration.py)"""
import json
import re

import pytest

from app import requests_functions as rf
from test_expiration import api, client, login  # noqa: F401 (fixtures)

USER = {"email": "alice", "sshkey": "ssh-ed25519 AAAA", "sshkeyhash": "x",
        "logfilesize": "Default", "comment": "", "mfa_method": "totp",
        "mfa_state": "pending enrollment until <b>2026-12-24</b>",
        "extra_sshkeyhashes": []}


@pytest.fixture
def show_user(api, monkeypatch):
    fake_get = rf.get
    def get(path):
        if path in ("api/user/show/alice", "api/user/show/bob"):
            return json.dumps([dict(USER, email=path.split("/")[-1])])
        return fake_get(path)
    monkeypatch.setattr(rf, "get", get)
    return api


def edit(client, name, **extra):
    data = {"name": name, "sshkey": "ssh-ed25519 AAAA", "comment": ""}
    data.update(extra)
    return client.post("/edit/user/" + name, data=data)


def test_page_shows_method_and_state(client, show_user):
    login(client, "admin")
    html = client.get("/edit/user/alice").data.decode()
    assert '<option selected value="totp">' in html
    assert "pending enrollment until &lt;b&gt;" in html # escaped
    assert 'id="mfareset"' in html and "user_mfa.js" in html


def test_page_of_a_simple_user(client, show_user):
    login(client, "bob")
    html = client.get("/edit/user/bob").data.decode()
    select = re.search(r'<select[^>]*name="mfa_method"[^>]*>', html).group(0)
    assert " disabled" in select
    assert 'id="mfareset"' not in html


def test_superadmin_sets_the_method(client, show_user):
    login(client, "admin")
    edit(client, "alice", mfa_method="choice")
    assert show_user[-1] == ("user/edit", show_user[-1][1])
    assert show_user[-1][1]["new_mfa_method"] == "choice"


def test_no_method_sent_when_empty(client, show_user):
    login(client, "admin")
    edit(client, "alice", mfa_method="")
    assert "new_mfa_method" not in show_user[-1][1]
    client.post("/edit/user", data={"name": "carol", "comment": "",
                                    "sshkey": "ssh-ed25519 AAAA"})
    assert show_user[-1][0] == "user/create"
    assert "mfa_method" not in show_user[-1][1]


def test_user_cannot_change_own_method(client, show_user):
    login(client, "bob")
    edit(client, "bob", mfa_method="none")
    assert show_user[-1][0] == "user/edit"
    assert "new_mfa_method" not in show_user[-1][1]


def test_reset_and_unlock(client, show_user):
    login(client, "admin")
    for action in ("reset", "unlock"):
        r = client.post("/ajax/user/mfa/" + action + "/alice")
        assert r.status_code == 200
        assert show_user[-1] == ("mfa/totp/" + action, {"name": "alice"})
    assert client.post("/ajax/user/mfa/delete/alice").status_code == 403
    assert client.get("/ajax/user/mfa/reset/alice").status_code == 405


def test_reset_superadmin_only(client, show_user):
    login(client, "mgr")
    assert client.post("/ajax/user/mfa/reset/alice").status_code == 403
    assert show_user == []


def test_usergroup_batch(client, show_user):
    login(client, "admin")
    r = client.post("/ajax/usergroup/mfa/ops", data={"method": "totp",
                                                     "dryrun": "1"})
    assert r.status_code == 200
    assert show_user[-1] == ("mfa/batch", {"method": "totp",
                                           "usergroup": "ops", "dryrun": "1"})
    client.post("/ajax/usergroup/mfa/ops", data={"method": "choice"})
    assert show_user[-1][1]["dryrun"] == ""

    login(client, "mgr")
    assert client.post("/ajax/usergroup/mfa/ops",
                       data={"method": "none"}).status_code == 403


def test_phones(client, show_user, monkeypatch):
    login(client, "admin")
    # older passhportd, or no phone
    assert "phoneremove" not in client.get("/edit/user/alice").data.decode()
    monkeypatch.setitem(USER, "phones", [
        {"id": "main", "created": "2026-12-01"},
        {"id": "spare", "created": "2026-12-22"}])
    page = client.get("/edit/user/alice").data.decode()
    assert page.count('data-phone="') == 2 and "2026-12-22" in page
    client.post("/ajax/user/mfa/removephone/alice", data={"phone": "main"})
    assert show_user[-1] == ("mfa/totp/phone/remove",
                             {"name": "alice", "phone": "main"})
    monkeypatch.setitem(USER, "phones", USER["phones"][:1])
    assert 'data-phone="' not in client.get("/edit/user/alice").data.decode()
    login(client, "mgr")
    assert client.post("/ajax/user/mfa/removephone/alice").status_code == 403
