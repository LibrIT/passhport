# -*- coding:Utf-8 -*-


import os, sys, stat, re, bcrypt, ssl
import config
import urllib
from datetime import datetime

from io import open
from ldap3 import Server, Connection, ALL, AUTO_BIND_TLS_BEFORE_BIND, \
                  AUTO_BIND_NO_TLS, Tls
from ldap3.core.exceptions import LDAPException
from ldap3.utils.conv import escape_filter_chars
from flask import request
from sqlalchemy import exc
from sqlalchemy.orm import sessionmaker
from app import app, db
from app.models_mod import user, target, apitoken
from . import api
from .. import utilities as utils
from ..mfa import mfa, web


def useruid(s, login):
    """Connect to a LDAP and check the uid matching the given field data"""
    uid = False
    c = Connection(s, config.LDAPACC, 
                   password=config.LDAPPASS, auto_bind=ldap_auto_bind())

    if c.result["description"] != "success":
        app.logger.error("Error connecting to the LDAP with the service account")
        return False

    # Look for the user entry.
    if not c.search(config.LDAPBASE,
                    "(" + config.LDAPFIELD + "=" + escape_filter_chars(login) + ")") :
        app.logger.error("Error: Connection to the LDAP with service account failed")
    else:
        if len(c.entries) >= 1 :
            if len(c.entries) > 1 :
                app.logger.error("Error: multiple entries with this login. "+ \
                          "Trying first entry...")
            uid = c.entries[0].entry_dn
        else:
            app.logger.error("Error: Login not found")
        c.unbind()
    
    return uid


def ldap_auto_bind():
    """Passwords never go in clear: STARTTLS before any bind, except with
       ldaps:// (TLS from the start) or LDAP_TLS = none (not recommended)"""
    if config.LDAPTLS == "starttls":
        return AUTO_BIND_TLS_BEFORE_BIND
    return AUTO_BIND_NO_TLS


def ldap_tls():
    """Check the certificate of the LDAP server when LDAP_CA_FILE is set
       (system: the CAs of the system), else accept any certificate (the
       behaviour of the previous versions)"""
    if not config.LDAPCAFILE:
        return None
    if config.LDAPCAFILE == "system":
        return Tls(validate=ssl.CERT_REQUIRED)
    return Tls(validate=ssl.CERT_REQUIRED, ca_certs_file=config.LDAPCAFILE)


def try_ldap_login(login, password):
    """ Connect to a LDAP directory to verify user login/passwords"""
    result = "Wrong login/password"
    s = Server(config.LDAPURI, port=config.LDAPPORT,
               use_ssl=(config.LDAPTLS == "ldaps"), get_info=ALL,
               tls=ldap_tls())
    try:
        # 1. connection with service account to find the user uid
        uid = useruid(s, escape_filter_chars(login))

        if uid:
            # 2. Try to bind the user to the LDAP (raises if refused)
            c = Connection(s, user = uid , password = password,
                           auto_bind = ldap_auto_bind())
            result =  c.result["description"] # "success" if bind is ok
            c.unbind()
    except LDAPException as e:
        app.logger.warning("LDAP error: " + str(e))
        result = "Wrong login/password"

    return result

def try_htaccess_login(login, password):
    """ Compare logins with the file in parameters """
    # read and parse file
    result = "Wrong login/password"
    try:
        with open(config.HTACCESSFILE, 'r') as file:
            for line in file:
                stored_login, stored_hash = line.strip().split(':')
                if stored_login == login:
                    # Compare password
                    if bcrypt.checkpw(password.encode('utf-8'), stored_hash.encode('utf-8')):
                        result = "success"
    except FileNotFoundError:
        result = "HTACCESS file not found"
    except Exception as e:
        result = f"An error occurred: {str(e)}"
    return result


def try_login(login, password):
    # If a global metho exists, we use it else, LDAP
    if not config.HTACCESSFILE == "None" :
        return try_htaccess_login(login, password)
    else:
        return try_ldap_login(login, password)


@app.route("/user/login", methods=["POST"])
def user_login():
    """Allow passhportd to handle login/passwords for users"""
    # Only POST data are handled
    if request.method != "POST":
        return utils.response("ERROR: POST method is required ", 405)

    # Simplification for the reading
    login = request.form["login"]
    password = request.form["password"]

    # Check for required fields
    if not login or not password:
        return utils.response("ERROR: The login and password are required ", 417)
    elif login != escape_filter_chars(login):
        return utils.response("ERROR: Bad input", 417)

    # Wrong passwords are limited by login and address (given by passhweb)
    ip = web.web_ip()
    if web.too_many_failures(login, ip):
        app.logger.warning("Authentication refused for {}: too many wrong " \
                           "attempts from {}".format(login, ip))
        return utils.response(web.too_many_response(), 200)

    # Check data validity uppon LDAP/local/whatever...
    result = try_login(login, password)
    if result == "success":
        app.logger.info("Authentication ok for {}".format(login))
        # If the LDAP connection is ok, user can connect
        web.clear_failures(web.password_key(login), ip)
        utils.db_commit()
        return utils.response("Authorized", 200)
    if ip:
        web.add_failure(web.password_key(login), ip)
    app.logger.warning("Authentication error for {} => ".format(login) + str(result))
    return utils.response("Refused: " + str(result), 200)


@app.route("/user/list")
def user_list():
    """Return the user list of database"""
    result = []
    query = db.session.query(user.User.name).order_by(user.User.name).all()

    for row in query:
        result.append(row[0])

    if not result:
        return utils.response("No user in database.", 200)

    return utils.response("\n".join(result), 200)


@app.route("/user/search/<pattern>")
def user_search(pattern):
    """Return a list of users that match the given pattern"""
    result = []
    query  = db.session.query(user.User.name)\
        .filter(user.User.name.like("%" + pattern + "%"))\
        .order_by(user.User.name).all()

    for row in query:
        result.append(row[0])

    if not result:
        return utils.response('No user matching the pattern "' + pattern + \
                              '" found.', 200)

    return utils.response("\n".join(result), 200)


@app.route("/user/show/<name>")
def user_show(name):
    """Return all data about a user"""
    # Check for required fields
    if not name:
        return utils.response("ERROR: The name is required ", 417)

    name = urllib.parse.unquote(name)
    user_data = user.User.query.filter_by(name=name).first()

    if user_data is None:
        return utils.response('ERROR: No user with the name "' + name + \
                              '" in the database.', 417)

    return utils.response(user_data.__repr__(), 200)

@app.route("/user/access/<name>")
def user_access(name):
    """Return all the targets accessible for this user in a simple way"""
    if not name:
    	return utils.response("ERROR: The name is required ", 417)

    user_data = user.User.query.filter_by(name=name).first()

    if user_data is None:
        return utils.response('ERROR: No user with the name "' + name + \
                              '" in the database.', 417)

    return utils.response(str(user_data.accessible_target_list("names")), 200)


@app.route("/user/memberof/<obj>/<name>")
def user_memberof(obj, name):
    """Return the list of obj this user is member of"""
    # Check for required fields
    if not name:
        return utils.response("ERROR: The name is required ", 417)

    user_data = user.User.query.filter_by(name=name).first()

    if user_data is None:
        return utils.response('ERROR: No user with the name "' + name + \
                              '" in the database.', 417)

    return utils.response(str(user_data.memberof(obj)), 200)


def atoi(text):
    return int(text) if text.isdigit() else text


def naturalkeys(text):
    """ stackoverflow how-to-correctly-sort-a-string-with-a-number-inside
        and http://nedbatchelder.com/blog/200712/human_sorting.html 
        basically sort a text list taking care of numbers """
    return [ atoi(c) for c in re.split(r'(\d+)', text) ]


def uaccessible_targets(name, withid = True, returnlist = False):
    """Return the list of the targets that the user can access
       with the ID or without the ID of the target"""
    # Check for required fields
    if not name:
        return utils.response("ERROR: The name is required ", 417)

    user_data = user.User.query.filter_by(name=name).first()

    if user_data is None:
        return utils.response('ERROR: No user with the name "' + name + \
                              '" in the database.', 417)

    access_map = user_data.accessible_target_map()
    target_list = [entry["target"] for entry in access_map.values()]
    formatted_target_list = []

    for each_target in target_list:
        # We show only ssh targets, other types will not be handle here
        if each_target.show_targettype() == "ssh":
            data = ""
            if withid:
                data = str(each_target.id) + " "
            data = data + each_target.show_name() + " " + \
                   each_target.show_hostname() + " " + \
                   each_target.show_comment()
            expires_at = access_map.get(each_target.id, {}).get("expires_at")
            if expires_at:
                data = data + " [expires " + \
                       expires_at.strftime("%Y-%m-%dT%H:%M:%S") + "]"
            formatted_target_list.append(data)
    if returnlist:
        return [target.show_name() for target in target_list 
                if target.show_targettype() == "ssh"]
    if withid:
        # We need to be sorted by target ID. Not so easy cause ID are strings
        formatted_target_list.sort(key=naturalkeys) #naturalkey is a method right above
    return utils.response("\n".join(formatted_target_list), 200)


@app.route("/user/access_expiration/<username>/<targetname>")
def user_access_expiration(username, targetname):
    """Return the effective expiration for this user/target access"""
    # Check for required fields
    if not username or not targetname:
        return utils.response("ERROR: Username or targetname is missing ", 417)

    user_data = user.User.query.filter_by(name=username).first()
    if user_data is None:
        return utils.response('ERROR: No user with the name "' + \
                              username + '" in the database.', 417)

    access_map = user_data.accessible_target_map()
    for entry in access_map.values():
        if entry["target"].show_name() == targetname:
            if entry["expires_at"] is None:
                return utils.response("unlimited", 200)
            return utils.response(
                entry["expires_at"].strftime("%Y-%m-%dT%H:%M:%S"), 200)

    return utils.response("ERROR: No access to target", 417)


@app.route("/user/accessible_targets/<name>")
def user_accessible_targets(name, returnlist = False):
    """Return the list of targets that the user can access"""
    return  uaccessible_targets(name, False, returnlist)


@app.route("/user/accessible_idtargets/<name>")
def user_accessible_idtargets(name, returnlist = False):
    """Return the list of targets that the user can access with ID"""
    return  uaccessible_targets(name, True, returnlist)


@app.route("/user/accessible_target/<username>/<targetname>")
def user_accssible_target(username, targetname):
    """ Return True if the user can access this target, else return False """
    # Check for required fields
    if not username or not targetname:
        return utils.response("ERROR: Username or targetname is missing ", 417)
    
    if targetname in user_accessible_targets(username, returnlist = True):
        return utils.response("True", 200)
    return utils.response("False", 200)


def check_user_form(mandatory, request):
    """Check the user form to test several mandatory elements"""
    # Must be POST
    if not utils.is_post(request):
        return utils.response("ERROR: POST method is required ", 405)

    form = request.form
    # Check mandatory fields
    web = web_account(form)
    if utils.miss_mandatory(["name"] if web else mandatory, form):
        return utils.response("ERROR: The name and SSH key are required ", 417)

    # User can't have same username
    if utils.name_already_taken(form["name"]):
        return utils.response("ERROR: The name is already taken ", 417)
    # User name can't contain spaces
    if form["name"] != form["name"].replace(" ",""):
        return utils.response("ERROR: The name can't contain spaces.", 417)
    if not utils.name_good_format(form["name"]):
        return utils.response(utils.NAME_FORMAT_ERROR, 417)
    if web:
        return True

    # Check SSHkey format
    hashkey = utils.sshkey_good_format(form["sshkey"])
    if not hashkey:
        return utils.response("ERROR: The SSHkey format is not recognized", 417)

    # Check SSHkey unicity
    if utils.sshkey_already_taken(hashkey):
        return utils.response("ERROR: Another user is using this SSHkey ", 417)

    # Check the MFA method (optional field) against the key
    return utils.check_mfa_method(create_mfa_method(form), form["sshkey"])


def web_account(form):
    """Return True if an account without SSH key is asked (web=1): never by
       mistake, a script with an empty key still gets an error"""
    return form.get("web") == "1" and not form.get("sshkey", "").strip()


def create_mfa_method(form):
    """Return the MFA method asked at user creation, or the default one"""
    if web_account(form):
        return "choice" # phone or security key, at the first login
    if form.get("mfa_method"):
        return form["mfa_method"].strip().lower()
    return utils.default_mfa_method()


@app.route("/user/create", methods=["POST"])
def user_create():
    """Add a user in the database"""
    # Check if fields are OK to be imported
    # Some fields are mandatory
    res = check_user_form(["name", "sshkey"],
                          request)
    if res is not True:
        return res

    sshkey = utils.clean_sshkey(request.form.get("sshkey", ""))
    # None and not "": the hashes are unique
    hashkey = utils.sshkey_good_format(sshkey) if sshkey else None
    mfa_method = create_mfa_method(request.form)

    if request.form.get("logfilesize"):
        u = user.User(
            name=request.form["name"],
            sshkey=sshkey,
            sshkeyhash=hashkey,
            comment=request.form["comment"],
            logfilesize=request.form.get("logfilesize"),
            mfa_method=mfa_method)
    else:
        u = user.User(
            name=request.form["name"],
            sshkey=sshkey,
            sshkeyhash=hashkey,
            comment=request.form["comment"],
            mfa_method=mfa_method)
    if mfa_method in mfa.ENROLL_METHODS:
        u.mfa_enroll_before = mfa.enroll_deadline()

    # Keys left by an old user with the same name
    res = utils.remove_user_lines(u.name)
    if not isinstance(res, int):
        return res # error response

    res = utils.db_add_commit(u)
    if res is not True:
        return res

    if mfa_method != "none":
        app.logger.info("MFA method_set user=" + request.form["name"] + \
                        " method=" + mfa_method)

    # Add the SSH key in the file authorized_keys
    if sshkey:
        res = utils.write_authorized_keys(request.form["name"], sshkey,
                                          mfa_method)
        if res is not True:
            return res

    return utils.response('OK: "' + request.form["name"] + '" -> created', 200)


@app.route("/user/togglesuperadmin/<name>", methods=["GET"])
def user_togglesuperadmin(name):
    """Change superadmin status of this user"""
    userobj = utils.check_user_get(request, name)
    if not userobj:
        return utils.response("ERROR: The request is not correct. " + \
                "Are you sure this user is register on passhport?", 417)

    # Toggle the superadmin flag
    new_state = userobj.togglesuperadmin()

    res = utils.db_commit()
    if res is not True:
        return res

    msg = "SUPERADMIN " + ("given to" if userobj.superadmin else
                           "taken from") + " user=" + userobj.name
    app.logger.warning(msg)
    utils.notif(msg, "PaSSHport: superadmin rights changed", request)
    return utils.response(new_state, 200)


@app.route("/user/issuperadmin/<name>", methods=["GET"])
def user_issuperadmin(name):
    """Return True if the user is superadmin"""
    userobj = utils.check_user_get(request, name)
    if not userobj:
        return utils.response("ERROR: The request is not correct. " + \
                "Are you sure this user is register on passhport?", 417)

    return utils.response(str(userobj.superadmin), 200)
    

@app.route("/user/generate_authorized_keys", methods=["GET"])
@app.route("/user/generate/authorized_keys", methods=["GET"])
def generate_authorized_keys():
    """Return a authorized_key files with all users"""
    query = db.session.query(user.User).order_by(user.User.name).all()
    r = ""
    
    for userdata in query:
        for sshkey in userdata.all_sshkeys():
            r = r + utils.authorized_keys_line(userdata.name, sshkey,
                                               userdata.show_mfa_method())
    return r


def update_authorized_keys(orig_name, orig_sshkey, new_name, new_sshkey,
                           mfa_method="none"):
    """Edit the ssh autorized_keys file"""
    # Set empty fields
    if not new_name:
        new_name = orig_name
    if not new_sshkey:
        new_sshkey = orig_sshkey

    return utils.replace_authorized_keys_line(orig_name, orig_sshkey,
               utils.authorized_keys_line(new_name, new_sshkey, mfa_method))


def check_user_editform(mandatory, request):
    """Check the user form to test several mandatory elements"""
    # Must be POST
    if not utils.is_post(request):
        return utils.response("ERROR: POST method is required.", 405)

    form = request.form
    # Check mandatory fields
    if utils.miss_mandatory(mandatory, form):
        return utils.response("ERROR: The name is required.", 417)

    # User must exit in database
    if not utils.name_already_taken(form["name"]):
        return utils.response("ERROR: User doesn't exist.", 417)

    if form["new_name"]:
        # User can't have same username
        if form["new_name"] != form["new_name"].replace(" ",""):
            return utils.response("ERROR: The name can't contain spaces.", 417)
        # Not for an unchanged name: users created before this rule must
        # still be editable
        if form["new_name"] != form["name"] and \
           not utils.name_good_format(form["new_name"]):
            return utils.response(utils.NAME_FORMAT_ERROR, 417)
        if form["new_name"] != form["name"] and  utils.name_already_taken(form["new_name"]):
            return utils.response("ERROR: The name is already taken.", 417)
    
    if form["new_sshkey"]:
        # Check SSHkey format
        hashkey = utils.sshkey_good_format(form["new_sshkey"])
        if not hashkey:
            return utils.response(
                             "ERROR: The SSHkey format is not recognized.", 417)

        # Check SSHkey unicity
        userwiththiskey = utils.get_key(hashkey)
        if userwiththiskey:
            if userwiththiskey.name != form["name"]:
                return utils.response(
                              "ERROR: Another user is using this SSHkey.", 417)
        if utils.get_extrakey(hashkey):
            return utils.response("ERROR: This SSHkey is already an " + \
                                  "additional key of the user.", 417)

    # A fido2 user needs at least one security key, see use_security_key()
    current = utils.get_user(form["name"])
    mfa_method = edit_mfa_method(form, current)
    if current.is_web_account() and form["new_sshkey"]:
        return utils.response("ERROR: this user has no SSH key: add it " + \
                              "with user addkey.", 417)
    if current.is_web_account():
        # Its method changes with a new code (/mfa/web/invite)
        return True if mfa_method == current.show_mfa_method() else \
            utils.response("ERROR: a user without SSH key chooses their " + \
                           "second factor in passhweb.", 417)
    # The additional classic keys of a fido2 user are disabled, except during
    # the grace time: see utils.grace_key_line()
    sshkey = form["new_sshkey"] or current.sshkey
    if mfa_method == "fido2" and not form["new_sshkey"]:
        sshkey = ([k for k in current.all_sshkeys() if utils.sshkey_is_sk(k)]
                  or [sshkey])[0]
    return utils.check_mfa_method(mfa_method, sshkey)


def edit_mfa_method(form, current):
    """Return the MFA method the user will have after this edition"""
    if form.get("new_mfa_method"):
        return form["new_mfa_method"].strip().lower()
    return current.show_mfa_method()


@app.route("/user/edit", methods=["POST"])
def user_edit():
    """Edit a user in the database"""
    # A login with a security key also writes authorized_keys: it must see
    # the user before or after this edition, never in between
    try:
        with utils.authorized_keys_lock():
            res, msg = edit_user()
    except IOError:
        db.session.rollback()
        return utils.file_error()
    if msg:
        app.logger.info(msg)
        utils.notif(msg, "PaSSHport MFA: method changed", request)
    return res


def edit_user():
    """Return (response, message to log and notify or None)"""
    # Check if fields are OK to be imported
    res = check_user_editform(["name"], request)
    if res is not True:
        return res, None

    need_authorizedkey_update = False
    form = request.form
    # Read before the name may change
    current = utils.get_user(form["name"])
    user_id = current.id
    # By id: the updates after a rename must still find the user
    usertoupdate = db.session.query(user.User).filter_by(id=user_id)
    legacy_mfa_method = current.show_mfa_method()
    mfa_method = edit_mfa_method(form, current)
    if mfa_method == "fido2" and not form["new_sshkey"]:
        current.use_security_key()
    legacysshkey = current.sshkey
    extrakeys = [k.sshkey for k in current.extrakeys]

    # Comment
    if form["new_comment"]:
        # This specific string allows admins to remove old comments of the user
        if form["new_comment"] == "PASSHPORTREMOVECOMMENT":
            form["new_comment"] = ""
        usertoupdate.update({"comment": form["new_comment"]})

    # SSHkey / Hash
    if form["new_sshkey"]:
        usertoupdate.update(
                        {"sshkey": utils.clean_sshkey(form["new_sshkey"])})
        newhash = user.User.hash(form["new_sshkey"])
        if newhash != current.show_sshkeyhash():
            usertoupdate.update({"sshkey_date": datetime.now()})
        usertoupdate.update({"sshkeyhash": newhash})
        need_authorizedkey_update = True
        if utils.sshkey_is_sk(legacysshkey):
            mfa.end_grace(user_id)

    # Username
    if form["new_name"]:
        usertoupdate.update({"name": form["new_name"]})
        need_authorizedkey_update = True

    # Logfilesize
    if form.get("new_logfilesize"):
        usertoupdate.update({"logfilesize": form["new_logfilesize"]})

    # MFA method (optional field, the authorized_keys options depend on it)
    if mfa_method != legacy_mfa_method:
        mfa_fields = mfa.method_change(user_id, mfa_method)
        mfa_fields["mfa_method"] = mfa_method
        usertoupdate.update(mfa_fields)
        need_authorizedkey_update = True


    # Edit authorized_keys to change username, sshkey or MFA options
    if form["new_name"] and form["new_name"] != form["name"]:
        # Keys left by an old user with the new name
        res = utils.remove_user_lines(form["new_name"])
        if not isinstance(res, int):
            db.session.rollback()
            return res, None # error response
    warnings = ""
    if need_authorizedkey_update:
        # Additional keys: same command (name) and options (MFA method)
        for sshkey in [k for k in [legacysshkey] + extrakeys if k]:
            res = update_authorized_keys(form["name"], sshkey,
                      form["new_name"],
                      form["new_sshkey"] if sshkey == legacysshkey else "",
                      mfa_method)
            if not isinstance(res, str):
                db.session.rollback()
                return res, None
            if res != "OK":
                warnings = warnings + "\n" + res

    res = utils.db_commit()
    if res is not True:
        return res, None

    msg = None
    if mfa_method != legacy_mfa_method:
        msg = "MFA method_change user=" + form["name"] + " " + \
              legacy_mfa_method + "->" + mfa_method

    return utils.response('OK: "' + form["name"] + '" -> edited' + warnings,
                          200), msg


@app.route("/user/delete/<name>")
def user_delete(name):
    """Delete a user in the database
       in the authorizedkey file
       in the associated targets
       and in the associated groups"""
    if not name:
        return utils.response("ERROR: The name is required ", 417)

    # Check if the name exists
    name = urllib.parse.unquote(name)
    query = db.session.query(user.User).filter_by(name=name).first()

    # Delete the SSH keys from the file authorized_keys, even if the user is
    # not in the database any more
    removed = utils.remove_user_lines(name)
    if not isinstance(removed, int):
        return removed # error response

    if query is None and removed:
        app.logger.warning("SSH keys without user removed: " + name)
        return utils.response('OK: "' + name + '" was not in the database, ' +
                              str(removed) + ' SSH key(s) removed from ' +
                              'authorized_keys', 200)
    if query is None:
        return utils.response('ERROR: No user with the name "' + name + \
                              '" in the database.', 417)

    # Accesses, groups, additional keys, MFA, API tokens...
    res = utils.delete_with_links(query)
    if res is not True:
        return res

    return utils.response('OK: "' + name + '" -> deleted', 200)


@app.route("/api/user/attached/<name>")
def user_attached(name):
    """What the deletion of this user detaches"""
    return utils.attached_response(utils.get_user(name))


@app.route("/user/lastlog/<name>")
def user_lastlog(name):
    """Return the 500 last logs as json"""
    u = utils.get_user(name)
    if not u:
        return "{}"
    return u.get_lastlog()


@app.route("/user/ismanager/<name>", methods=["GET"])
def user_is_manager(name):
    """Return True if the user is a manager of any usergroup"""
    u = utils.check_user_get(request, name)
    if not u:
        return utils.response("ERROR: The request is not correct", 417)

    return utils.response(str(u.is_manager()), 200)


@app.route("/user/generate/sshkeyhash", methods=["GET"])
def generate_sshkeyhash():
    """Re generate the sshkey hash for all users"""
    query = db.session.query(user.User).order_by(user.User.name).all()
    
    for u in query:
        u.sshkeyhash = u.hash(u.sshkey) if u.sshkey else None

    try:
        db.session.commit()
    except exc.SQLAlchemyError as e:
        return utils.response('ERROR: sshkey hash generation -> ' + str(e), 409)

    return utils.response('OK: All sshkey hash generated', 200)

   
@app.route("/user/attachedto/usergroup/<name>")
def user_attached_to_usergroup(name):
    """Return the list of the usergroups that contains this user"""
    u = utils.check_user_get(request, name)
    if not u:
        return utils.response("ERROR: The request is not correct", 417)

    return utils.response(str(u.show_usergroup()), 200)


# Additional SSH keys (the primary key is handled by /user/edit)
@app.route("/user/sshkey/add", methods=["POST"])
def user_sshkey_add():
    """Add an additional SSH key to a user"""
    if not utils.is_post(request):
        return utils.response("ERROR: POST method is required ", 405)
    form = request.form
    if not form.get("name") or not form.get("sshkey"):
        return utils.response("ERROR: The name and SSH key are required ", 417)

    u = utils.get_user(form["name"])
    if not u:
        return utils.response("ERROR: User doesn't exist.", 417)
    return add_sshkey(u, form["sshkey"], form.get("comment", ""))


def add_sshkey(u, sshkey, comment="", new=False):
    """Add this key to the user, return the response. new: see
       utils.NEW_KEY"""
    hashkey = utils.sshkey_good_format(sshkey)
    if not hashkey:
        return utils.response("ERROR: The SSHkey format is not recognized", 417)
    if utils.sshkey_already_taken(hashkey):
        return utils.response("ERROR: This SSHkey is already used ", 417)

    if u.is_web_account():
        # First key: SSH is open. The phone is kept, the code of the first
        # login is not
        u.sshkey, u.sshkeyhash = utils.clean_sshkey(sshkey), hashkey
        u.sshkey_date = datetime.now()
        mfa.forget_code(u.id)
        if u.show_mfa_method() != "totp" and \
           not (u.show_mfa_method() == "fido2" and
                utils.sshkey_is_sk(sshkey)):
            # Second factor of SSH: to choose at the first connection
            u.mfa_method = "choice"
            u.mfa_enroll_before = mfa.enroll_deadline()
    else:
        u.extrakeys.append(user.UserSshkey(
                                       sshkey=utils.clean_sshkey(sshkey),
                                       sshkeyhash=hashkey,
                                       comment=comment))
    res = utils.db_commit()
    if res is not True:
        return res

    res = utils.write_authorized_keys(u.name, sshkey, u.show_mfa_method(),
                                      new)
    if res is not True:
        return res

    msg = "MFA key_added user=" + u.name + " key=" + hashkey
    app.logger.info(msg)
    utils.notif(msg, "PaSSHport: SSH key added", request)
    note = ""
    if u.show_mfa_method() == "fido2" and \
       not utils.sshkey_is_sk(sshkey):
        note = "\nThis user logs in with a security key: this classic key " + \
               "is disabled, except during the grace time " + \
               "(FIDO2_GRACE_MINUTES)."
    return utils.response('OK: SSH key added to "' + u.name + '"' + note, 200)


@app.route("/user/sshkey/remove", methods=["POST"])
def user_sshkey_remove():
    """Remove an SSH key of a user, given its hash. The last key they can log
       in with is kept, unless web=1: the user will only use passhweb."""
    if not utils.is_post(request):
        return utils.response("ERROR: POST method is required ", 405)
    form = request.form
    if not form.get("name") or not form.get("sshkeyhash"):
        return utils.response("ERROR: The name and SSH key hash are " + \
                              "required ", 417)

    u = utils.get_user(form["name"])
    if not u:
        return utils.response("ERROR: User doesn't exist.", 417)

    return remove_sshkey(u, form["sshkeyhash"], form.get("web") == "1")


def remove_sshkey(u, sshkeyhash, web=False):
    """Remove this key of the user, return the response. web: the last one
       can be removed"""
    extrakey = utils.get_extrakey(sshkeyhash)
    if extrakey and extrakey.user_id == u.id:
        sshkey = extrakey.sshkey
    elif u.show_sshkeyhash() == sshkeyhash:
        # User.sshkey can't be empty: another key takes its place
        sshkey = u.sshkey
        fido2 = u.show_mfa_method() == "fido2"
        others = [k for k in u.extrakeys
                  if not fido2 or utils.sshkey_is_sk(k.sshkey)]
        if not others and not (web and not u.extrakeys):
            return utils.response("ERROR: this is the last " + \
                                  ("security key" if fido2 else "SSH key") + \
                                  " of the user, add another one first.", 417)
        extrakey = others[0] if others else None
    else:
        return utils.response("ERROR: No such key for this user.", 417)

    # Every line using this key: it may be a stolen one
    removed = utils.remove_sshkey_lines([sshkey])
    if not isinstance(removed, int):
        return removed # error response

    if utils.sshkey_is_sk(sshkey):
        # What the lost security key opened ends too
        mfa.end_grace(u.id)
    if extrakey is None:
        # Web account: the phone or the key of the browser is kept, else an
        # admin gives a code
        u.sshkey, u.sshkeyhash = "", None
        if u.show_mfa_method() == "totp":
            mfa.forget_code(u.id)
        elif u.show_webkeys():
            mfa.forget_code(u.id)
            u.mfa_method, u.mfa_enroll_before = "fido2", None
        else:
            u.mfa_enroll_before = mfa.method_change(u.id, "choice") \
                                  ["mfa_enroll_before"]
            u.mfa_method = "choice"
    elif sshkey == u.sshkey:
        u.sshkey, u.sshkeyhash = extrakey.sshkey, extrakey.sshkeyhash
        u.sshkey_date = extrakey.created_at
    if extrakey is not None:
        db.session.delete(extrakey)
    commit = utils.db_commit()
    if commit is not True:
        return commit

    msg = "MFA key_removed user=" + u.name + " key=" + sshkeyhash
    app.logger.info(msg)
    utils.notif(msg, "PaSSHport: SSH key removed", request)
    warning = ""
    if not removed:
        warning = "\nWARNING: this key was not in authorized_keys"
    return utils.response('OK: SSH key removed from "' + u.name + '"' + \
                          warning, 200)


@app.route("/user/sshkey/list/<name>")
def user_sshkey_list(name):
    """Return the SSH keys of a user: "<primary|additional> <hash> <key>" """
    u = utils.get_user(urllib.parse.unquote(name))
    if not u:
        return utils.response('ERROR: No user with the name "' + name + \
                              '" in the database.', 417)

    lines = ["primary " + u.show_sshkeyhash() + " " + u.sshkey] \
            if u.sshkey else []
    for k in u.extrakeys:
        lines.append("additional " + k.sshkeyhash + " " + k.sshkey)
    return utils.response("\n".join(lines), 200)
    
