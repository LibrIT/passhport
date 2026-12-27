# -*-coding:Utf-8 -*-

"""Common part of the views which attach something to a target, a usergroup or
a targetgroup, or remove it: /target/adduser, /usergroup/rmmanager..."""

from flask import abort, make_response, request
from sqlalchemy import exc

from app import db
from . import utilities as utils


def refuse(message, code=417):
    """Answer this message now, the view stops here"""
    abort(make_response(utils.response(message, code)))


def asked(*fields, no="no"):
    """Return the objects named in these fields of the request: the user for
       "username", the usergroup for "usergroupname" or "subusergroupname"...
       no: first word of the message if one doesn't exist, some views always
       wrote it with a capital"""
    names = [request.form[field] for field in fields]
    if not all(names):
        refuse("ERROR: The " + " and ".join(fields) + " are required ")

    objects = []
    for field, name in zip(fields, names):
        kind = field.replace("sub", "", 1)[:-len("name")]
        found = getattr(utils, "get_" + kind)(name)
        if not found:
            refuse('ERROR: ' + no + ' ' + kind + ' "' + name + \
                   '" in the database ')
        objects.append(found)
    return objects


def save(group):
    """Write the changes of this target or group in the database"""
    name = group.name
    try:
        db.session.commit()
    except exc.SQLAlchemyError as e:
        refuse('ERROR: "' + name + '" -> ' + str(e), 409)


def save_access(group, who, relation, **ids):
    """Give access to this target or targetgroup until expires_at (field of
       the request, optional), or change the date of an access which exists.
       relation: SQL class of the link, ids: its columns.
       Return the text of the expiration, None if it isn't a new access"""
    expires_at = utils.parse_expiration(request.form.get("expires_at"))
    if expires_at is False:
        refuse('ERROR: Bad expiration date format')

    link = db.session.query(relation).filter_by(**ids).first()
    if not link:
        db.session.add(relation(expires_at=expires_at, **ids))
        save(group)
        return utils.expiration_text(expires_at)

    if "expires_at" in request.form:
        link.expires_at = expires_at
    save(group)
    if "expires_at" in request.form:
        utils.notif_access_changed(who, group.name, link.expires_at, request)
    return None


def done(member, what, group):
    """Answer of a view which succeeded"""
    return utils.response('OK: "' + member.name + '" ' + what + ' "' + \
                          group.name + '"', 200)
