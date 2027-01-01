#-*-coding:Utf-8 -*-

"""Contains functions which make requests to the passhportd server"""
import requests, ast, html, json, re
from datetime import datetime
from urllib.parse import quote, urlencode
from flask import g, has_request_context
from flask_login import current_user
from app import app
import config
from urllib.parse import unquote
from werkzeug.exceptions import abort


# Seconds: to connect, and without any answer. passhportd may ask the LDAP or
# the targets
TIMEOUT = (10, 300)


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
        r = requests.get(url, verify=config.certificate_path, timeout=TIMEOUT)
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
        r = requests.post(url, data = data, verify=config.certificate_path,
                          timeout=TIMEOUT)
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


def access(username, target, kind="ssh"):
    """True if this user can open an SSH session (or rdp: a remote desktop) on
       this target now"""
    return any(a["target"] == target and a["type"] == kind
               for a in items("users", username, "access"))


def stream(path):
    """GET of a file, not loaded in memory. None if it is refused"""
    try:
        r = requests.get(address(path), stream=True, timeout=TIMEOUT,
                         verify=config.certificate_path)
    except requests.RequestException as e:
        app.logger.error("ERROR connecting to PaSSHportd: " + str(e))
        return None
    if r.status_code != requests.codes.ok:
        r.close()
        return None
    return r


def video(number, reader, part):
    """Video of a remote desktop, or the part (header Range) that the player
       wants. None without answer"""
    try:
        return requests.get(address("session/video/" + str(number)),
                            params={"by": reader}, stream=True,
                            headers={"Range": part} if part else None,
                            verify=config.certificate_path)
    except requests.RequestException as e:
        app.logger.error("ERROR connecting to PaSSHportd: " + str(e))
        return None


def proxypost(path, data):
    """Return a streaming object"""
    try:
        return requests.post(address(path), data=data, stream=True,
                             verify=config.certificate_path, timeout=TIMEOUT)
    except requests.RequestException as e:
        app.logger.error("ERROR connecting to PaSSHportd: " + str(e))
        return None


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


def user_state(u):
    """Can this user connect? ("ok", "wait" or "no", text)"""
    keys, mfa = u.get("ssh_keys"), u.get("mfa_state") or ""
    if u.get("deactivated"):
        return "no", "Deactivated, " + (u.get("deactivated_why") or "")
    if u.get("ended"):
        return "no", "Account ended " + (u["ends"] or "")[:10]
    if u.get("closed"):
        return "wait", "Outside allowed hours (" + (u["login_hours"] or "") + \
               ")"
    if not keys and (u.get("local") and not u.get("password_set") or
                     mfa.startswith("pending")):
        return "wait", "First login not done"
    if "expired" in mfa or "locked" in mfa or u.get("locked") and not keys:
        return "no", "Can't connect now, see MFA"
    return "ok", "Can connect"


def overview(element, username, people):
    """All the targets, users... for their list. people: this user
       manages something and sees the figures too. None: no answer.
       Who manages nothing only sees the targets they can access"""
    try:
        # Without the figures: only the names, much faster
        found = json.loads(get(element + "s/overview")) if people else \
            ask(element + "s")
        found["items"]
        access = ask("users", username, "access")["items"] \
            if element == "target" else []
    except (KeyError, TypeError, ValueError):
        return None
    shown = ("name", "comment")
    if element == "target":
        shown = shown + ("hostname", "login", "port", "type", "connect",
                         "files")
        if not people and not (user(username) or {}).get("manager_of"):
            own = {a["target"] for a in access}
            found["items"] = [t for t in found["items"] if t["name"] in own]
        reached = {a["target"] for a in access
                   if a["type"] == "ssh" or a["type"] == "rdp" and config.RDP
                   } if config.WEB_SSH else ()
        for t in found["items"]:
            t["connect"] = t["name"] in reached
            t["files"] = t["connect"] and t["type"] == "ssh" and \
                bool(config.WEB_FILES)
    elif element in ("usergroup", "targetgroup"):
        mine = (user(username) or {}).get("manager_of", [])
        shown = shown + ("users", "targets", "groups", "managers", "down",
                         "ends", "mine") if people else shown
        for group in found["items"]:
            group["mine"] = element == "usergroup" and group["name"] in mine
    else:
        shown = shown + ("prints", "superadmin", "mfa_method", "targets",
                         "usergroups",
                         "targetgroups", "last", "open", "inactive", "ends",
                         "deactivated", "in_directory",
                         "state", "why") if people else shown
        for u in found["items"]:
            u["state"], u["why"] = user_state(u)
            u.setdefault("deactivated", None) # older passhportd
            u.setdefault("in_directory", None)
            # Whose key is this? As ssh-keygen -l writes it
            u["prints"] = ["SHA256:" + k["id"].replace("-", "+").replace(
                           "_", "/") for k in u.get("ssh_keys", [])]
    if element != "target" or not people:
        found["items"] = [{k: i[k] for k in shown} for i in found["items"]]
    return found


def group_page(element, name):
    """Users, targets, groups and managers of a group. None: no answer"""
    try:
        found = json.loads(get(element + "/overview/" + quote(name, safe="")))
    except (TypeError, ValueError):
        return None
    return found if isinstance(found, dict) and "users" in found else None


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


def groups_of(member, access):
    """Groups of a user, with the number of targets each one gives. member:
       where the user is, in the API v1"""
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
                      if data["type"] not in ("ssh", "rdp")])


def get_password_datatable(targetname):
    """Return the passwords of a target"""
    return datatable([[(data["date"] or "").replace("T", " at "),
                        data["password"]] for data in escape(
                            items("targets", targetname, "passwords"))])
