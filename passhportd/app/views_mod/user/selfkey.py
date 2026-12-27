# -*-coding:Utf-8 -*-
"""The users add and remove their own SSH keys ([SSHKEYS]
SSH_KEY_SELF_SERVICE): ssh -t bastion add-key, ssh -t bastion rm-key.

A key added this way is "new" until the first login with it (utils.NEW_KEY):
a user can't remove their last key known to work."""
from flask import jsonify, request

import config
from app import app
from app.models_mod import keyage
from app.views_mod.keyage import label
from .. import utilities as utils
from ..mfa import mfa
from .user import add_sshkey, remove_sshkey

KEY_TYPES = ("ssh-ed25519", "ssh-rsa", "ecdsa-sha2-nistp256",
             "ecdsa-sha2-nistp384", "ecdsa-sha2-nistp521") + \
            tuple(utils.SK_KEY_TYPES)


def self_user():
    """Return (User, None) or (None, error): the user of the request, who
       proved their second factor in this very connection. The security keys
       are checked by sshd and by the passhport script."""
    if not config.SSH_KEY_SELF_SERVICE:
        return None, utils.response("ERROR: not enabled, ask your admin", 403)
    u, error = mfa.post_user()
    if error:
        return None, error
    method = u.show_mfa_method()
    if method == "totp":
        fields = mfa.connection_fields()
        if fields is None or not mfa.open_mfa_session(u, fields):
            return None, utils.response("ERROR: MFA required", 403)
    elif method == "choice":
        return None, utils.response("ERROR: choose your second factor first",
                                    403)
    return u, None


@app.route("/internal/user/selfkey/list/<name>")
def user_selfkey_list(name):
    """Keys of a user, as they are shown by rm-key"""
    u = utils.get_user(name)
    if not u:
        return utils.response('ERROR: No user with the name "' + name +
                              '" in the database.', 417)
    since, new = keyage.dates_since(), utils.new_key_hashes(u.name)
    keys = [(u.sshkey, u.show_sshkeyhash(), "", u.sshkey_date)] + \
           [(k.sshkey, k.sshkeyhash, k.comment, k.created_at)
            for k in u.extrakeys]
    return jsonify({"enabled": config.SSH_KEY_SELF_SERVICE, "keys": [
        {"type": sshkey.split()[0], "label": label(sshkey, comment),
         "sshkeyhash": keyhash, "created": keyage.show_date(created, since),
         "new": keyhash in new}
        for sshkey, keyhash, comment, created in keys]})


@app.route("/internal/user/selfkey/add", methods=["POST"])
def user_selfkey_add():
    """Add a key, next to the others"""
    u, error = self_user()
    if error:
        return error
    sshkey = request.form.get("sshkey", "").strip()
    # No options (from="..." ssh-rsa ...): they would break our line
    if not sshkey or sshkey.split()[0] not in KEY_TYPES:
        return utils.response("ERROR: The SSHkey format is not recognized",
                              417)
    if u.show_mfa_method() == "fido2" and not utils.sshkey_is_sk(sshkey) and \
       config.FIDO2_GRACE_MINUTES <= 0:
        return utils.response("ERROR: your account needs a security key " +
                              "(sk-...), this one would never work", 417)
    name, res = u.name, add_sshkey(u, sshkey, new=True)
    if res[1] == 200 and not utils.sshkey_is_sk(sshkey):
        # Grace time already open (fido2 user): this key can use it now
        try:
            with utils.authorized_keys_lock():
                mfa.write_grace_keys(name)
        except IOError:
            return utils.file_error()
    return res


@app.route("/internal/user/selfkey/remove", methods=["POST"])
def user_selfkey_remove():
    """Remove a key, if another one is known to work"""
    u, error = self_user()
    if error:
        return error
    sshkeyhash = request.form.get("sshkeyhash", "")
    fido2, new = u.show_mfa_method() == "fido2", utils.new_key_hashes(u.name)
    keys = [(u.sshkey, u.show_sshkeyhash())] + \
           [(k.sshkey, k.sshkeyhash) for k in u.extrakeys]
    others = [keyhash for sshkey, keyhash in keys if keyhash != sshkeyhash
              and (not fido2 or utils.sshkey_is_sk(sshkey))]
    if others and all(keyhash in new for keyhash in others):
        return utils.response("ERROR: log in once with your new key first, " +
                              "to be sure that it works", 409)
    return remove_sshkey(u, sshkeyhash)


@app.route("/internal/user/selfkey/used", methods=["POST"])
def user_selfkey_used():
    """First login with a new key: it works, give it a usual line"""
    u, error = mfa.post_user()
    if error:
        return error
    keyhash = request.form.get("sshkeyhash", "")
    for sshkey in u.all_sshkeys():
        if utils.sshkey_good_format(sshkey) == keyhash and \
           keyhash in utils.new_key_hashes(u.name):
            res = utils.replace_authorized_keys_line(
                u.name, sshkey,
                utils.authorized_keys_line(u.name, sshkey,
                                           u.show_mfa_method()))
            return utils.response("OK", 200) if isinstance(res, str) else res
    return utils.response("ERROR: No such new key for this user.", 417)
