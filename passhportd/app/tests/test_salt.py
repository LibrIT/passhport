# -*-coding:Utf-8 -*-
"""Generated SALT when passhportd.ini keeps the default value (app/salt.py)"""
import os
import stat

import pytest

import config
from app import app as flask_app, db, salt
from app.models_mod import passentry, target

DEFAULT = '"thepasshportsafeandsecuresalt"'


@pytest.fixture
def saltfile(app, tmp_path, monkeypatch):
    """Default SALT in the configuration, SALT_FILE in a temporary dir"""
    path = str(tmp_path / "passhportd.salt")
    monkeypatch.setattr(config, "SALT", DEFAULT)
    monkeypatch.setattr(config, "SALT_FILE", path)
    monkeypatch.setitem(flask_app.config, "SALT", DEFAULT)
    return path


def store_password():
    p = passentry.Passentry("20261220T120000", "rootpwd")
    db.session.add(p)
    db.session.commit()
    return p


def test_default_values():
    assert salt.is_default(DEFAULT)
    assert salt.is_default("thepasshportsafeandsecuresalt")
    assert salt.is_default("")
    assert not salt.is_default("my own long random salt")


def test_custom_salt_untouched(saltfile, monkeypatch):
    monkeypatch.setattr(config, "SALT", "my own long random salt")
    salt.setup()
    assert config.SALT == "my own long random salt"
    assert not os.path.exists(saltfile)


def test_generated_when_no_password_stored(saltfile):
    salt.setup()
    assert os.path.exists(saltfile)
    generated = open(saltfile).read().strip()
    assert len(generated) >= 32
    assert config.SALT == generated
    assert flask_app.config["SALT"] == generated
    if os.name == "posix":
        assert stat.S_IMODE(os.stat(saltfile).st_mode) == 0o600
    # Passwords are stored and read back with the generated SALT
    p = store_password()
    assert p.decryptpassword() == "rootpwd"


def test_existing_file_is_used(saltfile):
    with open(saltfile, "w") as f:
        f.write("x" * 40 + "\n")
    store_password() # does not matter once the file exists
    salt.setup()
    assert config.SALT == "x" * 40


def test_not_generated_when_passwords_stored(saltfile, caplog):
    store_password()
    salt.setup()
    assert not os.path.exists(saltfile)
    assert config.SALT == DEFAULT
    assert "SALT still has its default value" in caplog.text
    # The stored passwords stay readable
    assert passentry.Passentry.query.first().decryptpassword() == "rootpwd"


def test_not_generated_with_the_password_of_a_windows_server(saltfile):
    t = target.Target(name="win01", hostname="win01", targettype="rdp")
    t.write_secret("p")
    db.session.add(t)
    db.session.commit()
    assert salt.stored_passwords() == 1
    salt.setup()
    assert not os.path.exists(saltfile) and t.read_secret() == "p"


def test_not_generated_when_database_unknown(saltfile, monkeypatch, caplog):
    monkeypatch.setattr(salt, "stored_passwords", lambda: None)
    salt.setup()
    assert not os.path.exists(saltfile)
    assert config.SALT == DEFAULT
    assert "SALT still has its default value" in caplog.text


def test_missing_table_counts_as_empty(saltfile):
    db.drop_all()
    assert salt.stored_passwords() == 0


def test_invalid_file_keeps_default(saltfile, caplog):
    with open(saltfile, "w") as f:
        f.write("short")
    salt.setup()
    assert config.SALT == DEFAULT
    assert "cannot use" in caplog.text
    assert open(saltfile).read() == "short" # never overwritten


def test_unwritable_directory_keeps_default(app, tmp_path, monkeypatch,
                                            caplog):
    monkeypatch.setattr(config, "SALT", DEFAULT)
    monkeypatch.setattr(config, "SALT_FILE",
                        str(tmp_path / "missing" / "passhportd.salt"))
    salt.setup()
    assert config.SALT == DEFAULT
    assert "cannot use" in caplog.text


def test_concurrent_generation_keeps_first_file(saltfile):
    """Another process created the file first: its SALT is used"""
    with open(saltfile, "w") as f:
        f.write("y" * 40 + "\n")
    assert salt.generate_salt_file(saltfile) == "y" * 40
    assert open(saltfile).read().strip() == "y" * 40
    leftovers = [n for n in os.listdir(os.path.dirname(saltfile))
                 if ".tmp." in n]
    assert leftovers == []
