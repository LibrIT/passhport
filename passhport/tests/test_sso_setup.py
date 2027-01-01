# -*-coding:Utf-8 -*-
"""Questions of passhport-sso.sh. The SSO itself: passhweb/tests/test_sso.py"""
import importlib.util
import json
import os
import sys

import pytest

pytest.importorskip("grp") # Linux
pytest.importorskip("joserfc")
ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..")


@pytest.fixture
def setup(monkeypatch, tmp_path):
    path = list(sys.path)
    spec = importlib.util.spec_from_file_location("sso_setup", os.path.join(
        ROOT, "tools", "updates_scripts", "sso_setup.py"))
    found = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(found)
    sys.path[:] = path
    users = {"bob": {"name": "bob"}, "Ann": {"name": "Ann"},
             "guest": {"name": "guest", "local": True}}
    monkeypatch.setattr(found.helper, "show_user",
                        lambda name: users.get(name, {}))
    monkeypatch.setattr(found.helper, "call", lambda *a: (
        200, {"items": list(users.values())}))
    monkeypatch.setattr(found, "AUTHORITY", str(tmp_path / "ca"))
    monkeypatch.setattr(found, "write", lambda path, text: open(
        path, "w").write(text))
    return found


def settings(setup, **more):
    return setup.oidc.Settings(**dict({"issuer": "https://sso"}, **more))


def test_who_is_it(setup, capsys):
    s = settings(setup)
    assert setup.show(s, {"preferred_username": "bob"})
    assert "PaSSHport will ask its own" in capsys.readouterr().out
    assert setup.show(s, {"preferred_username": "ann", "amr": ["otp"]})
    assert "not asked again" in capsys.readouterr().out
    for claims in ({"preferred_username": "nobody"}, {},
                   {"preferred_username": "guest"}):
        assert not setup.show(s, claims)


def test_the_name_which_exists_is_proposed(setup):
    s = settings(setup)
    claims = {"preferred_username": "x12", "email": "bob"}
    assert not setup.show(s, claims) # not verified
    assert s.field == "email"
    assert setup.show(s, dict(claims, email_verified=True))


def test_a_name_the_users_can_change_is_not_used(setup):
    s = settings(setup)
    assert not setup.show(s, {"preferred_username": "x12", "name": "bob",
                              "nickname": "bob"})
    assert s.field == "preferred_username"


def test_text_of_the_sso_in_the_terminal(setup, capsys):
    setup.show(settings(setup), {"preferred_username": "a\x1b]0;x\x07b"})
    assert "a?]0;x?b" in capsys.readouterr().out


def test_file_of_the_authority(setup, tmp_path):
    path = tmp_path / "given"
    assert not setup.copy_authority(str(path))
    for text, right in (("x", False), ("-----BEGIN CERTIFICATE-----\n", True),
                        ("-----BEGIN CERTIFICATE-----\n"
                         "-----BEGIN PRIVATE KEY-----", False)):
        path.write_text(text)
        assert setup.copy_authority(str(path)) is right
    path.write_bytes(b"\x30\x82\xff\xfe")
    assert not setup.copy_authority(str(path))


@pytest.mark.parametrize("ready,name,right", [
    (["bob"], None, True), ([], "", False), ([], "other", False),
    ([], "bob", True)])
def test_somebody_without_the_sso(setup, monkeypatch, ready, name, right):
    sent = []

    def call(method, path, data=None):
        sent.append((method, path, data))
        ready.append("bob")
        return 200, {}
    monkeypatch.setattr(setup.helper, "call", call)
    monkeypatch.setattr(setup, "internal", lambda path: {
        "superadmins": ["bob"], "ready": list(ready)})
    monkeypatch.setattr("builtins.input", lambda text: name)
    assert setup.emergency() is right
    assert sent == ([("PATCH", "users/bob", {"no_sso": True})]
                    if name == "bob" else [])


def test_stop(setup, monkeypatch, capsys):
    monkeypatch.setattr(setup, "on", lambda: setup.ask("?"))

    def stop(text):
        raise EOFError
    monkeypatch.setattr("builtins.input", stop)
    assert setup.main(["on"]) == 1
    assert "Nothing is changed" in capsys.readouterr().out
