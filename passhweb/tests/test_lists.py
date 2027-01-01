# -*-coding:Utf-8 -*-
"""/ajax/list only gives the lists of the pages"""
import json

import pytest

from test_security import api, client, login, rf  # noqa: F401


@pytest.fixture
def answers(client, api, monkeypatch):
    monkeypatch.setattr(rf, "get", lambda path, errors=False: json.dumps(
        [{"date": "20260102T030405", "password": "secret"}]))
    api.answers["targets/web01/passwords"] = {"items": [
        {"date": "2026-01-02T03:04:05", "password": "secret"}]}
    login(client, "bob")
    return client


@pytest.mark.parametrize("element", ["password", "target_lastconnections",
                                     "accessible_database", "attached"])
def test_other_functions_are_not_lists(answers, element):
    r = answers.get("/ajax/list/" + element + "/web01")
    assert r.status_code == 404 and b"secret" not in r.data


@pytest.mark.parametrize("element", ["users", "targets", "usergroups",
                                     "targetgroups"])
def test_lists_of_the_pages(answers, element):
    """A simple user only has the one of their targets"""
    seen = element == "targets"
    r = answers.get("/ajax/list/" + element)
    assert r.status_code == (200 if seen else 403)
    assert not seen or json.loads(r.data) == {"data": []}
    assert answers.get("/list/" + element[:-1]).status_code == \
        (200 if seen else 302)
    answers.get("/logout")
    for name in "mgr", "admin":
        login(answers, name)
        # 503: the fake passhportd has no figures
        assert answers.get("/ajax/list/" + element).status_code in (200, 503)
        answers.get("/logout")


def test_passwords(answers, monkeypatch):
    """Only of the targets of this user, and with their second factor"""
    assert answers.get("/ajax/target/password/web01").status_code == 401
    monkeypatch.setattr("app.views.fresh_code", lambda: True)
    r = answers.get("/ajax/target/password/web01")
    assert json.loads(r.data)["data"] == [["2026-01-02 at 03:04:05", "secret"]]
    assert answers.get("/ajax/target/password/other").status_code == 403


def test_names_for_the_forms(client, api):
    login(client, "admin")
    api.answers["users"] = {"items": [{"name": 'a"b'}]}
    assert client.get("/ajax/namelist/user").json == [{"value": 'a"b'}]
    api.answers["targets"] = {"items": [{"name": "web01"}]}
    assert client.get("/ajax/namelist/target").json == [{"value": "web01"}]
    assert client.get("/ajax/namelist/apitoken").status_code == 403
    # Only what they can attach
    client.get("/logout")
    login(client, "mgr")
    assert client.get("/ajax/namelist/user").json == [{"value": 'a"b'}]
    assert client.get("/ajax/namelist/target").status_code == 403
    client.get("/logout")
    login(client, "bob")
    assert client.get("/ajax/namelist/user").status_code == 403
