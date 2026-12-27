# -*-coding:Utf-8 -*-
import urllib
from flask import request
from sqlalchemy import exc
from app import app, db
from app.models_mod import user, usergroup
from . import api

from .. import members
from .. import utilities as utils


@app.route("/usergroup/list")
def usergroup_list():
    """Return the usergroup list of database"""
    result = []
    query = db.session.query(
        usergroup.Usergroup.name).order_by(
        usergroup.Usergroup.name)

    for row in query.all():
        result.append(row[0])

    if not result:
        return utils.response("No usergroup in database.", 200)

    return utils.response("\n".join(result), 200)


@app.route("/usergroup/search/<pattern>")
def usergroup_search(pattern):
    """Return a list of usergroups that match the given pattern"""
    result = []
    query  = db.session.query(usergroup.Usergroup.name)\
        .filter(usergroup.Usergroup.name.like("%" + pattern + "%"))

    for row in query.all():
        result.append(row[0])

    if not result:
        return utils.response('No usergroup matching the pattern "' + \
                              pattern + '" found.', 200)

    return utils.response("\n".join(result), 200)


@app.route("/usergroup/show/<name>")
def usergroup_show(name):
    """Return all data about a usergroup"""
    # Check for required fields
    if not name:
        return utils.response("ERROR: The name is required ", 417)

    name = urllib.parse.unquote(name)
    usergroup_data = usergroup.Usergroup.query.filter_by(name=name).first()

    if usergroup_data is None:
        return utils.response('ERROR: No usergroup with the name "' + name + \
                              '" in the database.', 417)

    return utils.response(str(usergroup_data), 200)


@app.route("/usergroup/memberof/<obj>/<name>")
def usergroup_memberof(obj, name):
    """Return the list of obj this usergroup is member of"""
    # Check for required fields
    if not name:
        return utils.response("ERROR: The name is required ", 417)

    usergroup_data = usergroup.Usergroup.query.filter_by(name=name).first()

    if usergroup_data is None:
        return utils.response('ERROR: No usergroup with the name "' + name + \
                              '" in the database.', 417)

    return utils.response(str(usergroup_data.memberof(obj)), 200)

    
@app.route("/usergroup/access/<name>")
def usergroup_access(name):
    """Return all the targets accessible if you're in this usergroup"""
    # Check for required fields
    if not name:
        return utils.response("ERROR: The name is required ", 417)

    usergroup_data = usergroup.Usergroup.query.filter_by(name=name).first()

    if usergroup_data is None:
        return utils.response('ERROR: No usergroup with the name "' + name + \
                              '" in the database.', 417)

    return utils.response(str(usergroup_data.accessible_target_list()), 200)


@app.route("/usergroup/create", methods=["POST"])
def usergroup_create():
    """Add a usergroup in the database"""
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
    query = db.session.query(usergroup.Usergroup.name)\
        .filter_by(name=name).first()

    if query is not None:
        return utils.response('ERROR: The name "' + name + \
                              '" is already used by another usergroup ', 417)

    g = usergroup.Usergroup(
        name=name,
        comment=comment)
    db.session.add(g)

    # Try to add the usergroup on the database
    try:
        db.session.commit()
    except exc.SQLAlchemyError as e:
        return utils.response('ERROR: "' + name + '" -> ' + \
                              str(e), 409)

    return utils.response('OK: "' + name + '" -> created', 200)


@app.route("/usergroup/edit", methods=["POST"])
def usergroup_edit():
    """Edit a usergroup in the database"""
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
    query = db.session.query(usergroup.Usergroup.name).filter_by(
        name=name).first()

    if query is None:
        return utils.response('ERROR: No usergroup with the name "' + name + \
                              '" in the database.', 417)

    to_update = db.session.query(
        usergroup.Usergroup).filter_by(
        name=name)

    # Let's modify only relevent fields
    # Strangely the order is important, have to investigate why
    if new_comment:
        # This specific string allows admins to remove old comments
        if new_comment == "PASSHPORTREMOVECOMMENT":
            new_comment = ""
        to_update.update({"comment": new_comment})
    if new_name:
        # Check unicity for name
        query = db.session.query(usergroup.Usergroup.name)\
            .filter_by(name=new_name).first()

        if query is not None and new_name != query.name:
            return utils.response('ERROR: The name "' + new_name + \
                                  '" is already used by another usergroup ',
                                  417)

        to_update.update({"name": new_name})

    try:
        db.session.commit()
    except exc.SQLAlchemyError as e:
        return utils.response('ERROR: "' + name + '" -> ' + \
                              str(e), 409)

    return utils.response('OK: "' + name + '" -> edited', 200)


@app.route("/usergroup/delete/<name>")
def usergroup_delete(name):
    """Delete a usergroup in the database"""
    if not name:
        return utils.response("ERROR: The name is required ", 417)

    # Check if the name exists
    name = urllib.parse.unquote(name)
    elt = utils.get_usergroup(name)
    if not elt:
        return utils.response('ERROR: No usergroup with the name "' + name + \
                              '" in the database.', 417)

    res = utils.delete_with_links(elt)
    if res is not True:
        return res

    return utils.response('OK: "' + name + '" -> deleted', 200)


@app.route("/api/usergroup/attached/<name>")
def usergroup_attached(name):
    """What the deletion of this usergroup detaches"""
    return utils.attached_response(utils.get_usergroup(name))


@app.route("/usergroup/adduser", methods=["POST"])
def usergroup_adduser():
    """Add a user in the usergroup in the database"""
    u, ug = members.asked("username", "usergroupname")
    ug.adduser(u)
    members.save(ug)
    utils.notif(u.name + " added to usergroup " + ug.name + ".\n",
                "[PaSSHport] " + u.name + " added to usergroup " + ug.name,
                request)
    return members.done(u, "added to", ug)


@app.route("/usergroup/rmuser", methods=["POST"])
def usergroup_rmuser():
    """Remove a user from the usergroup in the database"""
    u, ug = members.asked("username", "usergroupname", no="No")
    if not ug.username_in_usergroup(u.name):
        members.refuse('ERROR: The user "' + u.name + \
                       '" is not a member of the usergroup "' + \
                       ug.name + '" ')

    ug.rmuser(u)
    members.save(ug)
    utils.notif(u.name + " removed from usergroup " + ug.name + ".",
                "[PaSSHport] " + u.name + " removed from usergroup " + \
                ug.name, request)
    return members.done(u, "removed from", ug)


@app.route("/usergroup/addmanager", methods=["POST"])
def usergroup_addmanager():
    """Add a manager in the usergroup in the database"""
    u, ug = members.asked("username", "usergroupname")
    ug.addmanager(u)
    members.save(ug)
    utils.notif(u.name + " is now manager of " + ug.name + ".",
                "[PaSSHport] " + u.name + " promoted manager of " + ug.name,
                request)
    return members.done(u, "is manager of", ug)


@app.route("/usergroup/rmmanager", methods=["POST"])
def usergroup_rmmanager():
    """Remove a manager from the usergroup in the database"""
    u, ug = members.asked("username", "usergroupname", no="No")
    if not ug.manager_in_usergroup(u.name):
        members.refuse('ERROR: The user "' + u.name + \
                       '" is not a manager of the usergroup "' + \
                       ug.name + '" ')

    ug.rmmanager(u)
    members.save(ug)
    utils.notif(u.name + " is no more manager of " + ug.name + ".",
                "[PaSSHport] " + u.name + " manager rights removed of " + \
                ug.name, request)
    return members.done(u, "is not anymore manager of", ug)


@app.route("/usergroup/ismanager/<name>/<user>", methods=["GET"])
def user_ismanager(name, user):
    """Return True if the user is superadmin"""
    usergroupobj = utils.check_usergroup_get(request, name)
    if not usergroupobj:
        return utils.response("ERROR: The request is not correct", 417)

    return utils.response(str(usergroupobj.name_is_manager(user)), 200)
    

@app.route("/usergroup/addusergroup", methods=["POST"])
def usergroup_addusergroup():
    """Add a usergroup (subusergroup) in the usergroup in the database"""
    sug, ug = members.asked("subusergroupname", "usergroupname")
    if not ug.addusergroup(sug) and sug == ug:
        members.refuse("ERROR: sorry you can't add a usergroup to itself")

    members.save(ug)
    utils.notif(sug.name + " added to usergroup " + ug.name + ".",
                "[PaSSHport] " + sug.name + " added to usergroup " + ug.name,
                request)
    return members.done(sug, "added to", ug)


@app.route("/usergroup/rmusergroup", methods=["POST"])
def usergroup_rmusergroup():
    """Remove a usergroup (subusergroup) from the usergroup in the database"""
    ug, sug = members.asked("usergroupname", "subusergroupname")
    if not ug.subusergroupname_in_usergroup(sug.name):
        members.refuse('ERROR: The subusergroup "' + sug.name + \
                       '" is not a member of the usergroup "' + \
                       ug.name + '" ')

    ug.rmusergroup(sug)
    members.save(ug)
    utils.notif(sug.name + " removed from usergroup " + ug.name + ".",
                "[PaSSHport] " + sug.name + " removed from usergroup " + \
                ug.name, request)
    return members.done(sug, "removed from", ug)
