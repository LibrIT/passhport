# -*-coding:Utf-8 -*-
"""Key of the stored target passwords ([Database] SALT)

The SALT only encrypts the root password history (passentry table). When
passhportd.ini keeps the public default value and no password is stored
yet, a random SALT is generated once in SALT_FILE (0600) and used instead:
nothing has to be decrypted with the old value, so nothing is lost.
"""
import os
import secrets

import sqlalchemy

import config
from app import app, db

DEFAULT_SALTS = ("thepasshportsafeandsecuresalt", "")


def is_default(salt):
    """True if salt is the public default value (or empty)"""
    return salt.strip().strip('"') in DEFAULT_SALTS


def read_salt_file(path):
    """Return the SALT stored in path, None if the file doesn't exist"""
    try:
        with open(path) as f:
            salt = f.read().strip()
    except FileNotFoundError:
        return None
    if len(salt) < 32:
        raise ValueError("invalid content (less than 32 characters)")
    return salt


def stored_passwords():
    """Return the number of stored target passwords and keys, None if
       unknown"""
    from app.models_mod import passentry, target, targetkey
    try:
        with app.app_context():
            try:
                # Before the first migration the table doesn't exist yet
                inspector = sqlalchemy.inspect(db.engine)
                tables = inspector.get_table_names()
                number = sum(model.query.count() for model in
                             (passentry.Passentry, targetkey.Targetkey)
                             if model.__tablename__ in tables)
                if "target" in tables and "secret" in [
                        c["name"] for c in inspector.get_columns("target")]:
                    # Accounts of the Windows servers
                    number += db.session.query(target.Target.id).filter(
                        target.Target.secret.isnot(None)).count()
                return number
            finally:
                db.session.remove()
    except Exception as e:
        app.logger.error("SECURITY: cannot count the stored target " +
                         "passwords: " + str(e))
        return None


def generate_salt_file(path):
    """Create path with a random SALT and return the SALT of the file

    Several WSGI processes start together: the file is written under a
    temporary name, then linked to path, which fails if another process
    was faster. Its SALT is then returned.
    """
    salt = secrets.token_urlsafe(48)
    tmp = path + ".tmp." + str(os.getpid())
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w") as f:
        f.write(salt + "\n")
    try:
        os.link(tmp, path)
    except FileExistsError:
        return read_salt_file(path)
    finally:
        os.unlink(tmp)
    app.logger.warning("SECURITY: generated a random SALT in " + path +
                       " (no target password was stored yet). Back it " +
                       "up with the database. Several nodes sharing one " +
                       "database must all have the same file.")
    return salt


def setup():
    """Replace the default SALT by the one of SALT_FILE when possible"""
    if not is_default(config.SALT):
        return

    path = config.SALT_FILE
    salt = None
    try:
        salt = read_salt_file(path)
        if salt is None and stored_passwords() == 0:
            salt = generate_salt_file(path)
    except (OSError, ValueError) as e:
        app.logger.error("SECURITY: cannot use " + path + ": " + str(e))
        salt = None

    if salt:
        config.SALT = salt
        app.config["SALT"] = salt
    else:
        app.logger.warning("SECURITY: [Database] SALT still has its " +
                           "default value. Set it to a long random value " +
                           "in passhportd.ini. Changing it resets the " +
                           "stored target passwords: they must be " +
                           "entered again.")
