# -*-coding:Utf-8 -*-
"""MCP: a chatbot asks questions, for the superadmins only"""
import hashlib
import ipaddress
import json
import os
import shutil
import subprocess

import pytest

import config
from app import app as flask_app, mcp, requests_functions as rf
from test_security import api, client  # noqa: F401 (fixtures)

KEY = "k" * 43
HEADERS = {"X-PaSSHport-Key": KEY, "X-PaSSHport-User": "admin"}
ANSWERS = ("session/", "access/", "dashboard/")
SESSION = {"id": 7, "start": "20261201T080000", "end": "", "open": True,
           "user": "bob", "target": "web01", "command": "secret",
           "replay": True}


@pytest.fixture
def asked(api, monkeypatch):
    """Questions sent to passhportd"""
    calls, get = [], rf.get

    def fake(path):
        calls.append(path)
        if path.startswith("session/list"):
            return json.dumps({"page": 1, "more": False,
                               "sessions": [SESSION]})
        if path.startswith("access/list"):
            return json.dumps({"total": 1, "accesses": [
                {"user": "bob", "target": "web01", "hostname": "h",
                 "via": ["direct"], "last": "", "expires": ""}]})
        if path.startswith("dashboard/admin"):
            return json.dumps({"superadmins": [{"name": "admin", "last": ""}],
                               "expiring": [{"expires": "20261201T080000"}],
                               "per_day": [1], "per_hour": [1], "old_keys": list(range(500))})
        return get(path)
    monkeypatch.setattr(rf, "get", fake)
    monkeypatch.setattr(config, "MCP_KEY_HASH",
                        hashlib.sha256(KEY.encode()).hexdigest())
    monkeypatch.setattr(config, "MCP_ALLOWED_IPS", [])
    # As in production: a chatbot has no CSRF token
    flask_app.config["WTF_CSRF_ENABLED"] = True
    yield calls
    flask_app.config["WTF_CSRF_ENABLED"] = False


def send(client, method, params=None, headers=HEADERS, **more):
    return client.post("/mcp", headers=headers, json=dict(
        {"jsonrpc": "2.0", "id": 1, "method": method,
         "params": params or {}}, **more))


def tool(client, name, headers=HEADERS, **arguments):
    r = send(client, "tools/call", {"name": name, "arguments": arguments},
             headers)
    assert r.status_code == 200
    result = r.json["result"]
    return result["isError"], json.loads(result["content"][0]["text"])


def test_off_by_default(client, api):
    assert config.MCP_KEY_HASH == ""
    assert send(client, "tools/list").status_code == 404


@pytest.mark.parametrize("key", [None, "", "x", KEY + "k"])
def test_wrong_key(client, asked, key):
    headers = {"X-PaSSHport-User": "admin"}
    if key is not None:
        headers["X-PaSSHport-Key"] = key
    for method in ("initialize", "tools/list", "tools/call"):
        assert send(client, method, headers=headers).status_code == 401
    assert asked == []


def test_addresses(client, asked, monkeypatch):
    for network, status in (("192.0.2.0/24", 403), ("127.0.0.1", 200)):
        monkeypatch.setattr(config, "MCP_ALLOWED_IPS",
                            [ipaddress.ip_network(network)])
        assert send(client, "tools/list").status_code == status
    r = send(client, "tools/list", headers=dict(
        HEADERS, Origin="https://evil.example"))
    assert r.status_code == 403


@pytest.mark.parametrize("name", [
    "bob", "mgr", "nobody", "", "{{USER_EMAIL}}", "x/../admin", "..",
    "admin?x", "admin#", "admin%00", "../issuperadmin/admin", "a" * 300])
def test_only_the_superadmins(client, asked, caplog, name):
    for question in mcp.TOOLS:
        failed, answer = tool(client, question, headers=dict(
            HEADERS, **{"X-PaSSHport-User": name}))
        assert failed and list(answer) == ["error"]
    assert not [path for path in asked if path.startswith(ANSWERS)]
    assert "refused" in caplog.text
    headers = {"X-PaSSHport-Key": KEY}
    assert tool(client, "overview", headers=headers)[0]


@pytest.mark.parametrize("user, good", [
    ({"superadmin": True, "closed": None}, True),
    ({"superadmin": True, "closed": "ended"}, False),
    ({"superadmin": False, "closed": None}, False), ({}, False), (None, False)])
def test_end_and_hours_of_the_account(client, asked, monkeypatch, user, good):
    monkeypatch.setattr(rf, "user", lambda name: user)
    assert tool(client, "overview")[0] is not good
    assert bool([p for p in asked if p.startswith(ANSWERS)]) is good


def test_answers(client, asked, caplog):
    failed, answer = tool(client, "list_sessions", user="a&b", last_days=1)
    assert not failed and "secret" not in json.dumps(answer)
    s, = answer["sessions"]
    assert s["end"] == "still open" and s["start"] == "2026-12-01 08:00"
    assert s["replay"].endswith("/sessions/7") and answer["now"]
    assert "user=a%26b&" in asked[-1] and "from=20" in asked[-1]
    assert 'MCP list_sessions {"last_days": 1, "user": "a&b"} by admin' \
           in caplog.text
    failed, answer = tool(client, "list_accesses", unused_days=90)
    assert answer["accesses"][0]["last_used"] == "never"
    assert "unused_days=90" in asked[-1]
    failed, answer = tool(client, "overview")
    assert "per_day" not in answer and "per_hour" not in answer
    assert answer["superadmins"][0]["last"] == "never"
    assert answer["expiring"][0]["expires"] == "2026-12-01 08:00"
    assert answer["old_keys"][-1] == "... and 300 others"


def test_wrong_arguments(client, asked, monkeypatch):
    for arguments in ({"path": "user/delete/bob"}, {"user": 1},
                      {"user": "a" * 201}, {"last_days": "1"},
                      {"last_days": -1}, {"last_days": True}):
        assert tool(client, "list_sessions", **arguments)[0]
    assert not [path for path in asked if path.startswith(ANSWERS)]
    r = send(client, "tools/call", {"name": "delete_user"})
    assert r.json["error"]["code"] == -32602
    monkeypatch.setattr(rf, "get", lambda path: "True"
                        if "issuperadmin" in path else None)
    assert "passhportd" in tool(client, "overview")[1]["error"]


def test_protocol(client, asked):
    r = send(client, "initialize", {"protocolVersion": "2025-06-18"})
    assert r.json["result"]["protocolVersion"] == "2025-06-18"
    r = send(client, "initialize", {"protocolVersion": "1"})
    assert r.json["result"]["protocolVersion"] == "2025-11-25"
    r = client.post("/mcp", headers=HEADERS, json={
        "jsonrpc": "2.0", "method": "notifications/initialized"})
    assert (r.status_code, r.data) == (202, b"")
    for t in send(client, "tools/list").json["result"]["tools"]:
        assert t["annotations"]["readOnlyHint"] is True
    assert send(client, "other").json["error"]["code"] == -32601
    for body in ([], [{}], "x", {"id": 1}, {"method": "ping", "params": 1}):
        assert client.post("/mcp", headers=HEADERS, json=body
                           ).status_code == 400
    assert client.post("/mcp", headers=HEADERS, data="{").status_code == 400
    assert client.get("/mcp", headers=HEADERS).status_code == 405


def test_stateless_protocol(client, asked):
    def ask(method, version, header=None):
        return send(client, method, {"_meta": {
            mcp.META + "protocolVersion": version}}, dict(
            HEADERS, **{"MCP-Protocol-Version": header or version}))
    r = ask("server/discover", mcp.STATELESS).json["result"]
    assert mcp.STATELESS in r["supportedVersions"]
    assert r["resultType"] == "complete"
    assert ask("tools/list", mcp.STATELESS).json["result"]["ttlMs"]
    assert ask("ping", mcp.STATELESS).status_code == 404
    r = ask("tools/list", "2030-01-01")
    assert (r.status_code, r.json["error"]["code"]) == (400, -32022)
    assert ask("tools/list", mcp.STATELESS, "x").status_code == 400


@pytest.mark.skipif(os.name == "nt" or not shutil.which("bash"),
                    reason="needs bash")
@pytest.mark.parametrize("before", [
    "[Misc]\nSECRET = a\n", "[MCP]\n# text\nKEY_HASH =\nALLOWED_IPS = 1.2.3.4\n",
    "[MCP]\nALLOWED_IPS = 1.2.3.4\n\n[Misc]\nKEY_HASH = other\n", ""])
def test_script_writes_the_ini(tmp_path, before):
    import configparser
    ini = tmp_path / "passhweb.ini"
    ini.write_text(before)
    script = os.path.join(os.path.dirname(__file__), "..", "..", "tools",
                          "bin", "passhport-mcp.sh")
    with open(script) as f:
        function = f.read().split("# Write KEY_HASH")[1].split("\n}\n")[0]
    old, new = configparser.ConfigParser(), configparser.ConfigParser()
    old.read(ini)
    for value in ("abc", "def", ""):
        subprocess.run(["bash", "-c", "INI=%s\n#%s\n}\nset_hash '%s'" % (
            ini, function, value)], check=True)
        new = configparser.ConfigParser()
        new.read(ini)
        assert new["MCP"]["KEY_HASH"] == value
        for section in old.sections():
            for name, was in old[section].items():
                if (section, name) != ("MCP", "key_hash"):
                    assert new[section][name] == was
