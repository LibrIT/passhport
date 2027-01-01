# -*-coding:Utf-8 -*-
"""Remote desktop: what "ssh bastion rdp-login" gives, and what the relay
keeps while the user chooses a server"""
from app import db


class RdpTicket(db.Model):
    """kind: ticket (rdp-login, one connection) or session (the relay, one
    server to open). Only their hash is here. target: "" for the list"""
    __tablename__ = "rdp_ticket"
    id         = db.Column(db.Integer, primary_key=True)
    hash       = db.Column(db.String(64), nullable=False, unique=True)
    kind       = db.Column(db.String(10), nullable=False)
    user_id    = db.Column(db.Integer,
                           db.ForeignKey("user.id", ondelete="CASCADE"),
                           nullable=False)
    target     = db.Column(db.String(256), nullable=False, default="")
    client_ip  = db.Column(db.String(45), nullable=False, default="")
    expires_at = db.Column(db.DateTime, nullable=False)
