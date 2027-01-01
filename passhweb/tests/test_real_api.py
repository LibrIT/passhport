# -*-coding:Utf-8 -*-
"""The pages of passhweb with a real passhportd (in memory): what the fakes
of the other tests can't see"""
import json
import os
import subprocess
import sys
import time
from pathlib import Path
from urllib.parse import quote, unquote

import pytest

import config

config.LDAP = True
from app import app as flask_app  # noqa: E402

PASSHPORTD = Path(__file__).parents[2] / "passhportd"
pytestmark = pytest.mark.skipif(not PASSHPORTD.exists(),
                                reason="passhweb alone")
SERVER = """
import conftest, sys
import config
from app import app, db
from app.models_mod.user import User
from werkzeug.serving import make_server
with app.app_context():
    db.create_all()
    db.session.add(User(name="admin", sshkey="ssh-ed25519 AAAA", comment="",
                        sshkeyhash="x", superadmin=True))
    db.session.commit()
server = make_server("127.0.0.1", 0, app)
print(server.server_port, flush=True)
server.serve_forever()
"""


@pytest.fixture(scope="module")
def passhportd():
    p = subprocess.Popen([sys.executable, "-c", SERVER], cwd=str(PASSHPORTD),
                         stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                         env=dict(os.environ, PYTHONPATH=str(PASSHPORTD)))
    port = p.stdout.readline().decode().strip()
    assert port, "passhportd doesn't start"
    yield "http://127.0.0.1:" + port + "/"
    p.kill()
    p.wait()


@pytest.fixture
def web(passhportd, monkeypatch):
    """web(user) -> client"""
    monkeypatch.setattr(config, "url_passhportd", passhportd)
    monkeypatch.setattr(config, "WEB_SSH", True)
    flask_app.config.update(TESTING=True, WTF_CSRF_ENABLED=False)

    def client(user):
        c = flask_app.test_client()
        with c.session_transaction() as s:
            s["_user_id"], s["_fresh"] = user, True
            s["strong"], s["strong_at"] = user, int(time.time())
        return c
    return client


def key(tmp_path, name):
    subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-C", name,
                    "-f", str(tmp_path / name)], check=True)
    return (tmp_path / (name + ".pub")).read_text().strip()


def text(r, status=200):
    assert r.status_code == status, r.data
    return r.data.decode()


def rows(client, path):
    return json.loads(text(client.get(path)))["data"]


def test_everything(web, tmp_path):
    admin, bob = web("admin"), web("bob")
    first, second = key(tmp_path, "pc"), key(tmp_path, "laptop")

    # Users
    form = {"name": "bob", "sshkey": first, "comment": 'it\'s "<b>',
            "mfa_method": "", "logfilesize": ""}
    assert admin.post("/edit/user", data=form).location.endswith("/user/bob")
    page = text(admin.get("/edit/user/bob"))
    assert "it&#39;s &#34;&lt;b&gt;" in page and 'placeholder="Default"' in page
    assert "Not saved" in text(admin.post("/edit/user", data=form))
    form.update(logfilesize="0", comment="")
    assert "is saved" in text(admin.post("/edit/user/bob", data=form))
    page = text(admin.get("/edit/user/bob"))
    assert "&lt;b&gt;" not in page and 'value="0"' in page
    assert text(admin.post("/ajax/user/sshkey/add/bob", data={
        "sshkey": second, "comment": "laptop"})).startswith("OK")
    page = text(admin.get("/edit/user/bob"))
    ids = [part.split('"')[0] for part in page.split('data-hash="')[1:]]
    assert len(ids) == 2
    text(admin.post("/ajax/user/sshkey/remove/bob", data={
        "sshkeyhash": ids[1]}))
    assert "last SSH key" in text(admin.post(
        "/ajax/user/sshkey/remove/bob", data={"sshkeyhash": ids[0]}), 400)
    listed = rows(admin, "/ajax/list/users")
    assert [(u["name"], u["state"]) for u in listed] == [
        ("admin", "ok"), ("bob", "ok")]
    assert text(bob.get("/edit/user/admin"), 302)

    # Targets
    target = {"name": "root@web", "hostname": "10.0.0.1", "login": "",
              "targettype": "ssh", "port": "", "sessiondur": "",
              "sshoptions": "-o A=b", "comment": "c", "changekey": "y"}
    r = admin.post("/edit/target", data=target)
    assert r.location.endswith("/edit/target/root@web")
    page = text(admin.get("/edit/target/root@web"))
    assert 'value="22"' in page and 'value="root"' in page
    assert "10.0.0.1" in page and "-o A=b" in page
    target.update(port="2222", login="adm", sshoptions="", name="web",
                  sessiondur="5")
    assert admin.post("/edit/target/root@web", data=target
                      ).location.endswith("/edit/target/web")
    page = text(admin.get("/edit/target/web"))
    assert "-o A=b" not in page and 'value="5"' in page
    listed = rows(admin, "/ajax/list/targets")[0]
    assert (listed["hostname"], listed["login"], listed["port"],
            listed["users"]) == ("10.0.0.1", "adm", 2222, 0)
    assert "2222" in page and text(admin.get("/edit/target/none"), 404)

    # Accesses
    def change(client, act, kind, member, status=200, **data):
        return text(client.post("/ajax/addrm/%s/%s/%s" % (act, kind, member),
                                data=data), status)
    text(bob.get("/edit/target/web"), 302)
    ids = {"username": "bob", "targetname": "web"}
    change(bob, "add", "target", "user", 403, **ids)
    change(admin, "add", "target", "user", expires_at="2099-01-02T03:04",
           **ids)
    page = text(admin.get("/edit/target/web"))
    assert "2099-01-02 03:04</button>" in page and "changeend" in page
    assert "2099-01-02" in text(bob.get("/edit/user/bob"))
    assert rows(admin, "/ajax/list/targets")[0]["users"] == 1
    listed = rows(bob, "/ajax/list/targets")[0]
    assert listed["connect"] and "users" not in listed
    text(bob.get("/ajax/list/users"), 403)
    text(bob.get("/edit/target/web"))
    change(admin, "add", "target", "user", expires_at="unlimited", **ids)
    assert ">Never</button>" in text(admin.get("/edit/target/web"))
    change(admin, "rm", "target", "user", **ids)
    assert "not in" in change(admin, "rm", "target", "user", 400, **ids)

    # Groups
    for kind in ("usergroup", "targetgroup"):
        for name in ("team one", "sub"):
            r = admin.post("/edit/" + kind, data={"name": name, "comment":
                                                  "x"})
            assert unquote(r.location).endswith("/" + kind + "/" + name)
        change(admin, "add", kind, kind, **{
            "sub" + kind + "name": "sub", kind + "name": "team one"})
        assert "team one</a>" in text(admin.get("/edit/" + kind + "/sub"))
        assert "sub</a>" in text(admin.get("/edit/" + kind + "/team one"))
    change(admin, "add", "usergroup", "manager", username="bob",
           usergroupname="sub")
    # A manager only changes this group, and its comment
    text(bob.post("/edit/usergroup/sub", data={"name": "z", "comment": "by"}))
    assert "by" in text(admin.get("/edit/usergroup/sub"))
    text(bob.post("/edit/usergroup/team one", data={"name": "z"}), 403)
    assert "targets" not in rows(bob, "/ajax/list/users")[0]
    change(bob, "add", "usergroup", "user", username="bob",
           usergroupname="sub")
    change(bob, "add", "usergroup", "user", 403, username="bob",
           usergroupname="team one")
    change(admin, "add", "targetgroup", "target", targetname="web",
           targetgroupname="sub")
    change(admin, "add", "targetgroup", "usergroup", usergroupname="team one",
           targetgroupname="team one", expires_at="")
    assert "web</a>" in text(bob.get("/edit/user/bob"))
    # bob is in sub, which is in "team one", and the same for web
    for kind in ("usergroup", "targetgroup"):
        page = text(admin.get("/edit/" + kind + "/team one"))
        assert "bob</a>" in page and "web</a>" in page
        listed = {g["name"]: g for g in rows(admin, "/ajax/list/" + kind + "s")}
        assert (listed["team one"]["users"], listed["team one"]["targets"]
                ) == (1, 1)
        assert "users" in listed["sub"] and listed["sub"]["mine"] is False
    mine = {g["name"]: g["mine"] for g in rows(bob, "/ajax/list/usergroups")}
    assert mine == {"sub": True, "team one": False}

    # Second factor
    group = "/ajax/usergroup/mfa/" + quote("team one")
    assert "bob: none -> totp" in text(admin.post(group, data={
        "method": "totp", "dryrun": "1"}))
    assert text(admin.post(group, data={"method": "totp"})).startswith("OK")
    page = text(admin.get("/edit/user/bob"))
    assert 'id="mfaunlock"' not in page and "Pending enrollment" in page
    for action in ("reset", "unlock"):
        text(admin.post("/ajax/user/mfa/" + action + "/bob"))
    assert "ERROR" in text(admin.post("/ajax/user/mfa/removephone/bob",
                                      data={"phone": "main"}), 400)
    # Without SSH key
    text(admin.post("/edit/user", data={"name": "eve", "sshkey": "",
                                        "comment": ""}), 302)
    page = text(admin.get("/edit/user/eve"))
    assert "Code for eve" in page and 'id="mfainvite"' in page

    # Deletion
    assert admin.get("/ajax/deletable/user/bob").json == [
        "1 usergroup", "1 managed usergroup"]
    for name in ("user/bob", "user/eve", "target/web", "usergroup/sub",
                 "usergroup/team one", "targetgroup/sub"):
        text(bob.post("/ajax/delete/" + name), 403)
        assert text(admin.post("/ajax/delete/" + name)).startswith("OK")
    assert "ERROR" in text(admin.post("/ajax/delete/user/bob"), 400)
    assert rows(admin, "/ajax/list/targets") == []
