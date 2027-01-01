# -*-coding:Utf-8 -*-
"""A refusal of passhportd reaches the page, with its reason"""
import pytest

import config

config.LDAP = True                 # passhportd authentication
import fake_v1  # noqa: E402
from app import app as flask_app, requests_functions as rf  # noqa: E402

REASON = 'no user "<b>x</b>" in the database '


class Answer:
    def __init__(self, status_code, answer):
        self.status_code, self.answer = status_code, answer
        self.ok = status_code < 400

    def json(self):
        return self.answer


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setattr(rf, "get", lambda path: None)
    # The user is known, the changes are sent
    v1, fake = rf.v1, fake_v1.Sent()
    monkeypatch.setattr(rf, "v1", lambda method, *path, **more: (
        fake.v1 if method == "GET" else v1)(method, *path, **more))
    flask_app.config.update(TESTING=False, WTF_CSRF_ENABLED=False)
    client = flask_app.test_client()
    with client.session_transaction() as s:
        s["_user_id"] = "admin"
        s["_fresh"] = True
    return client


@pytest.mark.parametrize("act", ["add", "rm"])
@pytest.mark.parametrize("answer, status, text", [
    (Answer(404, {"error": REASON}), 400, "ERROR: " + REASON),
    (Answer(200, {"name": "x"}), 200, "OK: \"x\" ")])
def test_attach(client, monkeypatch, act, answer, status, text):
    sent = []
    monkeypatch.setattr(rf.requests, "request", lambda *a, **k:
                        sent.append((a, k["headers"])) or answer)
    r = client.post("/ajax/addrm/" + act + "/target/user",
                    data={"username": "x", "targetname": "web01"})
    assert r.status_code == status and r.data.decode().startswith(text)
    assert sent[0][0][1].endswith("/api/v1/targets/web01/users/x")
    assert sent[0][1] == {"X-Author": "admin"} # for the log and the mails
    assert r.content_type.startswith("text/plain") # never read as HTML


def test_passhportd_down(client, monkeypatch):
    def down(*args, **kwargs):
        raise rf.requests.exceptions.ConnectionError("down")
    monkeypatch.setattr(rf.requests, "request", down)
    r = client.post("/ajax/addrm/add/target/user",
                    data={"username": "x", "targetname": "web01"})
    assert r.status_code == 400 and b"doesn't answer" in r.data


def test_error_pages_have_their_code(client, monkeypatch):
    assert client.get("/nothing/here").status_code == 404

    def crash(*args, **kwargs):
        raise ValueError
    monkeypatch.setattr(rf, "change", crash)
    assert client.post("/ajax/delete/target/web").status_code == 500
