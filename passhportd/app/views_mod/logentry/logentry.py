# -*- coding:Utf-8 -*-



from flask import request
from sqlalchemy import exc
from app import app, db
from app.models_mod import logentry
from .. import alert, certificate, retention
from ..target import system
from .. import utilities as utils



def linklog(logentry, user, target):
    """Link the logentry to a target and a user"""
    u = utils.get_user(user)
    u.addlogentry(logentry)
    t = utils.get_target(target)
    t.addlogentry(logentry)


@app.route("/internal/logentry/create", methods=["POST"])
def logentry_create():
    """Add a logentry in the database"""
    # Only POST data are handled
    if request.method != "POST":
        return utils.response("ERROR: POST method is required ", 405)

    # Before this connection is in the log
    unusual = alert.check(utils.get_user(request.form["user"]),
                          utils.get_target(request.form["target"]),
                          request.form["connectiondate"],
                          request.form.get("ip", ""))

    l = logentry.Logentry(
        connectiondate = request.form["connectiondate"],
        # PostgreSQL refuses a longer text. The whole command is in the file
        connectioncmd  = request.form["connectioncmd"][:200],
        pid           = request.form["pid"],
        logfilepath   = request.form["logfilepath"],
        logfilename   = request.form["logfilename"],
        address       = utils.address(request.form.get("ip")))

    # Try to add the Logentry on the database
    try:
        db.session.add(l)
        #Link this logentry with the user and the target
        linklog(l, request.form["user"], request.form["target"])
        db.session.commit()
    except exc.SQLAlchemyError as e:
        db.session.rollback()
        app.logger.error("Logentry creation: " + str(e))
        return utils.response('ERROR: logentry creation -> ' + str(e), 409)
    # The connection is refused if this call fails: not for these ones
    for job in (lambda: alert.send(unusual), retention.daily, system.weekly,
                certificate.weekly):
        try:
            job()
        except Exception as e:
            db.session.rollback()
            app.logger.error("After a login: " + str(e))

    return utils.response('OK: Log entry -> created', 200)
