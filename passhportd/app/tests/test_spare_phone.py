# -*-coding:Utf-8 -*-
"""Second phone (spare) of a totp user"""
import json

import pytest

import config
from app import db
from app.models_mod import user
from app.models_mod.mfa import MfaSession, MfaTotp, MfaTotpSpare

from .test_mfa_totp import (SK, clock, code, create,  # noqa: F401
                            enrolled, mfakey, post)


def add_phone(client, name="alice"):
    """Second phone of a user who has an MFA session, return its secret"""
    r = post(client, "/mfa/totp/spare/start", name)
    assert r.status_code == 200, r.data
    secret = json.loads(r.data)["secret"]
    # previous step: the next verify can use the current one
    r = post(client, "/mfa/totp/spare/confirm", name, code=code(secret, -1))
    assert r.status_code == 200, r.data
    return secret


def verify(client, value, name="alice"):
    return post(client, "/mfa/totp/verify", name, code=value).status_code


def remove(client, phone, name="alice"):
    return client.post("/mfa/totp/phone/remove", data={"name": name,
                                                       "phone": phone})


def phones(client, name="alice"):
    return json.loads(client.get("/api/user/show/" + name).data)[0]["phones"]


def test_both_phones_work(client, key, mfakey):
    first = enrolled(client, key)
    assert [p["id"] for p in phones(client)] == ["main"]
    second = add_phone(client)
    assert first != second
    assert [p["id"] for p in phones(client)] == ["main", "spare"]
    a, b = code(first), code(second)
    assert verify(client, a) == 200 and verify(client, b) == 200
    # each code only once
    assert verify(client, a) == 403 and verify(client, b) == 403


def test_the_first_phone_must_be_used(client, key, mfakey):
    create(client, "new", key(), "totp")
    assert post(client, "/mfa/totp/spare/start", "new").status_code == 403
    enrolled(client, key)
    for extra in ({"pid": "1"}, {"node": "n2"},
                  {"ssh_connection": "192.0.2.10 50001 192.0.2.1 22"}):
        assert post(client, "/mfa/totp/spare/start", "alice", **extra
                    ).status_code == 403
    create(client, "yubi", key(SK), "fido2")
    assert post(client, "/mfa/totp/spare/start", "yubi").status_code == 403


def test_not_used_before_its_first_code(client, key, mfakey):
    first = enrolled(client, key)
    r = post(client, "/mfa/totp/spare/start", "alice")
    second = json.loads(r.data)["secret"]
    assert "%282%29" in json.loads(r.data)["uri"]
    assert len(phones(client)) == 1
    assert verify(client, code(second)) == 403
    assert post(client, "/mfa/totp/spare/confirm", "alice", code="000000"
                ).status_code == 403
    assert verify(client, code(first)) == 200


def test_two_phones_at_most(client, key, mfakey):
    enrolled(client, key)
    add_phone(client)
    for url in ("start", "confirm"):
        assert post(client, "/mfa/totp/spare/" + url, "alice", code="1"
                    ).status_code == 409


@pytest.mark.parametrize("lost", ["main", "spare"])
def test_lost_phone(client, key, mfakey, lost):
    secrets = {"main": enrolled(client, key), "spare": add_phone(client)}
    kept = {"main": "spare", "spare": "main"}[lost]
    assert MfaSession.query.count() == 1
    assert remove(client, lost).status_code == 200
    assert MfaSession.query.count() == 0
    assert verify(client, code(secrets[lost])) == 403
    assert verify(client, code(secrets[kept])) == 200
    assert len(phones(client)) == 1
    # the last one: Reset MFA
    assert remove(client, "main").status_code == 417
    # and a new second phone can be added
    add_phone(client)


def test_lockout_is_common(client, key, mfakey):
    enrolled(client, key)
    second = add_phone(client)
    for _ in range(config.TOTP_MAX_FAILURES):
        verify(client, "000000")
    assert verify(client, code(second)) == 403
    client.post("/mfa/totp/unlock", data={"name": "alice"})
    assert verify(client, code(second)) == 200


def test_reset_method_and_delete_forget_both(client, key, mfakey):
    for action in ("reset", "method", "delete"):
        enrolled(client, key, action)
        add_phone(client, action)
        assert MfaTotpSpare.query.count() == 1
        if action == "reset":
            client.post("/mfa/totp/reset", data={"name": action})
        elif action == "method":
            client.post("/user/edit", data={
                "name": action, "new_name": "", "new_sshkey": "",
                "new_comment": "", "new_mfa_method": "none"})
        else:
            client.get("/user/delete/" + action)
        assert MfaTotpSpare.query.count() == MfaTotp.query.count() == 0


def test_secret_never_shown(client, key, mfakey):
    enrolled(client, key)
    second = add_phone(client)
    for url in ("/user/show/alice", "/api/user/show/alice", "/api/user/list",
                "/mfa/status/alice"):
        assert second not in client.get(url).data.decode()
    assert second not in MfaTotpSpare.query.first().secret


def test_lone_superadmin_phones(client, key, mfakey):
    enrolled(client, key)
    client.post("/user/sshkey/add", data={"name": "alice", "sshkey": key()})
    client.get("/user/togglesuperadmin/alice")

    def get(path):
        return json.loads(client.get("/api/dashboard/" + path).data)
    assert get("superadmins/alice")["phones"] == 1
    assert get("admin")["single_key_admins"] == ["alice"]
    add_phone(client)
    assert get("superadmins/alice")["phones"] == 2
    assert get("admin")["single_key_admins"] == []
