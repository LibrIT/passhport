# -*-coding:Utf-8 -*-
"""Home pages (superadmin, user) and guides"""
import html
import json
import re

import pytest

import config
from app import requests_functions as rf
from test_security import api, client, login  # noqa: F401

WEEK = [[0] * 24 for _ in range(7)]
WEEK[1][9], WEEK[1][3], WEEK[6][12] = 3, 1, 1
ADMIN = {"days": 30, "live": 1, "connections": 5, "users": 4,
         "connections_before": 4, "per_hour": WEEK, "own_keys": 100,
         "key_errors": 0, "old_keys": [], "old_keys_age": "1 year",
         "live_sessions": [{"id": 9, "user": "<b>bob</b>", "open": True,
                            "target": "root@web01", "end": "",
                            "start": "20261222T093000"}],
         "top_users": [{"name": "bob", "count": 5,
                        "last": "20261222T093000"}],
         "active_users": 2, "targets": 3, "used_targets": 1,
         "per_day": [["20261221", 0], ["20261222", 5]],
         "top_targets": [{"name": "root@web01", "count": 5,
                          "last": "20261222T093000"}],
         "new_users_days": 15,
         "new_users": [{"name": "<b>bob</b>", "date": "20261222T093000",
                        "target": "root@web01"}] +
                      [{"name": "new%d" % i, "date": "20261221T080000",
                        "target": ""} for i in range(12)],
         "recent": [{"id": 9, "open": True,
                     "start": "20261222T093000", "end": "", "user": "bob",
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
        if not path.startswith("dashboard/"):
            return get(path)
        if path.startswith("dashboard/superadmins/"):
            return json.dumps({"superadmins": ["admin"], "keys": 2})
        calls.append(path)
        return json.dumps(ADMIN if path.startswith("dashboard/admin")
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
    assert paths == ["dashboard/admin?days=30"]
    assert "Last 30 days" in text and "2026-12-24 10:00" in text
    assert "&lt;b&gt;bob" in text and "<b>bob</b>" not in text
    assert "(you)" in text and "&lt;i&gt;eve" in text and "(2 phones)" in text
    assert "and 5 more" in text # new users
    assert "25% more than the 30 days before" in text
    assert "2 at night or on weekends" in text and 'data-tip="Tue 9:00: 3"' \
        in text
    # What needs somebody, the most serious first. Never a zero
    flags = re.findall(r'<a class="(\w*)" href="([^"]*)"><strong>(\d+)<', text)
    assert flags == [("no", "/list/target#down", "30"),
                     ("wait", "/guides/admin", "1"),
                     ("wait", "/list/user#nomfa", "3"),
                     ("wait", "#ending", "1"),
                     ("", "/list/user#unused", "35")]
    assert 'id="ending"' in text and 'id="oldkeys"' not in text
    page(client, "admin", "/index?days=7")
    page(client, "admin", "/index?days=8;x")
    assert paths[1:] == ["dashboard/admin?days=7",
                         "dashboard/admin?days=30"]


def test_nothing_to_look_at(client, paths, monkeypatch):
    for name in ("expiring", "inactive_users", "single_key_admins",
                 "live_sessions", "recent", "top_targets", "top_users"):
        monkeypatch.setitem(ADMIN, name, [])
    monkeypatch.setitem(ADMIN, "without_mfa", 0)
    monkeypatch.setitem(ADMIN, "connections_before", 0)
    monkeypatch.setitem(ADMIN, "per_hour", [[0] * 24] * 7)
    monkeypatch.setitem(ADMIN, "per_day", [["20261221", 0]])
    monkeypatch.setitem(ADMIN, "targets_state", {
        "total": 0, "others": 0, "down": 0, "unknown": 0, "unread": 0,
        "systems": [], "check": None})
    text = page(client, "admin")
    assert "Nothing needs you" in text and "days before" not in text


@pytest.mark.parametrize("user", ["bob", "mgr"])
def test_users_only_get_their_own_figures(client, paths, user):
    text = page(client, user, "/index?days=90")
    assert paths == ["dashboard/user/" + user]
    assert "Your servers" in text and "2026-12-31 18:00" in text
    assert "Most used targets" not in text and "root%40web01" in text
    page(client, "admin", "/index?view=me")
    assert paths[-1] == "dashboard/user/admin"


def test_databases_only_with_their_module(client, paths, monkeypatch):
    monkeypatch.setattr(config, "DBP", False)
    assert "atabase" not in page(client, "bob")
    monkeypatch.setattr(config, "DBP", True)
    assert "Databases you can access" in page(client, "bob")


def test_no_answer_or_older_passhportd(client, api, monkeypatch):
    # the fake passhportd of test_security doesn't know api/dashboard
    for user in ("admin", "bob"):
        assert "Not available: passhportd" in page(client, user)
    assert "passhport@localhost:TARGET//tmp/" in \
           html.unescape(page(client, "bob", "/guides"))


def commands(text):
    return [html.unescape(c) for c in re.findall(r"<pre>(.*?)</pre>", text,
                                                 re.S)]


def test_guides(client, paths, monkeypatch):
    cmds = commands(page(client, "bob", "/guides?target=root@web01"))
    assert "ssh -t passhport@localhost root@web01" in cmds
    assert "ssh root_web01" in cmds
    # Ready to copy without any configuration
    to = '-o "SetEnv=PASSHPORT_TARGET=root@web01"'
    assert "scp " + to + " passhport@localhost:/tmp/file.txt ." in cmds
    assert "scp file.txt root_web01:/tmp/" in cmds
    assert 'scp -O file.txt "passhport@localhost:root@web01//tmp/"' in cmds
    assert ('rsync -av --partial -e "ssh -o SetEnv=PASSHPORT_TARGET='
            'root@web01" folder/ passhport@localhost:/tmp/folder/') in cmds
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
    assert "passh-add-key" not in text and "Send this line to your" in text
    monkeypatch.setitem(USER, "self_service_keys", True)
    cmds = commands(page(client, "bob", "/guides"))
    assert "ssh -t passhport@localhost passh-add-key" in cmds
    assert "ssh -t passhport@localhost passh-rm-key" in cmds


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
    assert "<em>MFA of the users</em>" in page(client, "admin", "/guides/admin")


def test_systems(client, paths):
    text = page(client, "admin")
    box = text[text.index('id="systems"'):].split("</section>")[0]
    assert "&lt;b&gt;Debian" in box and "/targets/system?name=%3Cb%3EDebian" \
        in box
    assert ">269<" in box and ">31<" in box # 30 unreachable, 1 unknown
    # 30 of 300 are unreachable, 100 have their key
    assert ">90%</text>" in text and ">33%</text>" in text


def test_servers_of_a_user(client, paths, monkeypatch):
    server = USER["accesses"][0]
    assert "data-search" not in page(client, "bob")
    monkeypatch.setitem(USER, "accesses", [
        dict(server, name="s%02d" % i, type="ssh",
             last="202612%02dT100000" % i if i in (3, 5) else "")
        for i in range(12)])
    monkeypatch.setattr(config, "WEB_SSH", True)
    text = page(client, "bob")
    # The last ones used, then all of them
    first = re.findall(r"<strong>(s\d\d)</strong>", text)
    assert first == ["s05", "s03"] and "data-search" in text
    assert text.count(">Connect</a>") == 14


def test_targets_list(client, paths, monkeypatch):
    get, asked = rf.get, []
    data = {"check": None, "total": 10, "targets": [
        {"name": "root@x", "login": "root", "hostname": "<i>x</i>",
         "port": 2222, "system": "", "error": "Connection timed out",
         "since": "2026-12-01", "last": "20250102T100000"}]}

    def fake(path):
        if not path.startswith("targets/state/"):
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


def test_guide_of_the_ai(client, paths, monkeypatch):
    """Only for those who can ask, and with what the AI can read"""
    def both(name):
        return html.unescape(page(client, name, "/guides") +
                             page(client, name, "/guides/admin"))
    assert "#ai" not in both("admin") and "chatbot" not in both("admin")
    monkeypatch.setattr(config, "MCP_KEY_HASH", "x")
    assert "#ai" not in page(client, "bob", "/guides")
    text = both("admin")
    assert 'id="ai"' in text and "http://localhost/mcp" in text
    assert "Only the superadmins can ask" in text
    assert "reverse proxies" not in text and "the sessions, with" not in text
    monkeypatch.setattr(config, "MCP_USERS", True)
    monkeypatch.setattr(config, "MCP_SESSIONS", True)
    text = page(client, "bob", "/guides")
    assert "Write a short report" in text and "about yourself" in text
    assert "reverse proxies" not in text and "/guides/admin" not in text
    text = both("admin")
    assert "reverse proxies" in text and "Every user can ask" in text
    assert "with the passwords" in text
