# -*-coding:Utf-8 -*-
"""passhweb fixes of the December 2026 review"""
import os

import config
from app import app as flask_app
from test_expiration import api, client, login  # noqa: F401 (fixtures)


def test_csrf_token_required(client, api):
    login(client, "admin")
    flask_app.config["WTF_CSRF_ENABLED"] = True
    try:
        r = client.post("/ajax/user/mfa/reset/alice")
        assert r.status_code == 400 # no token
        page = client.get("/edit/user/bob").data.decode()
        assert 'name="csrf-token"' in page
    finally:
        flask_app.config["WTF_CSRF_ENABLED"] = False
    assert api == []


def test_destructive_actions_are_post(client, api):
    login(client, "admin")
    for url in ("/ajax/delete/user/alice",
                "/ajax/connection/ssh/disconnect/1234",
                "/ajax/user/database/access/close/db1/alice"):
        assert client.get(url).status_code == 405, url


def test_open_sessions_refused_without_authentication(client, api,
                                                      monkeypatch):
    login(client, "admin")
    monkeypatch.setattr(config, "LDAP", False)
    monkeypatch.setattr(config, "ANONYMOUS_ADMIN", False)
    r = client.get("/list/user")
    assert r.status_code == 302 and "/login" in r.headers["Location"]


def test_secret_file_directory_created(tmp_path):
    path = tmp_path / "var" / "passhweb.secret"
    secret = config.persistent_secret(str(path))
    assert len(secret) == 64 and path.read_text() == secret
    assert config.persistent_secret(str(path)) == secret
    if os.name == "posix":
        assert oct(path.stat().st_mode & 0o777) == "0o600"
