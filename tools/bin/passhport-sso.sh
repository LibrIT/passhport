#!/bin/bash
# Login of the website with the SSO of your company (Keycloak, or any OpenID
# Connect one).
#
#   passhport-sso.sh on    ask the settings, check them, then let you try: the
#                          users see nothing before you say yes
#   passhport-sso.sh off   the SSO is down: back to the name and password, at
#                          once. The settings are kept for the next "on"
#
# SSH doesn't change: it works even if the SSO is down. Run as root.
set -Eeuo pipefail

HOME_DIR=/home/passhport
PYTHON="${HOME_DIR}/passhport-run-env/bin/python3"
INI=/etc/passhport/passhweb.ini

die() { echo -e "\033[0;31mERROR: $*\033[0m" >&2; exit 1; }

case "$*" in
    on|off) ;;
    *) sed -n '2,10p' "$0" | sed 's/^# \{0,1\}//'; exit 1 ;;
esac
[ "$(id -u)" -eq 0 ] || die "run as root"
[ -f "${INI}" ] || die "${INI} not found"
"${PYTHON}" -c "import joserfc" 2>/dev/null || \
    die "joserfc is missing: tools/bin/update-passhport.sh first"
exec "${PYTHON}" "${HOME_DIR}/passhport/tools/updates_scripts/sso_setup.py" "$1"
