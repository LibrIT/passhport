#!/bin/bash
# SSH in the browser: button "Connect" next to the servers in passhweb.
#
#   passhport-webssh.sh on    start the service of the terminals and connect it
#                             to apache2
#   passhport-webssh.sh off   remove them. The open terminals are closed
#   passhport-webssh.sh files on|off
#                             page "Files" too: folders of the servers, files
#                             to download and to send. Each copy is logged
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
        ini-set "${INI}" Modules "$1" "$2"
}
ini_on() {
    case "$(sed -n "s/^[[:space:]]*$1[[:space:]]*=[[:space:]]*//p" "${INI}" | tail -1 | tr -d '[:space:]' | tr '[:upper:]' '[:lower:]')" in
        true|yes|1|on) return 0 ;;
        *) return 1 ;;
    esac
}

remove() {
    set_ini WEB_SSH False
    a2disconf -q "${NAME}" 2>/dev/null || true
    systemctl disable --quiet --now "${NAME}" 2>/dev/null || true
    rm -f "${UNIT}" "${APACHE}"
    systemctl daemon-reload
}

case "$*" in
    on|off|"files on"|"files off") ;;
    *) sed -n '2,13p' "$0" | sed 's/^# \{0,1\}//'; exit 1 ;;
esac
[ "$(id -u)" -eq 0 ] || die "run as root"
[ -f "${INI}" ] || die "${INI} not found"
command -v a2enconf >/dev/null && [ -d /run/systemd/system ] || \
    die "apache2 and systemd are needed"

if [ "$1" = "files" ]
then
    ini_on WEB_SSH || die "SSH in the browser is off: passhport-webssh.sh on first"
    if [ "$2" = "off" ]
    then
        set_ini WEB_FILES False
        systemctl restart "${NAME}" apache2
        echo "The page \"Files\" is off."
        exit 0
    fi
    "${VENV}/bin/python3" -c "import paramiko" 2>/dev/null || \
        die "paramiko is missing: tools/bin/update-passhport.sh first"
    # Then as "on": the file of apache2 may be older than this page
    set_ini WEB_FILES True
fi

if [ "$1" = "off" ]
then
    remove
    systemctl restart apache2
    echo "SSH in the browser is off."
    exit 0
fi

ini_on LDAP || \
    die "passhweb has no login yet: tools/bin/passhport-first-admin.sh first"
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
# Page "Files": no limit on the size (1 GB by default)
<Location /webfiles/>
  ProxyPass http://127.0.0.1:5002/webfiles/
  ProxyPreserveHost On
  LimitRequestBody 0
</Location>
TEXT
systemctl daemon-reload
systemctl enable --quiet "${NAME}"
systemctl restart "${NAME}"
sleep 2
systemctl is-active --quiet "${NAME}" || \
    { remove; die "the service doesn't start: journalctl -u ${NAME}"; }
a2enmod -q proxy proxy_http proxy_wstunnel >/dev/null
a2enconf -q "${NAME}" >/dev/null
apache2ctl configtest 2>/dev/null || \
    { remove; die "apache2 refuses its configuration, SSH in the browser is off: apache2ctl configtest"; }
set_ini WEB_SSH True
systemctl restart apache2
echo "SSH in the browser is on: button \"Connect\" in passhweb."
ini_on WEB_FILES && echo "The page \"Files\" is on." || true
