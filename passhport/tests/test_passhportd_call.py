# -*-coding:Utf-8 -*-
"""tools/bin/passhportd-call: passhportd calls of the shell scripts and
crons, without wget or curl"""
import importlib.machinery
import importlib.util
import os

import pytest
import requests

PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..",
                    "tools", "bin", "passhportd-call")
loader = importlib.machinery.SourceFileLoader("passhportd_call", PATH)
spec = importlib.util.spec_from_loader("passhportd_call", loader)
call = importlib.util.module_from_spec(spec)
loader.exec_module(call)


class Answer(object):
    def __init__(self, text, status=200):
        self.text, self.status_code = text, status


class FakeGet(object):
    def __init__(self, answer=None, error=None):
        self.answer, self.error, self.calls = answer, error, []

    def __call__(self, url, **kwargs):
        self.calls.append((url, kwargs))
        if self.error:
            raise self.error
        return self.answer


def test_post_of_the_standard_input(ini, monkeypatch):
    import io
    post = FakeGet(Answer("System: x"))
    monkeypatch.setattr(call.sys, "stdin", io.TextIOWrapper(
        io.BytesIO(b"ID=debian\n\xff")))
    assert call.main(["--stdin", "content", "target/system/web"],
                     post=post) == 0
    url, kwargs = post.calls[0]
    assert url.endswith("/target/system/web")
    assert kwargs["data"] == {"content": "ID=debian\n\ufffd"}
    assert kwargs["verify"] == "/etc/cert.pem"


@pytest.fixture
def ini(tmp_path, monkeypatch):
    path = tmp_path / "passhport.ini"
    path.write_text("[SSL]\nSSL = True\nSSL_CERTIFICAT = /etc/cert.pem\n"
                    "[Network]\nPASSHPORTD_HOSTNAME = localhost\n"
                    "PORT = 5000 \n")
    monkeypatch.setattr(call, "INI_PATHS", [str(path)])
    return path


def test_config_from_passhport_ini(ini):
    assert call.read_config() == ("https://localhost:5000/", "/etc/cert.pem")


def test_config_without_ssl(ini):
    ini.write_text("[SSL]\nSSL = False\nSSL_CERTIFICAT = x\n"
                   "[Network]\nPASSHPORTD_HOSTNAME = 127.0.0.1\nPORT = 5001\n")
    assert call.read_config()[0] == "http://127.0.0.1:5001/"


def test_call_checks_the_certificate(ini, capsys):
    get = FakeGet(Answer("Done"))
    assert call.main(["connection/ssh/endsession/42"], get) == 0
    url, kwargs = get.calls[0]
    assert url == "https://localhost:5000/internal/connection/ssh/endsession/42"
    assert kwargs["verify"] == "/etc/cert.pem"
    assert capsys.readouterr().out == "Done\n"


def test_url_and_cert_given(ini):
    """passhport-connect.sh gives the URL and certificate of the session"""
    get = FakeGet(Answer("Done"))
    call.main(["--url", "https://bastion:5000", "--cert", "/dev/null",
               "/target/changepassword/web01"], get)
    url, kwargs = get.calls[0]
    assert url == "https://bastion:5000/internal/target/changepassword/web01"
    assert kwargs["verify"] is True # /dev/null: no CA file given


def test_insecure(ini):
    get = FakeGet(Answer("report"))
    call.main(["--insecure", "--url", "https://h:5000/", "reporting/daily"],
              get)
    assert get.calls[0][1]["verify"] is False


def test_http_error_status(ini, capsys):
    assert call.main(["x"], FakeGet(Answer("ERROR: nope", 417))) == 1
    out = capsys.readouterr()
    assert out.out == "ERROR: nope\n" and "HTTP 417" in out.err


def test_connection_error(ini, capsys):
    get = FakeGet(error=requests.ConnectionError("refused"))
    assert call.main(["x"], get) == 1
    assert "refused" in capsys.readouterr().err


def test_rest_api(ini):
    get = FakeGet(Answer("{}"))
    call.main(["api/v1/users"], get)
    assert get.calls[0][0] == "https://localhost:5000/api/v1/users"
