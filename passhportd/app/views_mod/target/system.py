# -*-coding:Utf-8 -*-
"""Distribution of the targets, for the dashboard of passhweb: which servers
are too old? /etc/os-release is read at the end of an interactive session,
through the connection of the user (passhport/passhport-targetkey.sh).
Nothing is written on the target, and no new connection is made."""
import re
import shlex
from datetime import date, datetime, timedelta

from flask import request

from app import app
from app.models_mod.target import Target
from .. import utilities as utils

MAX_SIZE = 10000
SOON_DAYS = 180
DATE = re.compile(r"\d{4}-\d{2}-\d{2}")

# End of the free security updates: LTS for Debian, without the paid
# extensions (Ubuntu Pro, ELS, LTSS...). Source: https://endoflife.date,
# read on 2026-12-26. A version which is not here has no date in passhweb.
ENDS = {
    "debian": "7 2018-05-31 8 2020-06-30 9 2022-07-01 10 2024-06-30 "
              "11 2026-08-31 12 2028-06-30 13 2030-06-30",
    "ubuntu": "14.04 2019-04-25 16.04 2021-04-02 18.04 2023-05-31 "
              "20.04 2025-05-31 22.04 2027-06-01 24.04 2029-05-31 "
              "24.10 2025-07-10 25.04 2026-01-15 25.10 2026-07-09 "
              "26.04 2031-05-29 26.10 2027-07-15",
    "rhel": "6 2020-11-30 7 2024-06-30 8 2029-05-31 9 2032-05-31 "
            "10 2035-05-31",
    "almalinux": "8 2029-05-31 9 2032-05-31 10 2035-05-31",
    "rocky": "8 2029-05-31 9 2032-05-31 10 2035-05-31",
    # From 9: CentOS Stream only
    "centos": "6 2020-11-30 7 2024-06-30 8 2021-12-31 9 2027-05-31 "
              "10 2030-05-31",
    "ol": "6 2021-03-31 7 2024-12-31 8 2029-07-31 9 2032-06-30 "
          "10 2035-06-30",
    "fedora": "38 2024-05-21 39 2024-11-26 40 2025-05-13 41 2025-12-15 "
              "42 2026-05-27 43 2026-12-02 44 2027-06-02 45 2027-12-08",
    "alpine": "3.16 2024-05-23 3.17 2024-11-22 3.18 2025-05-09 "
              "3.19 2025-11-01 3.20 2026-04-01 3.21 2026-11-01 "
              "3.22 2027-05-01 3.23 2027-11-01 3.24 2028-06-01 "
              "3.25 2028-11-01",
    "amzn": "2 2026-06-30 2018.03 2023-12-31 2023 2029-06-30",
    "opensuse-leap": "15.4 2023-12-07 15.5 2024-12-31 15.6 2026-04-30 "
                     "16.0 2027-10-31 16.1 2028-11-30",
    "sles": "12.5 2024-10-31 15.3 2022-12-31 15.4 2023-12-31 "
            "15.5 2024-12-31 15.6 2025-12-31 15.7 2031-07-31 "
            "16.0 2027-11-30 16.1 2028-11-30"}
ENDS = {name: dict(zip(text.split()[::2], text.split()[1::2]))
        for name, text in ENDS.items()}
ENDS["raspbian"] = ENDS["debian"]


def read(text):
    """Content of os-release -> (name, "id version", end of support given by
       the distribution), or None. Comes from the target: never trusted"""
    values = {}
    for line in text.splitlines():
        key, found, value = line.strip().partition("=")
        if not found or not re.fullmatch("[A-Z_]+", key):
            continue
        try:
            value = " ".join(shlex.split(value))
        except ValueError: # quote not closed
            continue
        values[key] = "".join(c for c in value if c.isprintable()).strip()
    if not re.fullmatch("[a-z0-9._-]{1,40}", values.get("ID", "")):
        return None
    version = values.get("VERSION_ID", "")[:40]
    if version:
        name = values.get("NAME", values["ID"])[:100] + " " + version
    else: # rolling, or in preparation
        name = values.get("PRETTY_NAME") or values.get("NAME", values["ID"])
    end = values.get("SUPPORT_END", "")
    return name[:150], (values["ID"] + " " + version).strip(), \
        end if DATE.fullmatch(end) else ""


def end_of(release, given=""):
    """End of the support as "2028-06-30", "" if it is not known. 3.19.1 is
       looked for as 3.19.1, 3.19, then 3"""
    if given:
        return given
    name, _, version = release.partition(" ")
    known, parts = ENDS.get(name, {}), version.split(".")
    for size in range(len(parts), 0, -1):
        if ".".join(parts[:size]) in known:
            return known[".".join(parts[:size])]
    return ""


def state_of(end, today):
    """"over", "soon" or "" """
    if not end:
        return ""
    return "over" if end < today.isoformat() else \
        "soon" if end < (today + timedelta(days=SOON_DAYS)).isoformat() else ""


def describe(t):
    """Text of the page of the target"""
    if not t.os_name:
        return ""
    end = end_of(t.os_release, t.os_end)
    return t.os_name + (
        {"over": ", no longer supported since ", "soon": ", supported until ",
         "": ", supported until "}[state_of(end, date.today())] + end
        if end else "") + " (read on " + t.os_date.strftime("%Y-%m-%d") + ")"


def systems(today):
    """([{name, end, state, targets}], the oldest first, then the ones of
       unknown end), number of SSH targets not read yet"""
    found, unknown = {}, 0
    for t in Target.query.order_by(Target.name):
        if t.show_targettype() != "ssh":
            continue
        if not t.os_name:
            unknown = unknown + 1
            continue
        end = end_of(t.os_release, t.os_end)
        found.setdefault((not end, end, t.os_name), []).append(t.name)
    return [{"name": name, "end": end, "state": state_of(end, today),
             "targets": targets}
            for (_, end, name), targets in sorted(found.items())], unknown


@app.route("/target/system/<name>", methods=["POST"])
def target_system(name):
    """End of a session: content of /etc/os-release of this target"""
    t = Target.query.filter_by(name=name).first()
    if t is None:
        return utils.response('ERROR: No target with the name "' + name +
                              '" in the database.', 417)
    found = read(request.form.get("content", "")[:MAX_SIZE])
    if found is None:
        return utils.response("System unknown", 200)
    # The same server may be there several times, with other logins
    for other in Target.query.filter_by(hostname=t.hostname):
        if other.show_targettype() == "ssh" and \
           str(other.show_port()) == str(t.show_port()) and \
           (other.sshoptions or "") == (t.sshoptions or ""):
            other.os_name, other.os_release, other.os_end = found
            other.os_date = datetime.now()
    res = utils.db_commit()
    return utils.response("System: " + found[0], 200) if res is True else res
