# -*-coding:Utf-8 -*-
"""tools/updates_scripts/update_helper.py: ini editing and user list parsing
of the guided update"""
import importlib.util
import os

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


def test_users_parsing_survives_broken_json():
    text = ('[{\n"email": "alice",\n"mfa_method": "none",\n'
            '"comment": "a "quoted" comment"\n},\n{\n"email": "bob",\n'
            '"mfa_method": "totp",\n"comment": ""\n}]')
    assert helper.users(text) == [("alice", "none"), ("bob", "totp")]
