# -*-coding:Utf-8 -*-
"""Text of "show" for each kind of object, from the API v1. call: see
requests_functions.py. None if the object doesn't exist"""


def ending(item):
    """Name of a member, with the end of its access"""
    return item["name"] + (" (expires at " + item["expires"] + ")"
                           if item.get("expires") else "")


def members(call, *path):
    """Direct members"""
    answer = call("GET", *path) or {"items": []}
    return " ".join(ending(i) for i in answer["items"])


def all_members(call, *path):
    """With the ones of the groups inside"""
    answer = call("GET", *path, query={"all": "true"}) or {"items": []}
    return " ".join(i["name"] for i in answer["items"])


def date(key):
    if key["added_before"]:
        return "before " + key["added_before"][:10]
    return (key["added"] or "unknown").replace("T", " ")


def user(call, name):
    u = call("GET", "users", name)
    if u is None:
        return None
    lines = ["Email: " + u["name"]]
    if not u["ssh_keys"]:
        lines.append("SSH key: none (passhweb only)")
    for number, key in enumerate(u["ssh_keys"]):
        title = "Additional SSH key" if number else "SSH key"
        lines += [title + ": " + key["ssh_key"],
                  title + " date: " + date(key)]
    lines += ["Comment: " + u["comment"], "MFA: " + u["mfa_method"] +
              (" (" + u["mfa_state"] + ")" if u["mfa_state"] else "")]
    if u["local"]:
        lines.append("Local account: " + ("password chosen"
                     if u["password_set"] else "waiting for the first login"))
    if u["ends"]:
        lines.append("End of the account: " + u["ends"].replace("T", " "))
    if u["login_hours"]:
        lines.append("Hours: " + u["login_hours"])
    if u.get("deactivated"):
        lines.append("Deactivated on " + u["deactivated"].replace("T", " ") +
                     ": " + (u["deactivated_why"] or ""))
    if u["closed"]:
        lines.append("This user can't connect now")
    access = (call("GET", "users", name, "access") or {"items": []})["items"]
    lines += ["Accessible target list: " +
              " ".join(a["target"] for a in access),
              "\nDetails in access:"]
    lines += [ending({"name": a["target"], "expires": a["expires"]})
              for a in access]
    if u["superadmin"]:
        lines.append("This user is a web interface superadmin")
    return lines


def target(call, name):
    t = call("GET", "targets", name)
    if t is None:
        return None
    lines = ["Name: " + t["name"], "Hostname: " + t["hostname"],
             "Target type : " + t["type"], "Login: " + t["login"],
             "Port: " + str(t["port"])]
    if t["type"] == "ssh":
        lines += ["SSH options: " + t["ssh_options"],
                  "Change password: " + str(t["change_password"]),
                  "Change SSH key: " + str(t["change_key"]),
                  "SSH key: " + t["ssh_key"]]
    elif t["type"] == "rdp":
        lines.append("Password: " + ("set" if t["password_set"] else
                                     "none, nobody can connect"))
    else:
        lines.append("Session duration: " + str(t["session_hours"]) + "h")
    lines += [
        "Comment: " + t["comment"],
        "Attached users: " + members(call, "targets", name, "users"),
        "Usergroup list: " + members(call, "targets", name, "usergroups"),
        "Users who can access this target: " +
        all_members(call, "targets", name, "users"),
        "All usergroups: " + all_members(call, "targets", name, "usergroups"),
        "Member of the following targetgroups: " +
        " ".join((call("GET", "targets", name, "memberof",
                       query={"all": "true"}) or {"targetgroups": []}
                  )["targetgroups"])]
    if t["type"] == "ssh":
        found = (call("GET", "targets", name, "passwords") or {}).get("items")
        if found:
            lines.append("Last root passwords for this targets by date:")
            lines += [str(p["date"]) + ": " + p["password"] for p in found]
    return lines


def group(call, kind, name, inside):
    """inside: kinds of members, singular"""
    g = call("GET", kind, name)
    if g is None:
        return None
    lines = ["Name: " + g["name"], "Comment: " + g["comment"]]
    for what in inside:
        lines.append(what.capitalize() + " list: " +
                     members(call, kind, name, what + "s"))
    for what in inside:
        lines.append("All " + what + "s: " +
                     all_members(call, kind, name, what + "s"))
    return lines


def usergroup(call, name):
    return group(call, "usergroups", name, ["user", "usergroup"])


def targetgroup(call, name):
    return group(call, "targetgroups", name,
                 ["user", "target", "usergroup", "targetgroup"])


def setmfa(answer, method, dry_run):
    """What changed, or would change"""
    changed = answer["changed"]
    lines = [("DRY RUN, nothing changed: " if dry_run else "OK: ") +
             str(len(changed)) + " user(s) " +
             ("would be " if dry_run else "") + "set to " + method]
    lines += ["  " + c["name"] + ": " + c["from"] + " -> " + method
              for c in changed]
    for field, title in (("unchanged", "Already " + method),
                         ("no_security_key", "Skipped (no security key)"),
                         ("no_ssh_key", "Skipped (no SSH key)"),
                         ("warnings", "WARNING authorized_keys")):
        if answer[field]:
            lines.append(title + ": " + ", ".join(answer[field]))
    return lines
