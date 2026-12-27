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
    client.get("/ajax/user/database/access/web",
               headers={"X-Forwarded-For": name})
    for url in called:
        assert "?" not in url and "#" not in url and "/../" not in url
        assert url.startswith(("api/v1/users/bob", "api/user/keyreminder/",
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
