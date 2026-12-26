# -*-coding:Utf-8 -*-
"""pytest bootstrap for passhportd.

The application reads its configuration when the "app" package is imported,
and pytest imports that package before app/tests/conftest.py. This file is
loaded first: it generates a test configuration and gives it through
PASSHPORTD_CONFIG. Nothing on the machine (/etc/passhport, real database,
real authorized_keys) is used by the tests.
"""
import configparser
import os
import sys
import tempfile

PASSHPORTD_DIR = os.path.dirname(os.path.abspath(__file__))
TEST_DIR = tempfile.mkdtemp(prefix="passhportd-tests-")

# Legacy nose tests, to be rewritten with pytest later
collect_ignore_glob = ["app/tests/test_models_mod/*",
                       "app/tests/test_views_mod/*"]


def _write_test_config():
    conf = configparser.ConfigParser()
    conf.optionxform = str # keep the keys case
    conf.read(os.path.join(PASSHPORTD_DIR, "passhportd.ini"))
    conf.set("Database", "SQLALCHEMY_DATABASE_URI", "sqlite:///:memory:")
    conf.set("Database", "SQLALCHEMY_DATABASE_DIR", TEST_DIR)
    conf.set("Database", "SALT_FILE", os.path.join(TEST_DIR, "salt"))
    conf.set("Environment", "SSH_KEY_FILE",
             os.path.join(TEST_DIR, "authorized_keys"))
    # Values of an updated bastion, whose file doesn't have these settings
    conf.remove_option("MFA", "DEFAULT_MFA_METHOD")
    conf.remove_option("MFA", "FIDO2_GRACE_MINUTES")
    conf.remove_option("MISC", "LOG_RETENTION_DAYS")
    conf.set("NOTIFICATIONS", "NOTIF_LOG_TYPE", "None")
    path = os.path.join(TEST_DIR, "passhportd.ini")
    with open(path, "w") as f:
        conf.write(f)
    return path


os.environ["PASSHPORTD_CONFIG"] = _write_test_config()
if PASSHPORTD_DIR not in sys.path:
    sys.path.insert(0, PASSHPORTD_DIR)
