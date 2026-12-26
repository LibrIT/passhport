# -*-coding:Utf-8 -*-
"""Home pages (superadmin, user) and guides"""
import html
import json
import re

import pytest

import config
from app import requests_functions as rf
from test_security import api, client, login  # noqa: F401

ADMIN = {"days": 30, "live": 1, "connections": 5, "users": 4,
         "active_users": 2, "targets": 3, "used_targets": 1,
         "per_day": [["20261221", 0], ["20261222", 5]],
         "top_targets": [{"name": "root@web01", "count": 5,
                          "last": "20261222T093000"}],
         "new_users_days": 15,
         "new_users": [{"name": "<b>bob</b>", "date": "20261222T093000",
                        "target": "root@web01"}] +
                      [{"name": "new%d" % i, "date": "20261221T080000",
                        "target": ""} for i in range(12)],
         "recent": [{"start": "20261222T093000", "end": "", "user": "bob",
                     "target": "root@web01"}],
         "unused_days": 90, "inactive_days": 30,
         "inactive_users": [{"name": "<u>gone</u>", "days": 412}] +
                           [{"name": "u%d" % i, "days": 400 - i}
                            for i in range(33)] +
                           [{"name": "ghost", "days": None}],
         "targets_state": {"total": 300, "others": 1, "down": 30,
                           "unknown": 1, "unread": 0, "check": None,
                           "systems": [{"name": "<b>Debian</b> 13",
                                        "count": 269}]},
         "unused_targets": [], "expires_soon_days": 7,
         "expiring": [{"expires": "20261224T100000", "who_type": "usergroup",
                       "who": "audit", "what_type": "target",
                       "what": "root@web01"}],
         "without_mfa": 3, "mfa_expired": [],
         "single_key_admins": ["admin"],
         "superadmins": [{"name": "admin", "mfa_method": "fido2", "keys": 1,
                          "phones": None, "last": ""},
                         {"name": "<i>eve</i>", "mfa_method": "totp",
                          "keys": 2, "phones": 2,
                          "last": "20261222T093000"}]}
USER = {"accesses": [{"name": "root@web01", "hostname": "h", "comment": "",
                      "expires": "20261231T180000", "last": ""}],
        "recent": [], "mfa_method": "fido2", "mfa_state": "", "keys": 2}


@pytest.fixture
def paths(api, monkeypatch):
    """Dashboard calls sent to passhportd"""
    calls, get = [], rf.get

    def fake(path):
        if not path.startswith("api/dashboard/"):
            return get(path)
        if path.startswith("api/dashboard/superadmins/"):
            return json.dumps({"superadmins": ["admin"], "keys": 2})
        calls.append(path)
        return json.dumps(ADMIN if path.startswith("api/dashboard/admin")
                          else USER)
    monkeypatch.setattr(rf, "get", fake)
    return calls


def page(client, user, url="/"):
    login(client, user)
    r = client.get(url)
    assert r.status_code == 200
    return r.data.decode()


def test_admin_home(client, paths):
    text = page(client, "admin")
    assert paths == ["api/dashboard/admin?days=30"]
    assert "Most used targets, last 30 days" in text and "2026-12-24 10:00" in text
    assert "and 5 more" in text
    assert "Not connected for more than 30 days: 35" in text
    assert "412 days" in text and "&lt;u&gt;gone" in text
    assert "Superadmins: 2" in text and "(you)" in text
    assert "&lt;i&gt;eve" in text and "phone (2)" in text
    assert "<b>bob</b>" not in text and "&lt;b&gt;bob" in text
    assert "First connection in the last 15 days: 13" in text and "new11" in text
    page(client, "admin", "/index?days=7")
    page(client, "admin", "/index?days=8;x")
    assert paths[1:] == ["api/dashboard/admin?days=7",
                         "api/dashboard/admin?days=30"]


@pytest.mark.parametrize("user", ["bob", "mgr"])
def test_users_only_get_their_own_figures(client, paths, user):
    text = page(client, user, "/index?days=90")
    assert paths == ["api/dashboard/user/" + user]
    assert "Servers you can access" in text and "2026-12-31 18:00" in text
    assert "Most used targets" not in text
    page(client, "admin", "/index?view=me")
    assert paths[-1] == "api/dashboard/user/admin"


def test_databases_only_with_their_module(client, paths, monkeypatch):
    monkeypatch.setattr(config, "DBP", False)
    assert "atabase" not in page(client, "bob")
    monkeypatch.setattr(config, "DBP", True)
    assert "Databases you can access" in page(client, "bob")


def test_no_answer_or_older_passhportd(client, api, monkeypatch):
    # the fake passhportd of test_security doesn't know api/dashboard
    for user in ("admin", "bob"):
        assert "figures are not available" in page(client, user)
    assert "passhport@localhost:TARGET//tmp/" in \
           html.unescape(page(client, "bob", "/guides"))


def commands(text):
    return [html.unescape(c) for c in re.findall(r"<pre>(.*?)</pre>", text,
                                                 re.S)]


def test_guides(client, paths, monkeypatch):
    cmds = commands(page(client, "bob", "/guides?target=root@web01"))
    assert "ssh -t passhport@localhost root@web01" in cmds
    assert "ssh root_web01" in cmds
    # only a target of the user is written in the commands
    text = page(client, "bob", "/guides?target=x;id")
    assert "x;id" not in text and "root@web01" in text

    monkeypatch.setattr(config, "SSH_HOSTNAME", "bastion.example.com")
    monkeypatch.setattr(config, "SSH_PORT", "2222")
    cmds = commands(page(client, "bob", "/guides"))
    assert "ssh -p 2222 passhport@bastion.example.com" in cmds
    for c in cmds:
        if "bastion.example.com" in c:
            assert ("-P 2222" if c.startswith("scp") else "-p 2222") in c


def test_guide_to_change_a_key(client, paths, monkeypatch):
    text = page(client, "bob", "/guides")
    assert "add-key" not in text and "Send this line to your" in text
    monkeypatch.setitem(USER, "self_service_keys", True)
    cmds = commands(page(client, "bob", "/guides"))
    assert "ssh -t passhport@localhost add-key" in cmds
    assert "ssh -t passhport@localhost rm-key" in cmds


def test_guides_need_a_login(client):
    assert client.get("/guides").status_code == 302


@pytest.mark.parametrize("method, state, wanted, unwanted", [
    ("none", "", "Ask your admin to set your account", "Reset MFA"),
    ("choice", "pending enrollment until x", "Your account is ready",
     "Reset MFA"),
    ("fido2", "", "one method at a time", "Reset MFA"),
    ("totp", "enrolled", "Reset MFA", "QR code with the application"),
    ("totp", "pending enrollment until x", "connect once and scan",
     "QR code with the application")])
def test_guide_of_the_phone(client, paths, monkeypatch, method, state, wanted,
                            unwanted):
    monkeypatch.setitem(USER, "mfa_method", method)
    monkeypatch.setitem(USER, "mfa_state", state)
    text = html.unescape(page(client, "bob", "/guides"))
    phone = text[text.index('id="phone"'):text.index('id="fido2"')]
    assert wanted in phone and unwanted not in phone


def test_admin_guide_gives_a_second_factor(client, paths):
    assert "MFA: user's choice" in page(client, "admin", "/guides/admin")


def test_targets_state(client, paths, monkeypatch):
    text = page(client, "admin")
    box = text[text.index('id="targetsstate"'):].split("</table>")[0]
    assert "Targets: <a" in box and ">300<" in box and ">10 %<" in box and ">90 %<" in box
    assert "&lt; 1 %" in box or "< 1 %" in box
    assert box.index("Unreachable") < box.index("&lt;b&gt;Debian")
    assert "/targets/system?name=%3Cb%3EDebian" in box
    assert "Not checked yet" not in box and "Check all the targets" in text
    monkeypatch.setitem(ADMIN["targets_state"], "check", {
        "running": True, "done": 12, "total": 300, "end": 0, "date": ""})
    assert "Check in progress: 12 out of 300" in page(client, "admin")
    monkeypatch.delitem(ADMIN, "targets_state") # older passhportd
    assert 'id="targetsstate"' not in page(client, "admin")


def test_targets_list(client, paths, monkeypatch):
    get, asked = rf.get, []
    data = {"check": None, "total": 10, "targets": [
        {"name": "root@x", "login": "root", "hostname": "<i>x</i>",
         "port": 2222, "system": "", "error": "Connection timed out",
         "since": "2026-12-01", "last": "20250102T100000"}]}

    def fake(path):
        if not path.startswith("api/targets/state/"):
            return get(path)
        asked.append(path)
        return json.dumps(data)
    monkeypatch.setattr(rf, "get", fake)
    login(client, "bob")
    assert client.get("/targets/down").location == "/"
    for url in ("check", "deletedown"):
        assert client.post("/ajax/targets/" + url).status_code == 403
    assert asked == []
    client.get("/logout")
    login(client, "admin")
    text = client.get("/targets/down").data.decode()
    assert "/edit/target/root%40x" in text and "<i>x" not in text
    assert ":2222" in text and "2025-01-02" in text and "2026-12-01" in text
    assert client.get("/targets/system?name=A+%26+B").status_code == 200
    assert asked[-1].endswith("system?name=A+%26+B")
    assert client.get("/targets/other").location == "/"
    assert 'id="selectall"' in text and 'value="root@x"' in text
    assert "more than half" not in text
    data["total"] = 4
    data["targets"] = data["targets"] * 3
    assert "more than half" in client.get("/targets/down").data.decode()
    assert 'id="selectall"' not in client.get("/targets/all").data.decode()
    data["targets"][0]["error"] = "=cmd|x"
    r = client.get("/targets/down?csv=1")
    assert "passhport-targets-" in r.headers["Content-Disposition"]
    assert r.data.decode("utf-8-sig").splitlines()[1] == \
        "root@x;root;<i>x</i>;2222;;2026-12-01;'=cmd|x;2025-01-02"
