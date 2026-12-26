# -*-coding:Utf-8 -*-
import secrets, os, shlex, subprocess, config
from datetime import datetime, timedelta, date
from app import app, db
from app.models_mod import targetgroup, passentry, user, usergroup
from app.models_mod.jsontext import to_json, to_json_list
from app.models import Target_User, Target_Group
from flask import jsonify
from subprocess import Popen, PIPE
from sqlalchemy import exc


class Target(db.Model):
    """Target defines information for every server accessible
    through passhport
    """
    __tablename__ = "target"
    id = db.Column(db.Integer, primary_key=True)
    name       = db.Column(db.String(256), index=True, unique=True)
    hostname   = db.Column(db.String(120), index=True, nullable=False)
    targettype = db.Column(db.String(120), index=True, server_default="ssh")
    login      = db.Column(db.String(120), index=True)
    port       = db.Column(db.Integer, index=False)
    sshoptions = db.Column(db.String(500), index=True)
    comment    = db.Column(db.String(500), index=True)
    changepwd  = db.Column(db.Boolean, index=True, unique=False, default=False)
    sessiondur = db.Column(db.Integer, index=True, unique=False, 
                                       default=60*config.DB_SESSIONS_TO) 

    # Dedicated SSH key, changed regularly (views_mod/target/keys.py).
    # NULL: yes, like every target. keyerror: why the last change failed.
    changekey  = db.Column(db.Boolean, nullable=True)
    keyerror   = db.Column(db.String(300), nullable=True)
    # Fingerprint of the server: the same one may have several names
    hostkey    = db.Column(db.String(100), nullable=True)

    # Distribution, read at the end of the sessions (views_mod/target/system.py):
    # "Debian GNU/Linux 12", "debian 12", end of support if the target gives it
    os_name    = db.Column(db.String(150), nullable=True)
    os_release = db.Column(db.String(100), nullable=True)
    os_end     = db.Column(db.String(10), nullable=True)
    os_date    = db.Column(db.DateTime, nullable=True)

    # This is true if the target has been deleted #TODO
    deleted    = db.Column(db.Boolean, unique=False, default=False)
    


    # Relations
    members = db.relationship(
        "User",
        secondary="target_user",
        back_populates="targets")
    gmembers = db.relationship(
        "Usergroup",
        secondary="target_group",
        back_populates="targets")
    memberoftg = db.relationship(
        "Targetgroup",
        secondary="tgroup_target",
        back_populates="tmembers")
    logentries = db.relationship(
        "Logentry",
        secondary="target_log",
        back_populates="target",
        order_by="Logentry.id")
    passentries = db.relationship(
        "Passentry",
        secondary="target_pass",
        back_populates="target",
        order_by="Passentry.id")
    exttargetaccess = db.relationship(
        "Exttargetaccess",
        secondary="target_extaccess",
        back_populates="target")


    def __repr__(self):
        """Return main data of the target as a string"""
        output = []
        output.append("Name: {}".format(self.name))
        output.append("Hostname: {}".format(self.hostname))
        output.append("Target type : {}".format(self.targettype))
        output.append("Login: {}".format(self.login))
        output.append("Port: {}".format(str(self.port)))
        if self.targettype == "ssh":
            output.append("SSH options: {}".format(self.sshoptions))
            output.append("Change password: {}".format(
                                        str(self.show_changepwd())))
            output.append("Change SSH key: {}".format(
                                        str(self.show_changekey())))
            output.append("SSH key: {}".format(self.show_keystate()))
        elif self.targettype in ["ssh", "mysql", "oracle", "postgresql"]:
            output.append("Session duration: {}".format(str(timedelta(
                        minutes= self.show_sessionduration()))[:-6] + "h"))
        output.append("Comment: {}".format(self.comment))
        output.append("Attached users: " + \
                      " ".join(self.username_list_with_expiration()))
        output.append("Usergroup list: " + \
                      " ".join(self.usergroupname_list_with_expiration()))

        output.append("Users who can access this target: " + \
                      " ".join(self.list_all_usernames()))
        output.append("All usergroups: " + \
                      " ".join(self.list_all_usergroupnames()))

        output.append("Member of the following targetgroups: " + \
                      " ".join(self.list_all_targetgroupnames()))

        return "\n".join(output)


    def simplejson(self):
        """Return a simplified data of the target as json but not all the data"""
        from app.views_mod.target.system import describe
        return to_json({"Name": self.name,
                        "Hostname": self.hostname,
                        "System": describe(self),
                        "Target type": self.show_targettype(),
                        "Login": self.login,
                        "Port": self.port,
                        "SSH options": self.sshoptions,
                        "Change password": self.show_changepwd(),
                        "Change key": self.show_changekey(),
                        "SSH key": self.show_keystate(),
                        "Session duration": self.show_sessionduration(),
                        "Comment": self.comment})
        

    def show_name(self):
        """Return a string containing the target's name"""
        return self.name


    def show_hostname(self):
        """Return a string containing the target's hostname"""
        return self.hostname
    
    
    def show_login(self):
        """Return a string containing the targets login"""
        if not self.login:
            return "root"
        return self.login


    def show_port(self):
        """Return an int containing the target's port"""
        if not self.port:
            return 22
        return self.port


    def show_sessionduration(self):
        """Return an int containing session duraion in minutes"""
        if not self.sessiondur:
            return 60*int(config.DB_SESSIONS_TO)
        return self.sessiondur

    def show_changepwd(self):
        """Return an True if this target needs to have the root password
           changed after each ssh connection"""
        if not self.changepwd:
            return False
        return self.changepwd

    def show_changekey(self):
        """Return True if this target has its own SSH key, changed regularly
           (when the option is enabled for PaSSHport)"""
        return self.changekey is not False


    def show_keystate(self):
        """Return the key which opens this target, as text"""
        from app.models_mod.targetkey import Targetkey
        key = Targetkey.query.filter_by(target_id=self.id,
                                        status="active").first()
        text = "key of the bastion" if key is None else \
               "its own, since " + key.created_at.strftime("%Y-%m-%d %H:%M")
        if self.keyerror:
            text = text + " (last change failed: " + self.keyerror + ")"
        return text


    def show_options(self):
        """Return a string with the options"""
        return self.sshoptions
    

    def show_targettype(self):
        """Return a string containing the target's targettype"""
        if not self.targettype:
            return "ssh"
        return self.targettype
    

    def show_comment(self):
        """Return a string containing the target's comment"""
        return self.comment


    def memberof(self, obj):
        """Return a string list of direct memberships of this target"""
        if obj == "targetgroup":
            members = self.memberoftg
        else:
            return "Error in object type"
            
        ret = "["
        for m in members:
            ret = ret + m.name + ","
        return ret[:-1] + "]"


    # Pass management
    def addpassentry(self, passentry):
        """Add a reference on a password changed on this target"""
        self.passentries.append(passentry)
        return self
    

    # Log management
    def addlogentry(self, logentry):
        """Add a reference on a connexion made on this target"""
        self.logentries.append(logentry)
        return self
    

    def get_lastlog(self):
        """Return 500 last log entries as json"""
        output = "{\n"
        if len(self.logentries) < 1:
            return "{}"

        for i in range(max(0, len(self.logentries) - 500),
                       len(self.logentries)):
            output = output + '"' + str(i) + '": ' + \
                     self.logentries[i].simplejson() + ",\n"

        return output[:-2] + "\n}"


    def rmlogentry(self, logentry):
        """Remove a logentry from the relation table"""
        self.logentries.remove(logentry)

        return self


    # User management
    def is_member(self, user):
        """Return true if the given user is a member of the target,
        false otherwise
        """
        return user in self.members


    def adduser(self, user):
        """Add a user to the relation table"""
        if not self.is_member(user):
            self.members.append(user)

        return self


    def rmuser(self, user):
        """Remove a user from the relation table"""
        if self.is_member(user):
            self.members.remove(user)

        return self


    def username_in_target(self, username):
        """Return true if the given username belongs to a member
        of the target
        """
        for user in self.members:
            if user.show_name() == username:
                return True

        return False


    def username_list(self):
        """Return all the direct users names of the target"""
        usernames = []

        for user in self.members:
            usernames.append(user.show_name())

        return usernames


    def username_list_with_expiration(self):
        """Return direct users with expiration when set"""
        entries = []
        assoc = db.session.query(Target_User).filter(
            Target_User.target_id == self.id).all()
        for row in assoc:
            user_obj = db.session.query(user.User).filter(
                user.User.id == row.user_id).first()
            if not user_obj:
                continue
            if row.expires_at:
                expires_at = row.expires_at.strftime("%Y-%m-%dT%H:%M:%S")
                entries.append(user_obj.show_name() + " (" + expires_at + ")")
            else:
                entries.append(user_obj.show_name())
        return entries
    

    def username_list_json(self):
        """Return all the direct users names of the target"""
        # Expiration of each relation ("" = unlimited)
        expires = {}
        for row in db.session.query(Target_User).filter(
                   Target_User.target_id == self.id).all():
            expires[row.user_id] = row.expires_at.strftime("%Y-%m-%dT%H:%M:%S") \
                              if row.expires_at else ""

        return to_json_list([{"Name": user.show_name(),
                              "Comment": user.show_comment(),
                              "Expires": expires.get(user.id, "")}
                             for user in self.members])


    def user_list(self):
        """Return all the direct users of the target"""
        users = []

        for user in self.members:
            users.append(user)

        return users

    # Usergroup management
    def is_gmember(self, usergroup):
        """Return true if the given usergroup is a member
        of the target, false otherwise
        """
        return usergroup in self.gmembers


    def addusergroup(self, usergroup):
        """Add a usergroup to the relation table"""
        if not self.is_gmember(usergroup):
            self.gmembers.append(usergroup)

        return self


    def rmusergroup(self, usergroup):
        """Remove a usergroup to the relation table"""
        if self.is_gmember(usergroup):
            self.gmembers.remove(usergroup)

        return self


    def usergroupname_in_target(self, usergroupname):
        """Return true if the given usergroupname belongs to a member
        of the target
        """
        for usergroup in self.gmembers:
            if usergroup.show_name() == usergroupname:
                return True

        return False


    def usergroups_users(self):
        """Return all the users of the target's usergroups"""
        Users = {}

        return Users


    def usergroupname_list(self):
        """Return all the direct usergroups' names of the target"""
        usergroupnames = []

        for usergroup in self.gmembers:
            usergroupnames.append(usergroup.show_name())

        return usergroupnames


    def usergroupname_list_with_expiration(self):
        """Return direct usergroups with expiration when set"""
        entries = []
        assoc = db.session.query(Target_Group).filter(
            Target_Group.target_id == self.id).all()
        for row in assoc:
            ug = db.session.query(usergroup.Usergroup).filter(
                usergroup.Usergroup.id == row.group_id).first()
            if not ug:
                continue
            if row.expires_at:
                expires_at = row.expires_at.strftime("%Y-%m-%dT%H:%M:%S")
                entries.append(ug.show_name() + " (" + expires_at + ")")
            else:
                entries.append(ug.show_name())
        return entries


    def usergroupname_list_json(self):
        """Return all the direct usergroups' names of the target json way"""
        # Expiration of each relation ("" = unlimited)
        expires = {}
        for row in db.session.query(Target_Group).filter(
                   Target_Group.target_id == self.id).all():
            expires[row.group_id] = row.expires_at.strftime("%Y-%m-%dT%H:%M:%S") \
                              if row.expires_at else ""

        return to_json_list([{"Name": usergroup.show_name(),
                              "Comment": usergroup.show_comment(),
                              "Expires": expires.get(usergroup.id, "")}
                             for usergroup in self.gmembers])


    def usergroup_list(self):
        """Return all the direct usergroups of the target"""
        usergroups = []

        for usergroup in self.gmembers:
            usergroups.append(usergroup)

        return usergroups


    # Targetgroup management
    def targetgroup_list(self):
        """Return a list of all targetgroups which contain
        this target
        """
        targetgroups = []

        query = db.session.query(
            targetgroup.Targetgroup).order_by(
            targetgroup.Targetgroup.name).all()

        for each_targetgroup in query:
            if self.name in each_targetgroup.all_targetname_list():
                targetgroups.append(each_targetgroup)

        return targetgroups

    # Access management
    def list_all_usernames(self):
        """Return a list with all the users who can access
        this target
        """
        usernames = self.username_list()

        for usergroup in self.usergroup_list():
            for username in usergroup.all_username_list():
                if username not in usernames:
                   usernames.append(username)

        for targetgroup in self.targetgroup_list():
            for username in targetgroup.all_username_list():
                if username not in usernames:
                    usernames.append(username)

        return usernames


    def list_all_usergroupnames(self):
        """Return a list with all the usergroups who can access
        this target
        """
        usergroupnames = self.usergroupname_list()

        for usergroup in self.usergroup_list():
            for subusergroupname in usergroup.all_usergroupname_list():
                if subusergroupname not in usergroupnames:
                   usergroupnames.append(subusergroupname)

        return usergroupnames


    def list_all_targetgroupnames(self):
        """Return a list with all the targetgroups which contain
        this target
        """
        targetgroupnames = []

        query = db.session.query(
            targetgroup.Targetgroup).order_by(
            targetgroup.Targetgroup.name).all()

        for each_targetgroup in query:
            if self.name in each_targetgroup.all_targetname_list():
                targetgroupnames.append(each_targetgroup.show_name())

        return targetgroupnames


    def direct_targetgroups(self):
        """Return the list of the directly attached targetgroups"""
        return self.memberoftg


    def dayssinceconnection(self):
        """Return the number of days since this target hasn't been used"""
        # Look for a log entry with this target
        lastuse = ""
        if self.logentries:
            lastuse = self.logentries[-1].connectiondate
            
        if lastuse != "":
            date = datetime.strptime(lastuse, '%Y%m%dT%H%M%S')
            today = date.today()
            numberofdays = today - date
            return int(numberofdays.days)
        return int(-1)


    def generatepass(self):
        """ Generate a random password
            interactivepython.org
            /runestone/static/everyday/2013/01/3_password.html """
        #alphabet = "abcdefghijklmnopqrstuvwxyz.&(-_)#{[]}@=+"
        alphabet = "abcdefghijklmnopqrstuvwxyz"
        upperalphabet = alphabet.upper()
        pw_len = 16
        pwlist = []
    
        for i in range(pw_len//3):
            # secrets: the random module is predictable
            pwlist.append(secrets.choice(alphabet))
            pwlist.append(secrets.choice(upperalphabet))
            pwlist.append(str(secrets.randbelow(10)))

        for i in range(pw_len-len(pwlist)):
            pwlist.append(secrets.choice(alphabet))

        secrets.SystemRandom().shuffle(pwlist)
        pwstring = "".join(pwlist)

        return pwstring


    def changepass(self, date):
        """Change the password for the login on this hostname"""
        # change password only if conf allow it
        if not self.show_changepwd():
            return "Password unchanged"

        # 1. Generate random passowrd
        pwdstring = self.generatepass()

        # 3. Propage password (this command HAS to be launched as root)
        # No shell on the bastion, and the password goes through stdin:
        # never on a command line (visible in ps by every local user)
        try:
            from app.views_mod.target import keys
            proc = subprocess.run(["ssh", "-q", "-o", "BatchMode=yes"] + \
                       keys.root_identity_options(self) + \
                       shlex.split(self.sshoptions or "") + \
                       ["-p", str(self.show_port()), "-l", "root", "--",
                        self.hostname, "chpasswd && echo -n changed"],
                       input=self.show_login() + ":" + pwdstring + "\n",
                       capture_output=True, text=True, timeout=60)
            r = proc.stdout
        except (OSError, subprocess.TimeoutExpired):
            r = ""

        # 4. Sore it if it has been changed
        if r == "changed":
            p = passentry.Passentry(date, pwdstring)
            self.addpassentry(p)
    
            # Try to add the Logentry on the database
            try:
                db.session.commit()
                return "Password changed"
            except exc.SQLAlchemyError as e:
                app.logger.error('ERROR: -> ' + str(e))
        app.logger.error("Error changing password on " + self.show_name())
        return "Password unchanged"
