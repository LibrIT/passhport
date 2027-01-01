# -*-coding:Utf-8 -*-
"""API v1"""
import json
import random
import re
from datetime import datetime
from pathlib import Path

import pytest

import config
from app import app as flask_app, db
from app.models_mod.logentry import Logentry
from app.models_mod.passentry import Passentry
from app.models_mod.target import Target
from app.models_mod.user import User
from app.views_mod import utilities, v1 as v1_views

from .test_apitoken import REMOTE, bearer, token_auth  # noqa: F401
from .test_sessions import connect  # noqa: F401

V1 = "/api/v1/"


@pytest.fixture
def api(client):
    """api("GET", "users") -> (status, JSON)"""
    def call(method, path, data=None, **more):
        if data is not None:
            more["json"] = data
        r = client.open(V1 + path, method=method, **more)
        if r.status_code == 204:
            assert r.data == b""
            return 204, None
        assert r.content_type == "application/json", r.data
        return r.status_code, r.json
    return call


@pytest.fixture
def mails(monkeypatch):
    sent = []
    monkeypatch.setattr(config, "NOTIF_LOG_TYPE", "email")
    monkeypatch.setattr(config, "NOTIF_TO", "admin@x.org")
    monkeypatch.setattr(utilities, "send_email",
                        lambda message, subject, to: sent.append(message))
    return sent


@pytest.fixture
def some(api, key):
    """bob, web01, and one group of each"""
    assert api("POST", "users", {"name": "bob", "ssh_key": key()})[0] == 201
    assert api("POST", "targets", {"name": "root@web01",
                                   "hostname": "web01.lan"})[0] == 201
    for kind in ("usergroups", "targetgroups"):
        assert api("POST", kind, {"name": "team"})[0] == 201


def names(answer):
    return [i["name"] for i in answer[1]["items"]]


# Users -----------------------------------------------------------------------
def test_user(api, key, authorized_keys):
    k = key()
    status, bob = api("POST", "users", {
        "name": "bob@x.org", "ssh_key": k, "comment": "it's <b>\n2",
        "superadmin": True, "mfa_method": "choice"})
    assert status == 201 and bob["superadmin"] is True
    assert bob["comment"] == "it's <b>\n2" and bob["mfa_method"] == "choice"
    assert bob["ssh_keys"][0]["type"] == "ssh-ed25519"
    assert k.split()[1] in authorized_keys()
    assert api("GET", "users/bob@x.org") == (200, bob)
    assert api("GET", "users")[1] == {"items": [bob]}

    status, bob = api("PATCH", "users/bob@x.org", {
        "name": "rob", "comment": "", "superadmin": False,
        "mfa_method": "none"})
    assert status == 200 and bob["name"] == "rob" and bob["comment"] == ""
    assert not bob["superadmin"] and bob["mfa_method"] == "none"
    assert ' rob"' in authorized_keys() and "bob@x" not in authorized_keys()
    # What is not given doesn't change
    api("PATCH", "users/rob", {"comment": "c"})
    assert api("PATCH", "users/rob", {})[1]["comment"] == "c"

    assert api("DELETE", "users/rob") == (204, None)
    assert authorized_keys() == "" and api("GET", "users/rob")[0] == 404
    assert api("DELETE", "users/rob")[0] == 404


def test_user_refused(api, key, some, authorized_keys):
    before, k = authorized_keys(), key()
    for data, expected in (
            ({}, 422), ({"name": "al"}, 422), ({"ssh_key": k}, 422),
            ({"name": "bob", "ssh_key": k}, 409),
            ({"name": "a b", "ssh_key": k}, 422),
            ({"name": "..", "ssh_key": k}, 422),
            ({"name": "a;id", "ssh_key": k}, 422),
            ({"name": "al", "ssh_key": "x"}, 422),
            ({"name": "al", "ssh_key": k + "\nssh-rsa A"}, 422),
            ({"name": "al", "ssh_key": k, "mfa_method": "x"}, 422),
            ({"name": "al", "ssh_key": k, "superadmin": "yes"}, 422),
            ({"name": "al", "ssh_key": k, "admin": True}, 422),
            ({"name": "a" * 200, "ssh_key": k}, 422),
            ({"name": "al", "ssh_key": k, "web_only": True}, 422)):
        status, answer = api("POST", "users", data)
        assert status == expected and answer["error"], data
    assert "use: name, comment" in api("PATCH", "users/bob", {"x": 1}
                                       )[1]["error"]
    # Nothing is written, even partly
    assert api("PATCH", "users/bob", {"mfa_method": "fido2",
                                      "superadmin": True})[0] == 422
    assert not User.query.one().superadmin and authorized_keys() == before


def test_web_only(api, authorized_keys):
    status, u = api("POST", "users", {"name": "al", "web_only": True})
    assert status == 201 and u["ssh_keys"] == [] and authorized_keys() == ""
    assert u["mfa_method"] == "choice"


def test_keys(api, key, some, authorized_keys):
    first = api("GET", "users/bob/keys")[1]["items"][0]["id"]
    k = key()
    status, added = api("POST", "users/bob/keys", {"ssh_key": k,
                                                   "comment": "laptop"})
    assert status == 201 and added["comment"] == "laptop"
    assert api("POST", "users/bob/keys", {"ssh_key": k})[0] == 409
    assert k.split()[1] in authorized_keys()
    assert api("DELETE", "users/bob/keys/" + first)[0] == 204
    assert api("DELETE", "users/bob/keys/" + first)[0] == 404
    # The last one stays
    status, answer = api("DELETE", "users/bob/keys/" + added["id"])
    assert status == 422 and "last" in answer["error"]
    # Always usable in an address
    for _ in range(30):
        assert re.fullmatch(r"[\w-]{43}", api(
            "POST", "users/bob/keys", {"ssh_key": key()})[1]["id"])


def test_log_size(api, some, key):
    assert api("GET", "users/bob")[1]["log_size_mb"] is None
    for size in (0, 50, None):
        assert api("PATCH", "users/bob", {"log_size_mb": size})[1][
            "log_size_mb"] == size
        assert api("PATCH", "users/bob", {"comment": "x"})[1][
            "log_size_mb"] == size
    for size in (-1, "5", 70000, True):
        assert api("PATCH", "users/bob", {"log_size_mb": size})[0] == 422
    assert api("PATCH", "users/bob", {"comment": None})[0] == 422
    assert api("POST", "users", {"name": "al", "ssh_key": key(),
                                 "log_size_mb": 7})[1]["log_size_mb"] == 7


def test_no_limit_is_never_cut(client, api, connect, monkeypatch):
    """log_size_mb 0: the text "0" was read as a limit of 0 MB"""
    from app import views
    connect("alice", "web", "20261220T101500")
    cut = []
    monkeypatch.setattr(views, "sshdisconnect", cut.append)
    for size, expected in ((0, 0), (1, 0), (None, 0)):
        api("PATCH", "users/alice", {"log_size_mb": size})
        client.get("/connection/ssh/current/killbiglog")
        assert len(cut) == expected, size


def test_manager(api, some):
    assert api("GET", "users/bob")[1]["manager_of"] == []
    api("PUT", "usergroups/team/managers/bob")
    assert api("GET", "users/bob")[1]["manager_of"] == ["team"]


def test_deletion_first_shown(api, some):
    api("PUT", "targets/root@web01/users/bob")
    for path in ("users/bob", "targets/root@web01"):
        answer = api("DELETE", path + "?dry_run=true")
        assert answer[0] == 200 and answer[1]["attached"][0].startswith("1 ")
        assert api("GET", path)[0] == 200
        assert api("DELETE", path + "?dry_run=1")[0] == 422
        assert api("GET", path)[0] == 200


def test_only_passhweb(api, some):
    """The last key can be removed, if it is asked"""
    path = "users/bob/keys/" + api("GET", "users/bob/keys")[1]["items"][0][
        "id"]
    assert api("DELETE", path)[0] == 422
    assert api("DELETE", path + "?web_only=true")[0] == 204
    assert api("GET", "users/bob")[1]["ssh_keys"] == []


def test_phones_and_browser_keys(api, some):
    assert api("DELETE", "users/bob/phones/main")[0] == 422 # none
    assert api("DELETE", "users/bob/phones/x")[0] == 404
    assert api("DELETE", "users/bob/browser_keys/1")[0] == 422


def test_change_the_key(api, key, some, authorized_keys):
    """The first one is replaced"""
    k, taken = key(), key()
    api("POST", "users", {"name": "al", "ssh_key": taken})
    old = api("GET", "users/bob")[1]["ssh_keys"][0]["ssh_key"]
    assert api("PATCH", "users/bob", {"ssh_key": taken})[0] == 409
    assert api("PATCH", "users/bob", {"ssh_key": "x"})[0] == 422
    assert api("PATCH", "users/bob", {"ssh_key": k})[1]["ssh_keys"][0][
        "ssh_key"] == k
    assert k.split()[1] in authorized_keys()
    assert old.split()[1] not in authorized_keys()
    # The same one again
    assert api("PATCH", "users/bob", {"ssh_key": k})[0] == 200


def test_search(api, some):
    api("POST", "targets", {"name": "db", "hostname": "web"})
    assert names(api("GET", "targets?search=WEB")) == ["root@web01"]
    assert names(api("GET", "usergroups?search=x")) == []
    assert api("GET", "users?name=bob")[0] == 422


def test_several_users(api, some, key, mails, authorized_keys):
    api("POST", "users", {"name": "al", "ssh_key": key()})
    api("PUT", "usergroups/team/users/bob")
    ask = {"mfa_method": "totp", "usergroup": "team", "dry_run": True}
    expected = {"changed": [{"name": "bob", "from": "none"}], "unchanged": [],
                "no_security_key": [], "no_ssh_key": [], "warnings": []}
    assert api("PATCH", "users", ask) == (200, expected)
    assert api("GET", "users/bob")[1]["mfa_method"] == "none"
    del mails[:]
    del ask["dry_run"]
    assert api("PATCH", "users", ask) == (200, expected)
    assert api("GET", "users/bob")[1]["mfa_method"] == "totp"
    assert len(mails) == 1
    assert api("PATCH", "users", {"mfa_method": "totp",
                                  "names": ["al", "bob"]})[1][
        "unchanged"] == ["bob"]
    for data, status in (({"mfa_method": "totp"}, 422), ({}, 422),
                         ({"mfa_method": "x", "names": ["al"]}, 422),
                         ({"mfa_method": "totp", "names": [1]}, 422),
                         ({"mfa_method": "totp", "names": "al"}, 422),
                         ({"mfa_method": "totp", "names": ["no"]}, 404),
                         ({"mfa_method": "totp", "usergroup": "no"}, 404)):
        assert api("PATCH", "users", data)[0] == status, data


def test_through_the_groups(api, some):
    for kind, member in (("usergroups", "users/bob"),
                         ("targetgroups", "targets/root@web01")):
        api("POST", kind, {"name": "top"})
        api("PUT", kind + "/team/" + member)
        api("PUT", kind + "/top/" + kind + "/team")
        what = member.split("/")[0]
        assert names(api("GET", kind + "/top/" + what)) == []
        assert names(api("GET", kind + "/top/" + what + "?all=true")) == [
            member.split("/")[1]]
        assert api("GET", member + "/memberof")[1][kind] == ["team"]
        assert api("GET", member + "/memberof?all=true")[1][kind] == [
            "team", "top"]
        assert api("GET", kind + "/team/memberof")[1][kind] == ["top"]
    api("PUT", "targets/root@web01/usergroups/top")
    assert api("GET", "usergroups/top/memberof")[1] == {
        "targets": ["root@web01"], "usergroups": [], "targetgroups": []}
    assert api("GET", "usergroups/team/access")[1] == {
        "items": [{"target": "root@web01"}]}
    assert api("GET", "usergroups/top/users?all=yes")[0] == 422
    assert api("GET", "usergroups/top/managers?all=true")[0] == 422


# Targets ---------------------------------------------------------------------
def test_target(api):
    status, t = api("POST", "targets", {"name": "db", "hostname": "db.lan",
                                        "type": "postgresql"})
    assert status == 201 and t == {
        "name": "db", "hostname": "db.lan", "type": "postgresql",
        "login": "root", "port": 5432, "ssh_options": "", "comment": "",
        "change_password": False, "change_key": True,
        "ssh_key": "key of the bastion", "password_set": False,
        "session_hours": int(config.DB_SESSIONS_TO), "system": None,
        "system_read": None, "unreachable_since": None,
        "unreachable_reason": None}
    Target.query.update({"down_since": datetime(2026, 1, 2), "os_name": "x"})
    db.session.commit()
    t = api("GET", "targets/db")[1]
    assert t["unreachable_since"] == "2026-01-02T00:00:00"
    t = api("PATCH", "targets/db", {"port": 22, "session_hours": 3,
                                    "comment": "c"})[1]
    assert (t["port"], t["session_hours"], t["comment"]) == (22, 3, "c")
    assert t["unreachable_since"] is None and t["system"] == "x"
    t = api("PATCH", "targets/db", {"hostname": "new", "name": "db2"})[1]
    assert t["system"] is None and t["name"] == "db2"
    assert api("DELETE", "targets/db2")[0] == 204
    assert api("GET", "targets")[1] == {"items": []}


def test_target_refused(api, some):
    good = {"name": "a", "hostname": "h"}
    for data in ({"name": "a"}, dict(good, port="22"), dict(good, port=0),
                 dict(good, port=True), dict(good, type="telnet"),
                 dict(good, hostname="-oProxyCommand=x"),
                 dict(good, login="a b"), dict(good, name="a/b"),
                 dict(good, name="a b"), dict(good, name="-a"),
                 dict(good, comment=None), dict(good, session_hours=0),
                 dict(good, system="x")):
        assert api("POST", "targets", data)[0] == 422, data
    assert api("POST", "targets", dict(good, name="root@web01"))[0] == 409
    assert api("PATCH", "targets/none", {"port": 1})[0] == 404
    assert Target.query.count() == 1


# Groups, members, accesses ---------------------------------------------------
def test_groups(api, some):
    for kind in ("usergroups", "targetgroups"):
        assert api("POST", kind, {"name": "team"})[0] == 409
        assert api("PATCH", kind + "/team", {"name": "The team",
                                             "comment": "c"}) == (
            200, {"name": "The team", "comment": "c"})
        assert api("GET", kind + "/The%20team")[1]["comment"] == "c"
        assert api("DELETE", kind + "/The team")[0] == 204
        assert api("GET", kind)[1] == {"items": []}


@pytest.mark.parametrize("where, member", [
    ("targets/root@web01/users", "bob"),
    ("targets/root@web01/usergroups", "team"),
    ("targetgroups/team/users", "bob"),
    ("targetgroups/team/usergroups", "team")])
def test_access(api, some, mails, where, member):
    path = where + "/" + member
    assert api("PUT", path, {"expires": "2027-03-31T18:00"}) == (
        200, {"name": member, "expires": "2027-03-31T18:00:00"})
    assert member + " added to" in mails[-1] and "2027-03-31" in mails[-1]
    # Again: the same, and the date stays without a new one
    assert api("PUT", path)[1]["expires"] == "2027-03-31T18:00:00"
    assert len(mails) == 1
    assert api("GET", where)[1] == {"items": [
        {"name": member, "comment": "", "expires": "2027-03-31T18:00:00"}]}
    assert api("PUT", path, {"expires": None})[1]["expires"] is None
    assert len(mails) == 2
    for wrong in ("tomorrow", "", "2027-02-30", 5, "2027-03-31T18:00Z"):
        assert api("PUT", path, {"expires": wrong})[0] == 422
    assert api("PUT", where + "/nobody")[0] == 404
    assert api("DELETE", path)[0] == 204
    assert "removed from" in mails[-1]
    assert api("DELETE", path)[0] == 404
    assert api("GET", where)[1] == {"items": []}


@pytest.mark.parametrize("where, member", [
    ("usergroups/team/users", "bob"), ("usergroups/team/managers", "bob"),
    ("targetgroups/team/targets", "root@web01"),
    ("usergroups/team/usergroups", "other"),
    ("targetgroups/team/targetgroups", "other")])
def test_members(api, some, mails, where, member):
    for kind in ("usergroups", "targetgroups"):
        api("POST", kind, {"name": "other"})
    for _ in range(2):
        assert api("PUT", where + "/" + member) == (200, {"name": member})
    assert len(mails) == 1 and names(api("GET", where)) == [member]
    assert api("PUT", where + "/" + member, {"expires": None})[0] == 422
    assert api("DELETE", where + "/" + member)[0] == 204
    assert api("DELETE", where + "/" + member)[0] == 404
    assert names(api("GET", where)) == [] and len(mails) == 2


def test_wrong_members(api, some):
    assert api("PUT", "usergroups/team/usergroups/team")[0] == 422
    for path in ("usergroups/team/targets/root@web01",
                 "targets/root@web01/targets/root@web01",
                 "targets/root@web01/managers/bob", "nothing", "users/a/b/c"):
        assert api("PUT", path)[0] in (404, 405)


def test_access_of_a_user(api, some):
    api("PUT", "usergroups/team/users/bob")
    api("PUT", "targets/root@web01/usergroups/team",
        {"expires": "2099-01-01"})
    assert api("GET", "users/bob/access")[1] == {"items": [
        {"target": "root@web01", "type": "ssh", "hostname": "web01.lan",
         "expires": "2099-01-01T00:00:00",
         "through": [{"usergroup": "team", "targetgroup": None}]}]}
    api("PUT", "targets/root@web01/users/bob")
    assert {"usergroup": None, "targetgroup": None} in \
        api("GET", "users/bob/access")[1]["items"][0]["through"]
    api("DELETE", "targets/root@web01/users/bob")
    api("PUT", "targets/root@web01/usergroups/team",
        {"expires": "2020-01-01"})
    assert api("GET", "users/bob/access")[1] == {"items": []}


def test_access_of_a_target(api, some):
    path = "targets/root@web01/access"
    assert api("GET", path)[1] == {"items": []}
    api("PUT", "usergroups/team/users/bob")
    api("PUT", "targetgroups/team/targets/root@web01")
    api("PUT", "targetgroups/team/usergroups/team", {"expires": "2099-01-01"})
    found = {"user": "bob", "comment": "", "expires": "2099-01-01T00:00:00",
             "through": [{"usergroup": "team", "targetgroup": "team"}]}
    assert api("GET", path)[1] == {"items": [found]}
    # Never after the end of the account
    api("PATCH", "users/bob", {"ends": "2098-01-01"})
    found["expires"] = "2098-01-01T00:00:00"
    assert api("GET", path)[1] == {"items": [found]}
    api("PATCH", "users/bob", {"ends": "2020-01-01"})
    assert api("GET", path)[1] == {"items": []}


def test_same_accesses_from_both_sides(api, client, key):
    """Random groups, in each other: a user reaches a target if and only if
       this target gives this user, by the same ways and until the same end"""
    chance = random.Random(4)
    kinds = {"users": 7, "targets": 7, "usergroups": 6, "targetgroups": 6}
    made = {kind: [kind[:-1] + str(i) for i in range(n)]
            for kind, n in kinds.items()}
    for kind in made:
        for name in made[kind]:
            data = {"users": {"ssh_key": key()}, "targets": {"hostname": "h"}
                    } if kind in ("users", "targets") else {}
            assert api("POST", kind, dict(data.get(kind, {}), name=name)
                       )[0] == 201
    api("PATCH", "users/user1", {"ends": "2098-01-01"})
    api("PATCH", "users/user2", {"ends": "2020-01-01"})
    for group, member, number in (
            ("targets", "users", 8), ("targets", "usergroups", 6),
            ("targetgroups", "users", 6), ("targetgroups", "usergroups", 7),
            ("targetgroups", "targets", 9), ("usergroups", "users", 10),
            ("usergroups", "usergroups", 6),
            ("targetgroups", "targetgroups", 6)):
        for _ in range(number):
            end = chance.choice([None, "2020-01-01", "2097-01-01",
                                 "2099-01-01"])
            api("PUT", "%s/%s/%s/%s" % (
                group, chance.choice(made[group]), member,
                chance.choice(made[member])), {"expires": end} if
                group.startswith("target") and member.startswith("user")
                else None)

    def lines(kind, other):
        return {(n, a[other], a["expires"], tuple(sorted(
                    (t["usergroup"] or "", t["targetgroup"] or "")
                    for t in a["through"])))
                for n in made[kind]
                for a in api("GET", kind + "/" + n + "/access")[1]["items"]}
    users = {(t, u, end, ways) for u, t, end, ways in lines("users", "target")}
    found = lines("targets", "user")
    assert users == found and len(users) > 10
    # The list of all the targets counts the same ones
    listed = client.get("/internal/targets/overview").get_json()["items"]
    assert [t["name"] for t in listed] == made["targets"]
    for t in listed:
        mine = [line for line in found if line[0] == t["name"]]
        assert t["users"] == len(mine)
        for i, kind in enumerate(("usergroups", "targetgroups")):
            used = {way[i] for line in mine for way in line[3]} - {""}
            where = {"usergroups": "targets/%s/usergroups" % t["name"],
                     "targetgroups": "targets/%s/memberof" % t["name"]}[kind]
            attached = api("GET", where)[1]
            attached = names((200, attached)) if i == 0 else \
                attached["targetgroups"]
            assert set(t[kind]) == used | set(attached)


    listed = client.get("/internal/users/overview").get_json()["items"]
    for u in listed:
        mine = [line for line in users if line[1] == u["name"]]
        assert u["targets"] == len(mine)
        attached = api("GET", "users/%s/memberof" % u["name"])[1]
        assert set(u["usergroups"]) == set(attached["usergroups"]) | {
            way[0] for line in mine for way in line[3]} - {""}
        assert u["targetgroups"] == len(attached["targetgroups"])


    # The page of a group: what its members reach, who reaches its targets
    def page(kind, name):
        found = client.get("/internal/%s/overview/%s" % (kind, name)
                           ).get_json()
        return {what: {l["name"] for l in found[what] if not l.get("out")}
                for what in ("users", "targets")}, found
    reach = {(line[1], line[0]) for line in found}
    for name in made["usergroups"]:
        shown, whole = page("usergroup", name)
        assert shown["users"] == set(names(api(
            "GET", "usergroups/%s/users?all=true" % name))) - {"user2"}
        assert shown["targets"] == {i["target"] for i in api(
            "GET", "usergroups/%s/access" % name)[1]["items"]
            if any(l["name"] == i["target"] and not l.get("out")
                   for l in whole["targets"])}
        assert {(u, t) for u in shown["users"] for t in shown["targets"]
                } <= reach
        for l in whole["groups"]:
            used = [w for w in whole[l["what"]] if not w.get("out") and any(
                t[l["kind"]] == l["name"] for t in w["through"])]
            assert l["count"] == len(used)
    for name in made["targetgroups"]:
        shown, whole = page("targetgroup", name)
        assert shown["targets"] == set(names(api(
            "GET", "targetgroups/%s/targets?all=true" % name)))
        assert {(u, t) for u in shown["users"] for t in shown["targets"]
                } <= reach
    # Every access is explained by a page: its own, or the one of a group
    pages = [page(kind[:-1], name)[0] for kind in
             ("usergroups", "targetgroups") for name in made[kind]]
    for user, target in reach:
        assert any(user in p["users"] and target in p["targets"]
                   for p in pages) or user in names(
            api("GET", "targets/%s/users" % target))
    for kind in ("usergroup", "targetgroup"):
        for g in client.get("/internal/%ss/overview" % kind
                            ).get_json()["items"]:
            shown, whole = page(kind, g["name"])
            assert (g["users"], g["targets"], g["groups"]) == (
                len(shown["users"]), len(shown["targets"]),
                len(whole["groups"]))


def test_page_of_a_group(api, client, some):
    def page(kind):
        return client.get("/internal/%s/overview/team" % kind).get_json()
    api("PUT", "usergroups/team/managers/bob")
    api("POST", "usergroups", {"name": "sub"})
    api("PUT", "usergroups/sub/users/bob")
    api("PUT", "usergroups/team/usergroups/sub")
    api("PUT", "targetgroups/team/targets/root@web01")
    api("PUT", "targetgroups/team/usergroups/team", {"expires": "2099-01-01"})
    found = page("usergroup")
    user, = found["users"]
    assert user["through"] == [{"usergroup": "sub", "targetgroup": None}]
    assert not user["own"] and user["mfa"] == "none"
    assert found["targets"][0]["expires"] == "2099-01-01T00:00:00"
    assert found["managers"] == [{"name": "bob", "comment": ""}]
    assert [(g["kind"], g["where"], g["own"], g["what"], g["count"])
            for g in found["groups"]] == [
        ("usergroup", "in", True, "users", 1),
        ("targetgroup", "access", True, "targets", 1)]
    user, = page("targetgroup")["users"]
    assert user["through"] == [{"usergroup": "team", "targetgroup": None}]
    # Ended: still in the page, to be removed or changed
    api("PUT", "targetgroups/team/usergroups/team", {"expires": "2020-01-01"})
    api("PUT", "targetgroups/team/users/bob", {"expires": "2020-01-01"})
    found = page("targetgroup")
    assert found["users"][0]["out"] == "access ended"
    assert found["groups"][0]["out"] and not page("usergroup")["targets"]
    assert client.get("/internal/usergroup/overview/none").get_json() == {}


def test_links_to_deleted_groups(api, client, some):
    """SQLite could leave some: they don't break the lists"""
    api("PUT", "usergroups/team/users/bob")
    api("PUT", "targets/root@web01/usergroups/team")
    for sql in ("insert into group_of_group (container_id, subgroup_id) "
                "select id, 99 from usergroup",
                "insert into group_of_group (container_id, subgroup_id) "
                "select 98, id from usergroup",
                "insert into tgroup_group (targetgroup_id, group_id) "
                "select 97, id from usergroup",
                "insert into tgroup_group (targetgroup_id, group_id) "
                "select id, 96 from targetgroup",
                "insert into target_user (target_id, user_id) "
                "select id, 95 from target"):
        db.session.execute(db.text(sql))
    db.session.commit()
    for kind in "usergroup", "targetgroup":
        lists = client.get("/internal/%ss/overview" % kind)
        assert lists.status_code == 200 and lists.json["items"]
        assert client.get("/internal/%s/overview/team" % kind).json["groups"] \
            is not None
    found = {t["name"]: t["users"] for t in
             client.get("/internal/targets/overview").json["items"]}
    assert found["root@web01"] == 1


def test_overview_of_the_targets(api, client, some, connect, monkeypatch):
    from app import views
    monkeypatch.setattr(views, "is_pid_running", lambda pid: True)
    api("PUT", "targets/root@web01/users/bob")
    number = connect("alice", "web", "20261221T101500")
    found = {t["name"]: t for t in client.get("/internal/targets/overview"
                                              ).get_json()["items"]}
    assert found["root@web01"]["users"] == 1
    assert found["root@web01"]["last"] == "" and not found["root@web01"]["open"]
    assert found["web"]["open"] == 1 and found["web"]["users"] == 0
    assert found["web"]["last"] == "20261221T101500"
    found = {u["name"]: u for u in client.get("/internal/users/overview"
                                              ).get_json()["items"]}
    assert found["bob"]["targets"] == 1 and found["alice"]["open"] == 1
    assert found["alice"]["last"] == "20261221T101500"
    assert found["bob"]["ssh_keys"] and found["bob"]["last"] == ""
    db.session.get(Logentry, number).endsessiondate = "20261221T111500"
    db.session.commit()
    assert client.get("/internal/targets/overview").get_json()["items"][-1][
        "open"] == 0


# Connections -----------------------------------------------------------------
def test_connections(api, client, connect):
    connect("alice", "web", "20261220T101500")
    number = connect("alice", "web", "20261221T101500")
    db.session.get(Logentry, number).endsessiondate = "20261221T111500"
    db.session.commit()
    status, found = api("GET", "connections")
    assert status == 200 and found["page"] == 1 and not found["more"]
    first = found["items"][0]
    assert (first["user"], first["target"], first["start"], first["end"],
            first["open"]) == ("alice", "web", "2026-12-21T10:15:00",
                               "2026-12-21T11:15:00", False)
    assert len(api("GET", "connections?open=true")[1]["items"]) == 1
    assert len(api("GET", "connections?open=false")[1]["items"]) == 1
    assert len(api("GET", "connections?to=2026-12-20")[1]["items"]) == 1
    assert api("GET", "connections?user=nobody")[1]["items"] == []
    for wrong in ("from=yesterday", "page=0", "page=x", "open=1", "usr=x"):
        assert api("GET", "connections?" + wrong)[0] == 422


# The API itself --------------------------------------------------------------
def test_get_never_writes(app):
    """And nothing else than GET is needed to read"""
    from app.views_mod import v1
    rules = [r for r in app.url_map.iter_rules()
             if r.rule.startswith("/api/v1")]
    assert len(rules) > 20
    source = Path(v1.__file__).read_text(encoding="utf8")
    for part in source.split("\n@v1.route(")[1:]:
        if "methods=" not in part.split("\ndef ")[0]:
            view = part.split("\ndef ")[1]
            assert not re.search(r"commit\(|\.delete\(|checked\(", view), view


def test_errors(api, client, some):
    assert api("GET", "nothing")[0] == 404
    assert api("DELETE", "users")[0] == 405
    r = client.post(V1 + "users", data={"name": "x"}) # HTML form
    assert r.status_code == 415 and r.json["error"]
    for text, status in (("{", 400), ("[]", 400), ('"x"', 400)):
        r = client.post(V1 + "users", data=text,
                        content_type="application/json")
        assert r.status_code == status and r.json["error"]


def test_log_and_author(api, some, mails, caplog, monkeypatch):
    api("PUT", "usergroups/team/users/bob", headers={"X-Author": "al%C3%A9"})
    assert "API PUT /api/v1/usergroups/team/users/bob by al\u00e9 -> 200" \
        in caplog.text
    assert "Modification made by al\u00e9." in mails[-1]


def test_tokens(api, client, some, token_auth):
    api("PATCH", "users/bob", {"superadmin": True})

    def token(**data):
        return json.loads(client.post("/internal/apitoken/create", data=dict(
            data, name="bob")).data)["token"]
    remote = {"environ_base": REMOTE}
    assert api("GET", "users", **remote)[0] == 401
    write = dict(remote, headers=dict(bearer(token()), **{"X-Author": "eve"}))
    read = dict(remote, headers=bearer(token(readonly="1")))
    assert api("POST", "usergroups", {"name": "new"}, **write)[0] == 201
    assert "new" in names(api("GET", "usergroups", **read))
    for method, path in (("POST", "usergroups"), ("PATCH", "users/bob"),
                         ("PUT", "usergroups/new/users/bob"),
                         ("DELETE", "usergroups/new")):
        status, answer = api(method, path, {}, **read)
        assert status == 403 and "only read" in answer["error"]
    # The internal part is closed to every token
    for path in ("/internal/user/generate/authorized_keys",
                 "/internal/apitoken/list/bob", "/internal/mfa/status/bob"):
        for given in (read, write):
            assert client.get(path, **given).status_code == 403
    assert User.query.one().superadmin
    assert "(read only)" in client.get("/internal/apitoken/list/bob").data.decode()


def test_passwords(api, client, some, token_auth):
    """Never for a token which only reads"""
    t = Target.query.one()
    t.passentries += [Passentry("20260101T1015", "old"),
                      Passentry("20260102T1015", "new")]
    db.session.commit()
    address = "targets/root@web01/passwords"
    assert api("GET", address)[1]["items"] == [
        {"date": "2026-01-02T10:15:00", "password": "new"},
        {"date": "2026-01-01T10:15:00", "password": "old"}]
    api("PATCH", "users/bob", {"superadmin": True})
    for readonly, status in (("", 200), ("1", 403)):
        token = json.loads(client.post("/internal/apitoken/create", data={
            "name": "bob", "readonly": readonly}).data)["token"]
        assert api("GET", address, environ_base=REMOTE,
                   headers=bearer(token))[0] == status


def test_the_author_is_the_one_of_the_token(api, client, some, token_auth,
                                            caplog):
    api("PATCH", "users/bob", {"superadmin": True})
    token = json.loads(client.post("/internal/apitoken/create", data={"name": "bob"}
                                   ).data)["token"]
    api("POST", "usergroups", {"name": "new"}, environ_base=REMOTE,
        headers=dict(bearer(token), **{"X-Author": "eve"}))
    assert "by bob -> 201" in caplog.text and "eve" not in caplog.text


def test_documentation(app, api, key, connect, monkeypatch):
    """Every command of the page works, and every address is in it"""
    page = (Path(__file__).parents[3] / "docs" /
            "installation-and-configuration" / "api.rst")
    if not page.exists():
        pytest.skip("passhportd alone")
    commands = re.findall(r"^    api ([A-Z]+) (\S+)(?: '(.*)')?$",
                          page.read_text(encoding="utf8"), re.M)
    assert len(commands) > 35
    adapter, used = app.url_map.bind(""), set()
    monkeypatch.setattr(v1_views, "try_connection", lambda t: (0, "ssh"))
    monkeypatch.setattr(v1_views.mfa, "remove_phone", lambda *a: ("", 200))
    monkeypatch.setattr(v1_views.browser_key, "remove_key",
                        lambda *a: ("", 200))
    for name in ("bob", "alice"):
        api("DELETE", "users/" + name) # created by connect

    def run(method, path, data):
        path = path.strip("'")
        rule, _ = adapter.match(V1[:-1] + path.split("?")[0], method=method,
                                return_rule=True)
        used.add((method, rule.endpoint))
        if "ssh-ed25519" in data: # shortened in the page
            data = re.sub('ssh-ed25519[^"]*', key(), data)
        if "/keys/" in path:
            path = "/users/alice/keys/" + api(
                "GET", "users/alice/keys")[1]["items"][-1]["id"]
        status, answer = api(method, path[1:],
                             json.loads(data) if data else None)
        assert status in (200, 201, 204), (method, path, answer)

    # The page explains one thing at a time: what it uses is created first,
    # then its members, and deleted last
    def order(command):
        method, path, _ = command
        alone = path.count("/") == 1 if method == "POST" else \
            path.count("/") == 2 and method == "DELETE"
        if alone:
            return 0 if method == "POST" else 3
        return 1 if method == "PUT" else 2
    for command in sorted(commands, key=order):
        run(*command)
        if command[1] == "/users/alice.martin": # renamed in the page
            api("PATCH", "users/alice.martin", {"name": "alice"})
    known = {(m, r.endpoint) for r in app.url_map.iter_rules()
             if r.endpoint.startswith("v1.")
             for m in r.methods - {"HEAD", "OPTIONS"}}
    assert known == used


def test_warnings(api, key):
    """What the admin must know, only when there is something"""
    sk = key("sk-ssh-ed25519@openssh.com")
    api("POST", "users", {"name": "eve", "ssh_key": sk + "\n",
                          "mfa_method": "fido2"})
    status, answer = api("POST", "users/eve/keys", {"ssh_key": key()})
    assert status == 201 and "disabled" in answer["warnings"][0]
    answer = api("PATCH", "users/eve", {"comment": "x"})[1]
    assert "warnings" not in answer


def test_names_which_fit_in_an_address(api):
    for name in ("a?b", "a#b", "a%31", "a\\b", "a/b"):
        assert api("POST", "targets", {"name": name, "hostname": "h"}
                   )[0] == 422
        assert api("POST", "usergroups", {"name": name})[0] == 422


def test_wrong_option_of_a_deletion(api, client, some):
    for path in ("users/bob?dryrun=true", "targets/root@web01?dry-run=true",
                 "users/bob?dry_run=true&x=1"):
        assert api("DELETE", path)[0] == 422
    assert User.query.count() and Target.query.count()
    # An empty name is not another address
    assert client.delete("/api/v1/users//mfa").status_code == 404


def test_exact_names(api, key):
    for name in ("a", "b", "a,b"):
        api("POST", "users", {"name": name, "ssh_key": key()})
    answer = api("PATCH", "users", {"mfa_method": "choice",
                                    "names": ["a,b"]})[1]
    assert [u["name"] for u in answer["changed"]] == ["a,b"]


def test_options_in_front_of_a_key(api, key, authorized_keys):
    """They are in every line of authorized_keys"""
    api("POST", "users", {"name": "eve", "ssh_key": key()})
    before = authorized_keys()
    for start in (before.split(" ssh-")[0], 'from="10.0.0.0/8"',
                  "cert-authority"):
        for method, path in (("POST", "users/eve/keys"),
                             ("PATCH", "users/eve")):
            assert api(method, path, {"ssh_key": start + " " + key()}
                       )[0] == 422
    # One which is already in the database: only its own line is removed
    old = before.split(" ssh-")[0] + " " + key()
    with open(config.SSH_KEY_FILE, "a") as f:
        f.write(utilities.authorized_keys_prefix("eve") + " " + old + "\n" +
                "x ssh-dss BBBB\n")
    assert utilities.remove_sshkey_lines([old, "ssh-dss BBBB"]) == 2
    assert authorized_keys() == before


def test_database_access(client, api, key, monkeypatch):
    """Only opened to the users of the target"""
    from app.views_mod.target import target
    opened = []

    def popen(command, **more):
        opened.append(command)
        raise RuntimeError
    monkeypatch.setattr(target, "Popen", popen)
    api("POST", "users", {"name": "eve", "ssh_key": key()})
    api("POST", "targets", {"name": "db", "hostname": "h", "type": "mysql"})
    path = "/internal/exttargetaccess/open/192.0.2.1/db/"
    assert client.get(path + "eve").status_code == 403
    assert client.get(path + "nobody").status_code == 403
    assert opened == []
    api("PUT", "targets/db/users/eve")
    with pytest.raises(RuntimeError):
        client.get(path + "eve")
    assert len(opened) == 1


def test_names_only(api, some):
    assert api("GET", "users?names=true")[1] == {"items": [{"name": "bob"}]}
    assert api("GET", "targets?names=true&search=zz")[1] == {"items": []}
    assert api("GET", "users?names=x")[0] == 422


def test_usual_characters(api, key):
    """Non-breaking space, emoji with a joiner"""
    comment = "Serveur\u00a0: \U0001f468\u200d\U0001f4bb"
    assert api("POST", "targets", {"name": "t", "hostname": "h",
                                   "comment": comment})[1]["comment"] == comment
    assert api("POST", "users", {"name": "eve", "ssh_key": key() +
                                 "\u00a0pc\tx"})[0] == 201
    assert api("PATCH", "users/eve", {"comment": "a\u2028b"})[0] == 422


def test_quote_not_closed(api):
    assert api("POST", "targets", {"name": "t", "hostname": "h",
                                   "ssh_options": '-o "x'})[0] == 422


def test_key_not_in_the_file(api, key):
    """Removed from the database, and the admin is told"""
    api("POST", "users", {"name": "eve", "ssh_key": key()})
    added = api("POST", "users/eve/keys", {"ssh_key": key()})[1]
    open(config.SSH_KEY_FILE, "w").close()
    status, answer = api("DELETE", "users/eve/keys/" + added["id"])
    assert status == 200 and "authorized_keys" in answer["warnings"][0]
    assert len(api("GET", "users/eve/keys")[1]["items"]) == 1


def test_older_key(api, key):
    from flask import g
    from app.models_mod.targetkey import Setting
    api("POST", "users", {"name": "eve", "ssh_key": key()})
    User.query.one().sshkey_date = User.query.one().sshkeyhash = None
    db.session.add(Setting(name="sshkey_dates_since", value="2026-01-02"))
    db.session.commit()
    g.pop("dates_since") # kept during a request
    shown = api("GET", "users/eve/keys")[1]["items"][0]
    assert shown["added"] is None
    assert shown["added_before"] == "2026-01-02T00:00:00"
    assert api("DELETE", "users/eve/keys/" + shown["id"])[0] == 422 # last one
