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
from app.models_mod.logentry import Logentry
from app.models_mod.target import Target
from app.models_mod.targetgroup import Targetgroup, tgroup_of_tgroup
from app.models_mod.user import User
from app.models_mod.usergroup import Usergroup, group_of_group
from . import v1
from .dashboard import (INACTIVE_DAYS, UNUSED_DAYS, answer, inactive_users,
                        log_date)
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
    ended = {i for i, in db.session.query(User.id).filter(User.ends_at <= now)}
    ug_names = dict(db.session.query(Usergroup.id, Usergroup.name).all())
    tg_names = dict(db.session.query(Targetgroup.id, Targetgroup.name).all())
    direct = together(Group_User.group_id, Group_User.user_id)
    subgroups = together(group_of_group.c.container_id,
                         group_of_group.c.subgroup_id)
    containers = together(tgroup_of_tgroup.c.subtargetgroup_id,
                          tgroup_of_tgroup.c.container_id)
    members = {g: set().union(*(direct.get(i, ()) for i in
                                closure([g], subgroups))) - ended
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
                    found[where][0].update({who} - ended)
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
    last = dict(db.session.query(User_Log.user_id,
                                 func.max(Logentry.connectiondate))
                .join(Logentry, Logentry.id == User_Log.logentry_id)
                .group_by(User_Log.user_id).all())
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
    result = []
    for u in User.query.options(
            selectinload(User.extrakeys),
            selectinload(User.adminofug)).order_by(User.name):
        found = v1.show_user(u)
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
