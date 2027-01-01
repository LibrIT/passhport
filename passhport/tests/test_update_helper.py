# -*-coding:Utf-8 -*-
"""tools/updates_scripts/update_helper.py: ini editing and user list parsing
of the guided update"""
import importlib.util
import os
from urllib.parse import quote

import pytest

PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..",
                    "tools", "updates_scripts", "update_helper.py")
spec = importlib.util.spec_from_file_location("update_helper", PATH)
helper = importlib.util.module_from_spec(spec)
spec.loader.exec_module(helper)

INI = """[SSL]
SSL = True

[Modules]
# True: logins checked by passhportd
LDAP = False
#ANONYMOUS_ADMIN = True

[Misc]
SECRET_FILE = /x
"""


def test_access_to_postgresql(tmp_path, capsys):
    path = tmp_path / "passhportd.ini"

    def ini(uri):
        path.write_text("[Database]\nSQLALCHEMY_DATABASE_URI = " + uri)
        return str(path)
    ini("postgresql://bob:a'%%40b@localhost/base?sslmode=require")
    helper.pg_env(str(path))
    said = capsys.readouterr().out
    for line in ("PGHOST=localhost", "PGUSER=bob", "PGDATABASE=base",
                 "PGSSLMODE=require", "unset PGPORT"):
        assert line in said
    import shlex
    assert "PGPASSWORD=a'@b" in shlex.split(said)
    assert helper.pg_role(str(path)) == 0
    assert capsys.readouterr().out == \
        "ALTER ROLE \"bob\" WITH LOGIN PASSWORD 'a''@b';\n"
    assert helper.pg_role(ini("postgresql+psycopg2://b:c@other/base")) == 1


def write(tmp_path, text=INI):
    path = tmp_path / "passhweb.ini"
    path.write_text(text)
    return str(path)


def test_replaces_active_line_and_keeps_comments(tmp_path):
    path = write(tmp_path)
    helper.ini_set(path, "Modules", "LDAP", "True")
    text = open(path).read()
    assert "LDAP = True\n" in text
    assert "LDAP = False" not in text
    assert "# True: logins checked by passhportd" in text
    assert text.count("LDAP =") == 1


def test_replaces_commented_line(tmp_path):
    path = write(tmp_path)
    helper.ini_set(path, "Modules", "ANONYMOUS_ADMIN", "False")
    text = open(path).read()
    assert "ANONYMOUS_ADMIN = False" in text
    assert "#ANONYMOUS_ADMIN" not in text


def test_adds_key_at_end_of_section(tmp_path):
    path = write(tmp_path)
    helper.ini_set(path, "SSL", "SSL_CERTIFICAT", "/c.pem")
    lines = open(path).read().splitlines()
    assert lines[1:3] == ["SSL = True", "SSL_CERTIFICAT = /c.pem"]


def test_key_of_another_section_untouched(tmp_path):
    path = write(tmp_path, INI + "\n[Other]\nLDAP = keep\n")
    helper.ini_set(path, "Modules", "LDAP", "True")
    assert "LDAP = keep" in open(path).read()


def test_adds_missing_section(tmp_path):
    path = write(tmp_path)
    helper.ini_set(path, "MISC", "HTACCESSFILE", "/etc/passhport/htaccess")
    assert open(path).read().endswith(
        "SECRET_FILE = /x\n\n[MISC]\nHTACCESSFILE = /etc/passhport/htaccess\n")


def test_mode_kept(tmp_path):
    path = write(tmp_path)
    os.chmod(path, 0o640)
    helper.ini_set(path, "Modules", "LDAP", "True")
    assert os.stat(path).st_mode & 0o777 == (0o640 if os.name != "nt"
                                             else os.stat(path).st_mode & 0o777)


@pytest.fixture
def api(monkeypatch):
    """Changes sent, and answers of passhportd"""
    sent, users = [], [{"name": "alice", "mfa_method": "none"},
                       {"name": "b/b", "mfa_method": "totp"}]

    def call(method, path, data=None):
        if method != "GET":
            sent.append((method, path, data))
            return 200, {}
        if path == "users":
            return 200, {"items": users}
        found = [u for u in users if path == "users/" + quote(u["name"], "")]
        return (200, found[0]) if found else (404, {"error": "no user"})
    monkeypatch.setattr(helper, "call", call)
    return sent


def test_users(api, capsys):
    assert helper.main(["users-without-mfa"]) == 0
    assert capsys.readouterr().out == "alice\n"
    assert helper.main(["user-exists", "b/b"]) == 0
    for name in ("eve", ".", "..", ""):
        assert helper.main(["user-exists", name]) == 1
        assert helper.main(["superadmin", name]) == 1
    assert api == []
    assert helper.main(["superadmin", "alice"]) == 0
    assert helper.main(["mfa-choice", "alice", "b/b"]) == 0
    assert api == [("PATCH", "users/alice", {"superadmin": True}),
                   ("PATCH", "users", {"mfa_method": "choice",
                                       "names": ["alice", "b/b"]})]
