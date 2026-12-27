# -*-coding:Utf-8 -*-
"""MFA state of the users (see docs/dev/mfa-architecture.md).

The TOTP secret lives in its own table, encrypted (Fernet, key file
[MFA] TOTP_KEY_FILE): User.__repr__ and User.simplejson never see it."""
from datetime import datetime

from app import db


class MfaTotp(db.Model):
    """TOTP secret of a user, 1-1 with user"""
    __tablename__ = "mfa_totp"
    user_id       = db.Column(db.Integer,
                             db.ForeignKey("user.id", ondelete="CASCADE"),
                             primary_key=True)
    # Fernet token of the base32 secret, never returned once confirmed
    secret        = db.Column(db.String(255), nullable=False)
    confirmed     = db.Column(db.Boolean, nullable=False, default=False)
    created_at    = db.Column(db.DateTime, default=datetime.now)
    confirmed_at  = db.Column(db.DateTime, nullable=True)
    # Anti-replay: last accepted TOTP step
    last_counter  = db.Column(db.BigInteger, nullable=True)
    failed_count  = db.Column(db.Integer, nullable=False, default=0)
    locked_until  = db.Column(db.DateTime, nullable=True)

    def __repr__(self):
        """Never show the secret"""
        return "<MfaTotp user_id={} confirmed={}>".format(self.user_id,
                                                         self.confirmed)


class MfaTotpSpare(db.Model):
    """Second phone of a totp user (spare), with its own secret. The lockout
       is the one of MfaTotp: it is common to both."""
    __tablename__ = "mfa_totp_spare"
    user_id       = db.Column(db.Integer,
                             db.ForeignKey("user.id", ondelete="CASCADE"),
                             primary_key=True)
    secret        = db.Column(db.String(255), nullable=False)
    confirmed     = db.Column(db.Boolean, nullable=False, default=False)
    created_at    = db.Column(db.DateTime, default=datetime.now)
    last_counter  = db.Column(db.BigInteger, nullable=True)

    def __repr__(self):
        """Never show the secret"""
        return "<MfaTotpSpare user_id={} confirmed={}>".format(self.user_id,
                                                              self.confirmed)


def user_phones(u):
    """Return the enrolled phones of a totp user (never the secret)"""
    if u.show_mfa_method() != "totp":
        return []
    return [{"id": phone, "created": t.created_at.strftime("%Y-%m-%d")
                                     if t.created_at else ""}
            for phone, t in (
                ("main", MfaTotp.query.filter_by(user_id=u.id).first()),
                ("spare", MfaTotpSpare.query.filter_by(user_id=u.id).first()))
            if t is not None and t.confirmed]


def user_webkeys(u):
    """Return the security keys used in the browser"""
    return [{"id": k.id, "site": k.site,
             "created": k.created_at.strftime("%Y-%m-%d")}
            for k in WebKey.query.filter_by(user_id=u.id).order_by(WebKey.id)]


def user_state(u, now):
    """Return (state, locked_until) of a user: state is none (no TOTP to
       enroll), pending, expired (enrollment window) or enrolled"""
    method = u.show_mfa_method()
    if u.is_web_account() and method == "fido2":
        return "enrolled" if user_webkeys(u) else "pending", None
    if method not in ("totp", "choice"):
        return "none", None
    t = MfaTotp.query.filter_by(user_id=u.id).first()
    lock = None
    if t is not None and t.locked_until and t.locked_until > now:
        lock = t.locked_until
    if method == "totp" and t is not None and t.confirmed:
        return "enrolled", lock
    if u.mfa_enroll_before is not None and u.mfa_enroll_before < now:
        return "expired", lock
    return "pending", lock


class MfaSession(db.Model):
    """A TOTP code validated in an SSH connection: the KEEPCONNECT relaunches
       of this connection (same node, SSH_CONNECTION and pid) don't ask again,
       and the grace window accepts non-interactive connections from the same
       client IP"""
    __tablename__ = "mfa_session"
    id             = db.Column(db.Integer, primary_key=True)
    user_id        = db.Column(db.Integer,
                              db.ForeignKey("user.id", ondelete="CASCADE"),
                              index=True, nullable=False)
    node_name      = db.Column(db.String(120))
    ssh_connection = db.Column(db.String(128), index=True)
    pid            = db.Column(db.Integer)
    client_ip      = db.Column(db.String(45), index=True)
    verified_at    = db.Column(db.DateTime, index=True, default=datetime.now)
    expires_at     = db.Column(db.DateTime, index=True, nullable=False)


class WebCode(db.Model):
    """Second factor of passhweb, given by "ssh bastion web-login". One code
       per user, used once; only its hash is stored."""
    __tablename__ = "web_code"
    user_id    = db.Column(db.Integer,
                          db.ForeignKey("user.id", ondelete="CASCADE"),
                          primary_key=True)
    codehash   = db.Column(db.String(64), nullable=False)
    expires_at = db.Column(db.DateTime, nullable=False)


class WebKey(db.Model):
    """Security key used in the browser (WebAuthn), for this name of the
       bastion only (site). credential: its public key, nothing secret"""
    __tablename__ = "web_key"
    id         = db.Column(db.Integer, primary_key=True)
    user_id    = db.Column(db.Integer,
                          db.ForeignKey("user.id", ondelete="CASCADE"),
                          index=True, nullable=False)
    site       = db.Column(db.String(255), nullable=False)
    credential = db.Column(db.String(5000), nullable=False)
    counter    = db.Column(db.BigInteger, nullable=False, default=0)
    created_at = db.Column(db.DateTime, nullable=False)


class WebChallenge(db.Model):
    """Question asked to the security key of a user, answered once"""
    __tablename__ = "web_challenge"
    user_id    = db.Column(db.Integer,
                          db.ForeignKey("user.id", ondelete="CASCADE"),
                          primary_key=True)
    state      = db.Column(db.String(1000), nullable=False)
    expires_at = db.Column(db.DateTime, nullable=False)


class WebFailure(db.Model):
    """Wrong password or code typed in passhweb, by login and address"""
    __tablename__ = "web_failure"
    id        = db.Column(db.Integer, primary_key=True)
    login     = db.Column(db.String(255), index=True, nullable=False)
    client_ip = db.Column(db.String(45), nullable=False)
    failed_at = db.Column(db.DateTime, index=True, nullable=False)
