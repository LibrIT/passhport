# -*-coding:Utf-8 -*-
"""Page Files: who can open it, and copies with a real SFTP server"""
import asyncio
import json
import os
import time

import pytest

import config
import tickets
from app import requests_functions as rf
from test_security import api, client, login  # noqa: F401 (fixtures)
from test_web_mfa import server  # noqa: F401
from test_webssh import TARGET, code, older, on, ticket  # noqa: F401

SFTP = "/usr/lib/openssh/sftp-server"


@pytest.fixture
def files_on(on, monkeypatch):
    monkeypatch.setattr(config, "WEB_FILES", True)
    return on


def files_ticket(client, target=TARGET):
    return client.post("/ajax/webfiles/" + target)


def test_the_password_is_not_enough(client, files_on):
    login(client, "bob")
    assert files_ticket(client).status_code == 401
    r = client.get("/files/" + TARGET)
    assert "/login/code" in r.location
    r = client.post(r.location, data={"code": "K7QM-2XRD"})
    assert r.location.endswith("/files/root%40web01")
    page = client.get("/files/" + TARGET)
    assert page.status_code == 200 and b"files.js" in page.data
    assert "frame-ancestors 'none'" in page.headers["Content-Security-Policy"]
    r = files_ticket(client)
    assert r.status_code == 200 and r.headers["Cache-Control"] == "no-store"
    given = r.data.decode()
    assert tickets.read_ticket(given) is None # never for a terminal
    assert tickets.read_ticket(files_ticket(client).data.decode(),
                               "files") == ("bob", TARGET, "127.0.0.1")
    assert tickets.read_ticket(ticket(client).data.decode(), "files") is None
    older(client, 3700)
    assert files_ticket(client).status_code == 401


def test_refused(client, files_on, monkeypatch):
    assert files_ticket(client).status_code == 401
    login(client, "bob")
    code(client)
    assert files_ticket(client, "root@db").status_code == 403
    assert client.get("/files/root@db").location == "/"
    monkeypatch.setattr(config, "WEB_FILES", False)
    assert files_ticket(client).status_code == 403
    assert client.get("/files/" + TARGET).location == "/"


def test_old_download(client, on, monkeypatch):
    """Without the page Files: second factor too, and the user is logged"""
    sent = []
    post = rf.post
    monkeypatch.setattr(rf, "post", lambda path, data, **more:
                        post(path, data, **more) if path != "prepdownload"
                        else sent.append(data) or "OK")

    class Answer(object):
        status_code = 200

        def iter_content(self, chunk_size):
            return iter([b"content"])
    monkeypatch.setattr(rf, "proxypost", lambda path, data:
                        sent.append(data) or Answer())
    form = {"targetname": TARGET, "filename": "/etc/x"}
    login(client, "bob")
    assert "/login/code" in client.get("/login/again?next=/x").location
    for url in ("/download", "/ajax/prepdownload"):
        assert client.post(url, data=form).status_code == 401
        assert client.post(url, data=dict(form, targetname="root@db")
                           ).status_code == 403
    assert sent == []
    code(client)
    assert client.post("/ajax/prepdownload", data=form).data == b"OK"
    assert client.post("/download", data=form).data == b"content"
    assert [d["user"] for d in sent] == ["bob", "bob"]
    assert sent[1]["ip"] == "127.0.0.1"


# The service -----------------------------------------------------------------

@pytest.fixture
def service(monkeypatch, tmp_path):
    if not os.path.exists(SFTP):
        pytest.skip("no SFTP server")
    import webfiles
    import webssh
    from tornado.httpclient import AsyncHTTPClient, HTTPRequest
    from tornado.httpserver import HTTPServer
    from tornado.testing import bind_unused_port
    from tornado.websocket import websocket_connect

    monkeypatch.setattr(config, "WEB_FILES", True)

    class Log(object):
        """passhportd"""
        status_code, text, lines = 200, "OK", []
    log = Log()
    log.lines = []

    def post(url, data, **more):
        assert url.endswith("logentry/file")
        log.lines.append(data)
        return log
    monkeypatch.setattr(webfiles.requests, "post", post)

    class Page(object):
        def __init__(self, port):
            self.host = "http://127.0.0.1:%d" % port
            self.log = log

        async def open(self, command="cd '%s' && exec %s" % (tmp_path, SFTP),
                       given=None):
            monkeypatch.setattr(webssh, "COMMAND",
                                ["/bin/sh", "-c", command, "sh"])
            given = given or tickets.new_ticket("bob", TARGET, "192.0.2.1",
                                                "files")
            self.ws = await websocket_connect(HTTPRequest(
                self.host.replace("http", "ws") + "/webssh/files/" + given,
                headers={"Origin": self.host}), max_message_size=10**8)
            return await self.read()

        async def read(self):
            message = await self.ws.read_message()
            return message and json.loads(message)

        async def ask(self, action, path, **more):
            self.ws.write_message(json.dumps(dict(more, do=action,
                                                  path=str(path))))
            return await self.read()

        async def fetch(self, address, method="GET", body=None):
            return await AsyncHTTPClient(
                max_body_size=10**9, force_instance=True).fetch(HTTPRequest(
                    self.host + address, method=method, body=body,
                    request_timeout=30), raise_error=False)

        async def put(self, path, content, **more):
            message = await self.ask("put", path, size=len(content), **more)
            if "put" not in message:
                return message
            return await self.fetch(message["put"], "PUT", content)

        async def get(self, path):
            message = await self.ask("get", path)
            if "get" not in message:
                return message
            return await self.fetch(message["get"])

    def run(test):
        async def main():
            monkeypatch.setattr(webssh, "COMMAND", [])
            sock, port = bind_unused_port()
            # The command is read when the page is opened
            original = webfiles.Files.connect

            def connect(self):
                self.command = webssh.COMMAND
                return original(self)
            monkeypatch.setattr(webfiles.Files, "connect", connect)
            http = HTTPServer(webssh.application())
            http.add_socket(sock)
            try:
                await asyncio.wait_for(test(lambda: Page(port)), 60)
            finally:
                http.stop()
        asyncio.run(main())
    return run


def test_folders(service, tmp_path):
    (tmp_path / "Zoo").mkdir()
    (tmp_path / "a <b>\u00e9").write_bytes(b"12345")
    (tmp_path / "to_zoo").symlink_to(tmp_path / "Zoo")
    (tmp_path / "broken").symlink_to("/nowhere")
    os.mkfifo(tmp_path / "pipe")

    async def scenario(page):
        p = page()
        home = await p.open()
        assert "error" not in home, home
        assert home["path"] == str(tmp_path) and home["more"] is False
        assert [(f["name"], f["kind"], f["size"]) for f in home["files"]] == [
            ("to_zoo", "folder", None), ("Zoo", "folder", None),
            ("a <b>\u00e9", "file", 5), ("broken", "other", None),
            ("pipe", "other", None)]
        # The real path, so that the names above it are right
        assert (await p.ask("list", tmp_path / "to_zoo"))["path"] == \
            str(tmp_path / "Zoo")
        assert "No such" in (await p.ask("list", "/nowhere"))["error"]
        for path in ("/dev/zero", tmp_path / "pipe", tmp_path / "Zoo"):
            assert "not a file" in (await p.ask("get", path))["error"]
        assert (await p.ask("list", tmp_path))["files"] == home["files"]
        # Name of an old file, not in UTF-8
        with open(os.fsencode(tmp_path / "Zoo") + b"/\xe9", "wb") as f:
            f.write(b"old")
        old = (await p.ask("list", tmp_path / "Zoo"))["files"][0]["name"]
        r = await p.get(str(tmp_path / "Zoo") + "/" + old)
        assert r.body == b"old"
        assert p.log.lines[0]["path"].endswith("Zoo/\ufffd")
        assert "error" in await p.ask("list", "/\ud800")
        p.ws.write_message(json.dumps({"do": "list", "path": "relative"}))
        assert await p.read() is None # closed
    service(scenario)


def test_copies(service, tmp_path):
    big = os.urandom(9 * 1024 * 1024 + 123)
    (tmp_path / "big <\u00e9>.html").write_bytes(big)

    async def scenario(page):
        p = page()
        await p.open()
        r = await p.get(tmp_path / "big <\u00e9>.html")
        assert r.code == 200 and r.body == big
        assert r.headers["Content-Type"] == "application/octet-stream"
        assert r.headers["Content-Disposition"] == \
            "attachment; filename=\"big____.html\"; " \
            "filename*=UTF-8''big%20%3C%C3%A9%3E.html"
        assert r.headers["Content-Security-Policy"].startswith("sandbox")
        r = await p.get("/proc/self/status") # its size is 0
        assert b"sftp-server" in r.body
        for size in (0, 1, 32768, 32769, 2097152, len(big)):
            path = tmp_path / ("new%d" % size)
            r = await p.put(path, big[:size])
            assert r.code == 200, r.body
            assert path.read_bytes() == big[:size]
        assert (await p.get(tmp_path / "new0")).body == b""
        log = p.log.lines
        assert [l["way"] for l in log] == ["download"] * 2 + \
            ["upload"] * 6 + ["download"]
        assert log[0]["path"].endswith("big <\u00e9>.html") and \
            log[0]["size"] == len(big) and log[0]["user"] == "bob" and \
            log[0]["target"] == TARGET and log[0]["ip"] == "192.0.2.1"
    service(scenario)


def test_links_in_the_log(service, tmp_path):
    """The log says which file is copied"""
    (tmp_path / "secret").write_bytes(b"secret")
    (tmp_path / "notes").symlink_to(tmp_path / "secret")
    (tmp_path / "real").mkdir()
    (tmp_path / "folder").symlink_to(tmp_path / "real")

    async def scenario(page):
        p = page()
        await p.open()
        address = (await p.ask("get", tmp_path / "notes"))["get"]
        (tmp_path / "secret").write_bytes(b"longer secret")
        r = await p.fetch(address)
        assert r.body == b"longer secret"
        assert "\"notes\"" in r.headers["Content-Disposition"]
        await p.put(tmp_path / "folder" / "new", b"1")
        await p.put(tmp_path / "notes", b"2", overwrite=True)
        assert [(l["path"], l["size"]) for l in p.log.lines] == [
            (str(tmp_path / "secret"), 13), (str(tmp_path / "real/new"), 1),
            (str(tmp_path / "secret"), 1)]
    service(scenario)


def test_end_of_the_access(service, tmp_path, monkeypatch):
    import webfiles
    answers, asked = [TARGET, None, "error", "other"], []

    class Answer(object):
        status_code = 200

        def json(self):
            return {"items": [{"target": self.text}]}

    def get(url, **more):
        asked.append(url)
        r, r.text = Answer(), answers.pop(0)
        if r.text is None:
            raise webfiles.requests.exceptions.ConnectionError
        if r.text == "error":
            r.status_code = 500
        return r
    monkeypatch.setattr(webfiles.requests, "get", get)
    monkeypatch.setattr(webfiles, "CHECK_SECONDS", 0.2)

    async def scenario(page):
        p = page()
        await p.open()
        assert "files" in await p.ask("list", tmp_path)
        assert await p.read() is None and p.ws.close_code == 4403
        assert asked[0].endswith("/api/v1/users/bob/access")
        assert len(asked) == 4
    service(scenario)


def test_too_many(service, tmp_path, monkeypatch):
    (tmp_path / "x").write_bytes(b"content")

    async def scenario(page):
        monkeypatch.setattr(tickets, "MAX_OPEN_USER", 1)
        p = page()
        await p.open()
        r = await p.fetch((await p.ask("get", tmp_path / "x"))["get"])
        assert r.code == 429 and "Too many" in (await p.read())["error"]
        other = page()
        assert await other.open() is None and other.ws.close_code == 4429
        monkeypatch.setattr(tickets, "MAX_OPEN_USER", 2)
        for _ in range(3): # counted again once it is over
            assert (await p.get(tmp_path / "x")).body == b"content"
        assert (await p.put(tmp_path / "y", b"1")).code == 200
        assert (await p.put(tmp_path / "z", b"1")).code == 200
    service(scenario)
    assert not +tickets.opened


def test_wrong_server():
    """Answers made to take the time or the memory of the service"""
    import struct
    import webfiles
    from paramiko import SFTPAttributes, SSHException
    start = time.time()
    for text in (struct.pack(">II", 0x80000000, 0xffffffff), b"\0", b""):
        with pytest.raises(SSHException):
            SFTPAttributes._from_msg(webfiles.Text(text), "x", "x")
    with pytest.raises(SSHException):
        webfiles.Text(struct.pack(">I", 100) + b"abc").get_text()
    assert time.time() - start < 1
    client = webfiles.Client.__new__(webfiles.Client)
    with pytest.raises(SSHException):
        client._read_all(16 * 1024 * 1024)


def test_a_browser_which_reads_nothing(service, tmp_path, monkeypatch):
    """The answers wait on the server, they don't fill the memory"""
    import webfiles
    for i in range(3000):
        (tmp_path / ("x" * 200 + str(i))).touch()
    waiting, show = [], webfiles.Files.show

    async def spy(self, path):
        waiting.append(len(self.ws_connection.stream._write_buffer))
        await show(self, path)
    monkeypatch.setattr(webfiles.Files, "show", spy)

    async def scenario(page):
        p = page()
        await p.open()
        for _ in range(100):
            try:
                p.ws.write_message(json.dumps({"do": "list",
                                               "path": str(tmp_path)}))
            except Exception: # closed: too many requests
                break
            await asyncio.sleep(0.05)
        assert len(waiting) > 2 and max(waiting) == 0
    service(scenario)


def test_folder_downloaded(service, tmp_path):
    import io
    import webfiles
    import zipfile
    top = tmp_path / "logs \u00e9"
    (top / "a" / "empty").mkdir(parents=True)
    big = os.urandom(5 * 1024 * 1024 + 7)
    (top / "a" / "big").write_bytes(big)
    (top / "a" / "run.sh").write_bytes(b"#!/bin/sh")
    (top / "a" / "run.sh").chmod(0o755)
    (top / "zero").touch()
    (top / "..\\..\\x").write_bytes(b"1")
    os.utime(top / "zero", (0, 0))
    with open(os.fsencode(top) + b"/\xe9", "wb") as f:
        f.write(b"old")
    (top / "link").symlink_to("/etc/passwd")
    (top / "loop").symlink_to(top)
    (top / "gone").write_bytes(b"gone")
    (top / "short").write_bytes(b"x" * 3000000)

    async def scenario(page):
        p = page()
        await p.open()
        address = (await p.ask("archive", top))["get"]
        # Changed since the list was made
        (top / "gone").unlink()
        (top / "short").write_bytes(b"x" * 10)
        r = await p.fetch(address)
        assert r.code == 200
        assert "logs%20%C3%A9.zip" in r.headers["Content-Disposition"]
        z = zipfile.ZipFile(io.BytesIO(r.body))
        assert z.testzip() is None
        root = "logs \u00e9/"
        assert sorted(z.namelist()) == sorted(root + n for n in (
            "", "a/", "a/empty/", "a/big", "a/run.sh", "zero", ".._.._x",
            "\ufffd", "short"))
        assert z.read(root + "a/big") == big
        assert z.read(root + "\ufffd") == b"old"
        assert z.getinfo(root + "a/run.sh").external_attr >> 16 == 0o100755
        assert z.getinfo(root + "zero").date_time[0] == 1980
        error = (await p.read())["error"]
        for text in ("link (link)", "loop (link)", "gone (No such",
                     "short (the file changed"):
            assert text in error
        # One line in the log for the folder
        line, = p.log.lines
        assert line["path"] == str(top) + "/" and line["way"] == "download"
        assert line["size"] == len(big) + 9 + 1 + 3 + 4 + 3000000
        assert "files" in await p.ask("list", top)
        p.log.status_code = 403
        r = await p.fetch((await p.ask("archive", top))["get"])
        assert r.code == 409 and "error" in await p.read()
    service(scenario)


def test_folder_refused(service, tmp_path, monkeypatch):
    import webfiles
    for i in range(30):
        (tmp_path / str(i)).touch()

    async def scenario(page):
        p = page()
        await p.open()
        old = (await p.ask("archive", tmp_path))["get"]
        assert "get" in await p.ask("archive", tmp_path)
        assert (await p.fetch(old)).code == 404 # one at a time
        monkeypatch.setattr(webfiles, "MAX_ARCHIVE", 20)
        for path in (tmp_path, "/proc"):
            assert "Too many" in (await p.ask("archive", path))["error"]
        assert "error" in await p.ask("archive", "/nowhere")
        assert p.log.lines == []
    service(scenario)


def test_folder_cut(service, tmp_path):
    """Connection lost in the middle: never a file which looks complete"""
    import subprocess
    from tornado.simple_httpclient import HTTPStreamClosedError
    for i in range(3000):
        (tmp_path / str(i)).write_bytes(b"x" * 20000)

    async def scenario(page):
        p = page()
        await p.open("cd '%s'; exec %s -d '%s'" % (tmp_path, SFTP, tmp_path))
        copy = asyncio.ensure_future(
            p.fetch((await p.ask("archive", tmp_path))["get"]))
        await asyncio.sleep(0.4)
        subprocess.run(["pkill", "-f", "sftp-server -d " + str(tmp_path)])
        with pytest.raises(HTTPStreamClosedError):
            await copy
    service(scenario)


def test_folder_created(service, tmp_path):
    (tmp_path / "file").touch()

    async def scenario(page):
        p = page()
        await p.open()
        new = str(tmp_path / "new \u00e9")
        for _ in range(2): # already there: nothing to do
            assert await p.ask("folder", new) == {"made": new}
        assert os.path.isdir(new)
        assert [(l["way"], l["path"], l["size"]) for l in p.log.lines] == [
            ("upload", new + "/", None)]
        assert (await p.put(new + "/x", b"in it")).code == 200
        r = await p.ask("folder", tmp_path / "file")
        assert "something else" in r["error"] and \
            r["path"] == str(tmp_path / "file")
        p.log.status_code = 403
        assert "error" in await p.ask("folder", tmp_path / "other")
        assert not (tmp_path / "other").exists()
    service(scenario)


def test_big_folder(service, tmp_path, monkeypatch):
    import webfiles
    for i in range(300):
        (tmp_path / str(i)).touch()

    async def scenario(page):
        p = page()
        home = await p.open()
        assert len(home["files"]) == 300 and home["more"] is False
        monkeypatch.setattr(webfiles, "MAX_FILES", 5)
        r = await p.ask("list", tmp_path)
        assert len(r["files"]) == 5 and r["more"] is True
        monkeypatch.setattr(webfiles, "MAX_FILES", 5000)
        monkeypatch.setattr(webfiles, "MAX_NAMES", 1)
        r = await p.ask("list", tmp_path)
        assert 0 < len(r["files"]) < 300 and r["more"] is True
    service(scenario)


def test_slow_server(service, tmp_path, monkeypatch):
    import webssh
    monkeypatch.setattr(webssh, "PING", 0.5)

    async def scenario(page):
        p = page()
        home = await p.open("sleep 3; cd '%s'; exec %s" % (tmp_path, SFTP))
        assert home["path"] == str(tmp_path)
        for _ in range(100): # too many at once
            try:
                p.ws.write_message(json.dumps({"do": "list", "path": "/"}))
            except Exception:
                break
        while await p.read():
            pass
        assert p.ws.close_code == 4413
    service(scenario)


def test_memory(service, tmp_path, monkeypatch):
    """Nothing is kept from one part of a file to the next"""
    import webfiles
    (tmp_path / "x").write_bytes(b"x" * 60000000)
    kept, read = [], webfiles.Files.read_part

    def read_part(file, start, size):
        data = read(file, start, size)
        kept.append(sum(len(d) for d in file._prefetch_data.values()))
        return data
    monkeypatch.setattr(webfiles.Files, "read_part", staticmethod(read_part))

    async def scenario(page):
        p = page()
        await p.open()
        assert len((await p.get(tmp_path / "x")).body) == 60000000
        assert len(kept) > 20 and max(kept) <= 2 * webfiles.WINDOW
    service(scenario)


def test_replace_only_if_asked(service, tmp_path):
    (tmp_path / "x").write_bytes(b"before, longer")

    async def scenario(page):
        p = page()
        await p.open()
        assert await p.put(tmp_path / "x", b"new") == \
            {"exists": str(tmp_path / "x")}
        assert (await p.put(tmp_path / "x", b"new", overwrite=True)
                ).body == b"OK"
        assert (tmp_path / "x").read_bytes() == b"new"
        # Created by somebody else in between
        address = (await p.ask("put", tmp_path / "y", size=3))["put"]
        (tmp_path / "y").write_bytes(b"other")
        assert (await p.fetch(address, "PUT", b"new")).code == 409
        assert (tmp_path / "y").read_bytes() == b"other"
        assert "something else" in (await p.put(tmp_path, b"x",
                                                overwrite=True))["error"]
    service(scenario)


def test_folder_opened_during_the_copies(service, tmp_path):
    content = os.urandom(20 * 1024 * 1024)
    (tmp_path / "x").write_bytes(content)

    async def scenario(page):
        p = page()
        await p.open()
        get = (await p.ask("get", tmp_path / "x"))["get"]
        put = (await p.ask("put", tmp_path / "y", size=len(content)))["put"]
        copies = asyncio.gather(p.fetch(get), p.fetch(put, "PUT", content))
        for _ in range(30):
            assert "files" in await p.ask("list", tmp_path)
        a, b = await copies
        assert a.body == content and b.code == 200
        assert (tmp_path / "y").read_bytes() == content
    service(scenario)


def test_no_copy_without_log(service, tmp_path):
    (tmp_path / "x").write_bytes(b"secret")

    async def scenario(page):
        p = page()
        await p.open()
        p.log.status_code = 403
        p.log.text = "ERROR: no access to this target any more"
        address = (await p.ask("get", tmp_path / "x"))["get"]
        r = await p.fetch(address)
        assert r.code == 409 and b"secret" not in r.body
        assert "no access" in (await p.read())["error"]
        r = await p.put(tmp_path / "y", b"z" * 5000000)
        assert r.code == 409 and b"no access" in r.body
        assert not (tmp_path / "y").exists()
    service(scenario)


def test_links(service, tmp_path):
    """One link for one copy, of a page still open"""
    (tmp_path / "x").write_bytes(b"content")

    async def scenario(page):
        p = page()
        await p.open()
        address = (await p.ask("get", tmp_path / "x"))["get"]
        assert (await p.fetch(address, "PUT", b"")).code == 404
        assert (await p.fetch(address)).body == b"content"
        assert (await p.fetch(address)).code == 404
        assert (await p.fetch("/webfiles/unknown")).code == 404
        assert (await p.fetch(address, "POST", b"")).code == 405
        address = (await p.ask("put", tmp_path / "y", size=3))["put"]
        assert (await p.fetch(address, "PUT", b"12345")).code != 200
        address = (await p.ask("get", tmp_path / "x"))["get"]
        p.ws.close()
        await asyncio.sleep(0.5)
        assert (await p.fetch(address)).code == 404
    service(scenario)


def test_the_command_ends_with_the_page(service, tmp_path):
    import subprocess
    from tornado.simple_httpclient import HTTPStreamClosedError

    def running():
        return subprocess.run(["pgrep", "-f", "marker_" + tmp_path.name],
                              stdout=subprocess.PIPE).stdout.split()

    async def scenario(page):
        with open(tmp_path / "x", "wb") as f:
            f.truncate(500000000) # long enough to be stopped
        p = page()
        command = "cd '%s'; : marker_%s; %s; exit" % (tmp_path, tmp_path.name,
                                                      SFTP)
        await p.open(command)
        assert running()
        address = (await p.ask("get", tmp_path / "x"))["get"]
        copy = asyncio.ensure_future(p.fetch(address))
        await asyncio.sleep(0.05)
        p.ws.close()
        try: # refused if it had not started yet, else cut
            assert (await copy).code in (404, 409)
        except HTTPStreamClosedError:
            pass
        end = time.time() + 8
        while running() and time.time() < end:
            await asyncio.sleep(0.1)
        assert not running()
        # Closed while the connection opens
        from tornado.httpclient import HTTPRequest
        from tornado.websocket import websocket_connect
        for wait in (0, 0.01, 0.1):
            ws = await websocket_connect(HTTPRequest(
                p.host.replace("http", "ws") + "/webssh/files/" +
                tickets.new_ticket("bob", TARGET, "::1", "files"),
                headers={"Origin": p.host}))
            await asyncio.sleep(wait)
            ws.close()
        await asyncio.sleep(1)
        assert not running()
    service(scenario)


def test_session_stopped_by_an_admin(service, tmp_path):
    import subprocess

    async def scenario(page):
        p = page()
        await p.open("cd '%s'; : marker_%s; exec %s -d '%s'" % (
            tmp_path, tmp_path.name, SFTP, tmp_path))
        subprocess.run(["pkill", "-f", "sftp-server -d " + str(tmp_path)])
        await asyncio.sleep(0.3)
        assert await p.ask("list", tmp_path) is None # closed
    service(scenario)


def test_refusal_of_the_script(service):
    async def scenario(page):
        r = await page().open("echo 'PaSSHport: not in your access list' >&2;"
                              " exit 1")
        assert r["error"] == "PaSSHport: not in your access list"
        r = await page().open("exit 1")
        assert "file copies" in r["error"]
        for given in ("x", tickets.new_ticket("bob", TARGET, "::1")):
            assert await page().open(given=given) is None
    service(scenario)
