# -*-coding:Utf-8 -*-
from sqlalchemy import exc, and_
from app import app, db
from app.models_mod import target, exttargetaccess
from . import keys
from subprocess import Popen, PIPE
import ast, shlex, subprocess
from datetime import datetime, timedelta
import config

from .. import utilities as utils

def try_connection(t):
    """Open an SSH connection to this target. Return (exit code of ssh,
       command)"""
    # Need to trick ssh: we don't want to check fingerprints
    # neither to interfer with the local fingerprints file
    # No shell: target fields are never interpreted on the bastion
    sshargs = ["ssh", "-p" + str(t.port or 22)] + \
              shlex.split(t.sshoptions or "") + keys.identity_options(t) + \
              ["-o", "PasswordAuthentication=no",
               "-o", "UserKnownHostsFile=/dev/null",
               "-o", "StrictHostKeyChecking=no",
               "-o", "ConnectTimeout=10",
               "--", (t.login or "root") + "@" + t.hostname, "echo OK"]
    return subprocess.call(sshargs, stdin=subprocess.DEVNULL,
                           stdout=subprocess.DEVNULL), \
           " ".join(shlex.quote(a) for a in sshargs)


@app.route("/internal/target/port/<name>")
def target_port(name):
    """Return port related to a target"""
    # Check for required fields
    if not name:
        return utils.response("ERROR: The name is required ", 417)

    target_data = target.Target.query.filter_by(name=name).first()

    if target_data is None:
        return utils.response('ERROR: No target with the name "' + name + \
                              '" in the database.', 417)

    port = target_data.port

    # If there is no port declared, we assume it's 22
    if port is None:
        app.logger.warning("No port set on " + name + ", 22 is used")
        port = "22"
    else:
        port = str(port).replace(" ","")
    
    return utils.response(port, 200)


@app.route("/internal/target/login/<name>")
def target_login(name):
    """Return login related to a target"""
    # Check for required fields
    if not name:
        return utils.response("ERROR: The name is required ", 417)

    target_data = target.Target.query.filter_by(name=name).first()

    if target_data is None:
        return utils.response('ERROR: No target with the name "' + name + \
                              '" in the database.', 417)

    login = target_data.login

    # If there is no user declared, we assume it's root
    if login is None:
        app.logger.warning("No login set on " + name + ", root is used")
        login = "root"
    else:
        login = str(login).replace(" ","")
    
    return utils.response(login, 200)


@app.route("/internal/target/sshoptions/<name>")
def target_options(name):
    """Return options related to a target"""
    # Check for required fields
    if not name:
        return utils.response("ERROR: The name is required ", 417)

    target_data = target.Target.query.filter_by(name=name).first()

    if target_data is None:
        return utils.response('ERROR: No target with the name "' + name + \
                              '" in the database.', 417)

    options = str(target_data.sshoptions)
    if keys.is_local():
        # Its own key, if it has one
        options = " ".join(keys.identity_options(target_data) + [options])
    return utils.response(options, 200)


@app.route("/internal/target/lastlog/<name>")
def target_lastlog(name):
    """Return the 500 last logs as json"""
    #TODO pagination for ajax call on all logs
    t = utils.get_target(name)
    if not t:
        return "{}"
    return t.get_lastlog()


@app.route("/internal/exttargetaccess/open/<ip>/<targetname>/<username>")
def extgetaccess(ip, targetname, username):
    """Create an external request to open a connection to a target"""

    t = utils.get_target(targetname)
    if not t:
        msg = 'ERROR: No target "' + targetname + '" in the database '
        app.logger.error(msg)
        return utils.response(msg, 417)
    u = utils.get_user(username)
    if not u or t.id not in u.accessible_target_map():
        return utils.response("ERROR: no access to this target", 403)
    if u.closed():
        return utils.response("ERROR: " + u.closed(), 403)
    if t.is_rdp():
        # Through PaSSHport only: second factor, recording
        return utils.response("ERROR: " + targetname +
                              " is a remote desktop", 403)

    #Date to stop access:
    startdate = datetime.now()
    stopdate  = startdate + timedelta(hours=int(t.show_sessionduration())/60)
    ends = (u.closes_at(), u.accessible_target_map()[t.id]["expires_at"])
    stopdate  = min([stopdate] + [e for e in ends if e])
    formatedstop = format(stopdate, '%Y%m%dT%H%M')
    
    #Call the external script
    process = Popen([config.OPEN_ACCESS_PATH, 
                    t.show_targettype(),
                    formatedstop,                    
                    ip,
                    t.show_hostname(),
                    str(t.show_port()),
                    username,
                    t.show_name()], stdout=PIPE)

    (output, err) = process.communicate()
    exit_code = process.wait()
    
    if exit_code != 0:
        app.logger.error('External script return ' + str(exit_code))
        app.logger.error('Output message was' + str(output))
        return utils.response('ERROR: external script return ' + \
                               str(exit_code), 500)

    if output:
        # Transform the ouput on Dict
        try:
            # literal_eval: the output is data, never code
            output = ast.literal_eval(output.decode())
        except:
            app.logger.error("Error on openaccess return: " + str(output))
            return utils.response('Openaccess script is broken', 400)

        if output["execution_status"] != "OK":
            app.logger.error("Error on openaccess return: " + str(output))
            return utils.response('ERROR: target seems unreachable.',
                                   200)

        # Create a exttarget object to log the connection
        ta = exttargetaccess.Exttargetaccess(
            startdate = startdate,
            stopdate = stopdate,
            userip = ip,
            proxy_ip = output["proxy_ip"],
            proxy_pid = output["pid"],
            proxy_port = output["proxy_port"])
        ta.addtarget(t)
        ta.adduser(u)

        db.session.add(ta)

        # Try to add the targetaccess on the database
        try:
            db.session.commit()
        except exc.SQLAlchemyError as e:
            app.logger.error('ERROR registering connection demand: ' + \
                             'exttargetaccess "' + str(output) + '" -> ' +
                             str(e))

        # Create the output to print
        response = "Connect via " + output["proxy_ip"] + " on  port " + \
                   output["proxy_port"] + " until " + \
                   format(stopdate, '%H:%M')
    else:
        return utils.response("Openaccess script is broken", 400)

    app.logger.info(response)
    return utils.response(response, 200)


@app.route("/internal/exttargetaccess/closebyname/<targetname>/<username>")
def extcloseaccessbyname(targetname, username):
    """Close a connection determined by target name and user name"""
    # Determine associated pid
    et = exttargetaccess.Exttargetaccess
    pidlist = et.query.filter(and_(et.target.any(name = targetname), 
                                   et.user.any(name = username),
                                   et.proxy_pid != 0))

    if not pidlist:
        return utils.response("Error: this connection is not registered", 400)
    return extcloseaccess(pidlist[0].proxy_pid, pidlist[0])


def extcloseaccess(pid, extaccess):
    """Close a connection determined by the PID"""
    #Call the external script
    process = Popen([config.OPEN_ACCESS_PATH, 
                    "db-close",
                    str(pid)], stdout=PIPE)

    (output, err) = process.communicate()
    exit_code = process.wait()
    
    if exit_code != 0:
        app.logger.error('External script return ' + str(exit_code))
        app.logger.error('Output message was' + str(output))
        return utils.response('ERROR: external script return ' + \
                               str(exit_code), 500)

    if output:
        # Transform the ouput on Dict
        try:
            # literal_eval: the output is data, never code
            output = ast.literal_eval(output.decode())
        except:
            app.logger.error("Error on openaccess return: " + str(output))
            return utils.response('Openaccess script is broken', 400)

        if output["execution_status"] != "OK":
            app.logger.error("Error on openaccess return: " + str(output))
            return utils.response('ERROR: connection can not be closed.',
                                   200)

    # Set the exttargetaccess proxy_pid to 0
    extaccess.set_proxy_pid(0)

    try:
        db.session.commit()
    except exc.SQLAlchemyError as e:
        return utils.response('ERROR:  impossible to change the pid ' + \
                    'on extarget with pid: "' + pid + '" -> ' + str(e), 409)

    response = "Connection closed. Click to reopen."
    return utils.response(response, 200)


@app.route("/internal/target/changepassword/<targetname>")
def changetargetpassword(targetname):
    """Change the password for the target if and only if the target
    is defined with automatic root password change option"""
    
    t = target.Target.query.filter_by(name=targetname).first()
    if t is None:
        return utils.response('ERROR: No target with the name "' + \
                               targetname + '" in the database.', 417)

    t.changepass(format(datetime.now(), '%Y%m%dT%H%M'))

    return utils.response("Automatic password change routine done on: " + \
                               targetname, 200)
