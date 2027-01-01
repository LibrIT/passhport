# -*-coding:Utf-8 -*-
import psutil
import shlex
import subprocess
import os
import config
from datetime import datetime
from datetime import timedelta
from datetime import date
from sqlalchemy import exc
from app import app
from app import db
from .views_mod import user
from .views_mod import target
from .views_mod.target import keys as target_keys
from .views_mod.target import target as target_views
from .views_mod import logentry
from .views_mod import apitoken
from .views_mod import mfa
from .views_mod import dashboard
from .views_mod import overview
from .views_mod import keyage
from .views_mod import sessions
from .views_mod import accesses
from .views_mod import audit
from .views_mod import filecopy
from .views_mod import rdp
from .views_mod import news
from .views_mod import menu
from .views_mod import v1
from .views_mod.user import directory
from .views_mod import utils
from .models_mod import logentry
from .models_mod import user
from .models_mod import target
from .models_mod import exttargetaccess
from .models import User_Log, Target_Log
from flask import request
from flask import  Response
from tabulate import tabulate

def reduce_daily_list(dailylist):
    """Reduce a daily list.

    If two or more consecutive entries have the same user or the same target, then replace those entries
    with a single one with 'Multiple sessions' written instead of the command.
    """
    
    if not dailylist:
        return []
    # Initialize the first entry with a count of 1
    reducedlist = [dailylist[0] + [1]]
    for i in range(0, len(dailylist) -1):
        # Case where the user ([2]) or the target ([3]) of the next entry are different than the ones in the current entry
        if (dailylist[i][2] != dailylist[i + 1][2]) or (dailylist[i][3] != dailylist[i + 1][3]):
            reducedlist[-1][1] = dailylist[i][1]
            reducedlist.append(dailylist[i+1] + [1])
        # Case where the user ([2]) or the target ([3]) of the next entry are the same than the ones in the current entry
        else:
            # Change the command entry to 'Multiple sessions'
            reducedlist[-1][5] = 'Multiple sessions'
            reducedlist[-1][6] += 1
    return reducedlist

@app.route("/")
def imalive():
    return """passhportd is running, gratz!\n"""

#########################
#### EMAIL REPORTING ####
@app.route("/internal/reporting/daily")
def dailyreport():
    """Return text containing previous day connections"""
    # 1. Define yesterday date at midnight.
    yesterday = date.today() - timedelta(1)
    yesterday = yesterday.strftime('%Y%m%d') + "T000000"

    # 2. Select logs entries from yesterday
    query = logentry.Logentry.query.filter(
            logentry.Logentry.connectiondate >= yesterday).all()


    # 3. Format the output
    headers = ["Start", "End", "User name", "Target name", "Target hostname", "Command", "Sessions"] #[SESSION]

    # First we create an ordonned list with the 5 columns
    olist=[]
    for row in query:
        olist.append([row.connectiondate[9:11] + ":" + \
                      row.connectiondate[11:13], # Start date
                      row.show_endsessiondate()[9:11] + ":" + \
                      row.show_endsessiondate()[11:13], # End date
                      row.show_username(), # User name
                      row.show_targetname(), # Target name
                      row.show_targethostname(), #Target hostname
                      row.connectioncmd]) # Command

    reducedlist = reduce_daily_list(olist)

    # Tabulate construct the table from this list
    output = tabulate(reducedlist, headers = headers, tablefmt="html")
    # Add some decorations
    output = '<!DOCTYPE HTML PUBLIC "-//W3C//DTD HTML 4.0 Transitional//EN">' + \
             '<html>' +  \
             '<head>' + \
             '<meta http-equiv=3D"Content-Type" content="text/html; charset=3Diso-8859-1">' + \
             '<style>table, th, td { border: 1px solid black; border-collapse: collapse; }\n' + \
             'th, td { padding: 5px; } </style>' + \
             '</head>' + \
             '<body>' + \
             '<center>' + \
             '<h1>PaSSHport Daily report</h1>' + output + \
             '</center>' + \
             '</body>' + \
             '</html>' 
    return output


@app.route("/internal/reporting/weekly/<weeksnb>")
def weeklyreport(weeksnb="4"):
    """Return text containing unused servers and unused accounts"""
    weeks = int(weeksnb) if weeksnb.isascii() and weeksnb.isdigit() else 4

    def unused(model, link, column):
        """[(name, days since the last connection, None: never)]"""
        last, now = logentry.connection_dates(link, column), datetime.now()
        return [(name, (now - datetime.strptime(
                    last[number], "%Y%m%dT%H%M%S")).days
                 if last.get(number) else None)
                for number, name in db.session.query(
                    model.id, model.name).order_by(model.name)]

    def lines(found, days):
        return "".join(name + " -> " + str(since // 7) + "\n"
                       for name, since in found
                       if since is not None and since >= days)

    def never(found):
        return ", ".join(n for n, since in found if since is None) + "\n"

    users = unused(user.User, User_Log, User_Log.user_id)
    targets = unused(target.Target, Target_Log, Target_Log.target_id)
    return "These users haven't used their account for weeks:\n" + \
           "Username\tWeeks since the last connection\n" + \
           lines(users, 8) + \
           "\nThese accounts have never been used:\n" + never(users) + \
           "\nNobody has connected to these targets for weeks:\n" + \
           "Target\tWeeks since the last connection\n" + \
           lines(targets, weeks * 7) + \
           "\nThese targets have never been used through PaSSHport:\n" + \
           never(targets)


def hours_minutes(td):
    """Takes timedelta object and express it in hours/min"""
    minutes = str((td.seconds//60)%60)
    if len(minutes) == 1:
        minutes = "0" + minutes

    return str((td.days * 24) + (td.seconds//3600)) + "h" + \
           minutes + "min"

########################################
#### Current connections management ####
@app.route("/internal/connection/ssh/current")
def currentsshconnections():
    """Return a json presenting the current ssh connections associated 
       to their PID"""
    # Sessions whose end was never received (scp -O, lost connection,
    # missing tool...) would stay "live" forever
    close_orphan_sessions()
    lentries = logentry.Logentry.query.filter(db.and_(
               logentry.Logentry.endsessiondate == None,
               # still open once their user or their target is deleted
               db.or_(logentry.Logentry.target != None,
                      logentry.Logentry.deleted_target != None),
               db.or_(logentry.Logentry.user != None,
                      logentry.Logentry.deleted_user != None))).all()

    if not lentries:
        return "[]"

    output = "[ "

    for entry in lentries:
        cdate = datetime.strptime(entry.connectiondate,
                                             '%Y%m%dT%H%M%S')
        duration = datetime.now() - cdate
        output = output + \
                '{"Email" : "' + \
                 entry.show_username() + '",' + \
                 '"Target" : "' + \
                 entry.show_targetname() + '",' + \
                 '"PID" : "' + str(entry.pid) + '",' + \
                 '"Date" : "' + hours_minutes(duration) + '"},'
                             
    return output[:-1] + "]"


@app.route("/internal/connection/db/current")
def currentdbconnections():
    """Return a json presenting the current database connections associated 
       to their PID"""
    now = datetime.now()
    access = exttargetaccess.Exttargetaccess.query.filter(db.and_(
               exttargetaccess.Exttargetaccess.stopdate >= str(now),
               exttargetaccess.Exttargetaccess.proxy_pid != 0 )).all()

    if not access:
        return "[]"

    output = "[ "

    for entry in access:
        duration = now - datetime.fromisoformat(entry.startdate)
        output = output + \
                '{"Email" : "' + \
                 entry.show_username() + '",' + \
                 '"Target" : "' + \
                 entry.show_targetname() + '",' + \
                 '"PID" : "' + str(entry.proxy_pid) + '",' + \
                 '"Date" : "' + hours_minutes(duration) + '"},'
                             
    return output[:-1] + "]"


@app.route("/internal/connection/ssh/current/killbiglog")
def currecntsshconnectionskillbiglog():
    """Kill the actives sessions whith log files too big"""
    # Request to check only the connections on this node
    lentries = logentry.Logentry.query.filter(db.and_(
               logentry.Logentry.endsessiondate == None,
               logentry.Logentry.target != None,
               logentry.Logentry.logfilename.like(
                                    config.NODE_NAME + '-%'),
               logentry.Logentry.connectioncmd.like('%ssh%'),
               logentry.Logentry.connectioncmd.notlike('rdp %'),
	           logentry.Logentry.user != None)).all()

    killedpid = ""
    confmaxsize = int(config.MAXLOGSIZE)*1024*1024

    if lentries:
        for entry in lentries:
            maxsize = confmaxsize
            # First we check if the user has a specific file size
            specsize = entry.user[0].show_logfilesize()
            if str(specsize) != "0": # 0 means unlimited (text in database)
                if specsize != "Default":
                    maxsize = int(specsize)*1024*1024 # we set the maxsize for this user
                # Now we check this size against the actual file
                try:
                    path = entry.logfilepath + entry.logfilename
                    logsize = os.path.getsize(path)
                    # Direct command: only its beginning is recorded
                    with open(path, "rb") as f:
                        if b'[DIRECT COMMAND="' in f.read(100):
                            continue
                except:
                    logsize = -1
                    print("Warning: File not found:" + entry.logfilename)

                if logsize > maxsize or logsize == -1 :
                    sshdisconnect(entry.pid)
                    killedpid = str(entry.pid) + " " + killedpid

    return "Killed PIDs: " + killedpid


def is_pid_running(pid):
    """Check if the process is still a PaSSHport session: the passhport
       script or the connection script (not a recycled PID of another
       program)"""
    try:
        cmdline = " ".join(psutil.Process(int(pid)).cmdline())
    except psutil.AccessDenied:
        # Exists but not readable (other user, hidepid): never close it
        return True
    except (psutil.Error, ValueError, TypeError):
        return False
    return config.PASSHPORT_PATH in cmdline or \
           "passhport-connect.sh" in cmdline or \
           "/rdp/service.py" in cmdline


def is_another_desktop(entry):
    """Remote desktops: all the processes of the relay look the same. This
       one started after the session: it has only the same number"""
    if not (entry.connectioncmd or "").startswith("rdp "):
        return False
    try:
        date = datetime.strptime(entry.connectiondate, "%Y%m%dT%H%M%S")
        started = psutil.Process(int(entry.pid)).create_time()
    except (psutil.Error, ValueError, TypeError):
        return False
    # fold: the hour which comes twice in autumn
    return started > max(date.timestamp(),
                         date.replace(fold=1).timestamp()) + 2


def session_end_date(entry):
    """End date of a session whose end was not received: last write of its
       log file, else now"""
    try:
        end = datetime.fromtimestamp(os.path.getmtime(
              os.path.join(entry.logfilepath or "", entry.logfilename)))
    except (OSError, TypeError, ValueError):
        end = datetime.now()
    return end.strftime("%Y%m%dT%H%M%S")


def close_orphan_sessions():
    """Close the open sessions of this node whose process is gone. Sessions
       of the other nodes (HA) are never touched. Return the number closed."""
    lentries = logentry.Logentry.query.filter(db.and_(
               logentry.Logentry.endsessiondate == None,
               logentry.Logentry.logfilename.like(
                                   config.NODE_NAME + '-%'))).all()
    closed = 0
    for entry in lentries:
        if entry.pid is not None and (not is_pid_running(entry.pid) or
                                      is_another_desktop(entry)):
            entry.setenddate(session_end_date(entry))
            closed = closed + 1
            app.logger.warning("Orphan connection with PID:" + \
                        str(entry.pid) + ". Now closed in the logentry.")
    if closed:
        try:
            db.session.commit()
        except exc.SQLAlchemyError as e:
            db.session.rollback()
            app.logger.error("Cannot close orphan connections: " + str(e))
            return 0
    return closed


def close_ended_accounts():
    """Close the open sessions of this node whose user can't connect any more:
       an admin may have just changed the end of the account or the hours"""
    for entry in logentry.Logentry.query.filter(db.and_(
                 logentry.Logentry.endsessiondate == None,
                 logentry.Logentry.logfilename.like(
                                   config.NODE_NAME + '-%'))).all():
        name, why = (entry.user[0].name, entry.user[0].closed()) \
            if entry.user else (entry.deleted_user, "deleted")
        if entry.pid is not None and name and why:
            app.logger.warning("Session of " + name + " closed: " + why)
            sshdisconnect(entry.pid)
    # Databases
    for access in exttargetaccess.Exttargetaccess.query.filter(db.and_(
                  exttargetaccess.Exttargetaccess.stopdate >=
                      str(datetime.now()),
                  exttargetaccess.Exttargetaccess.proxy_pid != 0)).all():
        if not access.user or access.user[0].closed():
            app.logger.warning("Access of " + access.show_username() +
                               " to " + access.show_targetname() + " closed")
            target_views.extcloseaccess(access.proxy_pid, access)


@app.route("/internal/connection/ssh/checkandterminate")
def checkandterminatesshsession():
    """Check all the connections and close those without a process runing"""
    close_orphan_sessions()
    directory.check_if_due()
    close_ended_accounts()
    return "Active connections: check done."


@app.route("/internal/connection/ssh/disconnect/<pid>")
def sshdisconnect(pid):
    """Check if the session is well terminated and log infos about the end"""
    # Be sure the session is closed or forceclose
    sshdisconnection(pid)
    # Validate logs
    return endsshsession(pid)


@app.route("/internal/connection/ssh/endsession/<pid>")
def endsshsession(pid):
    """log infos about the end of a session"""
    # modify the associated Logentry to signal the end date
    isodate    = datetime.now().isoformat().replace(":",""). \
                 replace("-","").split('.')[0]
    # taking the last connection with this PID (the most recent)
    lentry = logentry.Logentry.query.filter(db.and_(
             logentry.Logentry.pid == int(pid),
             logentry.Logentry.endsessiondate == None)).order_by(
             # Another node can have a process with the same number
             db.case((logentry.Logentry.logfilename.like(
                      config.NODE_NAME + '-%'), 0), else_=1),
             logentry.Logentry.id.desc()).first()

    if not lentry:
        return "Error: no logentry with this PID"

    lentry.setenddate(isodate)

    try:
        db.session.commit()
    except exc.SQLAlchemyError as e:
        return utils.response('ERROR: PID "' + str(pid) + '" -> ' + str(e), 409)

    return "Done"


def sshdisconnection(pid):
    """Kill the process of an open PaSSHport session (and its children)"""
    # Only PIDs of open sessions of this node: never any process of the
    # passhport user (Apache/WSGI, passhportd...)
    try:
        pid = int(pid)
    except ValueError:
        return "Error: invalid PID"
    entry = logentry.Logentry.query.filter(db.and_(
        logentry.Logentry.pid == pid,
        logentry.Logentry.endsessiondate == None,
        logentry.Logentry.logfilename.like(config.NODE_NAME + '-%'))).order_by(
        logentry.Logentry.id.desc()).first()
    if not entry or is_another_desktop(entry):
        app.logger.warning("Refused to kill PID " + str(pid) + \
                           ": no open session with this PID")
        return "Error: no open session with this PID"
    try:
        parent = psutil.Process(int(pid))
        for child in parent.children(): 
            child.kill()
        parent.kill()

    except Exception as E:
        if type(E) == psutil.NoSuchProcess:
            app.logger.warning("Impossible to kill: no such process with PID " + str(pid))

    return "Done"


########################
#### FILES DOWNLOAD ####
# File names come from passhweb users: they are never given to a shell on the
# bastion, and quoted for the target's shell.
def download_ssh_command(t):
    """Return the ssh argument list to reach the target"""
    return ["ssh", "-oBatchMode=yes", "-oConnectTimeout=15",
            "-oServerAliveInterval=15", "-p" + str(t.show_port())] + \
           target_keys.identity_options(t) + \
           shlex.split(t.show_options()) + \
           ["--", t.show_login() + "@" + t.show_hostname()]


def download_request():
    """Return [target, ssh command, quoted file name] or an error response"""
    targetname = request.form["target"]
    filename = request.form["filename"]

    t = target.Target.query.filter_by(name=targetname).first()
    if t is None:
        return utils.response('ERROR: No target with this name', 417)
    if not filename or "\n" in filename or "\0" in filename:
        return utils.response('ERROR: invalid file name', 417)
    return [t, download_ssh_command(t), shlex.quote(filename)]


@app.route("/internal/prepdownload", methods=["POST"])
def prepdownload():
    """Check if the file is a regular avalaible file before any transfer"""
    req = download_request()
    if not isinstance(req, list):
        return req
    t, command, filename = req

    if not filecopy.take_place():
        return utils.response(filecopy.BUSY, 503)
    try:
        p = subprocess.check_output(command + \
                                    ["test -f " + filename + " && echo 1"],
                                    stdin=subprocess.DEVNULL,
                                    timeout=filecopy.SILENCE)
    except (subprocess.SubprocessError, OSError):
        return utils.response("ERROR: file cannot be found", 404)
    finally:
        filecopy.leave_place()

    if str(p.decode()) != "1\n":
        return utils.response("ERROR: file cannot be found", 404)
    return utils.response("OK", 200)


@app.route("/internal/download", methods=["POST"])
def directdownload():
    """Return a stream containing file from target"""
    req = download_request()
    if not isinstance(req, list):
        return req
    t, command, filename = req

    user = request.form.get("user", "")
    if not filecopy.take_place(user):
        return utils.response(filecopy.BUSY, 503)
    # In the log first: no copy without trace
    res = filecopy.download_session(t, request.form["filename"])
    if res is not True:
        filecopy.leave_place(user)
        return res

    try:
        p = subprocess.Popen(command + ["test -f " + filename +
                                        " && exec cat -- " + filename],
                             stdin=subprocess.DEVNULL,
                             stdout=subprocess.PIPE, bufsize=0)
    except OSError:
        filecopy.leave_place(user)
        return utils.response("ERROR: can't connect", 404)

    try:
        return Response(filecopy.Download(p, user))
    except OSError:
        return utils.response("ERROR: file cannot be found", 404)
