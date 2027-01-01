# -*-coding:Utf-8 -*-
"""The shipped files enable the features (new installation); a file without
these lines (update) keeps the old behaviour: see the fallbacks of the two
config.py"""
import configparser
import os
import re

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..")
SETTINGS = (
    ("passhportd", "MFA", "DEFAULT_MFA_METHOD", "choice", "none"),
    ("passhportd", "MFA", "FIDO2_GRACE_MINUTES", "60", "0"),
    ("passhportd", "SSHKEYS", "SSH_KEY_REMINDER", "True", "False"),
    ("passhportd", "SSHKEYS", "SSH_KEY_SELF_SERVICE", "True", "False"),
    ("passhportd", "NOTIFICATIONS", "ALERTS", "True", "False"),
    ("passhportd", "LDAP", "LDAP_CHECK", "True", "False"),
    ("passhweb", "Modules", "WEB_MFA", "all", "off"),
    ("passhweb", "Modules", "OWN_SESSIONS", "True", "False"))


def read(*path):
    with open(os.path.join(ROOT, *path), encoding="utf-8") as f:
        return f.read()


def test_new_installation_and_update():
    for app, section, key, new, old in SETTINGS:
        conf = configparser.ConfigParser()
        conf.read_string(read(app, app + ".ini"))
        assert conf.get(section, key) == new
        fallback = re.search(r'"' + key + r'",\s*fallback=["\']?(\w+)',
                             read(app, "config.py"))
        assert fallback and fallback.group(1) == old, key


def test_update_asks_each_of_them():
    script = read("tools", "updates_scripts", "update-latest.sh")
    # Mandatory since 5.0: announced, not asked
    assert 'Modules WEB_MFA all\n' in script
    # Already there in a new installation: the choice of the admin is kept
    mark = re.search('MFA_NEWS="(.*)"', script).group(1)
    assert mark + "\nWEB_MFA = all\n" in read("passhweb", "passhweb.ini")
    for app, section, key, new, old in SETTINGS:
        if key == "WEB_MFA":
            continue
        assert " ".join((section, key, new, old)) in script
    # Enter never changes the behaviour, except for a file nobody uses yet
    yes = re.findall(r'ask "(.*?)" y', script)
    assert yes == ["Create it now? [Y/n]"]
