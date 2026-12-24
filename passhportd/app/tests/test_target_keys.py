# -*-coding:Utf-8 -*-
"""One SSH key per target: rotation against a fake server. ssh is replaced,
but the commands sent to the target are really run by a shell."""
import json
import os
import shutil
import subprocess

import pytest
from cryptography.hazmat.primitives import serialization

import config
from app import db
from app.models_mod.target import Target
from app.models_mod.targetkey import Targetkey
from app.views_mod.target import keys

SH = shutil.which("sh")
pytestmark = pytest.mark.skipif(SH is None, reason="needs a shell")
real_run = subprocess.run
LOCAL = {"REMOTE_ADDR": "127.0.0.1"}


def public_of(path):
    with open(path, "rb") as f:
        return serialization.load_ssh_private_key(
            f.read(), None).public_key().public_bytes(
            serialization.Encoding.OpenSSH,
            serialization.PublicFormat.OpenSSH).decode()


class Server(object):
    """One home directory by login, reached by the fake ssh"""

    def __init__(self, path):
        self.path, self.calls, self.down = path, [], False
        self.refuse_new = self.wrong_key = False
        self.hosts, self.asked = {}, []
        self.hostkey = keys.new_keypair()[1]
        self.break_removal = False

    def file(self, login="root"):
        return self.path / login / ".ssh" / "authorized_keys"

    def set(self, text, login="root"):
        self.file(login).parent.mkdir(parents=True, exist_ok=True)
        self.file(login).write_text(text, newline="\n")

    def lines(self, login="root"):
        return self.file(login).read_text().splitlines()

    def run(self, args, input=b"", **kw):
        if args[0] in ("ssh-keygen", "ssh-keyscan"):
            host = args[2] if args[0] == "ssh-keygen" else args[-1]
            self.asked.append((args[0], host))
            line = self.hosts.get(args[0], {}).get(host, "")
            return subprocess.CompletedProcess(args, 0, line.encode(), b"")
        assert args[0] == "ssh" and "BatchMode=yes" in args
        command = args[-1]
        login = args[args.index("-l") + 1]
        self.calls.append(args)
        bad = subprocess.CompletedProcess(args, 255, b"", b"denied")
        if self.down:
            return bad
        text = self.file(login).read_text()
        used = None
        # without -i, ssh offers its default keys
        offered = [args[i + 1] for i, a in enumerate(args) if a == "-i"] or \
                  keys.bastion_keys()
        for path in offered:
            if public_of(path).split()[1] in text:
                used = path
                break
        if used is None:
            return bad
        if self.refuse_new and "echo PASSHPORT-OK'" in command and \
           "cat" not in command:
            return bad
        if self.break_removal and "grep -vF" in command:
            return bad
        blob = public_of(used).split()[1]
        env = dict(os.environ, HOME=str(self.path / login).replace("\\", "/"))
        p = real_run([SH, "-c", command], input=input, capture_output=True,
                     env=env)
        accepted = "SHA256:other" if self.wrong_key and "cat" not in command \
                   else keys.fingerprint(blob)
        return subprocess.CompletedProcess(
            args, p.returncode, p.stdout, (
            "debug1: Server host key: ssh-ed25519 " + keys.fingerprint(
                self.hostkey.split()[1]) + "\r\ndebug1: Server accepts key: "
            + used + " ED25519 " + accepted + " explicit\r\n").encode())


@pytest.fixture
def bastion(tmp_path, monkeypatch):
    """Key of the bastion and rescue key; return the public ones"""
    ssh = tmp_path / "bastion"
    ssh.mkdir()
    private, public = keys.new_keypair()
    (ssh / "id_ed25519").write_bytes(private)
    (ssh / "id_ed25519.pub").write_text(public + " passhport@bastion\n")
    rescue = keys.new_keypair()[1]
    (ssh / "rescue.pub").write_text(rescue + " rescue\n")
    monkeypatch.setattr(keys, "ssh_dir", lambda: str(ssh))
    monkeypatch.setattr(config, "RESCUE_KEY_FILE", str(ssh / "rescue.pub"))
    monkeypatch.setattr(config, "TARGET_KEY_DIR", str(tmp_path / "keys"))
    monkeypatch.setattr(config, "TARGET_KEY_ROTATION", True)
    monkeypatch.setattr(config, "TARGET_KEY_DAYS", 0) # at each session
    pauses = []
    monkeypatch.setattr(keys.time, "sleep", pauses.append)
    return public, rescue


@pytest.fixture
def server(tmp_path, monkeypatch, bastion):
    s = Server(tmp_path / "server")
    s.set("# admins\nssh-ed25519 AAAAadmin admin@pc\n" +
          bastion[0] + " passhport@bastion") # no line break at the end
    monkeypatch.setattr(keys.subprocess, "run", s.run)
    return s


def create(client, name="web", login="root", hostname="web.lan", **extra):
    data = {"name": name, "hostname": hostname, "targettype": "ssh",
            "login": login, "port": "22", "sshoptions": "", "comment": "",
            "changepwd": "", "sessiondur": "0"}
    data.update(extra)
    assert client.post("/target/create", data=data).status_code == 200


def rotate(client, name="web"):
    r = client.get("/target/rotatekey/" + name, environ_base=LOCAL)
    assert r.status_code == 200
    return r.data.decode()


def options(client, name="web", ip="127.0.0.1"):
    return client.get("/target/sshoptions/" + name,
                      environ_base={"REMOTE_ADDR": ip}).data.decode()


def show(client):
    return json.loads(client.get("/api/target/show/web").data)[0]


def active(name="web"):
    t = Target.query.filter_by(name=name).first()
    return Targetkey.query.filter_by(target_id=t.id, status="active").first()


def test_first_session(client, server, bastion):
    create(client)
    assert options(client) == "" # nothing changes before
    assert rotate(client) == "Key changed"
    lines = server.lines()
    assert lines[:2] == ["# admins", "ssh-ed25519 AAAAadmin admin@pc"]
    assert len(lines) == 4 and lines[2].startswith(active().publickey)
    assert lines[3].startswith(bastion[1]) # rescue key
    assert bastion[0] not in "\n".join(lines)
    # what the sessions use now
    paths = options(client).split()
    assert paths[0] == "-i" and public_of(paths[1]) == active().publickey


def test_next_sessions(client, server, bastion, monkeypatch):
    create(client)
    seen = set()
    monkeypatch.setattr(keys, "OLD_KEPT", 3)
    for _ in range(5):
        assert rotate(client) == "Key changed"
        seen.add(active().publickey)
        text = "\n".join(server.lines())
        assert active().publickey in text and text.count(bastion[1]) == 1
        assert len(server.lines()) == 4
    assert len(seen) == 5
    # the last ones are kept, for a target restored from a snapshot
    assert options(client).count("-i") == 1 + keys.OLD_OFFERED + 1
    assert Targetkey.query.count() == 1 + keys.OLD_KEPT
    assert len([f for f in os.listdir(config.TARGET_KEY_DIR)
                if "." not in f]) == 1 + keys.OLD_KEPT


def test_target_restored_from_a_snapshot(client, server, bastion):
    create(client)
    rotate(client)
    snapshot = server.file().read_text()
    rotate(client)
    server.set(snapshot)
    assert rotate(client) == "Key changed"
    server.set(bastion[0] + "\n") # or installed again
    assert rotate(client) == "Key changed"
    assert bastion[0] not in "\n".join(server.lines())


@pytest.fixture
def mails(monkeypatch):
    sent = []
    monkeypatch.setattr(keys.utils, "notif",
                        lambda msg, subject: sent.append((subject, msg)))
    return sent


def test_old_key_used(client, server, bastion, mails, monkeypatch):
    """Snapshot: a new key at once, even before 30 days, and a mail"""
    monkeypatch.setattr(config, "TARGET_KEY_DAYS", 30)
    client.post("/user/create", data={
        "name": "alice@example.org", "comment": "",
        "sshkey": keys.new_keypair()[1]})
    create(client)
    url = "/target/rotatekey/web/alice@example.org"
    end = lambda: client.get(url, environ_base=LOCAL).data.decode()
    assert end() == "Key changed" and mails == [] # first key: normal
    snapshot, first = server.file().read_text(), active().created_at
    assert "less than 30 days" in end()
    active().created_at = first.replace(year=first.year - 1)
    db.session.commit()
    assert end() == "Key changed" and mails == [] # monthly change: normal

    server.set(snapshot)
    before = active().publickey
    assert end() == "Key changed" and active().publickey != before
    assert len(server.lines()) == 4 and \
           snapshot.splitlines()[2] not in server.lines()
    subject, text = mails.pop()
    assert subject == "[PaSSHport] old SSH key used on web"
    assert text.startswith("alice@example.org connected to web (root@web.lan) "
                           "with an old SSH key: the one of " +
                           str(first.year - 1))
    assert "nothing to do" in text
    assert "less than 30 days" in end() and mails == []

    # Installed again, and the change fails: said in the mail
    server.set(bastion[0] + "\n")
    server.break_removal = True
    assert "can't be removed" in rotate(client)
    text = mails.pop()[1]
    assert text.startswith("A user") and "the one of the bastion" in text
    assert "could not be replaced: the new key works, but" in text

    # Target down after a reboot: neither a mail nor an error
    server.break_removal = False
    assert rotate(client) == "Key changed" and mails == []
    server.down = True
    assert "less than 30 days" in rotate(client) and mails == []
    assert "failed" not in show(client)["SSH key"]


def test_previous_key_chosen_by_an_admin(client, server, mails, monkeypatch):
    """Replaced at the next session, without mail: the admin knows"""
    create(client)
    rotate(client)
    snapshot, old = server.file().read_text(), str(active().id)
    rotate(client)
    monkeypatch.setattr(config, "TARGET_KEY_DAYS", 30)
    server.set(snapshot)
    assert restore(client, old)[0] == 200
    assert rotate(client) == "Key changed" and mails == []


def test_nothing_without_the_rescue_key(client, server):
    create(client)
    before = server.lines()
    os.remove(config.RESCUE_KEY_FILE)
    assert "no rescue key" in rotate(client)
    assert server.lines() == before and server.calls == []


def test_switched_off(client, server):
    create(client, changekey="False")
    create(client, "db", hostname="db.lan")
    assert rotate(client) == "Key unchanged"
    client.post("/api/targetkeys", data={"enabled": "False"})
    assert rotate(client, "db") == "Key unchanged"
    client.post("/api/targetkeys", data={"enabled": "True"})
    assert rotate(client, "db") == "Key changed"
    assert client.post("/api/targetkeys", data={"enabled": "x"}
                       ).status_code == 417
    create(client, "mail", login="$email")
    assert rotate(client, "mail") == "Key unchanged"


@pytest.mark.parametrize("problem, message", [
    ("refuse_new", "doesn't work"), ("wrong_key", "doesn't work"),
    ("down", "can't connect")])
def test_a_failure_changes_nothing(client, server, problem, message):
    create(client)
    rotate(client)
    for again in range(2):
        before, key = sorted(server.lines()), active().publickey
        setattr(server, problem, True)
        assert message in rotate(client)
        assert sorted(server.lines()) == before
        assert active().publickey == key
        assert Targetkey.query.filter_by(status="pending").count() == 0
        setattr(server, problem, False)
        state = show(client)["SSH key"]
        assert "its own" in state and message in state
        assert rotate(client) == "Key changed"
    assert "failed" not in show(client)[
        "SSH key"]


def test_old_key_removed_later(client, server, bastion):
    create(client)
    server.break_removal = True
    assert "can't be removed" in rotate(client)
    assert bastion[0] in "\n".join(server.lines())
    server.break_removal = False
    assert rotate(client) == "Key changed"
    assert bastion[0] not in "\n".join(server.lines())
    assert len(server.lines()) == 4


def test_restrictions_are_kept(client, server, bastion):
    create(client)
    prefix = 'from="192.0.2.1",environment="A=\'x y\'" '
    server.set(prefix + bastion[0] + " c\n")
    assert rotate(client) == "Key changed"
    assert [l.startswith(prefix) for l in server.lines()] == [True, True]


def test_managed_by_another_tool(client, server, bastion):
    create(client)
    server.set("# " + bastion[0] + "\n") # accepted, but not from this line
    assert "managed by another tool" in rotate(client)


def test_targets_sharing_an_account(client, server, bastion):
    """The key of the bastion stays while another target needs it"""
    create(client)
    create(client, "web-admin", hostname="WEB.lan")
    assert rotate(client) == "Key changed"
    assert bastion[0] in "\n".join(server.lines())
    assert rotate(client, "web-admin") == "Key changed"
    text = "\n".join(server.lines())
    assert bastion[0] not in text
    assert active().publickey in text and \
           active("web-admin").publickey in text


def test_root_needed_by_the_password_change(client, server, bastion):
    create(client)
    create(client, "bob", login="bob", changepwd="True")
    rotate(client)
    assert bastion[0] in "\n".join(server.lines())
    # and it can use the key of the root target
    bob = Target.query.filter_by(name="bob").first()
    assert public_of(keys.root_identity_options(bob)[1]) == \
           active().publickey


def test_only_on_the_bastion(client, server):
    create(client)
    rotate(client)
    assert client.get("/target/rotatekey/web", environ_base={
        "REMOTE_ADDR": "198.51.100.7"}).status_code == 403
    assert options(client, ip="198.51.100.7") == ""


def test_own_identity_of_the_admin_comes_after(client, server):
    create(client, sshoptions="-i /keys/special")
    assert keys.identity_options(Target.query.first()) == []
    t = Target.query.first()
    server.set(open(os.path.join(keys.ssh_dir(), "id_ed25519.pub")).read())
    # reached with the key of the admin: here the one of the bastion
    t.sshoptions = "-i " + os.path.join(keys.ssh_dir(), "id_ed25519"
                                        ).replace("\\", "/")
    db.session.commit()
    assert rotate(client) == "Key changed"
    assert len([o for o in keys.identity_options(t) if o == "-i"]) == 1


def test_private_keys_are_never_shown(client, server):
    create(client)
    rotate(client)
    k = active()
    private = k.decryptkey().decode()
    assert "PRIVATE" in private and b"PRIVATE" not in k.privatekey
    middle = private.splitlines()[3]
    for url in ("/target/show/web", "/api/target/show/web",
                "/api/targetkeys", "/target/sshoptions/web"):
        assert middle not in client.get(url).data.decode()
    # the file is written again from the database
    path = options(client).split()[1]
    os.remove(path)
    assert public_of(options(client).split()[1]) == k.publickey


def test_state_and_deletion(client, server):
    create(client)
    create(client, "db", hostname="db.lan")
    rotate(client)
    d = client.get("/api/targetkeys").json
    assert d == {"enabled": True, "days": 0, "rescue": True, "targets": 2, "own": 1,
                 "shared": ["db"], "errors": []}
    client.get("/target/delete/web")
    assert Targetkey.query.count() == 0


def test_edit(client, server):
    create(client)
    data = dict.fromkeys(["new_name", "new_hostname", "new_targettype",
                          "new_login", "new_port", "new_sshoptions",
                          "new_comment", "new_changepwd"], "")
    client.post("/target/edit", data=dict(data, name="web",
                                          new_changekey="False"))
    assert not show(client)["Change key"] in (
        True, "True")
    client.post("/target/edit", data=dict(data, name="web")) # older client
    assert rotate(client) == "Key unchanged"


def test_once_a_month(client, server, monkeypatch):
    from datetime import datetime, timedelta
    monkeypatch.setattr(config, "TARGET_KEY_DAYS", 30)
    create(client)
    assert rotate(client) == "Key changed" # the first one at once
    first = active().publickey
    assert "less than 30 days" in rotate(client)
    active().created_at = datetime.now() - timedelta(days=31)
    db.session.commit()
    assert rotate(client) == "Key changed" and active().publickey != first


def known(server, name, tool="ssh-keygen", hostkey=None):
    server.hosts.setdefault(tool, {})[name] = "# comment\n" + name + " " + (
        hostkey or server.hostkey) + "\n"


def test_same_server_with_another_name(client, server, bastion):
    """Known by ssh: the key of the bastion waits for the other target"""
    create(client)
    create(client, "alias", hostname="192.0.2.5")
    known(server, "192.0.2.5")
    assert rotate(client) == "Key changed"
    assert bastion[0] in "\n".join(server.lines())
    assert rotate(client, "alias") == "Key changed"
    assert bastion[0] not in "\n".join(server.lines())
    # both still open it
    for name in ("web", "alias"):
        assert public_of(options(client, name).split()[1]) == \
               active(name).publickey
        assert rotate(client, name) == "Key changed"


def test_target_created_after_the_removal(client, server, bastion):
    """New name for a server which refuses the key of the bastion already"""
    create(client)
    rotate(client)
    assert bastion[0] not in "\n".join(server.lines())
    create(client, "alias", hostname="192.0.2.5")
    known(server, "192.0.2.5", "ssh-keyscan")
    # opened with the key of the other target, until it has its own
    assert public_of(options(client, "alias").split()[1]) == \
           active().publickey
    assert rotate(client, "alias") == "Key changed"
    text = "\n".join(server.lines())
    assert active("alias").publickey in text and active().publickey in text
    assert active("alias").publickey != active().publickey


def test_other_servers_and_accounts(client, server):
    create(client)
    rotate(client)
    server.asked.clear()
    create(client, "bob", login="bob", hostname="192.0.2.6")
    assert options(client, "bob") == "" and server.asked == [] # no scan
    create(client, "other", hostname="192.0.2.7")
    known(server, "192.0.2.7", "ssh-keyscan", keys.new_keypair()[1])
    assert options(client, "other") == ""


def restore(client, key, name="web"):
    r = client.post("/api/targetkeys/" + name, data={"key": key})
    return r.status_code, r.data.decode()


def test_old_snapshot(client, server, bastion):
    create(client)
    snapshots = []
    for _ in range(5):
        rotate(client)
        snapshots.append((server.file().read_text(), active().publickey))
    server.set(snapshots[0][0])
    # too old to be offered by itself
    assert "can't connect" in rotate(client)
    code, text = restore(client, "find")
    assert code == 200 and "works" in text
    assert active().publickey == snapshots[0][1]
    assert rotate(client) == "Key changed"
    # before the first change: only the key of the bastion
    server.set(bastion[0] + "\n")
    assert "key of the bastion works" in restore(client, "find")[1]
    assert active() is None and rotate(client) == "Key changed"
    # nothing works
    server.set("ssh-ed25519 AAAA x\n")
    before = active().id
    assert restore(client, "find")[0] == 417 and active().id == before


def test_the_target_never_bans_the_bastion(client, server):
    """Several keys by connection, and few failed connections"""
    create(client)
    for _ in range(12):
        rotate(client)
    server.set("ssh-ed25519 AAAA x\n")
    server.calls.clear()
    assert restore(client, "find")[0] == 417
    assert [c.count("-i") for c in server.calls] == [5, 5, 2, 1]


def test_choose_a_key(client, server):
    create(client)
    create(client, "db", hostname="db.lan")
    for _ in range(3):
        rotate(client)
    listed = json.loads(client.get("/api/targetkeys/web").data)
    assert [k["status"] for k in listed] == ["active", "old", "old"]
    assert listed[0]["fingerprint"].startswith("SHA256:")
    assert set(listed[0]) == {"id", "status", "created", "fingerprint"}
    assert restore(client, str(listed[2]["id"]))[0] == 200
    assert active().id == listed[2]["id"]
    # the key of another target, or nothing
    assert restore(client, str(listed[0]["id"]), "db")[0] == 417
    assert restore(client, "")[0] == 417
    assert restore(client, "find", "nothing")[0] == 417
