# -*-coding:Utf-8 -*-
import os, secrets, shlex, subprocess, config
from datetime import datetime
from app import app, db
from app.models import Target_Log
from app.models_mod import targetgroup, passentry, user, usergroup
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

    # RDP: password of the Windows account, encrypted. Never shown by the API.
    # hostkey is then the fingerprint of the certificate, seen at the first
    # connection
    secret     = db.Column(db.LargeBinary(1000), nullable=True)

    # Distribution ("Debian GNU/Linux 12"), and last check of the server
    # (views_mod/target/system.py): what was wrong, unreachable since
    os_name     = db.Column(db.String(150), nullable=True)
    os_date     = db.Column(db.DateTime, nullable=True)
    check_error = db.Column(db.String(200), nullable=True)
    down_since  = db.Column(db.DateTime, nullable=True)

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


    def show_name(self):
        """Return a string containing the target's name"""
        return self.name


    def show_hostname(self):
        """Return a string containing the target's hostname"""
        return self.hostname
    
    
    def show_login(self):
        """Return a string containing the targets login"""
        if not self.login:
            return "" if self.is_rdp() else "root"
        return self.login


    def show_port(self):
        """Return an int containing the target's port"""
        if not self.port:
            return 3389 if self.is_rdp() else 22
        return self.port


    def is_rdp(self):
        """True for a remote desktop"""
        return self.targettype == "rdp"


    def write_secret(self, password):
        """Keep the password of the Windows account. None: forget it"""
        if password is None:
            self.secret = None
            return
        salt = os.urandom(16)
        self.secret = salt + passentry.fernet(salt).encrypt(password.encode())


    def read_secret(self):
        """Password of the Windows account, only for the relay. None if there
           is none, or if the SALT has changed"""
        if not self.secret:
            return None
        try:
            return passentry.fernet(self.secret[:16]).decrypt(
                self.secret[16:]).decode()
        except passentry.InvalidToken:
            app.logger.error("Password of " + self.name +
                             " unreadable: has [Database] SALT changed?")
            return None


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
        # Not through self.logentries: all the past ones would be read
        db.session.add(logentry)
        db.session.flush()
        db.session.add(Target_Log(target_id=self.id, logentry_id=logentry.id))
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


    def username_list(self):
        """Return all the direct users names of the target"""
        usernames = []

        for user in self.members:
            usernames.append(user.show_name())

        return usernames


    # Usergroup management
    def usergroupname_list(self):
        """Return all the direct usergroups' names of the target"""
        usergroupnames = []

        for usergroup in self.gmembers:
            usergroupnames.append(usergroup.show_name())

        return usergroupnames


    def usergroup_list(self):
        """Return all the direct usergroups of the target"""
        usergroups = []

        for usergroup in self.gmembers:
            usergroups.append(usergroup)

        return usergroups


    # Targetgroup management
    # Access management
    def accessible_user_map(self):
        """Everybody who can reach this target, as accessible_target_map() of
        a user: {id: {"user", "expires_at", "through"}}"""
        now = datetime.now()
        access_map = {}

        def add(user, expires_at, ug=None, tg=None):
            if user.has_ended():
                return
            # Never after the end of the account
            if user.ends_at and (expires_at is None or
                                 expires_at > user.ends_at):
                expires_at = user.ends_at
            path = (ug and ug.name, tg and tg.name)
            current = access_map.setdefault(user.id, {
                "user": user, "expires_at": expires_at, "through": []})
            current["through"].append(path)
            if current["expires_at"] is not None and (
                    expires_at is None or expires_at > current["expires_at"]):
                current["expires_at"] = expires_at

        def add_all(place, users, usergroups, tg=None):
            """place: id of the target or of the targetgroup"""
            for relation, column in ((users, "user"), (usergroups, "group")):
                for entry in relation.query.filter(
                        getattr(relation, "targetgroup_id" if tg else
                                "target_id") == place):
                    if entry.expires_at and entry.expires_at < now:
                        continue
                    if column == "user":
                        user = db.session.get(User, entry.user_id)
                        if user:
                            add(user, entry.expires_at, tg=tg)
                        continue
                    usergroup = db.session.get(Usergroup, entry.group_id)
                    # Its subgroups too. The list grows during the loop
                    groups = [usergroup] if usergroup else []
                    for group in groups:
                        groups.extend(g for g in group.gmembers
                                      if g not in groups)
                    for user in {u for g in groups for u in g.members}:
                        add(user, entry.expires_at, usergroup, tg)

        from app.models_mod.user import User
        from app.models_mod.usergroup import Usergroup
        from app.models import (Target_Group, Target_User, Tgroup_Group,
                                TGroup_User)
        add_all(self.id, Target_User, Target_Group)
        targetgroups = list(self.memberoftg)
        for tg in targetgroups: # and the ones which contain them
            targetgroups.extend(g for g in tg.containedin
                                if g not in targetgroups)
            add_all(tg.id, TGroup_User, Tgroup_Group, tg)
        return access_map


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
