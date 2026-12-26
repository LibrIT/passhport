#-*-coding:Utf-8 -*-

"""Contains functions which make requests to the passhportd server"""
import sys, locale, requests, ast, html, json, re
from datetime import datetime, timedelta
from flask import jsonify
from app import app
import config


def safe_list(text):
    """Parse a passhportd answer (JSON or Python literal), never as code"""
    try:
        return json.loads(text, strict=False)
    except ValueError:
        return ast.literal_eval(text)


def escape(value):
    """Escape a value for HTML and for the hand made JSON of datatables"""
    if isinstance(value, dict):
        return {k: escape(v) for k, v in value.items()}
    if isinstance(value, list):
        return [escape(v) for v in value]
    if isinstance(value, str):
        value = html.escape(value, quote=True).replace("\\", "&#92;")
        return re.sub(r"[\x00-\x1f]", " ", value)
    return value

def get(path, errors = False):
    """Send the GET request to the passhport server and print a result. None
       if it is refused, or the message of passhportd if errors is True."""
    url = config.url_passhportd + path
    app.logger.info("==> Connection to passhportd: " + url)
    try:
        r = requests.get(url, verify=config.certificate_path)
    except requests.RequestException as e:
        app.logger.error("ERROR connecting to PaSSHportd")
        app.logger.error(e)
    else:
        if r.status_code == requests.codes.ok or errors:
            return r.text
    
    return None


def post(path, data, author = None, errors = False):
    """Send the POST request to the server and print a result. None if it is
       refused, or the message of passhportd if errors is True."""
    url = config.url_passhportd + path
    app.logger.info("Connection to passhportd: " + url)

    # Add request author on data
    if author:
        data = data.copy()
        data["author"] = author


    try:
        r = requests.post(url, data = data, verify=config.certificate_path)
    except requests.exceptions.Timeout:
        app.logger.error("ERROR: Connection timed out." + \
                                            "Check your configuration.")
    except requests.exceptions.ConnectionError as e:
        app.logger.error("ERROR: Connection error. " + \
                                  "Check your configuration.\n" + str(e))
    except requests.exceptions.TooManyRedirects:
        app.logger.error("ERROR: Too many redirects.")
    except requests.exceptions.RequestException as e:
        app.logger.error("Error: " + str(e))
    else:
        if r.status_code == requests.codes.ok:
            return r.text
        else:
            app.logger.error(r.text)
            if errors:
                return r.text

    return None


def stream(path):
    """GET of a file, not loaded in memory. None if it is refused"""
    try:
        r = requests.get(config.url_passhportd + path, stream=True,
                         verify=config.certificate_path)
    except requests.RequestException as e:
        app.logger.error("ERROR connecting to PaSSHportd: " + str(e))
        return None
    if r.status_code != requests.codes.ok:
        r.close()
        return None
    return r


def proxypost(path, data):
    """Return a streaming object"""
    url = config.url_passhportd + path
    print("==> Connection to passhportd via stream: " + url)
    return requests.post(url, data = data, stream = True, verify=config.certificate_path)


def check_list(api_resp, escaped=True):
    """Check if the list is really a list or None and do a proper json.
       Values are HTML escaped (they are put in pages as HTML), except with
       escaped=False (forms: Jinja escapes them)"""
    if api_resp:
        # passhportd return a json: parsed, never evaluated as code
        data = safe_list(str(api_resp))
        return escape(data) if escaped else data
    else:
        return None


def get_dict(element):
    """Return a list of existing element"""
    return check_list(get("api/" + element + "/list"))

def get_names_dict(element):
    """Return a list of existing elements names"""
    elements=check_list(get("api/" + element + "/list"))
    if elements and element == "user":
        return str([e["email"] for e in elements])
    return "[]"


def get_specific_dict(element, name):
    """Return a list of existing element accessible by name"""
    return check_list(get("api/" + element + "/list/" + name))


def get_attached(element, attached, name):
    """Return a list of attached user/target/targetgroup/usergroup"""
    return check_list(get("api/" + element + "/" + attached + "/" + name))


def get_element(element, name):
    """Return an element details"""
    # Used to fill the forms: Jinja escapes the values
    return check_list(get("api/" + element + "/show/" + name), escaped=False)


def addrmelt(obj, elt, operation, data, author = None):
    """Remove or add an element from an object on passhportd via API""" 
    return post(obj + "/" + operation + elt, data, author, errors=True)


def listeltlink(element, data):
    """Return a list of html links in str format created from data"""
    output = ""
    if not data:
        return "None"
    
    for obj in data[1:-1].replace("', ",",").replace("'","").split(","):
        # Names are user data: escaped before being put in HTML
        obj = escape(obj)
        link = "/edit/" + element + "/" + obj
        output = output + htmllink(link, obj) + ", "

    output = output[:-2]
    return output


def get_dashboard(path):
    """Return the figures of the home page (admin or user/<name>), None if
       passhportd doesn't answer. Not escaped: Jinja does it."""
    try:
        return json.loads(get("api/dashboard/" + path))
    except (ValueError, TypeError):
        return None


def get_effective_access(username):
    """Return the html list of the targets a user can access now, with the
       effective expiration (merged over every access path)"""
    try:
        r = json.loads(get("api/user/access/" + username))
    except (ValueError, TypeError):
        return "None"
    if not isinstance(r, type([])) or not r:
        return "None"
    lines = []
    for entry in r:
        name = escape(entry.get("Name", ""))
        lines.append(htmllink("/edit/target/" + name, name) + " " +
                     htmlexpires(entry.get("Expires"), False))
    return "<br>".join(lines)


### Datatables formatting ###
def htmllink(link, text):
    """Return a html formatted link"""
    return "<a href=\'" + link + "\'>" + text + "</a>"


def htmldelbutton(obj1, obj2):
    """Return html code for  delete button of obj1 from obj2"""
    return "<button id='deleteclose' type='button' " + \
           "class='deleteclose btn btn-block btn-danger' data-toggle=" + \
           "'tooltip' title='Remove " + obj1 + " from this " + obj2 +\
           "'>\\n" + \
           "<span id='butdelspan'>&times;</span>\\n" + \
           "</button>"


def htmlaskbutton(targetname, data):
    """Return html code for access ask button"""
    msg = "Click here to open a temporary access to this target"
    tooltip = "Create a temporary access for this computer"
    butclass = "btn-primary"
    if data:
        if targetname in data:
            msg = "Connect via " + data[targetname]["proxy_ip"] + \
                  " on port " + data[targetname]["proxy_port"] + \
                  " until " + data[targetname]["enddate"] 
            tooltip = "Close this connection"
            butclass = "btn-success"

    return "<button id='accessask' type='button' " + \
           "class='accessask btn btn-block " + butclass + "' data-toggle=" + \
           "'tooltip' title='"+ tooltip + "'" + \
           "'>\\n" + msg + "\\n" + \
           "</button>"


def htmldbcloseaccess(targetname, data, ishidden=True):
    """Return html code for closing opened access"""
    msg = "X"
    hidden = ""
    buttondef = "button id='accessclose' type='button' " + \
                "class='accessclose btn btn-block btn-danger' data-toggle=" + \
                "'tooltip' title='Close this access'"
    #TODO put this in a css
    if ishidden:
        hidden = " style='visibility: hidden'"
    if data:
        if targetname in data:
            return "<" + buttondef + ">\\n" + msg + "\\n" + \
                  "</button>"

    return "<" + buttondef + hidden + ">\\n" + msg + "\\n" + \
           "</button>"


def htmlclosebutton(targetname):
    """Return html code for closing opened access"""
    msg = "X"
    return "<button id='accessclose' type='button' " + \
           "class='accessclose btn btn-block btn-error' data-toggle=" + \
           "'tooltip' title='Close this access" + \
           "'>\\n" + msg + "\\n" + \
           "</button>"


def get_attached_datatable(element, attached, name, editable=False):
    """Return a list of attached user/target/targetgroup/usergroup"""
    tocall = "get_attached" + attached + "_datatable"
    if attached in ("users", "usergroups"):
        return getattr(sys.modules[__name__], tocall)(element, name,
                                                      editable)
    return getattr(sys.modules[__name__], tocall)(element , name)


# Access relations with an expiration date (target and targetgroup members)
EXPIRABLE = ("target", "targetgroup")
EXPIRES_FORMAT = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}$")
# An access expiring within this delay is highlighted
EXPIRES_SOON = timedelta(hours=24)


def htmlexpires(expires, editable, now=None):
    """Return the html of an expiration cell: date (red when expired,
       orange when soon) or Unlimited, and the edit button"""
    expires = (expires or "").strip()
    if expires and not EXPIRES_FORMAT.match(expires):
        expires = "" # never put an unexpected value in the page
    if expires:
        now = now or datetime.now()
        date = datetime.strptime(expires, "%Y-%m-%dT%H:%M:%S")
        text = date.strftime("%Y-%m-%d %H:%M")
        if date <= now:
            html = "<span class='badge badge-danger'>" + text + \
                   " (expired)</span>"
        elif date - now <= EXPIRES_SOON:
            html = "<span class='badge badge-warning'>" + text + "</span>"
        else:
            html = "<span>" + text + "</span>"
    else:
        html = "<span class='text-muted'>Unlimited</span>"
    # data-expires is also read by the remove/undo buttons
    html = "<span class='expires' data-expires='" + expires + "'>" + \
           html + "</span>"
    if editable:
        html = html + " <button type='button' class='editexpires btn " + \
               "btn-sm btn-outline-secondary' data-toggle='tooltip' " + \
               "title='Change the expiration'>&#9998;</button>"
    return html


def get_users_datatable():
    """Return a list compatible with datatable"""
    output = "{\"data\":[]}"
    r = get_dict("user")
    if r:
        output = '{"data":['
        for data in r:
            output = output + "\n["
            output = output + "\"" + \
                 htmllink("/edit/user/" + data["email"], data["email"]) + "\","
            output = output + "\""+ data["sshkeyhash"] + "\","
            output = output + "\""+ data["comment"] + "\""
            output = output + "],"
        output = output[:-1] + "]}"""

    return output


def get_users_select2():
    """Return a list compatible with select2"""
    output = "{\"results\":[]}"
    r = get_dict("user")
    if r:
        output = '{"results":['
        i = 1
        for data in r:
            output = output + "\n{"
            output = output + "\"id\": \"" + str(i) + "\",\n"
            output = output + "\"text\": \"" + data["email"] + "\"\n"
            output = output + "},\n"
            i = i + 1
        output = output[:-2] + "],\n"
        output = output + "\"pagination\": {\"more\": false}\n}"""

    return output


def get_player_datatable(name=None):
    """Return the list of the players accessible to the user "name" #jcd"""
    output = "{\"data\":[]}"
    if not name:
        return output

    # List all the players the user can access
    r =  get("user/access/" + name)
    print(r)
    if not r or len(r) == 0:
        return output
    players = [p for p in escape(safe_list(r)) if p[:3] == "jcd"]

    # List all the targets
    r = get_dict("target")
    if not r or len(r) == 0:
        return output
    
    output = '{"data":['
    # Get the players details by comparing the lists
    for target in r:
        if target["Name"] in players:
            output = output + "\n["
            output = output + "\"" + \
                 htmllink("/show/player/" + target["Name"], 
                          target["Name"]) + "\","
            output = output + "\""+ target["Comment"] + "\""
            output = output + "],"
    output = output[:-1] + "]}"
    return output


def get_targets_datatable():
    """Return a list compatible with datatable"""
    output = "{\"data\":[]}"
    r = get_dict("target")
    if r:
        output = '{"data":['
        for data in r:
            output = output + "\n["
            output = output + "\"" + \
                 htmllink("/edit/target/" + data["Name"], data["Name"]) + "\","
            output = output + "\""+ data["Hostname"] + "\","
            output = output + "\""+ data["Target type"] + "\","
            if data["Target type"] != "ssh":
                output = output + "\"-\","
            else:
                output = output + "\""+ data["Login"] + "\","
            output = output + "\""+ data["Port"] + "\","
            output = output + "\""+ data["Comment"] + "\""
            output = output + "],"
        output = output[:-1] + "]}"

    return output


def loglink(element, name):
    """Link to a user or a target of the connection log, only the name once
       it is deleted"""
    if name == "None" or name.endswith(" (deleted)"):
        return str(escape(name))
    return htmllink("/edit/" + element + "/" + name, name)


def get_target_lastconnections_datatable(name, replay=False):
    """Return a list of logfile compatible with datatable. replay: links to
       the sessions instead of the names of the files"""
    output = '{"data":[ '
    r = check_list(get("target/lastlog/" + name))
    if not r or r == []:
        return '{"data": ""}'

    for data in r:
        output = output + "\n["
        output = output + "\""+ dateisotohuman(r[data]["Start date"]) + "\","
        if r[data]["End date"] != "Connected":
            output = output + "\""+ dateisotohuman(r[data]["End date"]) + "\","
        else:
            output = output + "\"Still connected\","
        output = output + "\"" + \
                loglink("user", r[data]["User"]) + "\","
        logfile = r[data]["Logfile"]
        if replay and logfile and r[data].get("ID"):
            logfile = htmllink("/sessions/" + str(r[data]["ID"]), "Replay")
        output = output + "\""+ logfile + "\""
        output = output + "],"
    output = output[:-1] + "]}"

    return output


def get_accesstargets_datatable(name):
    """Return a list compatible with datatable"""
    output = '{"data":['
    r = get_specific_dict("accesstarget", name)
    if r == []:
        return '{"data": ""}'

    for data in r:
        output = output + "\n["
        output = output + "\"" + \
                 htmllink("/edit/target/" + data["Name"], data["Name"]) + "\","
        output = output + "\""+ data["Hostname"] + "\","
        output = output + "\""+ data["Lastconnection"] + "\""
        output = output + "],"
    output = output[:-1] + "]}"
    
    return output


def get_usergroups_datatable():
    """Return a list compatible with datatable"""
    output = "{\"data\":[]}"
    r = get_dict("usergroup")
    if r:
        output = '{"data":['
        for data in r:
            output = output + "\n["
            output = output + "\"" + \
                     htmllink("/edit/usergroup/" + data["Name"], data["Name"]) + "\","
            output = output + "\""+ data["Comment"] + "\""
            output = output + "],"
        output = output[:-1] + "]}"
    

    return output


def get_targetgroups_datatable():
    """Return a list compatible with datatable"""
    output = "{\"data\":[]}"
    r = get_dict("targetgroup")
    if r:
        output = '{"data":['
        for data in r:
            output = output + "\n["
            output = output + "\"" + \
                     htmllink("/edit/targetgroup/" + data["Name"], data["Name"]) + "\","
            output = output + "\""+ data["Comment"] + "\""
            output = output + "],"
        output = output[:-1] + "]}"

    return output


def get_attachedmanager_datatable(element, name):
    """Return a attached list compatible with datatable"""
    output = "{\"data\":[]}"
    r = get_attached(element, "manager", name)
    if r:
        output = '{"data":['
        for data in r:
            output = output + "\n["
            output = output + "\"" + \
                     htmllink("/edit/user/" + data["Name"], data["Name"]) + "\","
            output = output + "\""+ data["Comment"] + "\","
            output = output + "\""+ htmldelbutton("user", "target") + "\""
            output = output + "],"
        output = output[:-1] + "]}"""

    return output


def get_attachedusers_datatable(element, name, editable=False):
    """Return a attached list compatible with datatable"""
    output = "{\"data\":[]}"
    r = get_attached(element, "user", name)
    if r:
        output = '{"data":['
        for data in r:
            output = output + "\n["
            output = output + "\"" + \
                     htmllink("/edit/user/" + data["Name"], data["Name"]) + "\","
            output = output + "\""+ data["Comment"] + "\","
            if element in EXPIRABLE:
                output = output + "\"" + \
                         htmlexpires(data.get("Expires"), editable) + "\","
            output = output + "\""+ htmldelbutton("user", "target") + "\""
            output = output + "],"
        output = output[:-1] + "]}"""

    return output


def get_attachedusergroups_datatable(element, name, editable=False):
    """Return a attached usergroup list compatible with datatable"""
    output = "{\"data\":[]}"
    r = get_attached(element , "usergroup", name)
    if r:
        output = '{"data":['
        for data in r:
            output = output + "\n["
            output = output + "\"" + \
                     htmllink("/edit/usergroup/" + \
                     data["Name"], data["Name"]) + "\","
            output = output + "\""+ data["Comment"] + "\","
            if element in EXPIRABLE:
                output = output + "\"" + \
                         htmlexpires(data.get("Expires"), editable) + "\","
            output = output + "\""+ htmldelbutton("usergroup", "target") + "\""
            output = output + "],"
        output = output[:-1] + "]}"""

    return output


def get_attachedtargets_datatable(element, name):
    """Return a attached target list compatible with datatable"""
    output = "{\"data\":[]}"
    r = get_attached(element , "target", name)
    if r:
        output = '{"data":['
        for data in r:
            output = output + "\n["
            output = output + "\"" + \
                     htmllink("/edit/target/" + \
                     data["Name"], data["Name"]) + "\","
            output = output + "\""+ data["Comment"] + "\","
            output = output + "\""+ htmldelbutton("target", "target") + "\""
            output = output + "],"
        output = output[:-1] + "]}"""

    return output


def get_attachedtargetgroups_datatable(element, name):
    """Return a attached targetgroup list compatible with datatable"""
    output = "{\"data\":[]}"
    r = get_attached(element , "targetgroup", name)
    if r:
        output = '{"data":['
        for data in r:
            output = output + "\n["
            output = output + "\"" + \
                     htmllink("/edit/targetgroup/" + \
                     data["Name"], data["Name"]) + "\","
            output = output + "\""+ data["Comment"] + "\","
            output = output + "\""+ \
                     htmldelbutton("targetgroup", "target") + "\""
            output = output + "],"
        output = output[:-1] + "]}"""

    return output


def get_current_ssh_connections():
    """Return a datatable compatible list of current ssh connections"""
    output = "{\"data\":[]}"
    r = check_list(get("connection/ssh/current"))
    if r:
        output = '{"data":['
        for data in r:
            output = output + "\n["
            output = output + "\"" + data["Date"] + "\","
            output = output + "\"" + loglink("user", data["Email"]) + "\","
            output = output + "\"" + \
                     loglink("target", data["Target"]) + "\","
            output = output + "\"" + data["PID"] + "\","
            output = output + "\""+ htmldelbutton("user", "ssh connection") + "\""
            output = output + "],"
        output = output[:-1] + "]}"""

    return output


def get_current_db_connections():
    """Return a datatable compatible list of current db connections"""
    output = "{\"data\":[]}"
    r = check_list(get("connection/db/current"))
    if r:
        output = '{"data":['
        for data in r:
            output = output + "\n["
            output = output + "\"" + data["Date"] + "\","
            output = output + "\"" + \
                     htmllink("/edit/user/" + data["Email"], 
                                         data["Email"]) + "\","
            output = output + "\"" + \
                     htmllink("/edit/target/" + \
                     data["Target"], data["Target"]) + "\","
            output = output + "\"" + data["PID"] + "\","
            output = output + "\""+ htmldbcloseaccess("user",
                                         "db connection", False) + "\""
            output = output + "],"
        output = output[:-1] + "]}"""

    return output


def get_accessible_database_datatable(user):
    """Return a datatable compatible list of current user accessible DB"""
    output = "{\"data\":[]}"
    r = check_list(get("api/target/list/" + user))
    useraccess = check_list(get("api/target/openedaccess/" + user))
    if r:
        output = '{"data":['
        for data in r:
            output = output + "\n["
            output = output + "\"" + \
                 htmllink("/edit/target/" + data["Name"], data["Name"]) + "\","
            output = output + "\""+ data["Hostname"] + "\","
            output = output + "\""+ data["Target type"] + "\","
            output = output + "\"" + htmlaskbutton(data["Name"], useraccess) + "\","
            output = output + "\"" + \
                 htmldbcloseaccess(data["Name"], useraccess) + "\""
            output = output + "],"
        output = output[:-1] + "]}"

    return output


def get_password_datatable(targetname):
    """Return a datatable compatible list of target passwords"""
    output = "{\"data\":[]}"
    r = check_list(get("target/getpassword/" + targetname))
    if r:
        output = '{"data":['
        for data in r:
            output = output + "\n["
            output = output + "\"" + dateisotohuman(data["date"]) + "\","
            output = output + "\"" + data["password"] + "\""
            output = output + "],"
        output = output[:-1] + "]}"""

    return output

def dateisotohuman(d):
    """Takes a datein ISO format like 20180225T145522 and return it
    in human readable format"""
    return  d[0:4] + "-" + d[4:6] + "-" + d[6:8] + " at " + d[9:11] + ":" + d[11:13] + ":" + d[13:15]

