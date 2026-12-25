# -*-coding:Utf-8 -*-
"""Dedicated SSH keys of the targets, see views_mod/target/keys.py"""
import os
from datetime import datetime

from app import db
from app.models_mod.passentry import fernet


class Targetkey(db.Model):
    """SSH key of one target. The private key is encrypted like the stored
       passwords ([Database] SALT)."""
    __tablename__ = "targetkey"
    id         = db.Column(db.Integer, primary_key=True)
    target_id  = db.Column(db.Integer,
                          db.ForeignKey("target.id", ondelete="CASCADE"),
                          index=True, nullable=False)
    privatekey = db.Column(db.LargeBinary(2000), nullable=False)
    salt       = db.Column(db.LargeBinary(16), nullable=False)
    publickey  = db.Column(db.String(500), nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.now)
    # pending (not tested yet), active, old
    status     = db.Column(db.String(10), nullable=False, default="pending")

    def __init__(self, target_id, privatekey, publickey):
        self.target_id = target_id
        self.publickey = publickey
        self.status = "pending"
        self.created_at = datetime.now()
        self.salt = os.urandom(16)
        self.privatekey = fernet(self.salt).encrypt(privatekey)

    def __repr__(self):
        """Never show the private key"""
        return "<Targetkey target_id={} {}>".format(self.target_id,
                                                   self.status)

    def decryptkey(self):
        return fernet(self.salt).decrypt(self.privatekey)


class Setting(db.Model):
    """Settings changed from passhweb, they win over passhportd.ini"""
    __tablename__ = "setting"
    name  = db.Column(db.String(50), primary_key=True)
    value = db.Column(db.String(200), nullable=False)
