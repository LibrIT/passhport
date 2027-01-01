# -*-coding:Utf-8 -*-
"""MFA in passhweb: method of a user, reset/unlock, usergroup batch
(passhportd replaced by the fake of test_expiration.py)"""

import pytest

import fake_v1
from test_expiration import api, client, login  # noqa: F401 (fixtures)

USER = dict(fake_v1.USER, mfa_method="totp",
            mfa_state="pending enrollment until <b>2026-12-24</b>")


@pytest.fixture
def show_user(api):
    for name in ("alice", "bob"):
        api.answers["users/" + name] = dict(USER, name=name)
    return api


def edit(client, name, **extra):
    data = {"name": name, "sshkey": "ssh-ed25519 AAAA", "comment": ""}
    data.update(extra)
    return client.post("/edit/user/" + name, data=data)


def test_page_shows_method_and_state(client, show_user):
    login(client, "admin")
    html = client.get("/edit/user/alice").data.decode()
    assert '<option selected value="totp">' in html
    assert "Pending enrollment until &lt;b&gt;" in html # escaped
    # Nothing to unlock nor to reset yet
    assert 'id="mfareset"' not in html and 'id="mfaunlock"' not in html
    assert "user_mfa.js" in html


@pytest.mark.parametrize("change, buttons", [
    ({"mfa_state": "enrolled", "phones": [{"id": "main", "created": "x"}]},
     ["mfareset"]),
    ({"mfa_state": "enrolled", "locked": True}, ["mfaunlock"]),
    ({"mfa_state": "enrolled, locked until 2026-12-24 10:00"}, ["mfaunlock"]),
    ({"mfa_state": "enrollment window expired (reset needed)"}, ["mfareset"]),
    ({"mfa_state": None, "mfa_method": "none"}, [])])
def test_only_the_useful_buttons(client, api, change, buttons):
    api.answers["users/bob"] = dict(dict(USER, name="bob"), **change)
    login(client, "admin")
    html = client.get("/edit/user/bob").data.decode()
    assert [b for b in ("mfareset", "mfaunlock")
            if 'id="%s"' % b in html] == buttons


def test_page_of_a_simple_user(client, show_user):
    login(client, "bob")
    html = client.get("/edit/user/bob").data.decode()
    assert 'name="mfa_method"' not in html and 'type="submit"' not in html
    assert 'id="mfareset"' not in html


def test_superadmin_sets_the_method(client, show_user):
    login(client, "admin")
    edit(client, "alice", mfa_method="choice")
    assert show_user[-1] == ("PATCH users/alice", {
        "name": "alice", "comment": "", "log_size_mb": None, "ends": None,
        "login_hours": None, "local": False,
        "mfa_method": "choice"})


def test_no_method_sent_when_empty(client, show_user):
    login(client, "admin")
    edit(client, "alice", mfa_method="")
    assert "mfa_method" not in show_user[-1][1]
    client.post("/edit/user", data={"name": "carol", "comment": "",
                                    "logfilesize": "0",
                                    "sshkey": "ssh-ed25519 AAAA"})
    assert show_user[-1] == ("POST users", {
        "name": "carol", "comment": "", "log_size_mb": 0, "ends": None,
        "login_hours": None, "local": False,
        "ssh_key": "ssh-ed25519 AAAA"})


def test_user_cannot_change_own_method(client, show_user):
    login(client, "bob")
    edit(client, "bob", mfa_method="none")
    assert show_user[-1] == ("PATCH users/bob", {"comment": ""})


def test_reset_and_unlock(client, show_user):
    login(client, "admin")
    for action, what in (("reset", "mfa"), ("unlock", "lock")):
        r = client.post("/ajax/user/mfa/" + action + "/alice")
        assert r.status_code == 200
        assert show_user[-1] == ("DELETE users/alice/" + what, None)
    assert client.post("/ajax/user/mfa/delete/alice").status_code == 403
    assert client.get("/ajax/user/mfa/reset/alice").status_code == 405


def test_reset_superadmin_only(client, show_user):
    login(client, "mgr")
    assert client.post("/ajax/user/mfa/reset/alice").status_code == 403
    assert show_user == []


def test_usergroup_batch(client, show_user):
    login(client, "admin")
    show_user.result = 200, {
        "changed": [{"name": "al", "from": "none"}], "unchanged": ["bob"],
        "no_security_key": [], "no_ssh_key": [], "warnings": []}
    r = client.post("/ajax/usergroup/mfa/ops", data={"method": "totp",
                                                     "dryrun": "1"})
    assert r.data.decode() == "DRY RUN, nothing changed:\n" + \
        "  al: none -> totp\nAlready totp: bob"
    assert show_user[-1] == ("PATCH users", {
        "mfa_method": "totp", "usergroup": "ops", "dry_run": True})
    client.post("/ajax/usergroup/mfa/ops", data={"method": "choice"})
    assert show_user[-1][1]["dry_run"] is False
    show_user.result = 422, {"error": "none found"}
    r = client.post("/ajax/usergroup/mfa/ops", data={"method": "totp"})
    assert r.status_code == 400 and r.data == b"ERROR: none found"

    login(client, "mgr")
    assert client.post("/ajax/usergroup/mfa/ops",
                       data={"method": "none"}).status_code == 403


def test_phones(client, show_user):
    login(client, "admin")
    assert "phoneremove" not in client.get("/edit/user/alice").data.decode()
    alice = show_user.answers["users/alice"]
    alice["phones"] = [{"id": "main", "created": "2026-12-01"},
                       {"id": "spare", "created": "2026-12-22"}]
    page = client.get("/edit/user/alice").data.decode()
    assert page.count('data-phone="') == 2 and "2026-12-22" in page
    client.post("/ajax/user/mfa/removephone/alice", data={"phone": "main"})
    assert show_user[-1] == ("DELETE users/alice/phones/main", None)
    # Never "DELETE users/alice/phones"
    assert client.post("/ajax/user/mfa/removephone/alice").status_code == 400
    alice["phones"] = alice["phones"][:1]
    assert 'data-phone="' not in client.get("/edit/user/alice").data.decode()
    login(client, "mgr")
    assert client.post("/ajax/user/mfa/removephone/alice").status_code == 403


@pytest.mark.parametrize("state, text", [
    ("pending enrollment until 2026-12-24 10:00", "Can connect"),
    ("enrolled", "Can connect"),
    ("enrolled, locked until 2026-12-24 10:00", "Can&#39;t connect now"),
    ("enrollment window expired (reset needed)", "Can&#39;t connect now")])
def test_can_they_connect(client, api, state, text):
    """At the top of the page only what blocks: the rest is in the overview"""
    api.answers["users/bob"] = dict(USER, name="bob", mfa_state=state)
    login(client, "admin")
    html = client.get("/edit/user/bob").data.decode()
    top = html.split('<p class="state ')[1].split("</p>")[0]
    assert text in top and "MFA pending" not in html
    assert top.startswith("ok" if text == "Can connect" else "no")
