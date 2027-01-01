# -*-coding:Utf-8 -*-
"""API tokens ([API] AUTH = token): model, endpoints, authentication"""
import json
from datetime import datetime, timedelta

import pytest

import config
from app import db
from app.models_mod import apitoken, user

REMOTE = {"REMOTE_ADDR": "192.0.2.10"}
LOCAL = {"REMOTE_ADDR": "127.0.0.1"}


@pytest.fixture
def users(client, key):
    """alice is superadmin, bob is not"""
    for name in ("alice", "bob"):
        r = client.post("/api/v1/users", json={"name": name, "ssh_key": key()})
        assert r.status_code == 201, r.data
    user.User.query.filter_by(name="alice").first().superadmin = True
    db.session.commit()


@pytest.fixture
def token_auth(monkeypatch):
    monkeypatch.setattr(config, "API_AUTH", "token")
    monkeypatch.setattr(config, "API_TRUSTED_NETWORKS",
                        ["127.0.0.0/8", "::1/128"])


def create(client, name="alice", hours=""):
    return client.post("/internal/apitoken/create", data={"name": name,
                       "hours": hours}, environ_base=LOCAL)


def bearer(token):
    return {"Authorization": "Bearer " + token}


# Model -------------------------------------------------------------------

def test_token_format_and_hash(app):
    t, token = apitoken.new_token(1, 12)
    assert token.startswith("ppt_" + t.tokenid + "_")
    secret = token.split("_", 2)[2]
    assert secret not in t.secrethash
    assert t.secrethash == apitoken.hash_secret(secret)
    assert secret not in repr(t)


@pytest.mark.parametrize("token", ["", "ppt", "ppt__x", "ppt_id_",
                                   "abc_id_secret", "Bearer"])
def test_split_token_invalid(token):
    assert apitoken.split_token(token) is None


def test_find_valid(app, users):
    t, token = apitoken.new_token(1, 1)
    db.session.add(t)
    db.session.commit()
    assert apitoken.find_valid(token) == t
    assert apitoken.find_valid(token[:-1] + "x") is None
    assert apitoken.find_valid("ppt_000000000000_" + token.split("_", 2)[2]) \
        is None
    assert apitoken.find_valid(token, datetime.now() + timedelta(hours=2)) \
        is None


# Endpoints ---------------------------------------------------------------

def test_create_for_superadmin(client, users):
    r = create(client)
    assert r.status_code == 200, r.data
    answer = json.loads(r.data)
    assert answer["token"].startswith("ppt_" + answer["id"] + "_")
    t = apitoken.Apitoken.query.filter_by(tokenid=answer["id"]).first()
    assert t.user_id == user.User.query.filter_by(name="alice").first().id
    assert (t.expires - t.created) == timedelta(hours=config.API_TOKEN_HOURS)


def test_create_hours(client, users):
    answer = json.loads(create(client, hours="48").data)
    t = apitoken.Apitoken.query.filter_by(tokenid=answer["id"]).first()
    assert (t.expires - t.created) == timedelta(hours=48)


@pytest.mark.parametrize("hours", ["0", "-1", "abc",
                                   str(config.API_TOKEN_MAX_HOURS + 1)])
def test_create_bad_hours(client, users, hours):
    assert create(client, hours=hours).status_code == 417


def test_create_refused_for_non_superadmin(client, users):
    r = create(client, "bob")
    assert r.status_code == 403
    assert apitoken.Apitoken.query.count() == 0


def test_create_unknown_user(client, users):
    assert create(client, "nobody").status_code == 417


def test_create_purges_expired(client, users):
    t, _ = apitoken.new_token(1, 1, datetime.now() - timedelta(hours=2))
    db.session.add(t)
    db.session.commit()
    expired = t.tokenid
    create(client)
    assert apitoken.Apitoken.query.filter_by(tokenid=expired).count() == 0


def test_list_never_shows_secrets(client, users):
    token = json.loads(create(client).data)["token"]
    r = client.get("/internal/apitoken/list/alice", environ_base=LOCAL)
    assert r.status_code == 200
    text = r.data.decode()
    assert token.split("_")[1] in text
    assert token.split("_", 2)[2] not in text


def test_revoke_one_and_all(client, users):
    first = json.loads(create(client).data)
    create(client)
    r = client.post("/internal/apitoken/revoke", data={"name": "alice",
                    "id": first["id"]}, environ_base=LOCAL)
    assert r.status_code == 200
    assert apitoken.Apitoken.query.count() == 1
    r = client.post("/internal/apitoken/revoke", data={"name": "alice", "id": "all"},
                    environ_base=LOCAL)
    assert b"1 token(s)" in r.data
    assert apitoken.Apitoken.query.count() == 0


def test_revoke_only_own_tokens(client, users):
    first = json.loads(create(client).data)
    r = client.post("/internal/apitoken/revoke", data={"name": "bob",
                    "id": first["id"]}, environ_base=LOCAL)
    assert r.status_code == 417
    assert apitoken.Apitoken.query.count() == 1


# Authentication ----------------------------------------------------------

def test_auth_none_by_default(client, users):
    assert config.API_AUTH == "none"
    assert client.get("/api/v1/users", environ_base=REMOTE).status_code == 200


def test_trusted_network_without_token(client, users, token_auth):
    assert client.get("/api/v1/users", environ_base=LOCAL).status_code == 200


def test_remote_without_token(client, users, token_auth):
    r = client.get("/api/v1/users", environ_base=REMOTE)
    assert r.status_code == 401
    assert "Bearer" in r.headers["WWW-Authenticate"]
    assert b"passh-api-token" in r.data


def test_remote_with_token(client, users, token_auth):
    token = json.loads(create(client).data)["token"]
    r = client.get("/api/v1/users", environ_base=REMOTE, headers=bearer(token))
    assert r.status_code == 200
    assert b"alice" in r.data
    t = apitoken.Apitoken.query.first()
    assert t.last_used is not None


def test_remote_with_bad_token(client, users, token_auth):
    token = json.loads(create(client).data)["token"]
    for bad in (token[:-2] + "zz", "ppt_x_y", "notatoken"):
        r = client.get("/api/v1/users",
            environ_base=REMOTE,
            headers=bearer(bad))
        assert r.status_code == 401


def test_remote_with_expired_token(client, users, token_auth):
    t, token = apitoken.new_token(
        user.User.query.filter_by(name="alice").first().id, 1,
        datetime.now() - timedelta(hours=2))
    db.session.add(t)
    db.session.commit()
    r = client.get("/api/v1/users", environ_base=REMOTE, headers=bearer(token))
    assert r.status_code == 401


def test_remote_with_revoked_token(client, users, token_auth):
    answer = json.loads(create(client).data)
    client.post("/internal/apitoken/revoke", data={"name": "alice",
                "id": answer["id"]}, environ_base=LOCAL)
    r = client.get("/api/v1/users",
        environ_base=REMOTE,
        headers=bearer(answer["token"]))
    assert r.status_code == 401


def test_token_of_demoted_superadmin(client, users, token_auth):
    token = json.loads(create(client).data)["token"]
    user.User.query.filter_by(name="alice").first().superadmin = False
    db.session.commit()
    r = client.get("/api/v1/users", environ_base=REMOTE, headers=bearer(token))
    assert r.status_code == 403


def test_token_of_deleted_user(client, users, token_auth):
    token = json.loads(create(client).data)["token"]
    db.session.delete(user.User.query.filter_by(name="alice").first())
    db.session.commit()
    r = client.get("/api/v1/users", environ_base=REMOTE, headers=bearer(token))
    assert r.status_code in (401, 403)


def test_token_endpoints_refused_from_remote(client, users, token_auth):
    """A token can't create other tokens or list/revoke them remotely"""
    token = json.loads(create(client).data)["token"]
    for method, path, data in (
            ("post", "/internal/apitoken/create", {"name": "alice"}),
            ("get", "/internal/apitoken/list/alice", None),
            ("post", "/internal/apitoken/revoke", {"name": "alice", "id": "all"})):
        r = getattr(client, method)(path, data=data, environ_base=REMOTE,
                                    headers=bearer(token))
        assert r.status_code == 403
    assert apitoken.Apitoken.query.count() == 1


def test_forwarded_for_ignored(client, users, token_auth):
    r = client.get("/api/v1/users",
        environ_base=REMOTE,
        headers={"X-Forwarded-For": "127.0.0.1"})
    assert r.status_code == 401
