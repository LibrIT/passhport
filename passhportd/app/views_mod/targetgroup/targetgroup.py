# -*-coding:Utf-8 -*-
import urllib
from flask import request
from sqlalchemy import exc
from app import app, db
from app.models_mod import targetgroup
from app.models import TGroup_User, Tgroup_Group
from . import api

from .. import members
from .. import utilities as utils


@app.route("/targetgroup/list")
def targetgroup_list():
    """Return the targetgroup list of database"""
    result = []
    query = db.session.query(
        targetgroup.Targetgroup.name).order_by(
        targetgroup.Targetgroup.name)

    for row in query.all():
        result.append(str(row[0]))

    if not result:
        return  utils.response("No targetgroup in database.", 200)

    return utils.response("\n".join(result), 200)


@app.route("/targetgroup/search/<pattern>")
def targetgroup_search(pattern):
    """Return a list of targetgroups that match the given pattern"""
    result = []
    query = db.session.query(
        targetgroup.Targetgroup.name).filter(
        targetgroup.Targetgroup.name.like("%" + pattern + "%"))

    for row in query.all():
        result.append(str(row[0]))

    if not result:
        return utils.response('No targetgroup matching the pattern "' + \
                              pattern + '" found.', 200)

    return utils.response("\n".join(result), 200)


@app.route("/targetgroup/show/<name>")
def targetgroup_show(name):
    """Return all data about a targetgroup"""
    # Check for required fields
    if not name:
        return utils.response("ERROR: The name is required ", 417)
    
    name = urllib.parse.unquote(name)
    targetgroup_data = targetgroup.Targetgroup.query.filter_by(
        name=name).first()

    if targetgroup_data is None:
        return utils.response('ERROR: No targetgroup with the name "' + \
                              name + '" in the database.', 417)

    return utils.response(targetgroup_data.__repr__(), 200)


@app.route("/targetgroup/memberof/<obj>/<name>")
def targetgroup_memberof(obj, name):
    """Return the list of obj this targetgroup is member of"""
    # Check for required fields
    if not name:
        return utils.response("ERROR: The name is required ", 417)

    data = targetgroup.Targetgroup.query.filter_by(name=name).first()

    if data is None:
        return utils.response('ERROR: No targetgroup with the name "' + name + \
                              '" in the database.', 417)

    return utils.response(str(data.memberof(obj)), 200)


@app.route("/targetgroup/create", methods=["POST"])
def targetgroup_create():
    """Add a targetgroup in the database"""
    # Only POST data are handled
    if request.method != "POST":
        return utils.response("ERROR: POST method is required ", 405)

    # Simplification for the reading
    name = request.form["name"]
    comment = request.form["comment"]

    # Check for required fields
    if not name:
        return utils.response("ERROR: The name is required ", 417)

    # Check unicity for name
    query = db.session.query(targetgroup.Targetgroup.name)\
        .filter_by(name=name).first()

    if query is not None:
        return utils.response('ERROR: The name "' + name + \
                              '" is already used by another targetgroup ', 417)

    t = targetgroup.Targetgroup(
        name=name,
        comment=comment)
    db.session.add(t)

    # Try to add the targetgroup in the database
    try:
        db.session.commit()
    except exc.SQLAlchemyError as e:
        return utils.response('ERROR: "' + name + '" -> ' + \
                              str(e), 409)

    return utils.response('OK: "' + name + '" -> created', 200)


@app.route("/targetgroup/edit", methods=["POST"])
def targetgroup_edit():
    """Edit a targetgroup in the database"""
    # Only POST data are handled
    if request.method != "POST":
        return utils.response("ERROR: POST method is required ", 405)

    # Simplification for the reading
    name = request.form["name"]
    new_name = request.form["new_name"]
    new_comment = request.form["new_comment"]

    # Check required fields
    if not name:
        return utils.response("ERROR: The name is required ", 417)

    # Check if the name exists in the database
    query = db.session.query(targetgroup.Targetgroup.name).filter_by(
        name=name).first()

    if query is None:
        return utils.response('ERROR: No targetgroup with the name "' + \
                              name + '" in the database.', 417)

    to_update = db.session.query(
        targetgroup.Targetgroup).filter_by(
        name=name)

    # Let's modify only relevent fields
    if new_comment:
        # This specific string allows admins to remove old comments
        if new_comment == "PASSHPORTREMOVECOMMENT":
            new_comment = ""
        to_update.update({"comment": new_comment})
    if new_name:
        # Check unicity for name
        query = db.session.query(targetgroup.Targetgroup.name)\
            .filter_by(name=new_name).first()

        if query is not None and new_name != query.name:
            return utils.response('ERROR: The name "' + new_name + \
                                  '" is already used by another targetgroup.',\
                                  417)

        to_update.update({"name": new_name})

    try:
        db.session.commit()
    except exc.SQLAlchemyError as e:
        return utils.response('ERROR: "' + name + '" -> ' + \
                              str(e), 409)

    return utils.response('OK: "' + name + '" -> edited', 200)


@app.route("/targetgroup/delete/<name>")
def targetgroup_delete(name):
    """Delete a targetgroup in the database"""
    if not name:
        return utils.response("ERROR: The name is required ", 417)

    # Check if the name exists
    name = urllib.parse.unquote(name)
    elt = utils.get_targetgroup(name)
    if not elt:
        return utils.response('ERROR: No targetgroup with the name "' + name + \
                              '" in the database.', 417)

    res = utils.delete_with_links(elt)
    if res is not True:
        return res

    return utils.response('OK: "' + name + '" -> deleted', 200)


@app.route("/api/targetgroup/attached/<name>")
def targetgroup_attached(name):
    """What the deletion of this targetgroup detaches"""
    return utils.attached_response(utils.get_targetgroup(name))


@app.route("/targetgroup/adduser", methods=["POST"])
def targetgroup_adduser():
    """Add a user in the targetgroup in the database"""
    u, tg = members.asked("username", "targetgroupname")
    until = members.save_access(tg, u.name, TGroup_User, user_id=u.id,
                                targetgroup_id=tg.id)
    if until:
        utils.notif("User " + u.name + " is now in " + tg.name + \
                    " (" + until + ").",
                    "[PaSSHport] " + u.name + " joins " + tg.name, request)
    return members.done(u, "added to", tg)


@app.route("/targetgroup/rmuser", methods=["POST"])
def targetgroup_rmuser():
    """Remove a user from the targetgroup in the database"""
    u, tg = members.asked("username", "targetgroupname")
    if not tg.username_in_targetgroup(u.name):
        members.refuse('ERROR: The user "' + u.name + \
                       '" is not a member of the targetgroup "' + \
                       tg.name + '" ')

    tg.rmuser(u)
    members.save(tg)
    utils.notif("User " + u.name + " has been removed from " + tg.name + ".",
                "[PaSSHport] " + u.name + " removed from " + tg.name, request)
    return members.done(u, "removed from", tg)


@app.route("/targetgroup/addtarget", methods=["POST"])
def targetgroup_addtarget():
    """Add a target in the targetgroup in the database"""
    t, tg = members.asked("targetname", "targetgroupname")
    tg.addtarget(t)
    members.save(tg)
    utils.notif("Users from " + tg.name + " can now access to " + t.name + \
                ".",
                "[PaSSHport] " + t.name + " access granted to " + tg.name,
                request)
    return members.done(t, "added to", tg)


@app.route("/targetgroup/rmtarget", methods=["POST"])
def targetgroup_rmtarget():
    """Remove a target from the targetgroup in the database"""
    t, tg = members.asked("targetname", "targetgroupname", no="No")
    if not tg.targetname_in_targetgroup(t.name):
        members.refuse('ERROR: The target "' + t.name + \
                       '" is not a member of the targetgroup "' + \
                       tg.name + '" ')

    tg.rmtarget(t)
    members.save(tg)
    utils.notif("Users from " + tg.name + " can not access to " + t.name + \
                " via this targetgroup anymore.",
                "[PaSSHport] " + t.name + " removed from " + tg.name, request)
    return members.done(t, "removed from", tg)


@app.route("/targetgroup/addusergroup", methods=["POST"])
def targetgroup_addusergroup():
    """Add a usergroup in the targetgroup in the database"""
    ug, tg = members.asked("usergroupname", "targetgroupname")
    until = members.save_access(tg, "group " + ug.name, Tgroup_Group,
                                group_id=ug.id, targetgroup_id=tg.id)
    if until:
        utils.notif("Users from " + ug.name + \
                    " can now access to the targets from " + tg.name + \
                    " (" + until + ").",
                    "[PaSSHport] " + ug.name + " added to " + tg.name,
                    request)
    return members.done(ug, "added to", tg)


@app.route("/targetgroup/rmusergroup", methods=["POST"])
def targetgroup_rmusergroup():
    """Remove a usergroup from the targetgroup in the database"""
    ug, tg = members.asked("usergroupname", "targetgroupname")
    if not tg.usergroupname_in_targetgroup(ug.name):
        members.refuse('ERROR: The usergroup "' + ug.name + \
                       '" is not a member of the targetgroup "' + \
                       tg.name + '" ')

    tg.rmusergroup(ug)
    members.save(tg)
    utils.notif("Users from " + ug.name + \
                " lost access to the targets from " + tg.name + ".",
                "[PaSSHport] " + ug.name + " removed from " + tg.name,
                request)
    return members.done(ug, "removed from", tg)


@app.route("/targetgroup/addtargetgroup", methods=["POST"])
def targetgroup_addtargetgroup():
    """Add a targetgroup (subtargetgroup) in the targetgroup
    in the database
    """
    stg, tg = members.asked("subtargetgroupname", "targetgroupname")
    if not tg.addtargetgroup(stg) and tg == stg:
        members.refuse("ERROR: impossible to add a targetgroup into itself.")

    members.save(tg)
    utils.notif("Users from " + stg.name + \
                " can access to the targets from " + tg.name + ".",
                "[PaSSHport] " + stg.name + " added to " + tg.name, request)
    return members.done(stg, "added to", tg)


@app.route("/targetgroup/rmtargetgroup", methods=["POST"])
def targetgroup_rmtargetgroup():
    """Remove a targetgroup (subtargetgroup) from the targetgroup
    in the database
    """
    stg, tg = members.asked("subtargetgroupname", "targetgroupname")
    if not tg.subtargetgroupname_in_targetgroup(stg.name):
        members.refuse('ERROR: The subtargetgroup "' + stg.name + \
                       '" is not a member of the targetgroup "' + \
                       tg.name + '" ')

    tg.rmtargetgroup(stg)
    members.save(tg)
    utils.notif("Users from " + stg.name + " removed access to " + \
                tg.name + ".",
                "[PaSSHport] " + stg.name + " removed from " + tg.name,
                request)
    return members.done(stg, "removed from", tg)


@app.route("/targetgroup/access/<name>")
def targetgroup_access(name):
    """Return all the targets accessible if you're in this targetgroup"""
    # Check for required fields
    if not name:
        return utils.response("ERROR: The name is required ", 417)

    data = targetgroup.Targetgroup.query.filter_by(name=name).first()

    if data is None:
        return utils.response('ERROR: No targetgroup with the name "' + name + \
                              '" in the database.', 417)

    return utils.response(str(data.accessible_target_list(style="names")), 200)
