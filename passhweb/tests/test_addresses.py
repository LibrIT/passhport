# -*-coding:Utf-8 -*-
"""What a user types never changes the page of passhportd which is called"""
import pytest

from app import requests_functions as rf
from test_security import api, client, login  # noqa: F401


@pytest.fixture
def called(client, monkeypatch):
    called = []

    class Answer:
        status_code, text, ok = 200, "False", True

        def json(self):
            return {"items": []}

    def request(*args, **kwargs):
        called.append(args[-1].split("/", 3)[3])
        return Answer()
    monkeypatch.undo()
    monkeypatch.setattr(rf.requests, "get", request)
    monkeypatch.setattr(rf.requests, "post", request)
    monkeypatch.setattr(rf.requests, "request", request)
    login(client, "bob")
    return called


@pytest.mark.parametrize("path", [
    "user/show/../list", "user/show/./x", "user/%2e%2e/list", "a/..?b",
    "a/..#b", "a/..\\b", "../a"])
def test_refused(called, path):
    for call in (rf.get, rf.stream, lambda p: rf.post(p, {}),
                 lambda p: rf.proxypost(p, {})):
        with pytest.raises(Exception, match="400"):
            call(path)
    assert called == []


def test_accepted():
    assert rf.address("a/b..c/web 1?from=../x").endswith(
        "/a/b..c/web 1?from=../x")


@pytest.mark.parametrize("name", ["../../x/y", "%2e%2e/x", "a?b", "a#b"])
def test_names_in_the_forms(client, called, name):
    for path, data in (
            ("/ajax/prepdownload", {"targetname": name, "filename": "x"}),
            ("/download", {"targetname": name, "filename": "x"}),
            ("/ajax/addrm/add/usergroup/user", {"usergroupname": name})):
        client.post(path, data=data)
    client.post("/ajax/user/database/access/web",
               headers={"X-Forwarded-For": name})
    for url in called:
        assert "?" not in url and "#" not in url and "/../" not in url
        assert url.startswith(("api/v1/users/bob", "user/keyreminder/",
                               "mfa/")), url


def test_only_members(client, called):
    """A manager can't reach the other pages of the usergroups"""
    login(client, "mgr")
    for act, what in (("ed", "it"), ("cre", "ate"), ("add", "x")):
        assert client.post("/ajax/addrm/%s/usergroup/%s" % (act, what), data={
            "usergroupname": "team"}).status_code == 404


def test_every_part_is_quoted(called):
    for name in ("a/b", "a?b", "a#b", "a b"):
        rf.v1("DELETE", "users", name)
    assert called == ["api/v1/users/a%2Fb", "api/v1/users/a%3Fb",
                      "api/v1/users/a%23b", "api/v1/users/a%20b"]
    for name in ("..", ".", "x/../y"):
        with pytest.raises(Exception, match="400"):
            rf.v1("DELETE", "targets", "web", "users", name)
    assert len(called) == 4


def test_database_access(client, api, monkeypatch):
    """Only to the databases of this user, and in their name"""
    asked = []
    monkeypatch.setattr(rf, "get", lambda path: asked.append(path) or "ok")
    monkeypatch.setattr(rf.config, "DBP", True)
    api.answers["users/bob/access"] = {"items": [
        {"target": "db 1", "type": "mysql"}, {"target": "web", "type": "ssh"},
        {"target": "win", "type": "rdp"}]}
    login(client, "bob")
    ask = "/ajax/user/database/access/"
    for name in ("db2", "web", "win", "db 1%252Falice%3F", "db 1%3F"):
        assert client.post(ask + name).status_code == 403, name
    assert client.get(ask + "db 1").status_code == 405
    client.get("/logout")
    assert client.post(ask + "db 1").status_code in (302, 401)
    login(client, "bob")
    asked.clear()
    assert client.post(ask + "db 1").data == b"ok"
    client.post(ask + "close/db%252Falice%3F")
    client.post(ask + "close/db 1/alice") # not a superadmin
    assert asked == ["exttargetaccess/open/127.0.0.1/db%201/bob",
                     "exttargetaccess/closebyname/db%252Falice%3F/bob",
                     "exttargetaccess/closebyname/db%201/bob"]
    monkeypatch.setattr(rf.config, "DBP", False)
    assert client.post(ask + "db 1").status_code == 403


def test_links():
    def link(kind, name):
        return rf.htmllink("/edit/" + kind + "/" + name, name)
    assert "href='/edit/target/a%3Fb%25%20%26'" in link("target",
                                                        "a?b% &amp;")
    assert "href='/edit/user/jean@x.org'" in link("user", "jean@x.org")
