# -*-coding:Utf-8 -*-
from app import app, db
from app.models_mod import target,user
   
class Exttargetaccess(db.Model):
    """Exttargetaccess store special targets access demands"""
    __tablename__ = "exttargetaccess"
    id = db.Column(db.Integer, primary_key=True)
    startdate = db.Column(db.String(50), index=True)
    stopdate  = db.Column(db.String(50), index=True)
    userip    = db.Column(db.String(20), index=True)
    proxy_ip  = db.Column(db.String(20), index=True)
    proxy_pid = db.Column(db.Integer, index=True, default=0) #0 means closed
    proxy_port= db.Column(db.Integer, index=True)

    # Relations
    target = db.relationship(
        "Target",
        secondary="target_extaccess",
        back_populates="exttargetaccess")
    user = db.relationship(
        "User",
        secondary="user_extaccess",
        back_populates="exttargetaccess")

    def addtarget(self, target):
        self.target.append(target)
        return self
        

    def adduser(self, user):
        self.user.append(user)
        return self

    def show_username(self):
        if self.user:
            return self.user[0].show_name()
        return "None"


    def show_targetname(self):
        if self.target:
            return self.target[0].show_name()
        return "None"


    def set_proxy_pid(self, pid):
        self.proxy_pid = pid
        return self
