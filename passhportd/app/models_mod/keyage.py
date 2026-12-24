# -*-coding:Utf-8 -*-
"""Age of the SSH keys of the users ([SSHKEYS] in passhportd.ini).

The security keys are left out: their private part can't be copied."""
from datetime import datetime, timedelta

import config
from app.models_mod.targetkey import Setting

SINCE = "sshkey_dates_since"  # written by the migration, see dates_since()


def now():
    """Current time (replaced in the tests)"""
    return datetime.now()


def dates_since():
    """The keys without date are older than this day. None: unknown"""
    s = Setting.query.filter_by(name=SINCE).first()
    return datetime.strptime(s.value, "%Y-%m-%d") if s else None


def max_age():
    """SSH_KEY_MAX_DAYS as text: 2 years, 90 days"""
    days = config.SSH_KEY_MAX_DAYS
    number, unit = (days // 365, "year") if days % 365 == 0 else (days, "day")
    return str(number) + " " + unit + ("s" if number > 1 else "")


def is_old(sshkey, created, since):
    """True if this key must be changed"""
    created = created or since
    return config.SSH_KEY_MAX_DAYS > 0 and not sshkey.startswith("sk-") and \
           created is not None and \
           created < now() - timedelta(days=config.SSH_KEY_MAX_DAYS)


def show_date(created, since):
    """Date of a key as text, empty if nothing is known"""
    if created:
        return created.strftime("%Y-%m-%d")
    return "before " + since.strftime("%Y-%m-%d") if since else ""
