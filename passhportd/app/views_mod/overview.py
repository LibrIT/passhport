# -*-coding:Utf-8 -*-
"""All the targets and all the users with their state, their accesses and their
last session, for the lists of the web interface"""
from collections import defaultdict
from datetime import datetime

from sqlalchemy import func
from sqlalchemy.orm import selectinload

from app import app, db
from app.models import (Group_User, Target_Group, Target_Log, Target_User,
                        TGroup_Target, Tgroup_Group, TGroup_User, User_Log)
from app.models_mod.logentry import Logentry, connection_dates
from app.models_mod.target import Target
from app.models_mod.targetgroup import Targetgroup, tgroup_of_tgroup
from app.models_mod.user import User
from app.models_mod.usergroup import Usergroup, group_of_group
from . import v1
from .dashboard import (INACTIVE_DAYS, UNUSED_DAYS, answer, inactive_users,
                        log_date)
from .mfa import passhweb_login
from .target.system import last_connections, progress


def together(*columns):
    """{first column: set of the second one}"""
    found = defaultdict(set)
    for key, value in db.session.query(*columns):
        found[key].add(value)
    return found


def closure(start, links):
    """These groups and all the ones reached by the links"""
    found, todo = set(start), list(start)
    while todo:
        new = links.get(todo.pop(), set()) - found
        found |= new
        todo.extend(new)
    return found


def accesses():
    """{id of a target: (ids of the users, names of the usergroups, names of
       the targetgroups)}, and the ids of the usergroups which give an access
       to somebody: the same answer as Target.accessible_user_map(),
       for all the targets at once"""
    now = datetime.now()
    alive = {i for i, in db.session.query(User.id).filter(
        User.left_at == None,
        (User.ends_at == None) | (User.ends_at > now))}
    ug_names = dict(db.session.query(Usergroup.id, Usergroup.name).all())
    tg_names = dict(db.session.query(Targetgroup.id, Targetgroup.name).all())
    direct = together(Group_User.group_id, Group_User.user_id)
    subgroups = together(group_of_group.c.container_id,
                         group_of_group.c.subgroup_id)
    containers = together(tgroup_of_tgroup.c.subtargetgroup_id,
                          tgroup_of_tgroup.c.container_id)
    members = {g: set().union(*(direct.get(i, ()) for i in
                                closure([g], subgroups))) & alive
               for g in ug_names}

    def given(users, usergroups, place):
        """{place: (users, usergroups which give the access to somebody)}"""
        found = defaultdict(lambda: (set(), set()))
        for relation, column in ((users, users.user_id),
                                 (usergroups, usergroups.group_id)):
            for where, who in db.session.query(
                    getattr(relation, place), column).filter(
                    (relation.expires_at == None) |
                    (relation.expires_at >= now)):
                if relation is users:
                    found[where][0].update({who} & alive)
                elif members.get(who):
                    found[where][0].update(members[who])
                    found[where][1].add(who)
        return found

    on_target = given(Target_User, Target_Group, "target_id")
    on_group = given(TGroup_User, Tgroup_Group, "targetgroup_id")
    attached = together(Target_Group.target_id, Target_Group.group_id)
    groups_of = together(TGroup_Target.target_id, TGroup_Target.tgroup_id)
    result, giving = {}, set()
    for target, in db.session.query(Target.id):
        users, usergroups = map(set, on_target[target])
        targetgroups = set(groups_of[target])
        for tg in closure(groups_of[target], containers):
            if on_group[tg][0]:
                targetgroups.add(tg)
                users |= on_group[tg][0]
                usergroups |= on_group[tg][1]
        giving |= usergroups
        usergroups |= attached[target] # even when their access is ended
        result[target] = (users,
                          sorted(ug_names[g] for g in usergroups
                                 if g in ug_names),
                          sorted(tg_names[g] for g in targetgroups
                                 if g in tg_names))
    return result, giving


def open_sessions(link, link_id):
    """{id of the user or target: number}"""
    # Lost connections would stay open
    from app import views
    views.close_orphan_sessions()
    return dict(db.session.query(link_id, func.count(Logentry.id))
                .join(Logentry, Logentry.id == link.logentry_id)
                .filter(Logentry.endsessiondate == None)
                .group_by(link_id).all())


@app.route("/internal/targets/overview")
def api_targets_overview():
    live = open_sessions(Target_Log, Target_Log.target_id)
    last, access = last_connections(), accesses()[0]
    unused_before = log_date(UNUSED_DAYS)
    targets = [{
        "name": t.name, "hostname": t.hostname, "login": t.show_login(),
        "port": t.show_port(), "type": t.show_targettype(),
        "comment": t.comment or "", "system": t.os_name or "",
        "down": t.down_since.strftime("%Y-%m-%d") if t.down_since else "",
        "reason": t.check_error or "", "last": last.get(t.id, ""),
        "unused": last.get(t.id, "") < unused_before,
        "open": live.get(t.id, 0), "users": len(access[t.id][0]),
        "usergroups": access[t.id][1], "targetgroups": access[t.id][2]}
        for t in Target.query.order_by(Target.name)]
    return answer({"items": targets, "check": progress(), "days": UNUSED_DAYS})


@app.route("/internal/users/overview")
def api_users_overview():
    """The users as in the API v1, with these figures"""
    live = open_sessions(User_Log, User_Log.user_id)
    last = connection_dates(User_Log, User_Log.user_id)
    access, giving = accesses()
    reached = defaultdict(int)
    for users, _, _ in access.values():
        for user in users:
            reached[user] += 1
    names = dict(db.session.query(Usergroup.id, Usergroup.name).all())
    groups = together(Group_User.user_id, Group_User.group_id)
    containers = together(group_of_group.c.subgroup_id,
                          group_of_group.c.container_id)
    own = dict(db.session.query(TGroup_User.user_id, func.count())
               .group_by(TGroup_User.user_id).all())
    inactive = {u["name"] for u in inactive_users()}
    failing = passhweb_login.failing()
    result = []
    for u in User.query.options(
            selectinload(User.extrakeys),
            selectinload(User.adminofug)).order_by(User.name):
        found = v1.show_user(u, failing)
        # A container is shown when it gives an access, as in the page
        shown = groups[u.id] | (set() if found["ended"] else closure(
            groups[u.id], containers) & giving)
        found.update({
            "targets": reached[u.id], "last": last.get(u.id, ""),
            "open": live.get(u.id, 0), "inactive": u.name in inactive,
            "usergroups": sorted(names[g] for g in shown if g in names),
            "targetgroups": own.get(u.id, 0)})
        result.append(found)
    return answer({"items": result, "days": INACTIVE_DAYS})


# Groups #######################################################################
class Links:
    """Every group with what is in it and what it opens, read at once"""
    def __init__(self):
        self.now = datetime.now()
        self.users = {u.id: u for u in db.session.query(
            User.id, User.name, User.comment, User.ends_at, User.left_at,
            User.mfa_method,
            User.web_mfa, User.sshkey)}
        self.targets = {t.id: t for t in db.session.query(
            Target.id, Target.name, Target.hostname, Target.targettype,
            Target.os_name, Target.down_since)}
        self.groups = {"usergroup": {g.id: g for g in Usergroup.query},
                       "targetgroup": {g.id: g for g in Targetgroup.query}}
        ug, tg = group_of_group.c, tgroup_of_tgroup.c
        self.inside = {
            "usergroup": together(ug.container_id, ug.subgroup_id),
            "targetgroup": together(tg.container_id, tg.subtargetgroup_id)}
        self.above = {
            "usergroup": together(ug.subgroup_id, ug.container_id),
            "targetgroup": together(tg.subtargetgroup_id, tg.container_id)}
        self.members = together(Group_User.group_id, Group_User.user_id)
        self.user_groups = together(Group_User.user_id, Group_User.group_id)
        self.contents = together(TGroup_Target.tgroup_id,
                                 TGroup_Target.target_id)
        # SQLite could leave links to deleted groups
        for links in self.inside, self.above:
            for kind in links:
                self.forget(links[kind], self.groups[kind])
        self.forget(self.user_groups, self.groups["usergroup"])
        self.managers = defaultdict(set)
        for g in Usergroup.query.options(selectinload(Usergroup.ugadmins)):
            self.managers[g.id] = {u.id for u in g.ugadmins}
        # {group: {what it opens or who enters by it: end of the access}}
        self.opens = self.ends(Target_Group.group_id, Target_Group.target_id)
        self.opens_groups = self.ends(Tgroup_Group.group_id,
                                      Tgroup_Group.targetgroup_id)
        self.enters = self.ends(TGroup_User.targetgroup_id,
                                TGroup_User.user_id)
        self.enters_groups = self.ends(Tgroup_Group.targetgroup_id,
                                       Tgroup_Group.group_id)
        self.user_opens = self.ends(Target_User.user_id,
                                    Target_User.target_id)
        self.user_enters = self.ends(TGroup_User.user_id,
                                     TGroup_User.targetgroup_id)
        self.forget(self.user_enters, self.groups["targetgroup"])
        self.forget(self.opens_groups, self.groups["targetgroup"])
        self.forget(self.enters_groups, self.groups["usergroup"])

    @staticmethod
    def forget(links, known):
        for found in links.values():
            for gone in set(found) - set(known):
                found.pop(gone) if isinstance(found, dict) else \
                    found.remove(gone)

    @staticmethod
    def ends(group, other):
        found = defaultdict(dict)
        for key, value, end in db.session.query(
                group, other, group.class_.expires_at):
            found[key][value] = end
        return found

    def active(self, accesses):
        return [(key, end) for key, end in accesses.items()
                if end is None or end >= self.now]

    def name(self, kind, group, page):
        """Name shown in a path, None for the group of the page"""
        return None if group == page else self.groups[kind][group].name


def add_path(found, key, usergroup, targetgroup, end):
    """One more way to reach key. The latest end counts, None: unlimited"""
    line = found.setdefault(key, {"expires": end, "through": []})
    path = {"usergroup": usergroup, "targetgroup": targetgroup}
    if path not in line["through"]:
        line["through"].append(path)
    if line["expires"] is not None and (end is None or end > line["expires"]):
        line["expires"] = end


def finish(links, found, own, objects):
    """Lines of a page. own: {key: end} of what is attached to the group
       itself, the only one which can be removed there"""
    lines = []
    for key in set(found) | set(own):
        if key not in objects:
            continue
        thing, line = objects[key], found.get(key)
        ends = getattr(thing, "ends_at", None)
        if line is None: # its access is ended
            line = {"expires": own[key], "out": "access ended", "through": [
                {"usergroup": None, "targetgroup": None}]}
        if ends and (line["expires"] is None or line["expires"] > ends):
            line["expires"] = ends
        if ends and ends <= links.now or getattr(thing, "left_at", None):
            line["out"] = "account ended"
        line.update(name=thing.name, own=key in own)
        line["end"] = v1.iso(own[key])[:16] if own.get(key) else ""
        line["expires"] = v1.iso(line["expires"])
        lines.append((thing, line))
    return sorted(lines, key=lambda l: l[1]["name"].lower())


def group_lines(links, kind, group, users, targets):
    """The groups in this one, around it and the ones of the other kind"""
    other = "targetgroup" if kind == "usergroup" else "usergroup"
    attached = (links.opens_groups if kind == "usergroup" else
                links.enters_groups)
    ways = {}
    for what, lines in (("users", users), ("targets", targets)):
        for line in lines:
            for name in {(k, t[k]) for t in line["through"] for k in t
                         if t[k] and not line.get("out")}:
                ways.setdefault(name, {"users": 0, "targets": 0})[what] += 1
    around = {where: closure([group], place[kind]) - {group} for where, place
              in (("in", links.inside), ("above", links.above))}
    lines = [{"kind": kind, "id": g, "where": where, "own": where == "in" and
              g in links.inside[kind][group],
              "direct": g in getattr(links, {"in": "inside"}.get(
                  where, where))[kind][group]}
             for where in ("in", "above") for g in around[where]]
    for place in [group] + sorted(around["above"]):
        for g, end in attached[place].items():
            mine = place == group
            if any(l["kind"] == other and l["id"] == g for l in lines) or \
               not mine and end is not None and end < links.now:
                continue
            lines.append({"kind": other, "id": g, "where": "access",
                          "own": mine, "direct": mine, "end":
                          v1.iso(end)[:16] if mine and end else "",
                          "out": bool(mine and end and end < links.now)})
    for line in lines:
        line["name"] = links.groups[line["kind"]][line.pop("id")].name
        # In a loop of groups, the same one is in this one and around it
        users_first = (line["where"] == "in") == (kind == "usergroup")
        line["what"] = "users" if (users_first if line["kind"] == kind
                                   else kind == "targetgroup") else "targets"
        line["count"] = ways.get((line["kind"], line["name"]), {}).get(
            line["what"], 0)
    return sorted(lines, key=lambda l: (l["name"].lower(), l["kind"]))


def show_member(user, line):
    line["comment"] = user.comment or ""
    line["mfa"] = (user.mfa_method or "none") if user.sshkey else \
        (user.web_mfa or "choice")
    return line


def show_place(target, line):
    line.update(hostname=target.hostname, type=target.targettype or "ssh",
                system=target.os_name or "", down=bool(target.down_since))
    return line


def usergroup_page(links, group):
    """Who is in this usergroup, and what it opens to them"""
    users, targets = {}, {}
    for g in closure([group], links.inside["usergroup"]):
        for user in links.members[g]:
            add_path(users, user, links.name("usergroup", g, group), None,
                     None)
    for g in closure([group], links.above["usergroup"]):
        name = links.name("usergroup", g, group)
        for target, end in links.active(links.opens[g]):
            add_path(targets, target, name, None, end)
        for tg, end in links.active(links.opens_groups[g]):
            for inner in closure([tg], links.inside["targetgroup"]):
                for target in links.contents[inner]:
                    add_path(targets, target, name,
                             links.groups["targetgroup"][tg].name, end)
    return users, dict.fromkeys(links.members[group]), targets, \
        links.opens[group]


def user_targets(links, user):
    """{id of a target: the line of add_path()} this user can reach now"""
    found, account = {}, links.users[user]
    if account.left_at or account.ends_at and account.ends_at <= links.now:
        return found
    for target, end in links.active(links.user_opens[user]):
        add_path(found, target, None, None, end)

    def add_group(tg, usergroup, end):
        for inner in closure([tg], links.inside["targetgroup"]):
            for target in links.contents[inner]:
                add_path(found, target, usergroup,
                         links.groups["targetgroup"][tg].name, end)
    for tg, end in links.active(links.user_enters[user]):
        add_group(tg, None, end)
    for g in closure(links.user_groups[user], links.above["usergroup"]):
        name = links.groups["usergroup"][g].name
        for target, end in links.active(links.opens[g]):
            add_path(found, target, name, None, end)
        for tg, end in links.active(links.opens_groups[g]):
            add_group(tg, name, end)
    for line in found.values(): # never after the end of the account
        if account.ends_at and (line["expires"] is None or
                                line["expires"] > account.ends_at):
            line["expires"] = account.ends_at
    return {target: line for target, line in found.items()
            if target in links.targets}


def targetgroup_page(links, group):
    """What is in this targetgroup, and who can reach it"""
    users, targets = {}, {}
    for g in closure([group], links.inside["targetgroup"]):
        for target in links.contents[g]:
            add_path(targets, target, None,
                     links.name("targetgroup", g, group), None)
    for g in closure([group], links.above["targetgroup"]):
        name = links.name("targetgroup", g, group)
        for user, end in links.active(links.enters[g]):
            add_path(users, user, None, name, end)
        for ug, end in links.active(links.enters_groups[g]):
            for inner in closure([ug], links.inside["usergroup"]):
                for user in links.members[inner]:
                    add_path(users, user,
                             links.groups["usergroup"][ug].name, name, end)
    return users, links.enters[group], targets, \
        dict.fromkeys(links.contents[group])


def group_page(links, kind, group):
    users, own_users, targets, own_targets = (
        usergroup_page if kind == "usergroup" else targetgroup_page)(
        links, group)
    users = [show_member(*l) for l in finish(links, users, own_users,
                                             links.users)]
    targets = [show_place(*l) for l in finish(links, targets, own_targets,
                                              links.targets)]
    return {"users": users, "targets": targets,
            "groups": group_lines(links, kind, group, users, targets),
            "managers": sorted(({"name": links.users[u].name, "comment":
                                 links.users[u].comment or ""}
                                for u in links.managers[group]),
                               key=lambda m: m["name"].lower())
                        if kind == "usergroup" else []}


GROUP = "/internal/<any(usergroup, targetgroup):kind>"


@app.route(GROUP + "s/overview")
def api_groups_overview(kind):
    links, result = Links(), []
    now = v1.iso(links.now)[:16]
    for number, group in links.groups[kind].items():
        page = group_page(links, kind, number)
        inside = [l for l in page["targets"] if not l.get("out")]
        ends = [l["end"] for what in ("users", "targets", "groups")
                for l in page[what] if (l.get("end") or "") >= now]
        result.append({
            "name": group.name, "comment": group.comment or "",
            "users": sum(not l.get("out") for l in page["users"]),
            "targets": len(inside), "groups": len(page["groups"]),
            "managers": [m["name"] for m in page["managers"]],
            "down": sum(l["down"] for l in inside),
            "ends": min(ends) if ends else None})
    return answer({"items": sorted(result, key=lambda g: g["name"])})


@app.route(GROUP + "/overview/<name>")
def api_group_overview(kind, name):
    links = Links()
    for number, group in links.groups[kind].items():
        if group.name == name:
            return answer(group_page(links, kind, number))
    return answer({})
