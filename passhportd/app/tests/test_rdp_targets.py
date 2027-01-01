# -*-coding:Utf-8 -*-
"""Targets of type rdp: Windows account, password never shown"""
import pytest

from app import db
from app.models_mod.target import Target

from .test_v1 import api  # noqa: F401 (fixture)

PASSWORD = "S3cret & \"quote\" é"
WIN = {"name": "win01", "hostname": "win01.lan", "type": "rdp",
       "login": "CORP\\svc-bastion", "password": PASSWORD}


@pytest.fixture
def win(api):  # noqa: F811
    status, answer = api("POST", "targets", WIN)
    assert status == 201, answer
    return answer


def target():
    db.session.expire_all()
    return Target.query.filter_by(name="win01").one()


def test_create(api, win):  # noqa: F811
    assert win["type"] == "rdp" and win["port"] == 3389
    assert win["login"] == "CORP\\svc-bastion"
    assert win["password_set"] is True and "password" not in win
    for path in ("targets", "targets/win01"):
        assert "S3cret" not in str(api("GET", path))
    assert target().read_secret() == PASSWORD
    assert b"S3cret" not in target().secret


def test_wrong_values(api):  # noqa: F811
    for change, word in (({"login": ""}, "login"),
                         ({"ssh_options": "-v"}, "ssh_options"),
                         ({"change_password": True}, "change_password"),
                         ({"password": "x" * 256}, "password"),
                         ({"password": 12}, "password"),
                         ({"type": "ssh"}, "password")):
        status, answer = api("POST", "targets", dict(WIN, **change))
        assert status == 422 and word in answer["error"], change
    status, _ = api("POST", "targets", {"name": "w", "hostname": "h",
                                        "type": "rdp"})
    assert status == 422 # the Windows account is required


def test_account_with_a_space(api):  # noqa: F811
    t = api("POST", "targets", dict(WIN, login="CORP\\Jean Dupont"))[1]
    assert t["login"] == "CORP\\Jean Dupont"
    for wrong in (" x", "x ", "a\tb", "-x"):
        assert api("PATCH", "targets/win01", {"login": wrong})[0] == 422


def test_password_changed_and_forgotten(api, win):  # noqa: F811
    api("PATCH", "targets/win01", {"password": "other"})
    assert target().read_secret() == "other"
    api("PATCH", "targets/win01", {"comment": "ERP"})
    assert target().read_secret() == "other"
    assert api("PATCH", "targets/win01",
               {"password": None})[1]["password_set"] is False


@pytest.mark.parametrize("change", [{"hostname": "evil.lan"}, {"port": 4000},
                                    {"login": "other"}])
def test_the_password_never_follows_to_another_server(api, win,  # noqa: F811
                                                      change):
    assert api("PATCH", "targets/win01", change)[1]["password_set"] is False
    api("PATCH", "targets/win01", dict(change, password="new"))
    assert target().read_secret() == "new"


def test_type_changed(api, win):  # noqa: F811
    answer = api("PATCH", "targets/win01", {"type": "ssh", "port": 22})[1]
    assert answer["type"] == "ssh" and answer["password_set"] is False


def test_type_changed_with_the_usual_port(api, win):  # noqa: F811
    assert api("PATCH", "targets/win01", {"type": "ssh"})[1]["port"] == 22
    api("PATCH", "targets/win01", {"port": 2222})
    answer = api("PATCH", "targets/win01", {"type": "rdp", "password": "p"})
    assert answer[1]["port"] == 2222


def test_never_opened_as_a_database(api, client, win, key,  # noqa: F811
                                    monkeypatch):
    from app.views_mod.target import target as view
    monkeypatch.setattr(view, "Popen", None)
    api("POST", "users", {"name": "bob", "ssh_key": key()})
    api("PUT", "targets/win01/users/bob")
    assert client.get("/internal/exttargetaccess/open/192.0.2.1/win01/bob"
                      ).status_code == 403


def test_certificate(api, win):  # noqa: F811
    target().hostkey = "SHA256:abc"
    db.session.commit()
    api("PATCH", "targets/win01", {"comment": "x"})
    assert target().hostkey == "SHA256:abc"
    assert api("DELETE", "targets/win01/certificate")[0] == 204
    assert target().hostkey is None
    api("POST", "targets", {"name": "web", "hostname": "h"})
    assert api("DELETE", "targets/web/certificate")[0] == 422


def test_unreadable_password(win, monkeypatch):
    import config
    monkeypatch.setattr(config, "SALT", "another salt" * 4)
    assert target().read_secret() is None


def test_nothing_of_ssh_is_tried(api, client, win, key):  # noqa: F811
    api("POST", "users", {"name": "bob", "ssh_key": key()})
    api("PUT", "targets/win01/users/bob")
    # Not in the menu of ssh, but in the accesses
    assert client.get("/internal/user/accessible_targets/bob").data == b""
    assert api("GET", "users/bob/access")[1]["items"][0]["type"] == "rdp"
    assert api("POST", "targets/win01/check")[0] == 422
