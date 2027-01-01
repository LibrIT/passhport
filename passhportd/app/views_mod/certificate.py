# -*-coding:Utf-8 -*-
"""End of the certificate of passhportd: after it, the passhport script and the
website refuse passhportd, and nobody can connect any more"""
from datetime import datetime, timezone

from cryptography import x509

import config
from app import app
from . import utilities as utils
from .keyage import in_background, once_every

WARN = 45 # days


def days_left():
    """None if there is no certificate to read here"""
    if str(config.SSL).strip().lower() != "true":
        return None
    try:
        with open(config.SSL_CERTIFICAT, "rb") as f:
            end = x509.load_pem_x509_certificate(f.read()).not_valid_after_utc
    except (OSError, ValueError):
        return None
    return (end - datetime.now(timezone.utc)).days


def weekly():
    """Called after each login. No cron: the first one of the week tells it"""
    left = days_left()
    if left is None or left > WARN or not once_every(
            7, ("certificate " + config.NODE_NAME)[:50]):
        return
    text = "The certificate of passhportd on " + config.NODE_NAME + \
           " ends in " + str(left) + " days. After that, nobody can " + \
           "connect, SSH included.\n\nNew one, as root on the bastion: " + \
           "/home/passhport/passhport/tools/bin/passhport-certificate.sh new"
    app.logger.warning("CERTIFICATE " + text.replace("\n", " "))
    in_background(utils.notif, text.encode("ascii", "replace").decode(),
                  "[PaSSHport] The certificate ends in " + str(left) + " days")
