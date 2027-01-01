# -*-coding:Utf-8 -*-
"""SSH in the browser: who gets a ticket, and what the service does with it"""
import json
import os
import time

import pytest

import config
import fake_v1
import tickets
from app import requests_functions as rf
from test_security import api, client, login  # noqa: F401 (fixtures)
from test_web_mfa import server  # noqa: F401

TARGET = "root@web01"


@pytest.fixture
def on(server, api, monkeypatch):
    """bob can access root@web01 only. minutes: grace time"""
    get = rf.get
    server.minutes = {"grace_minutes": 60, "fido2_grace_minutes": 60}
    api.access = {"bob": [TARGET], "admin": [TARGET]}

    def fake(path, errors=False):
        if path.startswith("mfa/status/"):
            return json.dumps(dict(json.loads(get(path)), **server.minutes))
        return get(path)
    monkeypatch.setattr(rf, "get", fake)
    monkeypatch.setattr(config, "WEB_SSH", True)
    return server


def ticket(client, target=TARGET, **more):
    return client.post("/ajax/webssh/" + target, **more)


def code(client, target=TARGET):
    """Open the page of the terminal and give the second factor"""
    r = client.get("/terminal/" + target)
    assert "/login/code" in r.location
    return client.post(r.location, data={"code": "K7QM-2XRD"})


def older(client, seconds):
    with client.session_transaction() as s:
        s["strong_at"] = int(time.time()) - seconds


def test_the_password_is_not_enough(client, on):
    login(client, "bob")
    assert ticket(client).status_code == 401
    on.code = "ERROR: invalid or expired code"
    code(client)
    assert ticket(client).status_code == 401
    on.code = "OK"
    assert code(client).location.endswith("/terminal/root%40web01")
    page = client.get("/terminal/" + TARGET)
    assert page.status_code == 200 and b"xterm.js" in page.data
    assert "frame-ancestors 'none'" in page.headers["Content-Security-Policy"]
    r = ticket(client)
    assert r.status_code == 200 and r.headers["Cache-Control"] == "no-store"
    assert tickets.read_ticket(r.data.decode()) == ("bob", TARGET,
                                                    "127.0.0.1")


def test_the_code_of_the_login_is_enough(client, on, monkeypatch):
    """Second factor given to log in: not asked again by "Connect" """
    monkeypatch.setattr(config, "WEB_MFA", "all")
    r = client.post("/login", data={"email": "bob", "password": "good"})
    client.post(r.location, data={"code": "K7QM-2XRD"})
    assert client.get("/terminal/" + TARGET).status_code == 200
    assert ticket(client).status_code == 200
    older(client, 3700) # the grace time is over
    assert "/login/code" in client.get("/terminal/" + TARGET).location


def test_the_code_is_asked_again(client, on):
    login(client, "bob")
    code(client)
    older(client, 3590)
    assert ticket(client).status_code == 200
    older(client, 3700)
    assert ticket(client).status_code == 401
    assert "/login/code" in client.get("/terminal/" + TARGET).location
    on.minutes["fido2_grace_minutes"] = 90 # method of bob
    assert ticket(client).status_code == 200
    older(client, -100) # clock
    assert ticket(client).status_code == 401


def test_factor_reset_by_an_admin(client, on):
    login(client, "bob")
    code(client)
    for changed in ({"locked": True}, {"state": "pending"}):
        on.minutes.update(changed)
        assert ticket(client).status_code == 401
        on.minutes.update(locked=False, state="enrolled")
        assert ticket(client).status_code == 200


def test_a_code_for_each_terminal(client, on):
    on.minutes["fido2_grace_minutes"] = 0
    login(client, "bob")
    code(client)
    assert client.get("/terminal/" + TARGET).status_code == 200
    assert ticket(client).status_code == 200
    assert ticket(client).status_code == 401
    code(client)
    assert ticket(client).status_code == 200


def test_the_session_is_not_longer(client, on, monkeypatch):
    login(client, "bob")
    with client.session_transaction() as s:
        s["login_at"] = 12345
    code(client)
    with client.session_transaction() as s:
        assert s["login_at"] == 12345 and s["strong"] == "bob"
        assert "pending" not in s


def test_other_address_or_user(client, on):
    login(client, "bob")
    code(client)
    r = ticket(client, environ_base={"REMOTE_ADDR": "192.0.2.7"})
    assert r.status_code == 401
    login(client, "admin") # the code was given by bob
    assert ticket(client).status_code == 401


def test_refused(client, on, monkeypatch):
    assert ticket(client).status_code == 401 # no login
    assert "/login?" in client.get("/terminal/" + TARGET).location
    login(client, "bob")
    code(client)
    for target in ("root@db", "root@web01 id", "root@web01%0Aid", "%20",
                   "passh-api-token", "root@web01;id"):
        assert ticket(client, target).status_code == 403
        assert client.get("/terminal/" + target).location == "/"
    with monkeypatch.context() as m:
        m.setattr(rf, "v1", lambda *a, **k: (None, {}))
        assert ticket(client).status_code == 403
    monkeypatch.setattr(config, "WEB_SSH", False)
    assert ticket(client).status_code == 403


def test_csrf(client, on):
    from app import app
    login(client, "bob")
    code(client)
    app.config["WTF_CSRF_ENABLED"] = True
    try:
        assert ticket(client).status_code == 400
    finally:
        app.config["WTF_CSRF_ENABLED"] = False


def test_buttons(client, on, api, monkeypatch):
    get = rf.get
    names = [TARGET, "db", "x'><b>"]
    accesses = [{"name": n, "hostname": "h", "comment": "", "expires": "",
                 "last": "", "type": t} for n, t in
                zip(names, ("ssh", "postgresql", "ssh"))]
    listed = {"items": [dict(fake_v1.TARGET, name=n, users=3)
                        for n in names + ["other"]]}
    api.answers["targets"] = listed
    api.answers["users/bob/access"] = {"items": [
        {"target": a["name"], "type": a["type"]} for a in accesses]}
    monkeypatch.setattr(rf, "get", lambda path: json.dumps(
        {"accesses": accesses, "recent": [], "keys": 1, "mfa_method": "none",
         "mfa_state": "", "self_service_keys": True})
        if path.startswith("dashboard/user/") else json.dumps(listed)
        if path == "targets/overview" else get(path))
    login(client, "bob")
    page = client.get("/list/target").data.decode()
    assert "<b>" not in page.split('id="rows"')[1].split("</script>")[0]
    assert "data-filter" not in page and '"users"' not in page
    rows = json.loads(client.get("/ajax/list/targets").data)["data"]
    # Not "other": they can't access it
    assert [r["name"] for r in rows] == names and "other" not in page
    assert [r["connect"] for r in rows] == [True, False, True]
    home = client.get("/index").data.decode()
    assert home.count(">Connect</a>") == 2
    assert "{% if" not in client.get("/list/target").data.decode()
    monkeypatch.setattr(config, "WEB_SSH", False)
    rows = json.loads(client.get("/ajax/list/targets").data)["data"]
    assert not any(r["connect"] or r["files"] for r in rows)
    assert ">Connect</a>" not in client.get("/index").data.decode()
    # No answer about the accesses: nothing is shown
    api.answers["users/bob/access"] = 500, {"error": "x"}
    assert client.get("/ajax/list/targets").status_code == 503
    # A manager sees all of them
    api.answers["targets"] = {"items": [dict(fake_v1.TARGET, name=n)
                                        for n in names + ["other"]]}
    client.get("/logout")
    login(client, "mgr")
    rows = json.loads(client.get("/ajax/list/targets").data)["data"]
    assert [r["name"] for r in rows] == names + ["other"]


def test_tickets(monkeypatch):
    t = tickets.new_ticket("a.b-c@x", "t", "::1")
    assert tickets.read_ticket(t[:-2] + "xx") is None
    assert tickets.read_ticket("") is None
    assert tickets.read_ticket(t) == ("a.b-c@x", "t", "::1")
    assert tickets.read_ticket(t) is None # once
    late = tickets.new_ticket("a", "t", "::1")
    monkeypatch.setattr(tickets, "SECONDS", -1)
    assert tickets.read_ticket(late) is None
    # Session cookies are signed with the same key: never accepted here
    from flask.sessions import SecureCookieSessionInterface
    from app import app
    monkeypatch.setattr(tickets, "SECONDS", 30)
    cookie = SecureCookieSessionInterface().get_signing_serializer(app)
    assert tickets.read_ticket(cookie.dumps(["a", "t", "::1", "1"])) is None


# The service -----------------------------------------------------------------

@pytest.fixture
def service(monkeypatch):
    pytest.importorskip("ptyprocess" if os.name != "nt" else "no_windows")
    import asyncio
    import webssh
    from tornado.httpclient import HTTPRequest
    from tornado.httpserver import HTTPServer
    from tornado.testing import bind_unused_port
    from tornado.websocket import websocket_connect

    class Page(object):
        """Browser: text received so far"""
        async def open(self, command, given=None, origin=None):
            monkeypatch.setattr(webssh, "COMMAND",
                                ["/bin/sh", "-c", command, "sh"])
            given = given or tickets.new_ticket("bob", TARGET, "192.0.2.1")
            host = "http://127.0.0.1:%d" % self.port
            self.text, self.received = "", True
            self.ws = await websocket_connect(HTTPRequest(
                host.replace("http", "ws") + "/webssh/" + given,
                headers={"Origin": origin or host}))
            self.reading = asyncio.ensure_future(self.read())
            return self

        async def read(self):
            while True:
                message = await self.ws.read_message()
                if message is None:
                    return
                kind, value = json.loads(message)[:2]
                if kind == "stdout":
                    self.text += value

        def send(self, text):
            self.ws.write_message(json.dumps(["stdin", text]))

        async def wait(self, text, seconds=8):
            for _ in range(seconds * 20):
                if text in self.text:
                    return True
                await asyncio.sleep(0.05)
            return False

    def run(test):
        async def main():
            sock, port = bind_unused_port()
            server = HTTPServer(webssh.application())
            server.add_socket(sock)
            try:
                await asyncio.wait_for(test(
                    lambda: setattr(p := Page(), "port", port) or p), 40)
            finally:
                server.stop()
        asyncio.run(main())
    return run


def test_service_command(service):
    async def scenario(page):
        p = await page().open('echo "$1 $2 $SSH_ORIGINAL_COMMAND '
                              '$SSH_CONNECTION"; read x; echo "got $x"')
        assert await p.wait("bob web root@web01 192.0.2.1 0 127.0.0.1 443")
        p.send("\u00e9t\u00e9\r")
        assert await p.wait("got \u00e9t\u00e9")
        await p.reading # closed at the end of the command
    service(scenario)


def test_service_refuses(service):
    from tornado.httpclient import HTTPClientError

    async def scenario(page):
        good = tickets.new_ticket("bob", TARGET, "::1")
        with pytest.raises(HTTPClientError):
            await page().open("echo in", good, origin="https://evil.example")
        await page().open("echo in", good)
        for given in (good, "x", good[:-1] + "_"):
            p = await page().open("echo in", given)
            await p.reading
            assert p.text == "" and p.ws.close_code == 4403
    service(scenario)


def test_too_many_terminals(service, monkeypatch):
    import asyncio
    monkeypatch.setattr(tickets, "MAX_OPEN_USER", 2)
    monkeypatch.setattr(tickets, "MAX_OPEN", 3)

    async def scenario(page):
        async def start(user):
            p = await page().open("echo ready; read x", tickets.new_ticket(
                user, TARGET, "::1"))
            if not await p.wait("ready", 1):
                return p.ws.close_code
            return p
        first = await start("bob")
        await start("bob")
        assert await start("bob") == 4429
        await start("alice")
        assert await start("carol") == 4429 # for everybody
        first.ws.close()
        await asyncio.sleep(0.5)
        assert await start("carol") != 4429
    service(scenario)
    assert not +tickets.opened


def test_one_terminal_does_not_block_the_others(service):
    async def scenario(page):
        stuck = await page().open("stty raw -echo; echo ready; sleep 30")
        assert await stuck.wait("ready")
        stuck.send("x" * 500000) # never read by the command
        other = await page().open("read x; echo \"got $x\"")
        other.send("hello\r")
        assert await other.wait("got hello")
        stuck.ws.close()
    service(scenario)


def test_endless_output(service):
    import asyncio
    import webssh

    async def scenario(page):
        seen = []
        original = webssh.Terminal.send_json_message

        def spy(self, content):
            original(self, content)
            seen.append((self, self.waiting))
        webssh.Terminal.send_json_message = spy
        try:
            p = page()
            p.read = lambda: asyncio.sleep(0) # a browser which reads nothing
            await p.open("echo pid $$; exec yes")
            await asyncio.sleep(3)
            handler, count = seen[-1][0], len(seen)
            assert handler.paused
            assert max(w for _, w in seen) < webssh.MAX_WAITING + 100000
            process = handler.terminal.ptyproc
            await asyncio.sleep(1)
            assert len(seen) == count # the command waits
            p.read = lambda: type(p).read(p)
            reading = asyncio.ensure_future(p.read())
            await asyncio.sleep(1)
            assert len(seen) > count # and goes on
            p.ws.close()
            for _ in range(100):
                if not process.isalive():
                    break
                await asyncio.sleep(0.05)
            assert not process.isalive()
            reading.cancel()
        finally:
            webssh.Terminal.send_json_message = original
    service(scenario)


def test_closed_page_ends_the_command(service, tmp_path):
    import asyncio

    async def scenario(page):
        end = tmp_path / "end"
        p = await page().open("trap 'echo > %s; exit' HUP; echo ready; "
                              "while :; do sleep 0.1; done" % end)
        assert await p.wait("ready")
        p.ws.close()
        for _ in range(100):
            if end.exists():
                return
            await asyncio.sleep(0.05)
        assert False
    service(scenario)
