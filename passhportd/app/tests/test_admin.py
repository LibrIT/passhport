# -*-coding:Utf-8 -*-
"""Every command of passhport-admin, on the real API v1 (without network)"""
import re
import runpy
import sys
from pathlib import Path
from types import ModuleType, SimpleNamespace

import pytest

from app.models_mod.passentry import Passentry
from app.models_mod.target import Target
from app.models_mod.user import User
from app.views_mod import v1
from app import db

ADMIN = Path(__file__).parents[3] / "passhport-admin"
pytest.importorskip("docopt")
pytestmark = pytest.mark.skipif(not ADMIN.exists(), reason="passhportd alone")


@pytest.fixture
def admin(client, monkeypatch, capsys):
    """admin("user create bob", key) -> what is printed"""
    config = ModuleType("config")
    config.url_passhport, config.certificate_path = "http://b/", True
    config.API = {"token_command": "", "token_cache": ""}
    for name in [m for m in sys.modules if m.split(".")[0] == "manager"]:
        monkeypatch.delitem(sys.modules, name)
    monkeypatch.syspath_prepend(str(ADMIN))
    with monkeypatch.context() as m:
        m.setitem(sys.modules, "config", config)
        from manager import prompt_functions, requests_functions as req
        assert prompt_functions

    def send(method, url, json=None, params=None, **_):
        assert url.startswith("http://b/api/v1/"), url
        r = client.open(url[len("http://b"):], method=method, json=json,
                        query_string=params)
        return SimpleNamespace(status_code=r.status_code, ok=r.status_code
                               < 400, json=lambda: r.get_json(force=True))
    monkeypatch.setattr(req, "send", send)
    used = set()

    def run(command, *more, answers=()):
        argv = command.split() + [str(a) for a in more]
        used.add(tuple(argv[:2]))
        answers = iter(answers)
        for name in ("requests_functions", "prompt_functions", "user",
                     "target", "usergroup", "targetgroup"):
            monkeypatch.setattr(sys.modules["manager." + name], "input",
                                lambda *_: next(answers))
        monkeypatch.setattr(sys, "argv", ["passhport-admin"] + argv)
        with pytest.raises(SystemExit) as end:
            runpy.run_path(str(ADMIN / "passhport-admin"),
                           run_name="__main__")
        assert list(answers) == [], "questions not asked"
        out = capsys.readouterr().out
        if "ERROR: " in out or "OK: " in out: # for the scripts
            assert end.value.code == int("ERROR: " in out), out
        return out
    run.used = used
    yield run
    for name in [m for m in sys.modules if m.split(".")[0] == "manager"]:
        del sys.modules[name]


def test_every_command(admin, key, monkeypatch):
    k, k2, sk = key(), key(), key("sk-ssh-ed25519@openssh.com")
    # Users
    assert admin("user list") == "No user in database.\n"
    assert admin("user create bob", k, "--comment=The boss") == \
        'OK: "bob" -> created\n'
    assert "ERROR: " in admin("user create bob", k)
    admin("user create al", sk, "--mfa=fido2")
    assert admin("user list") == "al\nbob\n"
    assert admin("user search BO") == "bob\n"
    assert admin("user search zz") == \
        'No user matching the pattern "zz" found.\n'
    shown = admin("user show bob")
    assert shown.startswith("Email: bob\nSSH key: " + k + "\nSSH key date: 2")
    assert "\nComment: The boss\nMFA: none\n" in shown
    assert admin("user show nobody") == 'ERROR: no user "nobody"\n'
    assert admin("user edit bob", "--newname=rob", "--newsshkey=" + k2,
                 "--newcomment=PASSHPORTREMOVECOMMENT", "--newmfa=choice") == \
        'OK: "bob" -> edited\n'
    rob = User.query.filter_by(name="rob").one()
    assert (rob.sshkey, rob.comment, rob.mfa_method) == (k2, "", "choice")
    # Nothing given, nothing changed
    assert "edited" in admin("user edit rob", "--newcomment=")
    assert "now a superadmin" in admin("user toggleadmin rob")
    assert "web interface superadmin" in admin("user show rob")
    assert "no more" in admin("user toggleadmin rob")
    assert "MFA reset" in admin("user mfareset -f rob")
    assert "aborted" in admin("user mfareset rob", answers=["n"])
    assert "unlocked" in admin("user mfaunlock rob")
    # Local account, end and hours
    assert "LDAP" not in admin("user show rob") + admin(
        "user edit rob --newlocal=yes --newends=2099-3",
        "--newhours=mon-fri 8:00-19:00")
    shown = admin("user show rob")
    assert "waiting for the first login" in shown
    assert "2099-03-01 00:00:00" in shown and "mon-fri 08:00-19:00" in shown
    assert "Code for rob: " in admin("user code rob")
    assert "true or false" in admin("user edit rob --newlocal=maybe")
    admin("user edit rob --newlocal=no --newends=none --newhours=none")
    shown = admin("user show rob")
    assert "Local" not in shown and "Hours" not in shown
    out = admin("user create tmp --local --ends=2099-01-31T18", key())
    assert "created" in out and "Code for tmp: " in out
    admin("user delete -f tmp")
    assert "added" in admin("user addkey rob", k, "--comment=2nd")
    primary, other = admin("user listkeys rob").splitlines()
    assert primary.startswith("primary ") and other.endswith(" " + k)
    assert "additional" in other
    # The hash as ssh-keygen writes it
    base64 = User.hash(k)
    assert "removed" in admin("user rmkey rob", base64)

    # Targets
    assert admin("target create db db.lan --type=postgresql "
                 "--sessiondur=5") == 'OK: "db" -> created\n'
    admin("target create web 10.0.0.1 --login=adm --port=2222 "
          "--changekey=no --changepwd=yes", "--sshoptions=-o A=b",
          "--comment=x y")
    assert admin("target list") == "db\nweb\n"
    assert admin("target search we%") == "web\n"
    web = Target.query.filter_by(name="web").one()
    assert (web.login, web.port, web.changekey, web.changepwd, web.sshoptions,
            web.comment) == ("adm", 2222, False, True, "-o A=b", "x y")
    web.passentries += [Passentry("20260101T1015", "first"),
                        Passentry("20260102T1015", "second")]
    db.session.commit()
    shown = admin("target show web")
    assert "Port: 2222\nSSH options: -o A=b\nChange password: True" in shown
    assert shown.endswith("2026-01-02T10:15:00: second\n"
                          "2026-01-01T10:15:00: first\n")
    assert "Session duration: 5h" in admin("target show db")
    admin("target edit web --newname=www --newport=22 --newhostname=h "
          "--newlogin=root --newchangekey=yes --newchangepwd=no")
    db.session.expire_all()
    assert (web.name, web.port, web.hostname, web.login, web.changekey,
            web.changepwd) == ("www", 22, "h", "root", True, False)
    assert "session" not in admin("target edit db --sessiondur=7")
    assert "Session duration: 7h" in admin("target show db")
    monkeypatch.setattr(sys.modules["manager.target"], "ask_password",
                        lambda: "secret")
    admin("target create win win.lan --type=rdp --login=svc --password")
    win = Target.query.filter_by(name="win").one()
    assert win.read_secret() == "secret"
    assert "Password: set" in admin("target show win")
    win.hostkey = "aa"
    db.session.commit()
    assert "remembers" in admin("target forgetcertificate win")
    db.session.expire_all()
    assert win.hostkey is None
    assert "deleted" in admin("target delete win", "-f")
    codes = iter((0, 255))
    monkeypatch.setattr(v1, "try_connection", lambda t: (next(codes), "ssh x"))
    assert admin("target checkaccess H") == "OK:   h\twww\n"
    assert "code -> 255): ssh x" in admin("target checkaccess ww_")
    assert "No target" in admin("target checkaccess db") # not ssh

    # Accesses and groups
    for kind in ("usergroup", "targetgroup"):
        for name in ("one", "two"):
            admin(kind + " create " + name + " --comment=c")
        assert admin(kind + " list") == "one\ntwo\n"
        assert admin(kind + " search tw") == "two\n"
        assert "edited" in admin(kind + " edit two --newcomment=d")
    for command, start in (
            ("target adduser rob www", "users: rob"),
            ("target addusergroup one www", "Usergroup list: one"),
            ("targetgroup adduser rob one", "User list: rob"),
            ("targetgroup addusergroup one one", "Usergroup list: one")):
        kind, name = command.split()[0], command.split()[-1]
        assert " added to " in admin(command, "--expires-at=2099-3-1T18")
        assert start + " (expires at 2099-03-01T18:00:00)" in \
            admin(kind + " show " + name)
        admin(command, "--expires-at=unlimited")
        assert start + "\n" in admin(kind + " show " + name)
    for command, start in (
            ("usergroup adduser rob one", "User list: rob"),
            ("usergroup addusergroup two one", "Usergroup list: two"),
            ("targetgroup addtarget www one", "Target list: www"),
            ("targetgroup addtargetgroup two one", "Targetgroup list: two")):
        assert " added to " in admin(command)
        assert start + "\n" in admin(command.split()[0] + " show one")
    assert "following targetgroups: one\n" in admin("target show www")
    assert "can access this target: rob\n" in admin("target show www")
    assert "Details in access:\nwww\n" in admin("user show rob")
    for command in ("target adduser rob www", "target addusergroup one www",
                    "targetgroup adduser rob one",
                    "targetgroup addusergroup one one",
                    "targetgroup addtarget www one",
                    "targetgroup addtargetgroup two one"):
        assert " removed from " in admin(command.replace(" add", " rm"))
        assert "ERROR" in admin(command.replace(" add", " rm"))

    # Second factor of a group
    admin("usergroup adduser al two")
    text = admin("user setmfa fido2 --usergroup=one --dry-run")
    assert "DRY RUN" in text and "Skipped (no security key): rob" in text
    text = admin("user setmfa totp --usergroup=one", answers=["y"])
    assert text.endswith("OK: 2 user(s) set to totp\n  al: fido2 -> totp\n"
                         "  rob: choice -> totp\n")
    assert "1 user(s)" in admin("user setmfa none -f al")
    for command in ("adduser rob one", "addusergroup two one"):
        assert " removed " in admin("usergroup " + command.replace("add",
                                                                   "rm"))

    # Deletion
    assert "aborted" in admin("user delete rob", answers=["n"])
    assert 'OK: "rob" -> deleted' in admin("user delete rob", answers=["y"])
    for command in ("user delete al", "target delete www",
                    "usergroup delete one", "targetgroup delete one"):
        assert "-> deleted" in admin(command, "-f")
        assert "ERROR: no " in admin(command, "-f")

    # Nothing is forgotten here
    usage = (ADMIN / "passhport-admin").read_text(encoding="utf8")
    commands = set()
    for kind, actions in re.findall(r"^    passhport-admin (\w+) "
                                    r"(\([\w |]+\)|\w+)", usage, re.M):
        commands |= {(kind, a) for a in re.findall(r"\w+", actions)}
    assert commands - admin.used == set()


def test_questions(admin, key):
    """Without parameters, passhport-admin asks"""
    admin("user create", answers=["bob", key(), "c", ""])
    admin("user edit", answers=["bob", "", "", "", "y", ""])
    assert User.query.one().comment == ""
    admin("target create", answers=["web", "h", "", "", "", "", "", "c"])
    admin("target edit", answers=["web", "", "h2", "", "", "", "", "", "",
                                  "new"])
    t = Target.query.one()
    assert (t.hostname, t.comment, t.login, t.port) == ("h2", "new", "root",
                                                        22)
    admin("target edit", answers=["web", "", "", "postgresql", "5432", "3",
                                  "", ""])
    admin("target adduser", answers=["bob", "web", "2099"])
    assert "bob (expires at 2099-01-01T00:00:00)" in admin(
        "target show", answers=["web"])
    assert "deleted" in admin("target delete", answers=["web", "Y"])


def test_older_server(admin, monkeypatch):
    def html():
        raise ValueError
    monkeypatch.setattr(
        sys.modules["manager.requests_functions"], "send",
        lambda *a, **k: SimpleNamespace(status_code=404, ok=False, json=html))
    assert "same version" in admin("user list")


def test_names_in_addresses(admin, monkeypatch):
    seen = []
    monkeypatch.setattr(
        sys.modules["manager.requests_functions"], "send",
        lambda method, url, **k: seen.append(url) or SimpleNamespace(
            status_code=204))
    admin("target rmuser", "../a?b#c", "x y")
    for name in ("..", "."): # bob would be deleted
        assert "wrong name" in admin("target rmuser bob", name)
    assert seen == ["http://b/api/v1/targets/x%20y/users/..%2Fa%3Fb%23c"]
