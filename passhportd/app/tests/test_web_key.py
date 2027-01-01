# -*-coding:Utf-8 -*-
"""Security keys in the browser (WebAuthn), with a key made in Python"""
import base64
import hashlib
import json
import os

import pytest
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec

from app import db
from app.models_mod.mfa import WebChallenge, WebKey
from app.views_mod.mfa import browser_key

from .test_mfa_totp import (SK, clock, code, create,  # noqa: F401
                            enrolled, mfakey, post, status)
from .test_web_account import (IP, account, alice, confirm, invite, key_action,
                               start, verify)

SITE = "https://bastion.example.com"


def b64(data):
    return base64.urlsafe_b64encode(data).decode().rstrip("=")


class Key(object):
    """Security key and browser"""
    def __init__(self):
        self.private = ec.generate_private_key(ec.SECP256R1())
        self.id, self.counter, self.flags = os.urandom(32), 0, 0x01

    def data(self, question, extra=b"", flags=0):
        site = question.get("rpId") or question["rp"]["id"]
        self.counter += 1
        return hashlib.sha256(site.encode()).digest() + \
            bytes([self.flags | flags]) + self.counter.to_bytes(4, "big") + \
            extra

    def answer(self, kind, question, origin, **response):
        client = json.dumps(dict({"type": kind, "origin": origin,
                                  "challenge": question["challenge"],
                                  "crossOrigin": False},
                                 **response.pop("changed", {}))).encode()
        return client, lambda **more: json.dumps({
            "id": b64(self.id), "rawId": b64(self.id), "type": "public-key",
            "clientExtensionResults": {},
            "response": dict({"clientDataJSON": b64(client)}, **more)})

    def create(self, question, origin=SITE, **more):
        from fido2 import cbor
        from fido2.cose import ES256
        public = cbor.encode(ES256.from_cryptography_key(
            self.private.public_key()))
        data = self.data(question, bytes(16) +
                         len(self.id).to_bytes(2, "big") + self.id + public,
                         0x40)
        _, answer = self.answer("webauthn.create", question, origin, **more)
        return answer(attestationObject=b64(cbor.encode(
            {"fmt": "none", "attStmt": {}, "authData": data})))

    def get(self, question, origin=SITE, **more):
        data = self.data(question)
        client, answer = self.answer("webauthn.get", question, origin, **more)
        return answer(authenticatorData=b64(data), signature=b64(
            self.private.sign(data + hashlib.sha256(client).digest(),
                              ec.ECDSA(hashes.SHA256()))))


def call(client, path, name="alice", origin=SITE, **data):
    return post(client, "/mfa/web/key/" + path, name, origin=origin,
                client_ip=IP, **data)


def question(client, path, **data):
    r = call(client, path, **data)
    assert r.status_code == 200, r.data
    return json.loads(r.data)["publicKey"]


def add(client, key, **data):
    q = question(client, "add/start", **data)
    return call(client, "add/confirm", credential=key.create(q), **data)


def use(client, key, **more):
    q = question(client, "start")
    return call(client, "verify", credential=key.get(q, **more)).status_code


@pytest.fixture
def mine(client, key):
    """alice, an SSH user, and her security key"""
    create(client, "alice", key(), "none")
    k = Key()
    assert add(client, k).status_code == 200
    return k


def test_login(client, mine):
    assert status(client, "alice")["webkeys"] == 1
    assert status(client, "alice")["method"] == "none" # SSH doesn't change
    q = question(client, "start")
    assert [c["id"] for c in q["allowCredentials"]] == [b64(mine.id)]
    answer = mine.get(q)
    assert call(client, "verify", credential=answer).status_code == 200
    assert call(client, "verify", credential=answer).status_code == 403
    assert use(client, mine) == 200


def test_refused(client, mine, key):
    # Site of a thief between the user and the bastion
    assert use(client, mine, origin="https://bastion.example.com.evil") == 403
    assert use(client, mine, origin="https://evil.example.com") == 403
    assert use(client, mine, changed={"type": "webauthn.create"}) == 403
    assert use(client, mine, changed={"challenge": b64(b"x" * 32)}) == 403
    assert use(client, mine, changed={"crossOrigin": True}) == 403
    other = Key()
    assert use(client, other) == 403
    other.id = mine.id
    assert use(client, other) == 403
    mine.flags = 0 # not touched
    assert use(client, mine) == 403
    mine.flags = 1
    for wrong in ("", "{}", "[]", "x", '{"id": 1}', "null"):
        question(client, "start")
        assert call(client, "verify", credential=wrong).status_code == 403
    mine.counter = 0 # copy of the key
    assert use(client, mine) == 403
    mine.counter = 50
    assert use(client, mine) == 200


def test_question_used_once_and_expires(client, mine, clock):
    q = question(client, "start")
    assert call(client, "verify", credential="{}").status_code == 403
    assert call(client, "verify", credential=mine.get(q)).status_code == 403
    q = question(client, "start")
    clock.shift(minutes=browser_key.CHALLENGE_MINUTES, seconds=1)
    assert call(client, "verify", credential=mine.get(q)).status_code == 403
    # Question for a new key, answer of a login
    q = question(client, "add/start")
    assert call(client, "verify", credential=mine.get(
        dict(q, rpId=q["rp"]["id"]))).status_code == 403


def test_key_of_somebody_else(client, mine, key):
    create(client, "bob", key(), "none")
    assert call(client, "start", "bob").status_code == 417
    bobs = Key()
    q = json.loads(call(client, "add/start", "bob").data)["publicKey"]
    assert call(client, "add/confirm", "bob",
                credential=bobs.create(q)).status_code == 200
    q = json.loads(call(client, "start", "bob").data)["publicKey"]
    assert call(client, "verify", "bob",
                credential=mine.get(q)).status_code == 403


@pytest.mark.parametrize("origin", [
    "https://192.0.2.1", "https://[2001:db8::1]", "http://bastion.lan", "",
    "https://", "null", "https://[x"])
def test_site_without_keys(client, key, origin):
    create(client, "alice", key(), "none")
    assert call(client, "add/start", origin=origin).status_code == 417
    assert call(client, "start", origin=origin).status_code == 417


def test_other_name_of_the_bastion(client, mine):
    assert call(client, "start", origin="https://other.lan"
                ).status_code == 417
    # Other port: same name
    q = json.loads(call(client, "start", origin=SITE + ":8443"
                        ).data)["publicKey"]
    assert call(client, "verify", origin=SITE + ":8443", credential=mine.get(
        q, origin=SITE + ":8443")).status_code == 200


def test_no_pin(client, mine):
    """Only a touch, the password is already typed"""
    assert question(client, "start")["userVerification"] == "discouraged"


def test_web_account(client, mfakey):
    account(client)
    k = Key()
    assert call(client, "add/start").status_code == 403
    assert call(client, "add/start", code="AAAA-AAAA").status_code == 403
    value = invite(client)
    q = question(client, "add/start", code=value)
    assert call(client, "add/confirm", credential=k.create(q)
                ).status_code == 403 # without the code
    assert add(client, k, code=value).status_code == 200
    s = status(client, "alice")
    assert s["method"] == "fido2" and s["state"] == "enrolled" and s["web"]
    assert use(client, k) == 200
    # The code is used: neither another key nor a phone
    assert call(client, "add/start", code=value).status_code == 403
    assert post(client, "/mfa/web/enroll/start", "alice", code=value,
                client_ip=IP).status_code == 403
    assert verify(client, value).status_code == 403
    # Lost key: a new code forgets it
    invite(client)
    assert WebKey.query.count() == 0
    assert status(client, "alice")["state"] == "pending"


@pytest.mark.parametrize("keytype, method", [("ssh-ed25519", "choice"),
                                             (SK, "fido2")])
def test_ssh_opened(client, key, authorized_keys, keytype, method):
    account(client)
    add(client, Key(), code=invite(client))
    k = key(keytype)
    assert key_action(client, "add", sshkey=k).status_code == 201
    u = alice()
    assert u.show_mfa_method() == method and k in authorized_keys()
    assert (u.mfa_enroll_before is not None) == (method == "choice")


def test_ssh_closed_keeps_the_key(client, mine):
    key_action(client, "remove", sshkeyhash=alice().sshkeyhash, web="1")
    s = status(client, "alice")
    assert s["method"] == "fido2" and s["state"] == "enrolled"
    assert use(client, mine) == 200


def test_forgotten(client, mine, key):
    """Lost security key removed from SSH, method changed, reset, user
       deleted: not accepted in the browser any more"""
    def count():
        db.session.expire_all()
        return WebKey.query.count() + WebChallenge.query.count()
    key_action(client, "add", sshkey=key(SK))
    sk = alice().extrakeys[0].sshkeyhash
    key_action(client, "remove", sshkeyhash=sk)
    assert count() == 0
    add(client, mine)
    client.patch("/api/v1/users",
        json={"mfa_method": "totp", "names": ["alice"]})
    assert count() == 0
    add(client, mine)
    client.delete("/api/v1/users/alice/mfa")
    assert count() == 0
    add(client, mine)
    question(client, "start")
    assert client.delete("/api/v1/users/alice").status_code == 204
    assert count() == 0


def test_removed_by_an_admin(client, mine):
    shown = client.get("/api/v1/users/alice").json["browser_keys"]
    assert shown[0]["site"] == "bastion.example.com"
    account(client, "bob")
    path = "/browser_keys/" + str(shown[0]["id"])
    assert client.delete("/api/v1/users/bob" + path).status_code == 422
    assert client.delete("/api/v1/users/alice" + path).status_code == 204
    assert call(client, "start").status_code == 417


def test_last_key_of_a_web_account_removed(client):
    account(client)
    add(client, Key(), code=invite(client))
    number = WebKey.query.first().id
    assert client.delete("/api/v1/users/alice/browser_keys/" + str(number)
                         ).status_code == 204
    s = status(client, "alice")
    assert s["method"] == "choice" and s["state"] == "pending"
    assert call(client, "add/start").status_code == 403


def test_cancelled_code(client, key, mfakey):
    """SSH key added meanwhile: the code of the admin is not valid any more"""
    account(client)
    value, k = invite(client), Key()
    q = question(client, "add/start", code=value)
    assert key_action(client, "add", sshkey=key(), comment="").status_code \
        == 201
    for given in (value, "AAAA-AAAA"):
        assert call(client, "add/confirm", credential=k.create(q),
                    code=given).status_code == 403
        assert call(client, "add/start", code=given).status_code == 403
    assert WebKey.query.count() == 0
    assert add(client, k).status_code == 200 # after a passh-login


def test_one_code_one_factor(client, mfakey, monkeypatch):
    """Phone and key confirmed at the same time"""
    account(client)
    value, k = invite(client), Key()
    q = question(client, "add/start", code=value)
    monkeypatch.setattr(browser_key, "use_code", lambda u: False)
    assert call(client, "add/confirm", credential=k.create(q), code=value
                ).status_code == 403
    assert WebKey.query.count() == 0 and alice().mfa_method == "choice"


# Second factor imposed by the admin to a user without SSH key
def impose(client, method):
    r = client.patch("/api/v1/users/alice", json={"mfa_method": method})
    assert r.status_code == 200 and r.json["mfa_method"] == method
    return r.json.get("warnings", [])


def phone(client, value):
    """Answers of the two steps"""
    r = start(client, value)
    if r.status_code != 200:
        assert b"only allows a security key" in r.data
        return False
    secret = json.loads(r.data)["secret"]
    return confirm(client, value, code(secret, -1)).status_code == 200


def test_only_a_security_key(client):
    assert account(client, mfa_method="fido2").json["mfa_method"] == "fido2"
    value = invite(client)
    assert status(client, "alice")["factor"] == "fido2"
    assert not phone(client, value)
    assert post(client, "/mfa/web/enroll/confirm", "alice", code=value,
                phone_code="123456", client_ip=IP).status_code == 403
    k = Key()
    assert add(client, k, code=value).status_code == 200
    assert use(client, k) == 200
    # Still imposed with a new code
    value = invite(client)
    assert not phone(client, value)
    assert add(client, Key(), code=value).status_code == 200


def test_only_a_phone(client):
    assert account(client, mfa_method="totp").status_code == 201
    value = invite(client)
    for path in ("add/start", "add/confirm"):
        r = call(client, path, code=value, credential="{}")
        assert r.status_code == 403 and b"only allows a phone" in r.data
    # A wrong code doesn't tell it
    assert b"phone" not in call(client, "add/start", code="AAAA-AAAA").data
    assert phone(client, value)


def test_imposed_later(client):
    account(client)
    value = invite(client)
    assert impose(client, "totp") == [] # the code is still good
    assert impose(client, "choice") == []
    k = Key()
    assert add(client, k, code=value).status_code == 200
    assert impose(client, "fido2") == impose(client, "choice") == []
    assert use(client, k) == 200
    # They only have a key: forgotten at once
    assert "new code" in impose(client, "totp")[0]
    assert call(client, "start").status_code == 417
    assert alice().show_mfa_method() == "choice"
    assert phone(client, invite(client))
    assert impose(client, "totp") == []
    assert "new code" in impose(client, "fido2")[0]
    assert alice().show_phones() == []


def test_key_kept(client, mine):
    """SSH key removed: the key of the browser is kept"""
    key_action(client, "remove", sshkeyhash=alice().sshkeyhash, web="1")
    assert impose(client, "fido2") == [] and use(client, mine) == 200


def test_ssh_key_again(client, key):
    """SSH has its own list"""
    account(client, mfa_method="totp")
    key_action(client, "add", sshkey=key())
    assert alice().web_mfa is None
    assert status(client, "alice")["method"] == "choice"
