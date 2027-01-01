# -*-coding:Utf-8 -*-
"""API tokens of superadmins ([API] AUTH = token), given by
"ssh passhport@bastion passh-api-token". Only a SHA-256 of the secret is stored.
"""
import hashlib
import hmac
import secrets
from datetime import datetime, timedelta

from app import db

PREFIX = "ppt"


class Apitoken(db.Model):
    """API token: ppt_<tokenid>_<secret>"""
    __tablename__ = "apitoken"
    id          = db.Column(db.Integer, primary_key=True)
    tokenid     = db.Column(db.String(16), index=True, unique=True,
                            nullable=False)
    secrethash  = db.Column(db.String(64), nullable=False)
    # The user may be renamed: the id is kept. A deleted user or a user
    # without the superadmin flag can't use its tokens any more.
    user_id     = db.Column(db.Integer, db.ForeignKey("user.id", ondelete="CASCADE"),
                            index=True, nullable=False)
    created     = db.Column(db.DateTime, nullable=False)
    expires     = db.Column(db.DateTime, index=True, nullable=False)
    last_used   = db.Column(db.DateTime)
    # Only GET on /api/v1
    readonly    = db.Column(db.Boolean, nullable=False, default=False,
                            server_default=db.false())

    def __repr__(self):
        """Never shows the secret (unknown anyway)"""
        last = self.last_used.strftime("%Y-%m-%d %H:%M") \
               if self.last_used else "never"
        return "{} created {} expires {} last used {}{}".format(
               self.tokenid, self.created.strftime("%Y-%m-%d %H:%M"),
               self.expires.strftime("%Y-%m-%d %H:%M"), last,
               " (read only)" if self.readonly else "")

    def is_expired(self, now=None):
        return (now or datetime.now()) >= self.expires


def hash_secret(secret):
    return hashlib.sha256(secret.encode()).hexdigest()


def new_token(user_id, hours, now=None, readonly=False):
    """Return (Apitoken, token string). The string is shown once."""
    now = now or datetime.now()
    tokenid = secrets.token_hex(6)
    secret = secrets.token_urlsafe(32)
    t = Apitoken(tokenid=tokenid, secrethash=hash_secret(secret),
                 user_id=user_id, created=now,
                 expires=now + timedelta(hours=hours),
                 readonly=readonly)
    return t, PREFIX + "_" + tokenid + "_" + secret


def split_token(token):
    """Return (tokenid, secret) of ppt_<tokenid>_<secret>, else None"""
    parts = (token or "").split("_", 2)
    if len(parts) != 3 or parts[0] != PREFIX or not parts[1] or not parts[2]:
        return None
    return parts[1], parts[2]


def find_valid(token, now=None):
    """Return the Apitoken of a valid, unexpired token string, else None"""
    parts = split_token(token)
    if parts is None:
        return None
    t = Apitoken.query.filter_by(tokenid=parts[0]).first()
    if t is None:
        return None
    if not hmac.compare_digest(t.secrethash, hash_secret(parts[1])):
        return None
    if t.is_expired(now):
        return None
    return t


def purge_expired(now=None):
    """Delete expired tokens (the caller commits)"""
    return Apitoken.query.filter(
           Apitoken.expires <= (now or datetime.now())).delete()
