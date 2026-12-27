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
    r = answers.get("/ajax/list/" + element)
    assert r.status_code == 200 and json.loads(r.data) == {"data": []}


def test_passwords(answers):
    """Only of the targets of this user"""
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
