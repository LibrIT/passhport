#!/bin/bash
# Let an AI chatbot (Open WebUI...) ask questions about PaSSHport, read only.
#
#   passhport-mcp.sh on    give a key to the chatbot, shown once. The previous
#                          key doesn't work any more
#   passhport-mcp.sh off   refuse all the questions
#
# The answers contain the names of your users and servers: they are sent to
# the AI of the chatbot. If it is hosted in your company, it can also read the
# sessions. The superadmins of PaSSHport get every answer; the other users
# nothing, or only what is about themselves.
# Run as root.
set -Eeuo pipefail
umask 077

INI="${PASSHWEB_INI:-/etc/passhport/passhweb.ini}"

red() { echo -e "\033[1;31m$*\033[0m"; }
die() { echo -e "\033[0;31mERROR: $*\033[0m" >&2; exit 1; }

# Write a setting in the [MCP] section, added if needed. The owner and the
# rights of the file are kept
set_mcp() {
    python3 - "${INI}" "$1" "$2" <<'PY'
import re
import sys
path, name, value = sys.argv[1:]
with open(path, encoding="utf8", newline="") as f:
    text = f.read()
line = name + " = " + value
section = re.search(r"^\[MCP\][^\n]*\n((?:(?!\[)[^\n]*(?:\n|\Z))*?)(?=^\[|\Z)",
                    text, re.M)
if not section:
    text = text.rstrip() + "\n\n[MCP]\n# See tools/bin/passhport-mcp.sh\n" + \
        line + "\n"
elif re.search("^" + name + r"[ \t]*=.*$", section.group(1), re.M):
    start, end = section.span(1)
    text = text[:start] + re.sub("^" + name + r"[ \t]*=[^\r\n]*", line,
                                 section.group(1), flags=re.M) + text[end:]
else:
    text = text[:section.start(1)] + line + "\n" + text[section.start(1):]
with open(path, "w", encoding="utf8", newline="") as f:
    f.write(text)
PY
}

[ $# -eq 1 ] || set -- help
case "$1" in
    on|off) ;;
    *) sed -n '2,13p' "$0" | sed 's/^# \{0,1\}//'; exit 1 ;;
esac
[ "$(id -u)" -eq 0 ] || die "run as root"
[ -f "${INI}" ] || die "${INI} not found"

if [ "$1" = "off" ]
then
    set_mcp KEY_HASH ""
    set_mcp SESSIONS False
    set_mcp USERS False
    systemctl reload apache2
    echo "The chatbot can't ask anything any more."
    exit 0
fi

# The key is only shown on a terminal, never in a log
[ -t 1 ] || die "a terminal is needed: the key is shown once"
cat <<TEXT
Is the AI hosted in your company?
  1) No, or I don't know: it knows the accesses and the connections
  2) Yes: it can also read the sessions, with the passwords which are in them
TEXT
read -r -p "1 or 2 [1]: " ANSWER || ANSWER=""
SESSIONS=False
[ "${ANSWER}" != "2" ] || SESSIONS=True
cat <<TEXT

Who can ask questions?
  1) Only the superadmins of PaSSHport
  2) Every user too, but only about their own accesses and sessions
TEXT
read -r -p "1 or 2 [1]: " ANSWER || ANSWER=""
USERS=False
[ "${ANSWER}" != "2" ] || USERS=True

echo
red "WARNING"
if [ "${SESSIONS}" = "True" ]
then
    red "- The AI will read the sessions, WITH THE PASSWORDS which are in them."
    red "  Never connect an AI outside of your company: everything would be sent"
    red "  to it."
    red "- The administrators of the chatbot get access to ALL the sessions of"
    red "  PaSSHport, even if they are not superadmins: they can read the key, or"
    red "  take the name of a superadmin."
    red "- The chatbot keeps the conversations, with what was read in the sessions."
else
    red "- The names of your users and servers, and the connections, are sent to"
    red "  the AI."
    red "- The administrators of the chatbot can ask everything a superadmin can:"
    red "  they can read the key, or take the name of a superadmin."
fi
red "- PaSSHport believes the chatbot about who asks. Nobody must be able to"
red "  create an account there with the e-mail of somebody else, or to change"
red "  their own e-mail."
echo
read -r -p "Type yes to activate: " ANSWER || ANSWER=""
[ "${ANSWER}" = "yes" ] || die "nothing was changed"
KEY="$(python3 -c 'import secrets; print(secrets.token_urlsafe(32))')"
set_mcp SESSIONS "${SESSIONS}"
set_mcp USERS "${USERS}"
set_mcp KEY_HASH "$(printf %s "${KEY}" | sha256sum | cut -d' ' -f1)"
systemctl reload apache2
cat <<TEXT

The chatbot can ask questions. This key is shown ONCE: keep it secret.

In Open WebUI (Settings > Integrations > Tools > + > MCP):

  URL       https://$(hostname -f 2>/dev/null || hostname)/mcp
  Auth      None
  Headers   {"X-PaSSHport-Key": "${KEY}", "X-PaSSHport-User": "{{USER_EMAIL}}"}
  Access    $([ "${USERS}" = "True" ] &&
  echo "the users of PaSSHport" || echo "only the group of your administrators")

- The e-mail of the person must be their name in PaSSHport.
- Share this tool AND its model with these people: until then, only the
  administrators of the chatbot see them.
- Give this tool to a model which has no other tool (no web search).

To stop: $0 off
TEXT
