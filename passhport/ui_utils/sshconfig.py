# -*-coding:Utf-8 -*-
"""ssh client configuration of a user: one Host block per accessible target

    ssh passhport@bastion ssh-config > ~/.ssh/passhport_config

and once, at the top of ~/.ssh/config:

    Include ~/.ssh/passhport_config

Then "ssh web01", "scp file web01:/tmp/" and "sftp web01" go through the
bastion: the target is given by PASSHPORT_TARGET (SetEnv, OpenSSH >= 7.8;
the bastion needs "AcceptEnv PASSHPORT_TARGET").
"""
from __future__ import unicode_literals

import re

COMMAND = "ssh-config"

# Target names written in the configuration (value of SetEnv)
SAFE_TARGET = re.compile(r"^[A-Za-z0-9._@:+=,%-]+$")
# Characters kept in the Host alias: "@" would be read as user@host by ssh,
# "*", "?", "!" and "," are patterns
UNSAFE_ALIAS_CHARS = re.compile(r"[^A-Za-z0-9._-]")


def alias(targetname):
    """Return the Host alias of a target: root@web01 -> root_web01"""
    return UNSAFE_ALIAS_CHARS.sub("_", targetname)


def is_request(originalcmd, targetnames):
    """True if the client asks for its ssh configuration (a target with
       the same name keeps the priority: ssh bastion ssh-config connects
       to it, as before)"""
    return bool(originalcmd) and originalcmd.strip() == COMMAND and \
           COMMAND not in targetnames


def build(targetnames, username, hostname, port, login, date):
    """Return the ssh configuration (text) for these targets"""
    port = str(port).strip() or "22"
    portopt = "" if port == "22" else "-p " + port + " "
    lines = [
        "# PaSSHport: targets of " + username + " on " + hostname +
        " (generated " + date + ")",
        "# Save it:  ssh " + portopt + login + "@" + hostname + " " +
        COMMAND + " > ~/.ssh/passhport_config",
        "# Once, at the top of ~/.ssh/config:",
        "#           Include ~/.ssh/passhport_config",
        "# Then:     ssh <target>, scp file <target>:/path, sftp <target>",
        ""]

    aliases = {}
    for name in targetnames:
        if not SAFE_TARGET.match(name):
            lines.append("# Skipped (unsupported characters): " +
                         UNSAFE_ALIAS_CHARS.sub("?", name))
            lines.append("")
            continue
        a = alias(name)
        if a in aliases:
            lines.append("# Skipped " + name + ": alias " + a +
                         " already used by " + aliases[a])
            lines.append("")
            continue
        aliases[a] = name
        lines.append("Host " + a)
        lines.append("    HostName " + hostname)
        if port != "22":
            lines.append("    Port " + port)
        lines.append("    User " + login)
        lines.append("    SetEnv PASSHPORT_TARGET=" + name)
        lines.append("")

    return "\n".join(lines)
