# -*-coding:Utf-8 -*-
"""The menu of SSH (passhport/ui_utils/menu.py): all it shows, in one answer"""
import json

from app import app
from . import utilities as utils
from .dashboard import LOG_DATE, last_connections
from .news import read


@app.route("/internal/user/menu/<name>")
def api_user_menu(name):
    """SSH servers of this user, in the order of accessible_targets: it gives
       the numbers when UNIQ_TARGETS_ID = False. With the groups which were
       made by the admins: the user finds them by these names too"""
    u = utils.get_user(name)
    if not u:
        return utils.response('ERROR: No user with the name "' + name +
                              '" in the database.', 417)
    last, targets, progress = last_connections(u), [], read(u)
    for entry in u.accessible_target_map().values():
        t, end = entry["target"], entry["expires_at"]
        if t.show_targettype() == "ssh":
            targets.append({
                "id": t.id, "name": t.name, "hostname": t.hostname,
                "comment": (t.comment or "").strip(),
                "groups": sorted({g for path in entry["through"]
                                  for g in path if g}),
                "last": last.get(t.id, ""),
                "expires": end.strftime(LOG_DATE) if end else ""})
    return json.dumps({
        "targets": targets,
        "groups": sorted(g.name for g in u.usergroups),
        "rank": progress.get("rank", 0),
        "done": list(progress.get("done", {})),
        "theme": progress.get("theme", "light")
                 if progress.get("menu") else ""}), 200, \
        {"content-type": "application/json"}
