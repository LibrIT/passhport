# -*-coding:Utf-8 -*-
"""Sessions and their recordings, for the replay in passhweb"""
import json

import pytest

import config
from app.models_mod import apitoken
from app.models_mod.logentry import Logentry
from app.models_mod.user import User
from app import db


@pytest.fixture
def connect(client, key, tmp_path, monkeypatch):
    """Session with its recording: return its id"""
    monkeypatch.setattr(config, "NODE_NAME", "node1")
    for name in ("alice", "bob"):
        client.post("/api/v1/users", json={"name": name, "ssh_key": key()})
    for name in ("web", "db_1", "dbx1"):
        client.post("/api/v1/targets",
            json={"name": name, "hostname": name + ".lab", "type": "ssh",
            "login": "root", "port": 22})

    def run(user, target, date, files=("", ".timing"), node="node1", **data):
        name = "-".join((node, date, target, user))
        for suffix in files:
            (tmp_path / (name + suffix)).write_bytes(
                b"content\r\n\xc3\xa9" + suffix.encode())
        r = client.post("/internal/logentry/create", data=dict({
            "connectiondate": date, "connectioncmd": "ssh", "pid": "42",
            "logfilepath": str(tmp_path) + "/", "logfilename": name,
            "user": user, "target": target}, **data))
        assert r.status_code == 200, r.data
        return Logentry.query.order_by(Logentry.id.desc()).first().id
    return run


def listed(client, query=""):
    return json.loads(client.get("/internal/session/list" + query).data)


def test_list_and_filters(client, connect):
    a = connect("alice", "web", "20261201T080000")
    b = connect("bob", "db_1", "20261202T235900")
    c = connect("alice", "dbx1", "20261203T000000", files=())

    def ids(query=""):
        return [s["id"] for s in listed(client, query)["sessions"]]
    assert ids() == [c, b, a]
    assert ids("?user=ALI") == [c, a]
    assert ids("?owner=alice") == [c, a] and ids("?owner=ali") == []
    assert ids("?on=web") == [a] and ids("?on=we") == []
    assert ids("?target=db_") == [b] # "_" is not a wildcard
    assert ids("?user=alice&target=web") == [a]
    assert ids("?from=2026-12-02") == [c, b]
    assert ids("?to=2026-12-02") == [b, a]
    assert ids("?from=2026-12-02&to=2026-12-02") == [b]
    assert ids("?from=x&page=-1") == ids("?page=0") == [c, b, a]
    assert ids("?page=2") == [] and ids("?user=nobody") == []
    assert [s["replay"] for s in listed(client)["sessions"]] == \
           [False, True, True]


def test_pages(client, connect, monkeypatch):
    from app.views_mod import sessions
    monkeypatch.setattr(sessions, "PAGE", 2)
    for i in range(5):
        connect("alice", "web", "2026120%dT080000" % (i + 1))
    pages = [listed(client, "?page=%d" % p) for p in (1, 2, 3)]
    assert [len(p["sessions"]) for p in pages] == [2, 2, 1]
    assert [p["more"] for p in pages] == [True, True, False]


def test_deleted_names(client, connect):
    n = connect("bob", "web", "20261201T080000")
    client.delete("/api/v1/users/bob")
    s, = listed(client, "?user=bob")["sessions"]
    assert s["user"] == "bob (deleted)" and not s["user_exists"]
    assert s["target"] == "web" and s["target_exists"] and s["id"] == n


def test_replay_of_a_deleted_user(client, record):
    """The recordings stay after the user and the target"""
    n = record([b"$ htop\r\n"])
    for path in ("users/alice", "targets/web"):
        assert client.delete("/api/v1/" + path).status_code == 204
        s, = listed(client, "?user=alice")["sessions"]
        assert s["id"] == n and s["replay"]
        assert b"htop" in client.get(
            "/internal/session/file/%d/output" % n).data
        assert [f["session"] for f in find(client, "htop")] == [n]


def test_files(client, connect, caplog):
    n = connect("alice", "web", "20261201T080000")
    r = client.get("/internal/session/file/%d/output?by=admin%%0Afake" % n)
    assert r.data == b"content\r\n\xc3\xa9"
    assert "SESSION READ %d (alice on web, 20261201T080000) by adminfake" % n \
           in caplog.text
    r = client.get("/internal/session/file/%d/timing" % n)
    assert r.data.endswith(b".timing")
    for path in ("%d/other" % n, "999/output"):
        assert client.get("/internal/session/file/" + path).status_code == 417
    assert client.get("/internal/session/show/999").status_code == 417


def test_without_recording(client, connect):
    here = connect("alice", "web", "20261201T080000", files=("",))
    other = connect("alice", "web", "20261202T080000", files=(), node="n2")
    for n, other_node in ((here, False), (other, True)):
        s = json.loads(client.get("/internal/session/show/%d" % n).data)
        assert (s["replay"], s["other_node"]) == (False, other_node)
    # Just opened: nothing in the files yet
    n = connect("alice", "web", "20261203T080000", node="n2")
    e = db.session.get(Logentry, n)
    for suffix in ("", ".timing"):
        open(e.logfilepath + e.logfilename + suffix, "w").close()
    s = json.loads(client.get("/internal/session/show/%d" % n).data)
    assert (s["replay"], s["other_node"]) == (False, False)
    # Blanked by the retention
    e = db.session.get(Logentry, here)
    e.logfilepath = e.logfilename = ""
    db.session.commit()
    s = json.loads(client.get("/internal/session/show/%d" % here).data)
    assert (s["replay"], s["other_node"]) == (False, False)
    assert client.get("/internal/session/file/%d/output" % here
                      ).status_code == 417


@pytest.mark.parametrize("path, name", [
    ("/", "../secret"), ("", "secret"), ("relative/", "secret")])
def test_never_out_of_the_directory(client, connect, tmp_path, monkeypatch,
                                    path, name):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "secret").write_text("x")
    n = connect("alice", "web", "20261201T080000", logfilepath=path,
                logfilename=name)
    assert client.get("/internal/session/file/%d/output" % n).status_code == 417


def test_not_with_a_token(client, connect, monkeypatch):
    """The recordings are only given to passhweb"""
    n = connect("alice", "web", "20261201T080000")
    client.patch("/api/v1/users/bob", json={"superadmin": True})
    monkeypatch.setattr(config, "API_AUTH", "token")
    path = "/internal/session/file/%d/output?by=alice" % n
    remote = {"REMOTE_ADDR": "192.0.2.10"}
    assert client.get(path, environ_base=remote).status_code == 403
    token = apitoken.new_token(User.query.filter_by(name="bob").first().id,
                               1)
    db.session.add(token[0])
    db.session.commit()
    r = client.get(path, environ_base=remote,
                   headers={"Authorization": "Bearer " + token[1]})
    assert r.status_code == 403


def test_open_sessions_first(client, connect, monkeypatch):
    from app import views
    monkeypatch.setattr(views, "is_pid_running", lambda pid: int(pid) == 42)
    a = connect("alice", "web", "20261201T080000")
    b = connect("bob", "web", "20261202T080000", pid="43") # process gone
    c = connect("bob", "db_1", "20261203T080000", node="n2", pid="44")
    client.delete("/api/v1/users/bob")
    rows = listed(client)["sessions"]
    assert [(s["id"], s["open"], s["pid"]) for s in rows] == \
           [(c, True, None), (a, True, 42), (b, False, None)]
    assert [s["id"] for s in listed(client, "?user=bob")["sessions"]] == [c, b]


HEADER = b'Script started on 2026-12-01 08:00:00+01:00 [COMMAND="ssh"]\n'


@pytest.fixture
def record(connect):
    """Session with these outputs, one second apart: return its id"""
    def run(outputs, user="alice", target="web", date="20261201T080000"):
        n = connect(user, target, date)
        e = db.session.get(Logentry, n)
        path = e.logfilepath + e.logfilename
        with open(path, "wb") as f:
            f.write(HEADER + b"".join(outputs) + b"\nScript done on x\n")
        with open(path + ".timing", "w") as f:
            f.writelines("1.0 %d\n" % len(o) for o in outputs)
        return n
    return run


def moment(client, f):
    return json.loads(client.get("/internal/session/show/%d?place=%d" % (
        f["session"], f["place"])).data)


def find(client, text, target="web", **data):
    """Every line found, in as many calls as needed"""
    found, following = [], {}
    while following is not None:
        r = client.post("/internal/session/search", data=dict(
            data, target=target, text=text, **following))
        assert r.status_code == 200, r.data
        r = json.loads(r.data)
        found += r["found"]
        following = r["next"]
    return found


def test_search(client, record, caplog):
    a = record([b"$ ls\r\n", b"\x1b[01;34mSecret\x1b[0m.txt\r\n",
                b"$ rm hellp\x08\x1b[Ko\r\n"])
    b = record([b"secret one\r\n" * 3, b"secret two\r\n"], "bob",
               date="20261202T080000")
    record([b"secret\r\n"], target="db_1")

    def lines(text, **data):
        return [(f["session"], f["line"], moment(client, f)["at"])
                for f in find(client, text, **data)]
    caplog.clear()
    assert lines("SECRET", ignorecase="1", by="admin") == [
        (b, "secret one", 1.0), (b, "secret two", 2.0),
        (a, "Secret.txt", 2.0)]
    assert "SESSION SEARCH on web by admin, lines shown of %d, %d" % (a, b) \
           in caplog.text
    assert "SECRET" not in caplog.text
    assert [x[1] for x in lines("Secret")] == ["Secret.txt"]
    assert [x[1] for x in lines("t(wo|hree)$")] == ["secret two"]
    assert [x[1] for x in lines("^. rm")] == ["$ rm hello"]
    assert lines("ssh") == lines("Script") == [] # written by "script"
    assert len(lines("secret", user="bob")) == 2
    assert lines("secret", to="2026-11-30") == []


def test_search_refused(client, record):
    record([b"x\r\n"])
    record([b"x\r\n"], target="db_1")
    record([b"x\r\n"], target="dbx1")

    def post(**data):
        r = client.post("/internal/session/search", data=data)
        return r.status_code, r.data.decode()
    assert post(text="x") == (417, "ERROR: choose a target")
    assert post(text="x", target="db") == \
           (417, "ERROR: choose one target: db_1, dbx1")
    # A part of the name is enough if there is only one
    code, size = post(target="_1")
    assert code == 200 and json.loads(size)["target"] == "db_1"
    assert json.loads(size)["sessions"] == 1
    code, message = post(text="(x", target="web")
    assert code == 417 and "(" in message and "grep" not in message
    assert json.loads(post(text="x", target="none")[1])["found"] == []
    # Options of grep and commands are only text
    for text in ("--help", "$(id)", "';id;'"):
        assert post(text=text, target="web")[0] == 200


def test_long_recording(client, record, monkeypatch):
    from app.views_mod import recordings, sessions
    monkeypatch.setattr(recordings, "CHUNK", 100)
    monkeypatch.setattr(recordings, "MATCHES", 3)
    monkeypatch.setattr(recordings, "PART", 1000)
    monkeypatch.setattr(sessions, "SEARCH_TIME", 0)
    monkeypatch.setattr(sessions, "SEARCH_LINES", 7)
    n = record([b"line %03d aaaaaaa\r\n" % i for i in range(300)])
    found = find(client, "a")
    assert [f["line"] for f in found] == \
           ["line %03d aaaaaaa" % i for i in range(300)]
    # The place in the replay
    s = json.loads(client.get("/internal/session/show/%d" % n).data)
    assert s["parts"] == 6
    for f in (found[0], found[57], found[299]):
        f.update(moment(client, f))
        files = [client.get("/internal/session/file/%d/%s?part=%d" % (
            n, name, f["part"])).data for name in ("output", "timing")]
        head, output = files[0].split(b"\n", 1)
        shown = 0
        elapsed = 0.0
        for line in files[1].splitlines():
            delay, size = line.split()
            elapsed += float(delay)
            shown += int(size)
            if elapsed >= f["at"]:
                break
        assert output[:shown].endswith(f["line"].encode() + b"\r\n")
        # The clock of the page
        second = int(f["line"][5:8]) + 1
        start = int(head[29:31]) * 3600 + int(head[32:34]) * 60 + \
                int(head[35:37]) - 8 * 3600
        assert start + elapsed == second
    assert client.get("/internal/session/file/%d/output?part=99" % n
                      ).status_code == 417


def test_search_what_was_typed(client, record):
    """Every key is in the recording: typing mistakes, bell of Tab"""
    keys = [b"$ hotp", b"\x08\x1b[K" * 3, b"top\r\n", b"$ ht\x07op 2\r\n",
            b"# hx\x08 \x08top 3\r\n", "$ hé".encode() +
            b"\x08\x1b[Ktop 4\r\n", b"\x08\x1b[K" * 9 + b"$ htop 5\r\n"]
    record(keys)
    found = find(client, "htop")
    assert [f["line"] for f in found] == [
        "$ htop", "$ htop 2", "# htop 3", "$ htop 4", "$ htop 5"]
    # The replay starts at the right moment
    assert [moment(client, f)["at"] for f in found] == [1, 4, 5, 6, 7]
    assert find(client, "hotp") == []


def test_search_on_the_screen(client, record, monkeypatch):
    """What grep sees is the text, without the codes of the terminal"""
    from app.views_mod import recordings
    record([b"\x1b]0;title /etc\x07$ id\r\n", b"\x1b[31mro\x1b[1mot\x1b[0m\r\n",
            b"\x1b[2;1Hpassword=one" + b"\x1b[3;1Hzz" * 9000 +
            b"\x1b[4;1Hpassword=two"])

    def lines(text):
        return [f["line"] for f in find(client, text)]
    assert lines("^root$") == ["root"]
    assert lines("31") == lines("/etc") == lines("title") == []
    assert lines("password") == ["password=one", "password=two"]
    monkeypatch.setattr(recordings, "CHUNK", 1000)
    found = find(client, "password")
    assert [f["line"] for f in found] == ["password=one", "password=two"]
    with open(db.session.get(Logentry, 1).logfilepath +
              db.session.get(Logentry, 1).logfilename, "rb") as f:
        data = f.read()
    for f in found:
        assert data[f["place"]:].startswith(f["line"].encode())


def test_expensive_expressions(client, record, monkeypatch):
    from app.views_mod import recordings
    monkeypatch.setattr(recordings, "TIMEOUT", 1)
    record([b"needle\r\n"])
    record([b"passwrd " + b"passw " * 60000 + b"\r\n", b"needle\r\n"],
           date="20261202T080000")
    r = client.post("/internal/session/search", data={
        "target": "web", "text": "(.{1,1000}){1,1000}"})
    assert r.status_code == 417 or json.loads(r.data)["slow"]
    # The piece is skipped, the search goes on
    assert find(client, r"(p.*a.*s.*s.*w.*)\1rd|needle")
    r = client.post("/internal/session/search", data={"target": "web",
                                                 "text": "\\d+"})
    assert r.status_code == 417 and b"[0-9]" in r.data


def test_address(client, connect):
    for user, ip in (("alice", ""), ("alice", "10.0.0.1"), ("bob", "2001:DB8::1"),
                     ("alice", "10.0.0.1"), ("alice", "192.0.2.7"),
                     ("alice", "<b>x</b>")):
        connect(user, "web", "20261201T080000", ip=ip)
    found = [(s["address"], s["new_address"])
             for s in reversed(listed(client)["sessions"])]
    assert found == [("", False), ("10.0.0.1", False),
                     ("2001:db8::1", False), ("10.0.0.1", False),
                     ("192.0.2.7", True), ("", False)]
    assert len(listed(client, "?address=10.0.")["sessions"]) == 2
    assert listed(client, "?address=%25")["sessions"] == []
    items = client.get("/api/v1/connections?user=bob").json["items"]
    assert items[0]["address"] == "2001:db8::1"
