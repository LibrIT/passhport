# -*-coding:Utf-8 -*-
"""What the menu of SSH shows"""
import json
from datetime import datetime, timedelta

from .test_news import bob, connect  # noqa: F401 (fixture)
from .test_v1 import api  # noqa: F401 (fixture)


def menu(client):
    return json.loads(client.get("/internal/user/menu/bob").data)


def test_servers_of_the_user(bob, api, client):  # noqa: F811
    assert menu(client) == {"targets": [], "groups": [], "rank": 0,
                            "done": [], "theme": ""}
    end = (datetime.now() + timedelta(days=3)).replace(microsecond=0)
    api("POST", "targets", {"name": "db", "hostname": "h2",
                            "comment": "Orders"})
    api("POST", "usergroups", {"name": "admins"})
    api("POST", "targetgroups", {"name": "prod"})
    api("PUT", "usergroups/admins/users/bob", {})
    api("PUT", "targetgroups/prod/targets/db", {})
    api("PUT", "targetgroups/prod/usergroups/admins", {})
    api("PUT", "targets/web/users/bob", {"expires": end.isoformat()})
    api("PUT", "targets/win/users/bob", {}) # not with SSH
    connect("db")
    data = menu(client)
    web, db = data["targets"]
    assert (web["name"], web["groups"], web["last"]) == ("web", [], "")
    assert web["expires"] == end.strftime("%Y%m%dT%H%M%S")
    assert (db["hostname"], db["comment"]) == ("h2", "Orders")
    assert db["groups"] == ["admins", "prod"] and db["expires"] == ""
    assert db["last"] and data["groups"] == ["admins"]
    assert web["id"] < db["id"]


def test_theme(bob, client):  # noqa: F811
    bob(action="theme", key="nord")
    assert menu(client)["theme"] == "" # only in passhweb
    bob(action="menu", key="on")
    bob(action="done", key="config", rank="1")
    data = menu(client)
    assert (data["theme"], data["rank"], data["done"]) == \
        ("nord", 1, ["config"])
    bob(action="menu", key="off")
    assert menu(client)["theme"] == ""


def test_nobody(client):
    assert client.get("/internal/user/menu/nobody").status_code == 417
