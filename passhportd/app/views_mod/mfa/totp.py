# -*-coding:Utf-8 -*-
"""TOTP helpers without Flask nor database (tested in test_mfa_totp.py)"""
import hmac
import io
import os
import stat
import time

from cryptography.fernet import Fernet, MultiFernet, InvalidToken

import config


class MfaKeyError(Exception):
    """The Fernet key file is missing, unreadable or not private"""


def key_file_is_private(mode):
    """Return True if nobody but the owner can read the key file"""
    return not mode & (stat.S_IRWXG | stat.S_IRWXO)


def load_fernet(path=None):
    """Return a MultiFernet built from the key file (first key encrypts)"""
    path = path or config.TOTP_KEY_FILE
    try:
        # Unix rights only: the tests also run on Windows
        if os.name == "posix" and \
           not key_file_is_private(os.stat(path).st_mode):
            raise MfaKeyError("TOTP_KEY_FILE " + path + " is readable by " +
                              "other users: chmod 600 it")
        with open(path, encoding="utf8") as f:
            keys = [l.strip() for l in f if l.strip() and
                    not l.strip().startswith("#")]
    except OSError as e:
        raise MfaKeyError("TOTP_KEY_FILE " + path + " unreadable: " +
                          str(e)) from e

    if not keys:
        raise MfaKeyError("TOTP_KEY_FILE " + path + " contains no key")
    try:
        return MultiFernet([Fernet(k) for k in keys])
    except (ValueError, TypeError) as e:
        raise MfaKeyError("TOTP_KEY_FILE " + path + " contains an invalid " +
                          "key: " + str(e)) from e


def encrypt_secret(secret, path=None):
    return load_fernet(path).encrypt(secret.encode()).decode()


def decrypt_secret(token, path=None):
    try:
        return load_fernet(path).decrypt(token.encode()).decode()
    except InvalidToken as e:
        raise MfaKeyError("the TOTP secret can't be decrypted with " +
                          "TOTP_KEY_FILE (wrong key?)") from e


def new_secret():
    """160 random bits, base32"""
    import pyotp
    return pyotp.random_base32(32)


def _totp(secret):
    # Imported here: passhportd starts without pyotp/qrcode when MFA is not
    # used (requirements.txt not installed again after an update)
    import pyotp
    return pyotp.TOTP(secret, digits=config.TOTP_DIGITS,
                      interval=config.TOTP_PERIOD)


def counter_at(timestamp):
    return int(timestamp) // config.TOTP_PERIOD


def match_counter(secret, code, timestamp=None):
    """Return the TOTP step matching this code within the accepted drift,
       None if the code is wrong"""
    code = (code or "").strip()
    if len(code) != config.TOTP_DIGITS or not (code.isascii() and
                                               code.isdigit()):
        return None
    if timestamp is None:
        timestamp = time.time()

    totp = _totp(secret)
    now = counter_at(timestamp)
    found = None
    for counter in range(now - config.TOTP_VALID_WINDOW,
                         now + config.TOTP_VALID_WINDOW + 1):
        # Every step is compared: the time doesn't tell which one matched
        if hmac.compare_digest(totp.generate_otp(counter), code):
            found = counter
    return found


def provisioning_uri(secret, name):
    return _totp(secret).provisioning_uri(name=name,
                                          issuer_name=config.TOTP_ISSUER)


def svg_qr(uri):
    """QR code for a web page (<svg>)"""
    import qrcode
    from qrcode.image.svg import SvgPathFillImage
    qr = qrcode.QRCode(border=2, image_factory=SvgPathFillImage)
    qr.add_data(uri)
    qr.make(fit=True)
    return qr.make_image().to_string(encoding="unicode")


def ascii_qr(uri):
    """QR code drawn with block characters, readable in a terminal"""
    import qrcode
    qr = qrcode.QRCode(border=1)
    qr.add_data(uri)
    qr.make(fit=True)
    out = io.StringIO()
    qr.print_ascii(out=out, invert=True)
    return out.getvalue()
