#!/bin/bash
# Create the first administrator: SSH access, passhweb login, superadmin.
# Called by the installers. Run as root.
set -Euo pipefail

HOME_DIR=/home/passhport
CODE="${HOME_DIR}/passhport"
PYTHON="${HOME_DIR}/passhport-run-env/bin/python3"
HTACCESS=/etc/passhport/htaccess
RED=$'\033[0;31m'; BOLD=$'\033[1m'; END=$'\033[0m'

die() { echo "${RED}ERROR: $*${END}" >&2; exit 1; }
again() { echo "${RED}$*${END}"; }
# Arguments are quoted: they are typed by hand
as_passhport() { su - passhport -c "$(printf '%q ' "$@")" < /dev/null; }
helper() { "${PYTHON}" "${CODE}/tools/updates_scripts/update_helper.py" "$@"; }

[ "$(id -u)" -eq 0 ] || die "run as root"
[ -t 0 ] || die "a terminal is needed"
helper users-without-mfa > /dev/null || die "passhportd doesn't answer"

echo
echo "${BOLD}Your administrator account${END}"
while true
do
    read -r -p "Name (your e-mail for example): " NAME || die "cancelled"
    [ -n "${NAME}" ] || continue
    read -r -p "Your SSH public key (on YOUR computer: cat ~/.ssh/id_ed25519.pub): " KEY || die "cancelled"
    # No second factor: this account must always be able to repair the others
    ANSWER="$(as_passhport "${CODE}/tools/bin/passhport-admin.sh" user create "${NAME}" "${KEY}" --mfa=none 2>&1)"
    helper user-exists "${NAME}" && break
    again "${ANSWER:-Not created}"
done
helper superadmin "${NAME}" || die "${NAME} is not superadmin"
as_passhport "${CODE}/tools/bin/passhport-admin.sh" target adduser "${NAME}" root@localhost > /dev/null 2>&1

echo "Password for the web interface:"
umask 077
[ -f "${HTACCESS}" ] || touch "${HTACCESS}"
until htpasswd -B "${HTACCESS}" "${NAME}"
do
    again "Try again"
done
chown passhport:passhport "${HTACCESS}"
helper ini-set /etc/passhport/passhportd.ini MISC HTACCESSFILE "${HTACCESS}"
helper ini-set /etc/passhport/passhweb.ini Modules LDAP True
systemctl restart apache2

echo
echo "${BOLD}SSH from the browser${END}"
echo "A button \"Connect\" opens a terminal in the web page: no SSH client needed."
echo "A second factor is always asked: a stolen password doesn't open a server."
read -r -p "Allow it? (recommended) [Y/n] " ANSWER || ANSWER=n
case "${ANSWER,,}" in
    n|no|non) echo "Later: ${CODE}/tools/bin/passhport-webssh.sh on" ;;
    *)
        if bash "${CODE}/tools/bin/passhport-webssh.sh" on
        then
            read -r -p "Copy files from the browser too? Each copy is logged. [y/N] " ANSWER || ANSWER=n
            case "${ANSWER,,}" in
                y|yes|o|oui) bash "${CODE}/tools/bin/passhport-webssh.sh" files on ;;
                *) echo "Later: ${CODE}/tools/bin/passhport-webssh.sh files on" ;;
            esac
        else
            again "SSH from the browser is not started"
        fi ;;
esac

# Not in a container: its image must have the relay, see docker.rst
if [ -S /run/systemd/private ] || [ -x /opt/passhport-rdp/bin/freerdp-proxy ]
then
    echo
    echo "${BOLD}Windows servers${END}"
    echo "Their remote desktop goes through PaSSHport too: same accesses, same second"
    echo "factor, and each session is recorded. It takes a few minutes to install."
    read -r -p "Do you have Windows servers? [y/N] " ANSWER || ANSWER=n
    case "${ANSWER,,}" in
        y|yes|o|oui) bash "${CODE}/tools/bin/passhport-rdp.sh" on || again "The remote desktop is not started" ;;
        *) echo "Later: ${CODE}/tools/bin/passhport-rdp.sh on" ;;
    esac
fi

HOST="$(hostname -f 2>/dev/null || hostname)"
# In a container, the ports seen from outside
SSH="ssh passhport@${HOST}"
[ "${SSH_PORT:-22}" = 22 ] || SSH="ssh -p ${SSH_PORT} passhport@${HOST}"
WEB="https://${HOST}/"
[ "${WEB_PORT:-443}" = 443 ] || WEB="https://${HOST}:${WEB_PORT}/"
echo
echo "${BOLD}Ready.${END}  SSH: ${SSH}    Web: ${WEB}"
