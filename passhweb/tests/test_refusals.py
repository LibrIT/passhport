# -*-coding:Utf-8 -*-
"""A refusal of passhportd reaches the page, with its reason"""
import pytest

import config

config.LDAP = True                 # passhportd authentication
config.FIRSTLAUNCH = False
from app import app as flask_app, requests_functions as rf  # noqa: E402

REASON = 'ERROR: no user "<b>x</b>" in the database '


class Answer:
    def __init__(self, status_code, text):
        self.status_code, self.text = status_code, text


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setattr(rf, "get", lambda path: str(
        path == "user/issuperadmin/admin"))
    flask_app.config.update(TESTING=False, WTF_CSRF_ENABLED=False)
    client = flask_app.test_client()
    with client.session_transaction() as s:
        s["_user_id"] = "admin"
        s["_fresh"] = True
    return client


@pytest.mark.parametrize("act", ["add", "rm"])
@pytest.mark.parametrize("answer, status, text", [
    (Answer(417, REASON), 400, REASON),
    (Answer(200, 'OK: "bob" added'), 200, 'OK: "bob" added')])
def test_attach(client, monkeypatch, act, answer, status, text):
    monkeypatch.setattr(rf.requests, "post", lambda *a, **k: answer)
    r = client.post("/ajax/addrm/" + act + "/target/user",
                    data={"username": "x", "targetname": "web01"})
    assert (r.status_code, r.get_data(as_text=True)) == (status, text)
    assert r.content_type.startswith("text/plain") # never read as HTML


def test_passhportd_down(client, monkeypatch):
    def down(*args, **kwargs):
        raise rf.requests.exceptions.ConnectionError("down")
    monkeypatch.setattr(rf.requests, "post", down)
    r = client.post("/ajax/addrm/add/target/user",
                    data={"username": "x", "targetname": "web01"})
    assert r.status_code == 400 and b"doesn't answer" in r.data


def test_error_pages_have_their_code(client, monkeypatch):
    assert client.get("/nothing/here").status_code == 404

    def crash(*args, **kwargs):
        raise ValueError
    monkeypatch.setattr(rf, "addrmelt", crash)
    assert client.post("/ajax/addrm/add/target/user").status_code == 500
