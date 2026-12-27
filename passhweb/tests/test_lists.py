# -*-coding:Utf-8 -*-
"""/ajax/list only gives the lists of the pages"""
import json

import pytest

from test_security import api, client, login, rf  # noqa: F401


@pytest.fixture
def answers(client, monkeypatch):
    def get(path, errors=False):
        if path.startswith("api/") and path.endswith("/list"):
            return "[]"
        if path.startswith("user/issuperadmin/"):
            return "False"
        return json.dumps([{"date": "20260102T030405", "password": "secret"}])
    monkeypatch.setattr(rf, "get", get)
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
