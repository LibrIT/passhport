# -*-coding:Utf-8 -*-
"""Lot 3: TOTP backend (enrollment, verification, anti-replay, lockout,
sessions, grace window, choice mode, reset, unlock)"""
import json
import stat
from datetime import datetime, timedelta

import pyotp
import pytest
from cryptography.fernet import Fernet

import config
from app import db
from app.models_mod import user
from app.models_mod.mfa import MfaTotp, MfaSession
from app.views_mod.mfa import mfa, totp

SK = "sk-ssh-ed25519@openssh.com"
SSHC = "192.0.2.10 50000 192.0.2.1 22"
CONN = {"ssh_connection": SSHC, "pid": "4242", "node": "node1"}


@pytest.fixture
def mfakey(tmp_path, monkeypatch):
    path = tmp_path / "mfa.key"
    path.write_text(Fernet.generate_key().decode() + "\n")
    path.chmod(0o600)
    monkeypatch.setattr(config, "TOTP_KEY_FILE", str(path))
    return path


@pytest.fixture
def clock(monkeypatch):
    """Move the passhportd clock: clock.shift(minutes=...)"""
    class Clock:
        offset = timedelta(0)
        def shift(self, **kw):
            self.offset = self.offset + timedelta(**kw)
    c = Clock()
    monkeypatch.setattr(mfa, "now", lambda: datetime.now() + c.offset)
    return c


def create(client, name, key, method):
    r = client.post("/user/create", data={"name": name, "sshkey": key,
                                          "comment": "", "mfa_method": method})
    assert r.status_code == 200, r.data
    return r


def status(client, name):
    r = client.get("/mfa/status/" + name)
    assert r.status_code == 200
    return json.loads(r.data)


def start(client, name):
    return client.post("/mfa/totp/enroll/start", data={"name": name,
                                                       "ssh_connection": SSHC})


def post(client, url, name, **extra):
    data = {"name": name}
    data.update(CONN)
    data.update(extra)
    return client.post(url, data=data)


def code(secret, offset=0):
    t = pyotp.TOTP(secret)
    return t.at(datetime.now() + timedelta(seconds=30 * offset))


def enrolled(client, key, name="alice"):
    """A totp user who confirmed the enrollment, return the secret"""
    create(client, name, key(), "totp")
    secret = json.loads(start(client, name).data)["secret"]
    # previous step: the next verify can use the current one
    r = post(client, "/mfa/totp/enroll/confirm", name, code=code(secret, -1))
    assert r.status_code == 200, r.data
    return secret


# Pure helpers ###############################################################

def test_key_file_rules(tmp_path, mfakey):
    assert totp.key_file_is_private(stat.S_IFREG | 0o600)
    assert not totp.key_file_is_private(stat.S_IFREG | 0o640)
    assert not totp.key_file_is_private(stat.S_IFREG | 0o604)

    token = totp.encrypt_secret("JBSWY3DPEHPK3PXP")
    assert "JBSWY3DPEHPK3PXP" not in token
    assert totp.decrypt_secret(token) == "JBSWY3DPEHPK3PXP"

    # rotation: a new first key, the old one still decrypts
    mfakey.write_text(Fernet.generate_key().decode() + "\n" +
                      mfakey.read_text())
    assert totp.decrypt_secret(token) == "JBSWY3DPEHPK3PXP"

    with pytest.raises(totp.MfaKeyError):
        totp.load_fernet(str(tmp_path / "missing"))
    (tmp_path / "empty").write_text("\n")
    with pytest.raises(totp.MfaKeyError):
        totp.load_fernet(str(tmp_path / "empty"))
    (tmp_path / "other").write_text(Fernet.generate_key().decode())
    with pytest.raises(totp.MfaKeyError):
        totp.decrypt_secret(token, str(tmp_path / "other"))


def test_match_counter():
    secret = totp.new_secret()
    assert len(secret) == 32
    now = 1_800_000_000
    t = pyotp.TOTP(secret)
    for offset in (-1, 0, 1):
        assert totp.match_counter(secret, t.at(now + 30 * offset), now) == \
               totp.counter_at(now) + offset
    for offset in (-2, 2):
        assert totp.match_counter(secret, t.at(now + 30 * offset), now) is None
    assert totp.match_counter(secret, "", now) is None
    assert totp.match_counter(secret, "12345a", now) is None
    assert totp.match_counter(secret, " " + t.at(now) + " ", now) is not None


def test_qr_and_uri():
    uri = totp.provisioning_uri(totp.new_secret(), "alice@example.com")
    assert uri.startswith("otpauth://totp/PaSSHport:alice%40example.com?")
    assert "issuer=PaSSHport" in uri
    assert len(totp.ascii_qr(uri).splitlines()) > 10


def test_client_ip():
    assert mfa.client_ip(SSHC) == "192.0.2.10"
    assert mfa.client_ip("2001:db8::1 5000 2001:db8::2 22") == "2001:db8::1"
    assert mfa.client_ip("") is None
    assert mfa.client_ip("nope 1 2 3") is None
    assert mfa.client_ip("192.0.2.10 50000") is None


# Status and enrollment ######################################################

def test_status_none_and_fido2(client, key):
    create(client, "nobody", key(), "none")
    create(client, "keyuser", key(SK), "fido2")
    assert status(client, "nobody")["state"] == "none"
    assert status(client, "keyuser") == dict(status(client, "keyuser"),
                                             method="fido2", state="none")
    assert client.get("/mfa/status/ghost").status_code == 417


def test_enrollment(client, key, mfakey):
    create(client, "alice", key(), "totp")
    s = status(client, "alice")
    assert s["method"] == "totp" and s["state"] == "pending"
    assert s["enroll_before"]

    first = json.loads(start(client, "alice").data)
    second = json.loads(start(client, "alice").data)
    # a new secret on every start while not confirmed
    assert first["secret"] != second["secret"]
    assert "otpauth://" in second["uri"] and second["qr"]

    stored = MfaTotp.query.first()
    assert second["secret"] not in stored.secret # encrypted

    r = post(client, "/mfa/totp/enroll/confirm", "alice",
             code=code(first["secret"]))
    assert r.status_code == 403 # the first secret is forgotten
    r = post(client, "/mfa/totp/enroll/confirm", "alice",
             code=code(second["secret"]))
    assert r.status_code == 200
    assert status(client, "alice")["state"] == "enrolled"
    assert MfaSession.query.count() == 1

    # never again
    assert start(client, "alice").status_code == 409


def test_secret_never_shown(client, key, mfakey):
    secret = enrolled(client, key)
    for url in ("/user/show/alice", "/api/user/show/alice", "/api/user/list",
                "/mfa/status/alice"):
        r = client.get(url)
        assert secret not in r.data.decode(), url
    assert secret not in repr(MfaTotp.query.first())


def test_enrollment_window(client, key, mfakey, clock):
    create(client, "alice", key(), "totp")
    clock.shift(hours=config.TOTP_ENROLL_HOURS + 1)
    assert status(client, "alice")["state"] == "expired"
    assert start(client, "alice").status_code == 403

    # an admin reset opens a new window
    assert client.post("/mfa/totp/reset", data={"name": "alice"}
                       ).status_code == 200
    assert status(client, "alice")["state"] == "pending"
    assert start(client, "alice").status_code == 200


def test_key_file_missing_fails_closed(client, key, tmp_path, monkeypatch):
    monkeypatch.setattr(config, "TOTP_KEY_FILE", str(tmp_path / "missing"))
    create(client, "alice", key(), "totp")
    r = start(client, "alice")
    assert r.status_code == 500
    assert MfaTotp.query.count() == 0


def test_start_refused_for_other_methods(client, key, mfakey):
    create(client, "nobody", key(), "none")
    assert start(client, "nobody").status_code == 403


# Verification ###############################################################

def test_verify_and_replay(client, key, mfakey):
    secret = enrolled(client, key)
    good = code(secret)
    assert post(client, "/mfa/totp/verify", "alice", code=good
                ).status_code == 200
    r = post(client, "/mfa/totp/verify", "alice", code=good)
    assert r.status_code == 403 # replayed
    assert MfaTotp.query.first().failed_count == 1


def test_lockout(client, key, mfakey, clock):
    secret = enrolled(client, key)
    for _ in range(config.TOTP_MAX_FAILURES):
        r = post(client, "/mfa/totp/verify", "alice", code="000000")
    assert r.status_code == 403
    s = status(client, "alice")
    assert s["locked"] and s["locked_until"]

    # while locked the right code is not even evaluated
    r = post(client, "/mfa/totp/verify", "alice", code=code(secret))
    assert r.status_code == 403 and b"locked" in r.data

    clock.shift(minutes=config.TOTP_LOCKOUT_MINUTES + 1)
    assert not status(client, "alice")["locked"]
    assert post(client, "/mfa/totp/verify", "alice", code=code(secret)
                ).status_code == 200


def test_unlock(client, key, mfakey, monkeypatch):
    monkeypatch.setattr(config, "TOTP_LOCKOUT_MINUTES", 0) # admin unlock
    secret = enrolled(client, key)
    for _ in range(config.TOTP_MAX_FAILURES):
        post(client, "/mfa/totp/verify", "alice", code="000000")
    assert status(client, "alice")["locked"]
    assert client.post("/mfa/totp/unlock", data={"name": "alice"}
                       ).status_code == 200
    assert post(client, "/mfa/totp/verify", "alice", code=code(secret)
                ).status_code == 200


def test_verify_needs_connection(client, key, mfakey):
    secret = enrolled(client, key)
    r = client.post("/mfa/totp/verify", data={"name": "alice",
                                              "code": code(secret)})
    assert r.status_code == 417


# Sessions and grace window ##################################################

def test_session_check(client, key, mfakey, clock):
    enrolled(client, key)
    url = "/mfa/session/check"
    assert post(client, url, "alice").status_code == 200
    assert post(client, url, "alice", pid="4243").status_code == 403
    assert post(client, url, "alice", node="node2").status_code == 403
    assert post(client, url, "alice",
                ssh_connection="192.0.2.10 50001 192.0.2.1 22"
                ).status_code == 403
    clock.shift(hours=config.MFA_SESSION_MAX_HOURS, minutes=1)
    assert post(client, url, "alice").status_code == 403
    assert MfaSession.query.count() == 0 # purged


def test_grace(client, key, mfakey, clock, monkeypatch):
    enrolled(client, key)
    url = "/mfa/grace/check"
    other = "192.0.2.10 60000 192.0.2.1 22"
    assert post(client, url, "alice", ssh_connection=other).status_code == 200
    assert post(client, url, "alice",
                ssh_connection="198.51.100.7 60000 192.0.2.1 22"
                ).status_code == 403
    clock.shift(minutes=config.GRACE_MINUTES + 1)
    assert post(client, url, "alice", ssh_connection=other).status_code == 403

    clock.shift(minutes=-config.GRACE_MINUTES - 1)
    monkeypatch.setattr(config, "GRACE_MINUTES", 0)
    assert post(client, url, "alice", ssh_connection=other).status_code == 403


def test_grace_only_for_totp(client, key, mfakey):
    create(client, "nobody", key(), "none")
    create(client, "chooser", key(), "choice")
    for name in ("nobody", "chooser"):
        assert post(client, "/mfa/grace/check", name).status_code == 403


def test_purge(client, key, mfakey, clock):
    enrolled(client, key)
    assert b"0 expired" in client.get("/mfa/session/purge").data
    clock.shift(hours=config.MFA_SESSION_MAX_HOURS + 1)
    assert b"1 expired" in client.get("/mfa/session/purge").data


# Method changes, reset, deletion ############################################

def test_leaving_totp_deletes_secret(client, key, mfakey):
    enrolled(client, key)
    r = client.post("/user/edit", data={"name": "alice", "new_name": "",
                                        "new_sshkey": "", "new_comment": "",
                                        "new_mfa_method": "none"})
    assert r.status_code == 200, r.data
    assert MfaTotp.query.count() == 0 and MfaSession.query.count() == 0
    assert status(client, "alice")["state"] == "none"

    # back to totp: a new enrollment
    client.post("/user/edit", data={"name": "alice", "new_name": "",
                                    "new_sshkey": "", "new_comment": "",
                                    "new_mfa_method": "totp"})
    assert status(client, "alice")["state"] == "pending"


def test_reset(client, key, mfakey):
    enrolled(client, key)
    assert client.post("/mfa/totp/reset", data={"name": "alice"}
                       ).status_code == 200
    assert MfaTotp.query.count() == 0 and MfaSession.query.count() == 0
    assert status(client, "alice")["state"] == "pending"
    assert start(client, "alice").status_code == 200


def test_delete_user(client, key, mfakey):
    enrolled(client, key)
    assert client.get("/user/delete/alice").status_code == 200
    assert MfaTotp.query.count() == 0 and MfaSession.query.count() == 0


# Choice #####################################################################

def test_choice_totp(client, key, mfakey):
    create(client, "ext", key(), "choice")
    assert status(client, "ext")["state"] == "pending"
    secret = json.loads(start(client, "ext").data)["secret"]
    assert post(client, "/mfa/totp/enroll/confirm", "ext", code=code(secret)
                ).status_code == 200
    s = status(client, "ext")
    assert s["method"] == "totp" and s["state"] == "enrolled"


def test_choice_fido2(client, key, mfakey, authorized_keys):
    classic = key()
    create(client, "ext", classic, "choice")
    client.post("/user/sshkey/add", data={"name": "ext", "sshkey": key(),
                                          "comment": ""})
    assert post(client, "/mfa/choice/fido2", "ext", sshkey=key()
                ).status_code == 417 # not a security key

    sk = key(SK)
    r = post(client, "/mfa/choice/fido2", "ext", sshkey=sk)
    assert r.status_code == 200, r.data
    u = user.User.query.filter_by(name="ext").first()
    assert u.mfa_method == "fido2" and u.sshkey == sk and \
           len(u.extrakeys) == 2
    # the old keys are kept, disabled
    lines = authorized_keys().splitlines()
    assert len(lines) == 3 and "verify-required " + sk in lines[0]
    assert all('expiry-time="20000101"' in l for l in lines[1:])

    # done: no second choice until an admin sets choice again
    assert post(client, "/mfa/choice/fido2", "ext", sshkey=key(SK)
                ).status_code == 403


def test_choice_fido2_key_of_another_user(client, key, mfakey):
    sk = key(SK)
    create(client, "keyuser", sk, "fido2")
    create(client, "ext", key(), "choice")
    assert post(client, "/mfa/choice/fido2", "ext", sshkey=sk
                ).status_code == 417


def test_choice_expired(client, key, mfakey, clock):
    create(client, "ext", key(), "choice")
    clock.shift(hours=config.TOTP_ENROLL_HOURS + 1)
    assert status(client, "ext")["state"] == "expired"
    assert post(client, "/mfa/choice/fido2", "ext", sshkey=key(SK)
                ).status_code == 403
    assert start(client, "ext").status_code == 403


def test_no_deadline(client, key, mfakey, clock, monkeypatch):
    monkeypatch.setattr(config, "TOTP_ENROLL_HOURS", 0)
    create(client, "alice", key(), "totp")
    clock.shift(days=365)
    assert status(client, "alice")["state"] == "pending"


def test_state_in_user_show(client, key, mfakey):
    create(client, "alice", key(), "totp")
    assert "MFA: totp (pending enrollment until" in \
           client.get("/user/show/alice").data.decode()
    enrolled(client, key, "bob")
    assert "MFA: totp (enrolled)" in client.get("/user/show/bob").data.decode()
    shown = json.loads(client.get("/api/user/show/bob").data)[0]
    assert shown["mfa_method"] == "totp" and shown["mfa_state"] == "enrolled"
    create(client, "nobody", key(), "none")
    assert "MFA: none\n" in client.get("/user/show/nobody").data.decode()
