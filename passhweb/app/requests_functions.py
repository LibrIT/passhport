#-*-coding:Utf-8 -*-

"""Contains functions which make requests to the passhportd server"""
import requests, ast, html, json, re
from datetime import datetime, timedelta
from urllib.parse import quote
from app import app
import config
from urllib.parse import unquote
from werkzeug.exceptions import abort


def safe_list(text):
    """Parse a passhportd answer (JSON or Python literal), never as code"""
    try:
        return json.loads(text, strict=False)
    except ValueError:
        return ast.literal_eval(text)


def escape(value):
    """Escape a value for HTML"""
    if isinstance(value, dict):
        return {k: escape(v) for k, v in value.items()}
    if isinstance(value, list):
        return [escape(v) for v in value]
    if isinstance(value, str):
        value = html.escape(value, quote=True).replace("\\", "&#92;")
        return re.sub(r"[\x00-\x1f]", " ", value)
    return value

def address(path):
    """Address of this page of passhportd. What a user typed never leads to
       another page"""
    page = unquote(path.partition("?")[0])
    if {".", ".."} & set(re.split(r"[/\\?#]", page)):
        app.logger.warning("Address refused: " + repr(path))
        abort(400)
    return config.url_passhportd + path


def get(path, errors = False):
    """Send the GET request to the passhport server and print a result. None
       if it is refused, or the message of passhportd if errors is True."""
    url = address(path)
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
    url = address(path)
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
        r = requests.get(address(path), stream=True,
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
    url = address(path)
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
def datatable(rows):
    """Return the lines of a table in the json format of datatables. The cells
       are HTML: values already escaped by check_list"""
    return json.dumps({"data": rows})


def htmllink(link, text):
    """Return a html formatted link"""
    return "<a href=\'" + link + "\'>" + text + "</a>"


def htmldelbutton(obj1, obj2):
    """Return html code for  delete button of obj1 from obj2"""
    return "<button id='deleteclose' type='button' " + \
           "class='deleteclose btn btn-block btn-danger' data-toggle=" + \
           "'tooltip' title='Remove " + obj1 + " from this " + obj2 +\
           "'>\n" + \
           "<span id='butdelspan'>&times;</span>\n" + \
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
           "'>\n" + msg + "\n" + \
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
            return "<" + buttondef + ">\n" + msg + "\n" + \
                  "</button>"

    return "<" + buttondef + hidden + ">\n" + msg + "\n" + \
           "</button>"


# Name in the address of the page: (name for passhportd, kind of element)
ATTACHED = {"users": ("user", "user"), "manager": ("manager", "user"),
            "usergroups": ("usergroup", "usergroup"),
            "targets": ("target", "target"),
            "targetgroups": ("targetgroup", "targetgroup")}


def get_attached_datatable(element, attached, name, editable=False):
    """Return the users/targets/targetgroups/usergroups/managers attached to
       an element"""
    attached, kind = ATTACHED[attached]
    rows = []
    for data in get_attached(element, attached, name) or []:
        row = [htmllink("/edit/" + kind + "/" + data["Name"], data["Name"]),
               data["Comment"]]
        if element in EXPIRABLE and attached in ("user", "usergroup"):
            row.append(htmlexpires(data.get("Expires"), editable))
        rows.append(row + [htmldelbutton(kind, "target")])
    return datatable(rows)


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
    """Return the list of the users"""
    return datatable([[htmllink("/edit/user/" + data["email"], data["email"]),
                       data["sshkeyhash"] or "none (passhweb only)",
                       data["comment"]] for data in get_dict("user") or []])


def htmlconnect(name):
    """Buttons which open a terminal and the files in a new tab (name already
       escaped)"""
    link = "<a class='btn btn-%s btn-xs' target='_blank' rel='noopener' " + \
           "href='/%s/" + quote(html.unescape(name), safe="").replace(
               "%", "%%") + "'>%s</a>"
    button = link % ("primary", "terminal", "Connect")
    if config.WEB_FILES:
        button = button + " " + link % ("default", "files", "Files")
    return button


def get_targets_datatable(username=None):
    """Return the list of the targets. username: last column with the terminal
       of the targets this user can access"""
    data = get_dashboard("user/" + quote(username, safe="")) if username \
        else None
    ssh = [str(escape(a["name"])) for a in (data or {}).get("accesses", [])
           if a.get("type") == "ssh"]
    rows = []
    for data in get_dict("target") or []:
        row = [htmllink("/edit/target/" + data["Name"], data["Name"]),
               data["Hostname"], data["Target type"],
               data["Login"] if data["Target type"] == "ssh" else "-",
               data["Port"], data["Comment"]]
        if username:
            row.append(htmlconnect(data["Name"]) if data["Name"] in ssh
                       else "")
        rows.append(row)
    return datatable(rows)


def loglink(element, name):
    """Link to a user or a target of the connection log, only the name once
       it is deleted"""
    if name == "None" or name.endswith(" (deleted)"):
        return str(escape(name))
    return htmllink("/edit/" + element + "/" + name, name)


def get_target_lastconnections_datatable(name, replay=False):
    """Return the last connections to a target. replay: links to the sessions
       instead of the names of the files"""
    rows = []
    for data in (check_list(get("target/lastlog/" + name)) or {}).values():
        logfile = data["Logfile"]
        if replay and logfile and data.get("ID"):
            logfile = htmllink("/sessions/" + str(data["ID"]), "Replay")
        rows.append([dateisotohuman(data["Start date"]),
                     dateisotohuman(data["End date"])
                     if data["End date"] != "Connected" else "Still connected",
                     loglink("user", data["User"]), logfile])
    return datatable(rows)


def get_accesstargets_datatable(name):
    """Return the targets a user can access, with their last connection"""
    return datatable([[htmllink("/edit/target/" + data["Name"], data["Name"]),
                       data["Hostname"], data["Lastconnection"]]
                      for data in get_specific_dict("accesstarget", name)
                      or []])


def list_groups(element):
    """Return the list of the usergroups or of the targetgroups"""
    return datatable([[htmllink("/edit/" + element + "/" + data["Name"],
                                data["Name"]), data["Comment"]]
                      for data in get_dict(element) or []])


def get_usergroups_datatable():
    return list_groups("usergroup")


def get_targetgroups_datatable():
    return list_groups("targetgroup")


def get_live_databases():
    """Open connections to the databases. Not escaped: Jinja does it."""
    if not config.DBP:
        return []
    return check_list(get("connection/db/current"), escaped=False) or []


def get_accessible_database_datatable(user):
    """Return the databases accessible to the user"""
    useraccess = check_list(get("api/target/openedaccess/" + user))
    return datatable([[htmllink("/edit/target/" + data["Name"], data["Name"]),
                       data["Hostname"], data["Target type"],
                       htmlaskbutton(data["Name"], useraccess),
                       htmldbcloseaccess(data["Name"], useraccess)]
                      for data in check_list(get("api/target/list/" + user))
                      or []])


def get_password_datatable(targetname):
    """Return the passwords of a target"""
    return datatable([[dateisotohuman(data["date"]), data["password"]]
                      for data in check_list(get("target/getpassword/" +
                                                 targetname)) or []])


def dateisotohuman(d):
    """Takes a datein ISO format like 20180225T145522 and return it
    in human readable format"""
    return  d[0:4] + "-" + d[4:6] + "-" + d[6:8] + " at " + d[9:11] + ":" + d[11:13] + ":" + d[13:15]
