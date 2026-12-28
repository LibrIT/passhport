#-*-coding:Utf-8 -*-

"""Contains functions which make requests to the passhportd server"""
import requests, ast, html, json, re
from datetime import datetime, timedelta
from urllib.parse import quote, urlencode
from flask import g, has_request_context
from flask_login import current_user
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

def address(path, part="internal/"):
    """Address of this page of passhportd, in its internal part (login,
       second factor, sessions...) or in its REST API. What a user typed never leads to
       another page"""
    page = unquote(path.partition("?")[0])
    if {".", ".."} & set(re.split(r"[/\\?#]", page)):
        app.logger.warning("Address refused: " + repr(path))
        abort(400)
    return config.url_passhportd + part + path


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


def v1(method, *path, data=None, query=None):
    """Call the API v1 of passhportd (docs/installation-and-configuration/
       api.rst): v1("GET", "users", name). Return (status, answer), (None, {})
       if it doesn't answer. Each part of the path is quoted here."""
    url = address("/".join(quote(p, safe="") for p in path), "api/v1/")
    headers = {}
    if method != "GET" and has_request_context():
        g.pop("users", None) # see user()
        if current_user.is_authenticated:
            headers["X-Author"] = quote(current_user.id)
    try:
        r = requests.request(method, url, json=data, params=query,
                             headers=headers, timeout=60,
                             verify=config.certificate_path)
        answer = r.json() if r.status_code != 204 else {}
    except (requests.RequestException, ValueError) as e:
        app.logger.error("ERROR connecting to PaSSHportd: " + str(e))
        return None, {}
    if not r.ok:
        app.logger.info("passhportd: " + method + " " + url + " " + str(answer))
    return r.status_code, answer


def ask(*path, **query):
    """Answer of a GET, None if there is none"""
    status, answer = v1("GET", *path, query=query)
    return answer if status == 200 else None


def items(*path):
    """List of the API v1, empty if there is no answer"""
    return (ask(*path) or {}).get("items", [])


def change(method, *path, **options):
    """Return None if it is done, else the reason as text. g.warnings: what
       the admin must know"""
    status, answer = v1(method, *path, **options)
    g.warnings = answer.get("warnings", [])
    if status is None:
        return "passhportd doesn't answer"
    return None if status < 300 else answer.get("error", "refused")


def user(name):
    """User of passhportd: {} if they don't exist, None without a clear
       answer. Asked once for each page."""
    if "users" not in g:
        g.users = {}
    if name not in g.users:
        status, answer = v1("GET", "users", name)
        g.users[name] = answer if status == 200 else \
            {} if status == 404 else None
    return g.users[name]


def access(username, target):
    """True if this user can open an SSH session on this target now"""
    return any(a["target"] == target and a["type"] == "ssh"
               for a in items("users", username, "access"))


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


def listeltlink(element, data):
    """Return html links to these names"""
    # Names are user data: escaped before being put in HTML
    return ", ".join(htmllink("/edit/" + element + "/" + name, name)
                     for name in escape(data)) or "None"


def get_dashboard(path):
    """Return the figures of the home page (admin or user/<name>), None if
       passhportd doesn't answer. Not escaped: Jinja does it."""
    try:
        return json.loads(get("dashboard/" + path))
    except (ValueError, TypeError):
        return None


### Datatables formatting ###
def datatable(rows):
    """Return the lines of a table in the json format of datatables. The cells
       are HTML: values already escaped by check_list"""
    return json.dumps({"data": rows})


def htmllink(link, text):
    """Return a html formatted link. Both are already escaped"""
    link = quote(html.unescape(link), safe="/@:+=,")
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


# Name in the address of the page: (name in the API, kind of element)
ATTACHED = {"users": ("users", "user"), "manager": ("managers", "user"),
            "usergroups": ("usergroups", "usergroup"),
            "targets": ("targets", "target"),
            "targetgroups": ("targetgroups", "targetgroup")}


def get_attached_datatable(element, attached, name, editable=False):
    """Return the users/targets/targetgroups/usergroups/managers attached to
       an element"""
    attached, kind = ATTACHED[attached]
    rows = []
    for data in escape(items(element + "s", name, attached)):
        row = [htmllink("/edit/" + kind + "/" + data["name"], data["name"]),
               data["comment"]]
        if "expires" in data:
            row.append(htmlexpires(data["expires"], editable))
        rows.append(row + [htmldelbutton(kind, "target")])
    return datatable(rows)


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


def user_state(u):
    """Can this user connect? ("ok", "wait" or "no", text)"""
    keys, mfa = u.get("ssh_keys"), u.get("mfa_state") or ""
    if u.get("ended"):
        return "no", "Account ended " + (u["ends"] or "")[:10]
    if u.get("closed"):
        return "wait", "Outside allowed hours (" + (u["login_hours"] or "") + \
               ")"
    if u.get("local") and not u.get("password_set") or \
       not keys and mfa.startswith("pending"):
        return "wait", "First login not done"
    if "expired" in mfa or "locked" in mfa or u.get("locked") and not keys:
        return "no", "Can't connect now, see MFA"
    return "ok", "Can connect"


def overview(element, username, people):
    """All the targets or all the users, for their list. people: this user
       manages something and sees the figures too"""
    try:
        found = json.loads(get(element + "s/overview"))
        found["items"]
    except (KeyError, TypeError, ValueError):
        found = {"items": []}
    shown = ("name", "comment")
    if element == "target":
        shown = shown + ("hostname", "login", "port", "type", "connect",
                         "files")
        reached = {a["target"] for a in items("users", username, "access")
                   if a["type"] == "ssh"} if config.WEB_SSH else ()
        for t in found["items"]:
            t["connect"] = t["name"] in reached
            t["files"] = t["connect"] and bool(config.WEB_FILES)
    else:
        shown = shown + ("superadmin", "mfa_method", "targets", "usergroups",
                         "targetgroups", "last", "open", "inactive", "ends",
                         "state", "why") if people else shown
        for u in found["items"]:
            u["state"], u["why"] = user_state(u)
    if element == "user" or not people:
        found["items"] = [{k: i[k] for k in shown} for i in found["items"]]
    return found


def last_sessions(element, name):
    """The open sessions of this user or target then the last ones, None if
       there is no answer"""
    try:
        found = json.loads(get("session/list?" + urlencode(
            {"owner" if element == "user" else "on": name})))
    except (TypeError, ValueError):
        return None
    # An older passhportd gives the sessions of everybody
    return [s for s in found["sessions"] if s[element] == name][:8]


def people_of(name):
    """(lines of the list "Users", lines of the list "Groups") of a target.
       own: attached to the target itself, end: when this access ends"""
    now = datetime.now().isoformat()
    users = {a["user"]: dict(a, own=False) for a in
             items("targets", name, "access")}
    for u in items("targets", name, "users"):
        line = users.setdefault(u["name"], {
            "user": u["name"], "comment": u["comment"], "expires":
            u["expires"], "through": [{"usergroup": None,
                                       "targetgroup": None}],
            "out": "access ended" if u["expires"] and u["expires"] < now
                   else "account ended"})
        line.update(own=True, end=(u["expires"] or "")[:16])
    groups = {("usergroup", g["name"]): {
        "kind": "usergroup", "name": g["name"], "own": True, "users": 0,
        "expires": g["expires"], "end": (g["expires"] or "")[:16],
        "out": bool(g["expires"] and g["expires"] < now)}
        for g in items("targets", name, "usergroups")}
    for group in (ask("targets", name, "memberof") or {}).get("targetgroups", []):
        groups["targetgroup", group] = {"kind": "targetgroup", "name": group,
                                        "direct": True, "users": 0}
    for u in users.values():
        if "out" in u:
            continue
        for kind in ("usergroup", "targetgroup"):
            for group in {t[kind] for t in u["through"] if t[kind]}:
                groups.setdefault((kind, group), {"kind": kind, "name": group,
                                                  "users": 0})["users"] += 1
    return (sorted(users.values(), key=lambda u: u["user"].lower()),
            sorted(groups.values(), key=lambda g: (g["name"].lower(),
                                                   g["kind"])))


def groups_of(name, access):
    """Groups of a user, with the number of targets each one gives"""
    member = ask("users", name, "memberof") or {}
    found = {(kind, group): {"kind": kind, "name": group, "direct": True,
                             "targets": 0}
             for kind in ("usergroup", "targetgroup")
             for group in member.get(kind + "s", [])}
    for target in access:
        through = target.get("through", [])
        # A usergroup can also give accesses by a usergroup it belongs to
        for group in {t["usergroup"] for t in through if t["usergroup"]}:
            found.setdefault(("usergroup", group), {
                "kind": "usergroup", "name": group, "direct": False,
                "targets": 0})["targets"] += 1
        for group in {t["targetgroup"] for t in through}:
            if ("targetgroup", group) in found:
                found["targetgroup", group]["targets"] += 1
    return sorted(found.values(), key=lambda g: (g["name"].lower(), g["kind"]))


def list_groups(element):
    """Return the list of the usergroups or of the targetgroups"""
    return datatable([[htmllink("/edit/" + element + "/" + data["name"],
                                data["name"]), data["comment"]]
                      for data in escape(items(element + "s"))])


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
    useraccess = check_list(get("target/openedaccess/" + user))
    return datatable([[htmllink("/edit/target/" + data["target"],
                                data["target"]),
                       data["hostname"], data["type"],
                       htmlaskbutton(data["target"], useraccess),
                       htmldbcloseaccess(data["target"], useraccess)]
                      for data in escape(items("users", user, "access"))
                      if data["type"] != "ssh"])


def get_password_datatable(targetname):
    """Return the passwords of a target"""
    return datatable([[(data["date"] or "").replace("T", " at "),
                        data["password"]] for data in escape(
                            items("targets", targetname, "passwords"))])


def dateisotohuman(d):
    """Takes a datein ISO format like 20180225T145522 and return it
    in human readable format"""
    return  d[0:4] + "-" + d[4:6] + "-" + d[6:8] + " at " + d[9:11] + ":" + d[11:13] + ":" + d[13:15]
