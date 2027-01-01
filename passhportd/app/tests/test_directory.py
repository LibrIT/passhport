# -*-coding:Utf-8 -*-
"""Users who left the LDAP: their accesses are closed"""
import time

import pytest
from ldap3.core.exceptions import LDAPException

import config
from app import db
from app.models_mod.user import User
from app.views_mod.user import directory, user as users
from app.views_mod import utilities as utils

from .test_local_accounts import api  # noqa: F401
from .test_mfa_totp import clock, mfakey  # noqa: F401


@pytest.fixture
def ldap(client, api, key, monkeypatch):  # noqa: F811
    class Ldap:
        people = {}
        down = False
        mails = []

        @staticmethod
        def check(times=1):
            for _ in range(times):
                directory.check()
            db.session.expire_all()
    Ldap.people, Ldap.mails = {}, []

    class Connection:
        def unbind(self):
            pass

    def look_for(connection, name):
        if Ldap.down:
            raise LDAPException("socket closed")
        return Ldap.people.get(name, [])
    monkeypatch.setattr(config, "LDAP_CHECK", True)
    monkeypatch.setattr(config, "LDAPURI", "ldap.example")
    monkeypatch.setattr(config, "HTACCESSFILE", "None")
    monkeypatch.setattr(directory, "connect", Connection)
    monkeypatch.setattr(directory, "look_for", look_for)
    monkeypatch.setattr(users, "useruid", lambda s, l: bool(
        Ldap.people.get(l)))
    monkeypatch.setattr(utils, "notif",
                        lambda msg, *a, **k: Ldap.mails.append(msg))
    for name in ("ann", "bob"):
        assert api("POST", "users", {"name": name, "ssh_key": key()})[0] == 201
        Ldap.people[name] = [("id-" + name, False)]
    assert api("POST", "users", {"name": "robot", "ssh_key": key()})[0] == 201
    Ldap.mails.clear()
    return Ldap


def shown(api, name="bob"):  # noqa: F811
    return api("GET", "users/" + name)[1]


def closed(client, name="bob"):
    return client.get("/internal/user/closed/" + name).data.decode()


def test_somebody_leaves(client, api, ldap):  # noqa: F811
    assert api("POST", "targets", {"name": "web", "hostname": "h"})[0] == 201
    assert api("PUT", "targets/web/users/bob")[0] in (200, 201, 204)
    ldap.check()
    assert not closed(client)
    ldap.mails.clear()
    del ldap.people["bob"]
    ldap.check()
    assert not closed(client) # a replica may be late
    assert directory.state()["next"] <= time.time() + directory.AGAIN
    ldap.check()
    assert "directory" in closed(client)
    assert shown(api)["deactivated"] and shown(api)["ended"]
    assert shown(api)["deactivated_why"] == "not in the LDAP any more"
    assert api("GET", "users/bob/access")[1]["items"] == []
    assert api("GET", "targets/web/access")[1]["items"] == []
    assert not closed(client, "ann") and not closed(client, "robot")
    assert len(ldap.mails) == 1 and "bob" in ldap.mails[0]
    ldap.check(2)
    assert len(ldap.mails) == 1
    # In the lists and on the dashboard
    line = [u for u in client.get("/internal/users/overview").get_json(
        force=True)["items"] if u["name"] == "bob"][0]
    assert line["deactivated"] and line["targets"] == 0
    found = client.get("/internal/dashboard/admin").get_json(force=True)
    assert found["directory"]["deactivated"] == ["bob"]
    assert found["directory"]["never_seen"] == ["robot"]


def test_disabled_then_enabled(client, api, ldap):  # noqa: F811
    ldap.check()
    ldap.people["bob"] = [("id-bob", True)]
    ldap.check()
    assert closed(client)
    ldap.people["bob"] = [("id-bob", False)]
    ldap.check()
    assert not closed(client)


def test_the_same_name_for_somebody_else(client, api, ldap):  # noqa: F811
    ldap.check()
    ldap.people["bob"] = [("id-new", False)]
    ldap.check()
    assert "somebody else" in shown(api)["deactivated_why"]
    ldap.check(2)
    assert closed(client)
    # Left, then another one comes with this name
    ldap.people["robot"] = [("id-robot", False)]
    del ldap.people["ann"]
    ldap.check(2)
    ldap.people["ann"] = [("id-new2", False)]
    ldap.check(2)
    assert closed(client, "ann")
    ldap.people["ann"] = [("id-ann", False)]
    ldap.check()
    assert not closed(client, "ann")


def test_without_number_an_admin_decides(client, api, ldap):  # noqa: F811
    ldap.people["bob"] = [("", False)]
    ldap.check()
    del ldap.people["bob"]
    ldap.check(2)
    ldap.people["bob"] = [("", False)]
    ldap.check(2)
    assert closed(client)
    assert api("PATCH", "users/bob", {"deactivated": True})[0] == 422
    assert api("PATCH", "users/bob", {"deactivated": False})[0] == 200
    ldap.check(2)
    assert not closed(client)


def test_kept_as_a_local_account(client, api, ldap):  # noqa: F811
    ldap.check()
    del ldap.people["bob"]
    ldap.check(2)
    assert api("PATCH", "users/bob", {"local": True})[0] == 200
    assert not closed(client) and shown(api)["local"]
    ldap.check(3)
    assert not closed(client)


def test_disabled_but_kept_as_local(client, api, ldap):  # noqa: F811
    ldap.check()
    assert api("PATCH", "users/bob", {"local": True})[0] == 409
    ldap.people["bob"] = [("id-bob", True)]
    ldap.check()
    assert api("PATCH", "users/bob", {"local": True})[0] == 200
    ldap.check(2)
    assert not closed(client)


def test_the_ldap_is_down(client, api, ldap):  # noqa: F811
    ldap.check()
    ldap.down = True
    ldap.check(5)
    assert not closed(client) and directory.state()["error"]
    assert directory.figures()["error"] == ""
    directory.save(ok=1)
    assert "socket" in directory.figures()["error"]


def test_everybody_disappears(client, api, key, ldap):  # noqa: F811
    for i in range(8):
        name = "u%d" % i
        assert api("POST", "users", {"name": name, "ssh_key": key()})[0] == 201
        ldap.people[name] = [(name, False)]
    ldap.check()
    people, ldap.people = ldap.people, {}
    ldap.mails.clear()
    ldap.check(3)
    assert not closed(client) and len(ldap.mails) == 1
    assert len(directory.figures()["held"]) == 10
    ldap.people = people
    ldap.check()
    assert directory.figures()["held"] == []
    assert client.post("/internal/directory/confirm").status_code == 409
    ldap.people = {}
    ldap.check()
    assert client.post("/internal/directory/confirm").data == b"OK"
    db.session.expire_all()
    assert closed(client) and closed(client, "u3")
    assert not closed(client, "robot")


def test_nobody_is_found_any_more(client, api, ldap):  # noqa: F811
    ldap.check()
    for wrong in ({}, {n: [("new-" + n, False)] for n in ldap.people}):
        right, ldap.people = ldap.people, wrong
        ldap.mails.clear()
        ldap.check(3)
        assert not closed(client) and not closed(client, "ann")
        assert directory.figures()["held"] == ["ann", "bob"]
        assert len(ldap.mails) == 1 and "ann, bob" in ldap.mails[0]
        ldap.people = right
        ldap.check()
        assert directory.figures()["held"] == []


def test_disabled_at_the_first_look_then_a_newcomer(client, api,
                                                    ldap):  # noqa: F811
    ldap.people["bob"] = [("id-bob", True)]
    ldap.check()
    assert closed(client)
    ldap.people["bob"] = [("id-new", False)]
    ldap.check(2)
    assert closed(client)
    ldap.people["bob"] = [("id-bob", False)]
    ldap.check()
    assert not closed(client)


def test_renamed(client, api, ldap):  # noqa: F811
    ldap.check()
    assert api("PATCH", "users/bob", {"name": "bobby"})[0] == 200
    ldap.check(3)
    assert not closed(client, "bobby")
    assert "bobby" in directory.figures()["never_seen"]
    # Renamed in the LDAP, then here
    ldap.people["anna"] = ldap.people.pop("ann")
    ldap.people["robot"] = [("id-robot", False)]
    ldap.check(2)
    assert closed(client, "ann")
    assert api("PATCH", "users/ann", {"name": "anna"})[0] == 200
    ldap.check()
    assert not closed(client, "anna")


@pytest.mark.parametrize("more,wanted", [
    ({"entryUUID": "a-b"}, ("a-b", False)),
    ({"userAccountControl": "514"}, ("", True)),
    ({"nsUniqueId": "c-d"}, ("c-d", False))])
def test_the_real_search(client, monkeypatch, more, wanted):
    """Each LDAP says which attributes it knows, and ldap3 refuses to ask for
       the others: this schema must not be read"""
    from ldap3 import MOCK_SYNC, Connection

    def connection(server, user, **options):
        assert server.get_info == "NO_INFO"
        made = Connection(server, client_strategy=MOCK_SYNC)
        made.strategy.add_entry("cn=bob,dc=x", dict(
            {"cn": "bob", "objectClass": "person"}, **more))
        made.bind()
        return made
    monkeypatch.setattr(directory, "Connection", connection)
    monkeypatch.setattr(config, "LDAPBASE", "dc=x")
    monkeypatch.setattr(config, "LDAPFIELD", "cn")
    made = directory.connect()
    assert directory.look_for(made, "nobody") == []
    assert directory.look_for(made, "bob") == [wanted]


def test_one_node_at_a_time(client, ldap):
    assert directory.take_turn()
    assert not directory.take_turn()
    directory.save(next=int(time.time()) - 1)
    assert directory.take_turn() and not directory.take_turn()
    directory.save(next=int(time.time()) + 10 ** 6) # the clock went back
    assert directory.take_turn()


def test_off(client, ldap, monkeypatch):
    monkeypatch.setattr(config, "LDAP_CHECK", False)
    monkeypatch.setattr(directory, "check", lambda: 1 / 0)
    client.get("/internal/connection/ssh/checkandterminate")
    assert directory.figures() == {}


def test_entries_of_the_directories():
    def entry(**found):
        return directory.read({"raw_attributes": {
            k: v if isinstance(v, list) else [v] for k, v in found.items()}})
    assert entry(objectGUID=b"\x01\xff", userAccountControl=b"512",
                 accountExpires=b"9223372036854775807") == ("01ff", False)
    assert entry(userAccountControl=b"514") == ("", True)
    assert entry(accountExpires=b"132000000000000000") == ("", True)
    assert entry(accountExpires=b"0", entryUUID=b"a-b") == ("a-b", False)
    assert entry(nsAccountLock=b"TRUE", ipaUniqueID=b"c") == ("c", True)
    assert entry(pwdAccountLockedTime=b"000001010000Z") == ("", True)
    assert entry(pwdAccountLockedTime=b"20270101120000Z") == ("", False)
    assert entry(entryUUID=[], nsAccountLock=[]) == ("", False)


def sso(client, subject="s1", name="bob", **data):
    r = client.post("/internal/user/sso", data=dict(
        {"issuer": "https://sso", "subject": subject, "name": name}, **data))
    return r.get_json(force=True, silent=True) or r.data.decode()


def test_sso_keeps_the_number(client, api, ldap):  # noqa: F811
    assert sso(client, name="BOB") == {"name": "bob", "confirm": False}
    assert shown(api)["sso"]
    # The name changed there, then somebody else takes it
    assert sso(client, name="robert")["name"] == "bob"
    assert sso(client, "s2") == "ERROR: linked"
    assert sso(client, "s3", "nobody") == "ERROR: unknown"
    assert sso(client, "s1", issuer="https://other") == "ERROR: linked"
    assert api("PATCH", "users/bob", {"sso": False})[0] == 200
    assert sso(client, "s2")["name"] == "bob"
    assert api("PATCH", "users/ann", {"ends": "2020-01-01T00:00:00"})[0] == 200
    assert sso(client, "s4", "ann").startswith("Closed: ")
    assert not shown(api, "ann")["sso"]


def test_sso_of_a_local_account(client, api, ldap):  # noqa: F811
    assert api("POST", "users", {"name": "guest", "web_only": True,
                                 "local": True})[0] == 201
    assert sso(client, "s9", "guest") == "ERROR: local"


def test_sso_of_a_superadmin(client, api, ldap):  # noqa: F811
    assert api("PATCH", "users/ann", {"superadmin": True})[0] == 200
    assert sso(client, "s1", "ann") == {"name": "ann", "confirm": True}
    assert not shown(api, "ann")["sso"]
    assert not sso(client, "s1", "ann", confirmed="1")["confirm"]
    assert not sso(client, "s1", "ann")["confirm"]
    found = client.get("/internal/sso/emergency").get_json(force=True)
    assert found == {"superadmins": ["ann"], "ready": []}
    assert api("PATCH", "users/ann", {"no_sso": True})[0] == 200
    assert client.get("/internal/sso/emergency").get_json(
        force=True)["ready"] == ["ann"]
