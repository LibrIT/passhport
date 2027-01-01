# -*-coding:Utf-8 -*-
from app import app, db
from app.models_mod import target,usergroup,targetgroup,user
from app.models_mod.jsontext import to_json
   
class Logentry(db.Model):
    """Logentry store connection history for furture reference"""
    __tablename__ = "logentry"
    id = db.Column(db.Integer, primary_key=True)
    pid            = db.Column(db.Integer, index=True)
    connectiondate = db.Column(db.String(20), index=True)
    endsessiondate = db.Column(db.String(20), index=True)
    connectioncmd  = db.Column(db.String(200), index=True)
    logfilepath    = db.Column(db.String(200)) # Empty if archived or logrotated
    logfilename    = db.Column(db.String(200), nullable=False)
    # Where the user was. None before this column was added
    address        = db.Column(db.String(45), index=True)
    # Names of the user and of the target once they are deleted
    deleted_user   = db.Column(db.String(256))
    deleted_target = db.Column(db.String(256))

    # Relations
    target = db.relationship(
        "Target",
        secondary="target_log",
        back_populates="logentries")
    user = db.relationship(
        "User",
        secondary="user_log",
        back_populates="logentries")

    def simplejson(self):
        """Return a json of logentry infos"""
        return to_json({"ID": self.id,
                        "Start date": self.connectiondate,
                        "End date": self.show_endsessiondate(),
                        "Command": self.connectioncmd,
                        "PID": self.pid,
                        "Logfile": self.logfilepath + self.logfilename,
                        "User": self.show_username(),
                        "Target": self.show_targetname()})


    def lightjson(self):
        """Return a json of logentry infos"""
        return to_json({"Start date": self.connectiondate,
                        "End date": self.show_endsessiondate(),
                        "Command": self.connectioncmd,
                        "Logfile": self.logfilepath + self.logfilename})


    def setenddate(self, enddate):
        """Add a enddate at the moment this is called"""
        self.endsessiondate = enddate
        return True

    def show_endsessiondate(self):
        """Return "Connected" if not ended"""
        if self.endsessiondate:
            return self.endsessiondate
        return "Connected"


    def show_username(self):
        """Return the username connected to this logentry"""
        if len(self.user) != 0:
            return self.user[0].show_name()
        if self.deleted_user:
            return self.deleted_user + " (deleted)"
        return "None"


    def show_targetname(self):
        """Return the targetname connected to this logentry"""
        if len(self.target) != 0:
            return self.target[0].show_name()
        if self.deleted_target:
            return self.deleted_target + " (deleted)"
        return "None"


    def show_targethostname(self):
        """Return the target hostname connected to this logentry"""
        if len(self.target) != 0:
            return self.target[0].show_hostname()
        return "None"


    def show_endsessiondate(self):
        """Return a random date if there is not"""
        if not self.endsessiondate:
            return "20180609T000000"
        return self.endsessiondate


def connection_dates(link, column, first=False):
    """{id of the user or of the target: date of the last connection, or of
       the first one}. Only the numbers of the sessions are compared: reading
       all the dates of a big log takes a minute"""
    edge = (db.func.min if first else db.func.max)(link.logentry_id)
    found = db.session.query(column.label("who"), edge.label("entry")) \
        .group_by(column).subquery()
    return dict(db.session.query(found.c.who, Logentry.connectiondate)
                .join(Logentry, Logentry.id == found.c.entry).all())


class FileCopy(db.Model):
    """File copied during a session, with passhweb"""
    __tablename__ = "file_copy"
    id          = db.Column(db.Integer, primary_key=True)
    logentry_id = db.Column(db.Integer,
                           db.ForeignKey("logentry.id", ondelete="CASCADE"),
                           index=True, nullable=False)
    date        = db.Column(db.String(20), nullable=False)
    way         = db.Column(db.String(10), nullable=False)
    path        = db.Column(db.String(5000), nullable=False)
    size        = db.Column(db.BigInteger)
