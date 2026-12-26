# -*-coding:Utf-8 -*-

import sys
import uuid
from datetime import datetime
from datetime import timedelta
from datetime import date
from sshpubkeys import SSHKey

from app import app
from app import db
from app.models_mod import target
from app.models_mod import usergroup
from app.models_mod import targetgroup
from app.models_mod.jsontext import to_json
from app.models import Target_User, Target_Group, TGroup_User, Tgroup_Group
   
class User(db.Model):
    """User defines information for every adminsys using passhport"""
    __tablename__ = "user"
    id = db.Column(db.Integer, primary_key=True)
    name        = db.Column(db.String(120), 
                           index=True, unique=True, nullable=False)
    sshkey      = db.Column(db.String(5000),
                           index=False, unique=False, nullable=False)
    sshkeyhash  = db.Column(db.String(64),
                           index=True, unique=True, nullable=True)
    # NULL: before the dates were stored, see models_mod/keyage.py
    sshkey_date = db.Column(db.DateTime, nullable=True, default=datetime.now)
    comment     = db.Column(db.String(5000), index=False)
    superadmin  = db.Column(db.Boolean, unique=False, default=False)
    logfilesize = db.Column(db.String(30), unique=False, index=False)
    # MFA method: none, totp or fido2 (only admins can change it)
    mfa_method  = db.Column(db.String(10), nullable=False,
                           default="none", server_default="none")
    # totp and choice: self-service enrollment deadline (None: no deadline)
    mfa_enroll_before = db.Column(db.DateTime, nullable=True)


    # Relations (in targetgroups)
    targets = db.relationship(
        "Target",
        secondary="target_user",
        back_populates="members")
    usergroups = db.relationship(
        "Usergroup",
        secondary="group_user",
        back_populates="members")
    targetgroups = db.relationship(
        "Targetgroup",
        secondary="tgroup_user",
        back_populates="members")
    logentries = db.relationship(
        "Logentry",
        secondary="user_log",
        back_populates="user",
        order_by="Logentry.connectiondate")
    # Admins - can admin usergroups and targetgroups (add and remove users)
    adminoftg = db.relationship(
        "Targetgroup",
        secondary="tg_admins",
        back_populates="tgadmins")
    adminofug = db.relationship(
        "Usergroup",
        secondary="ug_admins",
        back_populates="ugadmins")
    # Connections demands
    exttargetaccess = db.relationship(
        "Exttargetaccess",
        secondary="user_extaccess",
        back_populates="user")
    # Additional SSH keys (sshkey stays the primary key)
    extrakeys = db.relationship(
        "UserSshkey",
        back_populates="user",
        cascade="all, delete-orphan",
        order_by="UserSshkey.id")


    def __repr__(self):
        """Return main data of the user as a string"""
        output = []

        output.append("Email: {}".format(self.name))
        dates = [k["created"] or "unknown" for k in self.show_sshkeys()]
        output.append("SSH key: {}".format(self.sshkey or
                                           "none (passhweb only)"))
        if self.sshkey:
            output.append("SSH key date: {}".format(dates[0]))
        for k, date in zip(self.extrakeys, dates[1:]):
            output.append("Additional SSH key: {}".format(k.sshkey))
            output.append("Additional SSH key date: {}".format(date))
        output.append("Comment: {}".format(self.comment))
        output.append("MFA: {}".format(self.show_mfa()))
        output.append("Accessible target list: " + \
            " ".join(self.accessible_targetname_list()))
        output.append("\nDetails in access:\n" + \
            "".join(self.accessible_target_list("details")))
        if self.superadmin:
            output.append("This user is a web interface superadmin")

        return "\n".join(output)


    def simplejson(self):
        """Return a simplified data of the user as json but not all the data"""
        return to_json({"email": self.name,
                        "sshkey": self.sshkey,
                        "sshkeyhash": self.show_sshkeyhash(),
                        "logfilesize": self.show_logfilesize(),
                        "mfa_method": self.show_mfa_method(),
                        "mfa_state": self.show_mfa_state(),
                        "extra_sshkeyhashes": [k.sshkeyhash
                                       for k in self.extrakeys],
                        "sshkeys": self.show_sshkeys(),
                        "phones": self.show_phones(),
                        "webkeys": self.show_webkeys(),
                        "comment": self.comment})


    def show_name(self):
        """Return a string containing the user's name"""
        return self.name


    def show_mfa_method(self):
        """Return the MFA method of the user (none if not set)"""
        if not self.mfa_method:
            return "none"
        return self.mfa_method


    def show_mfa_state(self):
        """Return the MFA enrollment state as text (never the secret)"""
        from app.models_mod import mfa
        state, lock = mfa.user_state(self, datetime.now())
        if state == "none":
            return ""
        if state == "pending" and self.mfa_enroll_before:
            text = "pending enrollment until " + \
                   self.mfa_enroll_before.isoformat(" ", "minutes")
        elif state == "pending":
            text = "pending enrollment"
        elif state == "expired":
            text = "enrollment window expired (reset needed)"
        else:
            text = "enrolled"
        if lock:
            text = text + ", locked until " + lock.isoformat(" ", "minutes")
        return text


    def show_mfa(self):
        """Return the MFA method and its state, e.g. totp (enrolled)"""
        state = self.show_mfa_state()
        if state:
            return self.show_mfa_method() + " (" + state + ")"
        return self.show_mfa_method()


    def all_sshkeys(self):
        """Return every SSH key of the user, the primary one first. Empty:
           web account, see is_web_account()"""
        return [k for k in [self.sshkey] + [k.sshkey for k in self.extrakeys]
                if k]


    def is_web_account(self):
        """Return True if the user has no SSH key: they only use passhweb.
           Their second factor is a phone (totp) or a security key in the
           browser (fido2), choice before their first login"""
        return not self.sshkey


    def show_phones(self):
        """Return the enrolled phones (TOTP), without any secret"""
        from app.models_mod import mfa
        return mfa.user_phones(self)


    def show_webkeys(self):
        """Return the security keys used in passhweb"""
        from app.models_mod import mfa
        return mfa.user_webkeys(self)


    def show_sshkeys(self):
        """Return every SSH key of the user, described for passhweb"""
        from app.models_mod import keyage
        since = keyage.dates_since()
        keys = [(self.sshkey, self.show_sshkeyhash(), "",
                 self.sshkey_date)] + \
               [(k.sshkey, k.sshkeyhash, k.comment, k.created_at)
                for k in self.extrakeys]
        return [{"type": sshkey.split(" ")[0], "sshkeyhash": sshkeyhash,
                 "comment": comment or " ".join(sshkey.split()[2:]),
                 "created": keyage.show_date(created, since),
                 "old": keyage.is_old(sshkey, created, since)}
                for sshkey, sshkeyhash, comment, created in keys if sshkey]


    def use_security_key(self):
        """fido2 needs a security key as User.sshkey: swap it with an
           additional one if needed. Return False if the user has none."""
        if self.sshkey.startswith("sk-"):
            return True
        for k in self.extrakeys:
            if k.sshkey.startswith("sk-"):
                sshkey, sshkeyhash = self.sshkey, self.show_sshkeyhash()
                self.sshkey, self.sshkeyhash = k.sshkey, k.sshkeyhash
                k.sshkey, k.sshkeyhash = sshkey, sshkeyhash
                self.sshkey_date, k.created_at = k.created_at, self.sshkey_date
                k.comment = ""
                return True
        return False


    def show_usergroup(self):
        """Return the usergroup list as str"""
        return " ".join([u.show_name() for u in self.usergroups])


    def show_comment(self):
        """Return a string containing the user's comment"""
        return self.comment


    def is_manager(self):
        """Return True if this user is a manager of any usergroup"""
        if self.adminofug:
            return True
        return False


    def show_logfilesize(self):
        """Return the logfile maximum size fore this user, 0 if unlimited"""
        if not self.logfilesize:
            if self.logfilesize != 0:
                return "Default"
            
        return self.logfilesize


    def show_sshkeyhash(self):
        """Return the sshkey hash or False it if field is empty"""
        if self.sshkeyhash:
            return self.sshkeyhash
        if not self.sshkey:
            return ""

        app.logger.warning("WARN: This user sshkey hash is not stored: " + self.name)
        return self.hash(self.sshkey)


    def accessible_targetname_list(self):
        """Return target names which are accessible to the user"""
        return self.accessible_target_list("names")


    def accessible_target_list(self, style="object"):
        """Return targets accessible to the users (as object or names list)"""
        access_map = self.accessible_target_map()
        targets = [entry["target"] for entry in access_map.values()]

        # Format depending on the requested style.
        if style == "names":
            targetnames = []
            for t in targets:
                targetnames.append(t.show_name())
            return sorted(targetnames)
        if style == "details":
            lines = []
            for entry in sorted(access_map.values(),
                                key=lambda e: e["target"].show_name()):
                # Show the effective expiration when applicable.
                expires_at = entry["expires_at"]
                if expires_at:
                    expires_at = expires_at.strftime("%Y-%m-%dT%H:%M:%S")
                    lines.append(entry["target"].show_name() + \
                                 " (expires at " + expires_at + ")")
                else:
                    lines.append(entry["target"].show_name())
            return "\n".join(lines)

        return targets


    def all_usergroups(self):
        """Return the usergroups of the user, and the ones which contain
        them at any level"""
        usergroups = list(self.usergroups)
        # The list grows during the loop. A group is never added twice:
        # groups can contain each other
        for ug in usergroups:
            for parent in ug.containedin:
                if parent not in usergroups:
                    usergroups.append(parent)

        return usergroups


    def accessible_target_map(self):
        """Return a map of accessible targets with effective expirations."""
        now = datetime.now()
        access_map = {}
        usergroups = self.all_usergroups()

        def merge_access(target_obj, expires_at):
            # Merge multiple access paths: keep the latest expiration,
            # and treat any "no expiration" as unlimited.
            current = access_map.get(target_obj.id)
            if current is None:
                access_map[target_obj.id] = {
                    "target": target_obj,
                    "expires_at": expires_at
                }
                return
            if current["expires_at"] is None:
                return
            if expires_at is None:
                current["expires_at"] = None
                return
            if expires_at > current["expires_at"]:
                current["expires_at"] = expires_at

        # Direct access: user -> target.
        direct_query = db.session.query(Target_User, target.Target).join(
            target.Target, Target_User.target_id == target.Target.id
        ).filter(Target_User.user_id == self.id)
        for entry, t in direct_query:
            if entry.expires_at and entry.expires_at < now:
                continue
            merge_access(t, entry.expires_at)

        # Access via usergroups: usergroup -> target.
        for ug in usergroups:
            group_query = db.session.query(Target_Group, target.Target).join(
                target.Target, Target_Group.target_id == target.Target.id
            ).filter(Target_Group.group_id == ug.id)
            for entry, t in group_query:
                if entry.expires_at and entry.expires_at < now:
                    continue
                merge_access(t, entry.expires_at)

        # Access via targetgroups directly attached to the user.
        tg_query = db.session.query(TGroup_User, targetgroup.Targetgroup).join(
            targetgroup.Targetgroup,
            TGroup_User.targetgroup_id == targetgroup.Targetgroup.id
        ).filter(TGroup_User.user_id == self.id)
        for entry, tg in tg_query:
            if entry.expires_at and entry.expires_at < now:
                continue
            for t in tg.accessible_target_list():
                merge_access(t, entry.expires_at)

        # Access via usergroups that grant targetgroups.
        for ug in usergroups:
            tgg_query = db.session.query(Tgroup_Group, targetgroup.Targetgroup).join(
                targetgroup.Targetgroup,
                Tgroup_Group.targetgroup_id == targetgroup.Targetgroup.id
            ).filter(Tgroup_Group.group_id == ug.id)
            for entry, tg in tgg_query:
                if entry.expires_at and entry.expires_at < now:
                    continue
                for t in tg.accessible_target_list():
                    merge_access(t, entry.expires_at)

        return access_map


    def direct_targets(self):
        """Return the list of the targets where the user is directly attached"""
        return self.targets
        

    def direct_usergroups(self):
        """Return the list of the groups where the user is directly attached"""
        return self.usergroups


    def direct_targetgroups(self):
        """Return the list of the targetgroups with user directly attached"""
        return self.targetgroups


    def memberof(self, obj):
        """Return a string list of direct memberships of this user"""
        if obj == "target":
            members = self.targets
        elif obj == "targetgroup":
            members = self.targetgroups
        elif obj == "usergroup":
            members = self.usergroups
        else:
            return "Error in object type"
            
        ret = "["
        for m in members:
            ret = ret + m.name + ","
        return ret[:-1] + "]"


    def togglesuperadmin(self):
        """Change the superadmin flag"""
        self.superadmin = not self.superadmin
        return "This user is now:" + " NOT"*(1-self.superadmin) + " administrator"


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

        for i in range(1, min(500, len(self.logentries)) + 1):
            output = output + '"' + str(i) + '": ' + \
                     self.logentries[len(self.logentries) - i].lightjson() + \
                     ",\n"

        return output[:-2] + "\n}"


    def dayssinceconnection(self):
        """Return the number of days since this account hasn't been used"""
        # Look for a log entry with this user
        lastuse = ""
        if self.logentries:
            lastuse = self.logentries[-1].connectiondate
            
        if lastuse != "":
            date = datetime.strptime(lastuse, '%Y%m%dT%H%M%S')
            today = date.today()
            numberofdays = today - date
            return numberofdays.days
        else:
            return (-1)

    @staticmethod
    def hash(sshkey):
        """ Return hash of sshkey """
        key = SSHKey(sshkey, strict = True)
        try:
            key.parse()
        except:
            app.logger.error("ERROR: wrong sshkey format: " + sshkey)
            return("Wrong ssh key format - " + str(uuid.uuid4()))
        # We remove the "SHA256:" header and we add "=" at the end
        return key.hash_sha256()[7:] + "="


class UserSshkey(db.Model):
    """Additional SSH key of a user (backup security key, second laptop...).
       The primary key stays in User.sshkey."""
    __tablename__ = "user_sshkey"
    id          = db.Column(db.Integer, primary_key=True)
    user_id     = db.Column(db.Integer,
                           db.ForeignKey("user.id", ondelete="CASCADE"),
                           index=True, nullable=False)
    sshkey      = db.Column(db.String(5000), nullable=False)
    sshkeyhash  = db.Column(db.String(64),
                           index=True, unique=True, nullable=False)
    comment     = db.Column(db.String(500))
    created_at  = db.Column(db.DateTime, default=datetime.now)

    user = db.relationship("User", back_populates="extrakeys")

