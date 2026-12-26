#!/bin/bash
# Let an AI chatbot (Open WebUI...) ask questions about PaSSHport, read only.
#
#   passhport-mcp.sh on    give a key to the chatbot, shown once. The previous
#                          key doesn't work any more
#   passhport-mcp.sh off   refuse all the questions
#
# The answers contain the names of your users and servers: they are sent to
# the AI of the chatbot. Only the superadmins of PaSSHport get an answer.
# Run as root.
set -Eeuo pipefail
umask 077

INI="${PASSHWEB_INI:-/etc/passhport/passhweb.ini}"

die() { echo -e "\033[0;31mERROR: $*\033[0m" >&2; exit 1; }

# Write KEY_HASH in the [MCP] section, added if needed. The owner and the
# rights of the file are kept
set_hash() {
    python3 - "${INI}" "$1" <<'PY'
import re
import sys
path, value = sys.argv[1:]
with open(path, encoding="utf8", newline="") as f:
    text = f.read()
line = "KEY_HASH = " + value
section = re.search(r"^\[MCP\][^\n]*\n((?:(?!\[)[^\n]*(?:\n|\Z))*?)(?=^\[|\Z)",
                    text, re.M)
if not section:
    text = text.rstrip() + "\n\n[MCP]\n# See tools/bin/passhport-mcp.sh\n" + \
        line + "\n"
elif re.search(r"^KEY_HASH[ \t]*=.*$", section.group(1), re.M):
    start, end = section.span(1)
    text = text[:start] + re.sub(r"^KEY_HASH[ \t]*=[^\r\n]*", line,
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
    *) sed -n '2,11p' "$0" | sed 's/^# \{0,1\}//'; exit 1 ;;
esac
[ "$(id -u)" -eq 0 ] || die "run as root"
[ -f "${INI}" ] || die "${INI} not found"

if [ "$1" = "off" ]
then
    set_hash ""
    systemctl reload apache2
    echo "The chatbot can't ask anything any more."
    exit 0
fi

# The key is only shown on a terminal, never in a log
[ -t 1 ] || die "a terminal is needed: the key is shown once"
KEY="$(python3 -c 'import secrets; print(secrets.token_urlsafe(32))')"
set_hash "$(printf %s "${KEY}" | sha256sum | cut -d' ' -f1)"
systemctl reload apache2
cat <<TEXT

The chatbot can ask questions. This key is shown ONCE: keep it secret.

In Open WebUI (Settings > Integrations > Tools > + > MCP):

  URL       https://$(hostname -f 2>/dev/null || hostname)/mcp
  Auth      None
  Headers   {"X-PaSSHport-Key": "${KEY}", "X-PaSSHport-User": "{{USER_EMAIL}}"}
  Access    only the group of your administrators

- The e-mail of the person must be the name of a superadmin in PaSSHport.
- Give this tool to a model which has no other tool (no web search).
- The names of your users and servers are sent to the AI: prefer a local one.

To stop: $0 off
TEXT
