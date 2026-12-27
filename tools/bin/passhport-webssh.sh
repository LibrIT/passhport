#!/bin/bash
# SSH in the browser: button "Connect" next to the servers in passhweb.
#
#   passhport-webssh.sh on    start the service of the terminals and connect it
#                             to apache2
#   passhport-webssh.sh off   remove them. The open terminals are closed
#
# The second factor is always asked, whatever WEB_MFA is: a stolen password
# doesn't open a server. Run as root. apache2 is restarted.
set -Eeuo pipefail

HOME_DIR=/home/passhport
CODE="${HOME_DIR}/passhport"
VENV="${HOME_DIR}/passhport-run-env"
INI=/etc/passhport/passhweb.ini
NAME=passhport-webssh
UNIT="/etc/systemd/system/${NAME}.service"
APACHE="/etc/apache2/conf-available/${NAME}.conf"

die() { echo -e "\033[0;31mERROR: $*\033[0m" >&2; exit 1; }
set_ini() {
    "${VENV}/bin/python3" "${CODE}/tools/updates_scripts/update_helper.py" \
        ini-set "${INI}" Modules WEB_SSH "$1"
}

remove() {
    set_ini False
    a2disconf -q "${NAME}" 2>/dev/null || true
    systemctl disable --quiet --now "${NAME}" 2>/dev/null || true
    rm -f "${UNIT}" "${APACHE}"
    systemctl daemon-reload
}

[ $# -eq 1 ] || set -- help
case "$1" in
    on|off) ;;
    *) sed -n '2,10p' "$0" | sed 's/^# \{0,1\}//'; exit 1 ;;
esac
[ "$(id -u)" -eq 0 ] || die "run as root"
[ -f "${INI}" ] || die "${INI} not found"
command -v a2enconf >/dev/null && [ -d /run/systemd/system ] || \
    die "apache2 and systemd are needed"

if [ "$1" = "off" ]
then
    remove
    systemctl restart apache2
    echo "SSH in the browser is off."
    exit 0
fi

LDAP="$(sed -n 's/^[[:space:]]*LDAP[[:space:]]*=[[:space:]]*//p' "${INI}" | tail -1 | tr -d '[:space:]')"
case "${LDAP,,}" in
    true|yes|1|on) ;;
    *) die "passhweb has no login yet: tools/bin/passhport-first-admin.sh first" ;;
esac
"${VENV}/bin/python3" -c "import terminado" 2>/dev/null || \
    die "terminado is missing: tools/bin/update-passhport.sh first"

cat > "${UNIT}" <<TEXT
# Written by ${CODE}/tools/bin/passhport-webssh.sh
[Unit]
Description=PaSSHport: SSH in the browser
After=network.target

[Service]
User=passhport
WorkingDirectory=${CODE}/passhweb
ExecStart=${VENV}/bin/python3 ${CODE}/passhweb/webssh.py
Environment=LANG=C.UTF-8
NoNewPrivileges=yes
Restart=on-failure
RestartSec=2
TimeoutStopSec=10

[Install]
WantedBy=multi-user.target
TEXT
# For every site of this apache2, as the file of passhweb may have been
# changed. Without a ticket of passhweb, the service refuses everything
cat > "${APACHE}" <<TEXT
# Written by ${CODE}/tools/bin/passhport-webssh.sh
<Location /webssh/>
  ProxyPass ws://127.0.0.1:5002/webssh/
  ProxyPreserveHost On
</Location>
TEXT
systemctl daemon-reload
systemctl enable --quiet "${NAME}"
systemctl restart "${NAME}"
sleep 2
systemctl is-active --quiet "${NAME}" || \
    { remove; die "the service doesn't start: journalctl -u ${NAME}"; }
a2enmod -q proxy proxy_wstunnel >/dev/null
a2enconf -q "${NAME}" >/dev/null
apache2ctl configtest 2>/dev/null || \
    { remove; die "apache2 refuses its configuration, SSH in the browser is off: apache2ctl configtest"; }
set_ini True
systemctl restart apache2
echo "SSH in the browser is on: button \"Connect\" in passhweb."
