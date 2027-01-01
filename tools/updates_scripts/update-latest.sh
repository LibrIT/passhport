#!/bin/bash
# Bring a PaSSHport bastion to the version of this checkout, from any
# supported version (3.0 or later). Run as root once the new code is in
# place: update-passhport.sh runs it after the code update, or by hand:
#
#   su passhport -c "git -C /home/passhport/passhport pull"
#   bash /home/passhport/passhport/tools/updates_scripts/update-latest.sh
#
#   update-latest.sh [-y] [-n] [-k]
#     -y   no question: no new feature is enabled, the summary lists what is
#          left to do. The website still asks everybody a second factor (5.0)
#     -n   no backup (made by update-passhport.sh when it runs this script)
#     -k   create the TOTP key file if missing
#
# Steps: backup, Python requirements, database migrations, version scripts
# (tools/updates_scripts/update<YYYYMM>.sh, in order: each one can run
# several times), restart, configuration of the new features (one question
# per feature, with its impact), checks, summary: done, to do, recommended.
# -E: the ERR trap (restore hint) also fires inside functions
set -Eeuo pipefail

CODE="$(cd "$(dirname "$0")/../.." && pwd)"
HOME_DIR=/home/passhport
VENV="${UPDATE_VENV:-${HOME_DIR}/passhport-run-env}"
CONF_DIR=/etc/passhport
INI="${CONF_DIR}/passhportd.ini"
WEB_INI="${CONF_DIR}/passhweb.ini"
PYTHON="${VENV}/bin/python3"
HELPER="${CODE}/tools/updates_scripts/update_helper.py"
ARCHIVE="${UPDATE_ARCHIVE:-}"
YES="${UPDATE_YES:-0}"
CREATE_KEY="${UPDATE_CREATE_KEY:-0}"
BACKUP=1
[ -n "${UPDATE_ARCHIVE+set}" ] && BACKUP=0

usage() { sed -n '2,18p' "$0" | sed 's/^# \{0,1\}//'; exit "${1:-0}"; }
while getopts "ynkh" OPTION
do
    case "${OPTION}" in
        y) YES=1 ;;
        n) BACKUP=0 ;;
        k) CREATE_KEY=1 ;;
        h) usage 0 ;;
        *) usage 1 ;;
    esac
done
# No terminal: no question
[ -t 0 ] || YES=1

die() {
    echo -e "\033[0;31mERROR: $*\033[0m" >&2
    [ "$(type -t restore_hint)" = function ] && restore_hint
    exit 1
}
step() { echo -e "\n\033[0;34m==> $*\033[0m"; }
explain() { echo -e "\033[0;33m$*\033[0m"; }
as_passhport() { su - passhport -c "$1"; }
helper() { "${PYTHON}" "${HELPER}" "$@"; }
ini_get() {
    [ -f "$1" ] || return 0
    tr -d '\r' < "$1" | \
        sed -n "s/^[[:space:]]*$2[[:space:]]*=[[:space:]]*//p" | tail -1 | \
        sed 's/[[:space:]]*$//'
}
ini_value() { ini_get "${INI}" "$1"; }
is_true() { case "${1,,}" in true|yes|1|on) return 0 ;; *) return 1 ;; esac; }
# ask "question" default(y|n): 0 for yes
ask() {
    local answer
    [ "${YES}" -eq 1 ] && return 1
    read -r -p "$1 " answer < /dev/tty || answer=""
    answer="${answer:-$2}"
    case "${answer,,}" in y|yes|o|oui) return 0 ;; *) return 1 ;; esac
}
# Commands given in the summary: with sudo when the system has it
if command -v sudo >/dev/null
then
    SUDO="sudo "
    AS_ROOT=""
else
    SUDO=""
    AS_ROOT=" (as root)"
fi

# Setting absent from the file of this bastion: never asked again once answered
is_new() { ! grep -qE "^[[:space:]]*$2[[:space:]]*=" "$1"; }
# new_setting file section key "value if yes" "value if no" "text for yes"
#   Asks the question (default: no). "no" writes the value which changes nothing.
new_setting() {
    [ "${YES}" -eq 1 ] && return 1
    if ask "Enable it? [y/N]" n
    then
        helper ini-set "$1" "$2" "$3" "$4" && RESTART_NEEDED=1 && DONE+=("$6")
    else
        helper ini-set "$1" "$2" "$3" "$5"
        ADVICE+=("not enabled: $3 (change it in $1, section [$2])")
    fi
}

# add_section NAME: copy this section of the shipped passhportd.ini, with its
# comments, if the one of this bastion doesn't have it: easy to find
add_section() {
    grep -q "^[[:space:]]*\\[$1\\]" "${INI}" && return 0
    { echo; tr -d '\r' < "${CODE}/passhportd/passhportd.ini" | \
        awk -v name="[$1]" '/^\[/ { found = ($0 == name) } found'; } >> "${INI}"
}

# Print a file of the version installed before this update, fail if it had no
# such file or if this version is unknown (script run by hand)
previous_file() {
    [ -n "${UPDATE_FROM:-}" ] && \
        as_passhport "git -C '${CODE}' show '${UPDATE_FROM}:$1'" 2>/dev/null
}
DONE=()
TODO=()
ADVICE=()
RESTART_NEEDED=0
summary() {
    local line
    step "Summary"
    echo "Version: ${UPDATE_FROM:-?} -> $(as_passhport "git -C '${CODE}' describe --tags --always" 2>/dev/null || echo ?)"
    [ -n "${ARCHIVE}" ] && echo "Backup: ${ARCHIVE}"
    if [ "${#DONE[@]}" -gt 0 ]
    then
        echo -e "\n\033[0;32mDone:\033[0m"
        for line in "${DONE[@]}"; do echo -e "  - ${line}"; done
    fi
    if [ "${#TODO[@]}" -gt 0 ]
    then
        echo -e "\n\033[0;31mTo do:\033[0m"
        for line in "${TODO[@]}"; do echo -e "  - ${line}"; done
    fi
    if [ "${#ADVICE[@]}" -gt 0 ]
    then
        echo -e "\n\033[0;33mRecommended:\033[0m"
        for line in "${ADVICE[@]}"; do echo -e "  - ${line}"; done
    fi
    # Only once: when the previous version (before 4.0) didn't have them
    if ! previous_file tools/updates_scripts/update-latest.sh >/dev/null
    then
        echo -e "\nNew, optional (see the documentation): passh-ssh-config for the users' ~/.ssh,"
        echo "scp/sftp/rsync without -O, API tokens for a remote passhport-admin, several"
        echo "SSH keys per user (passhport-admin user addkey), backups (passhport-backup.sh)."
        echo "Changes: ${CODE}/CHANGELOG.md, docs/installation-and-configuration/upgrade.rst"
    fi
}
restore_hint() {
    if [ -n "${ARCHIVE}" ]
    then
        echo "To go back: bash ${CODE}/tools/bin/passhport-restore.sh -c ${ARCHIVE}" >&2
    fi
}
trap 'echo "Update failed." >&2; restore_hint' ERR

restart() {
    if systemctl is-active --quiet apache2 2>/dev/null
    then
        # Terminals of the browser (passhport-webssh.sh), if they are used
        systemctl try-restart passhport-webssh 2>/dev/null || true
        systemctl restart apache2
        sleep 2
    else
        TODO+=("apache2 is not running: restart passhportd and passhweb yourself")
    fi
    RESTART_NEEDED=0
}

###############################################################################
step "Checks"
[ "$(id -u)" -eq 0 ] || die "run as root"
[ -x "${PYTHON}" ] || die "${PYTHON} not found"
# The Python packages need 3.10 (Debian 11 has 3.9): stop before any change
if ! "${PYTHON}" -c 'import sys; sys.exit(sys.version_info < (3, 10))'
then
    BACK="${UPDATE_FROM:-$(as_passhport "git -C '${CODE}' rev-parse -q --verify --short ORIG_HEAD" 2>/dev/null || true)}"
    [ -n "${BACK}" ] || BACK="<previous version>"
    die "$("${PYTHON}" -V) is too old: this version needs Python 3.10 or later (Debian 12 or 13).
Only the code changed. Put the previous one back now:
  su - passhport -c \"git -C '${CODE}' reset --keep '${BACK}'\"
Then upgrade Debian, recreate the Python environment, and update again:
  su - passhport -c \"python3 -m venv --clear '${VENV}' && '${VENV}/bin/pip' install -r '${CODE}/requirements.txt'\""
fi
[ -f "${INI}" ] || die "${INI} not found"

DB_URI="$(ini_value SQLALCHEMY_DATABASE_URI)"
db_revision() {
    "${PYTHON}" - "${DB_URI}" <<'EOF'
import sys
from sqlalchemy import create_engine, inspect, text
engine = create_engine(sys.argv[1])
with engine.connect() as c:
    tables = inspect(c).get_table_names()
    if "alembic_version" in tables:
        print(",".join(r[0] for r in c.execute(text("select version_num from alembic_version"))) or "empty")
    elif "user" in tables:
        print("unmanaged")
    else:
        print("nodatabase")
EOF
}
FOUND=""
REVISION="$(db_revision)" || die "cannot read the database (${INI}: SQLALCHEMY_DATABASE_URI)"
case "${REVISION}" in
    unmanaged|empty)
        # Old installations: the revision was not written in the database
        FOUND="$("${PYTHON}" "${CODE}/tools/updates_scripts/update_helper.py" db-find "${DB_URI}")" || \
            die "unknown database: this version updates PaSSHport 2.5 or later"
        REVISION="${FOUND}"
        echo "The database doesn't know its revision, found: ${FOUND}" ;;
    nodatabase)
        die "no PaSSHport database found: install it first" ;;
esac
echo "Code: ${CODE}, database revision ${REVISION}"

###############################################################################
if [ "${BACKUP}" -eq 1 ]
then
    step "Backup"
    # After a "git pull", ORIG_HEAD is the code that matches the database:
    # recorded in the backup so that passhport-restore.sh -c brings it back
    HEAD_COMMIT="$(as_passhport "git -C '${CODE}' rev-parse HEAD")"
    OLD_COMMIT="$(as_passhport "git -C '${CODE}' rev-parse -q --verify ORIG_HEAD" 2>/dev/null || true)"
    if [ -z "${OLD_COMMIT}" ] || [ "${OLD_COMMIT}" = "${HEAD_COMMIT}" ]
    then
        OLD_COMMIT="${HEAD_COMMIT}"
        echo "Note: previous code unknown (no git pull?): the backup records the current code."
    fi
    UPDATE_FROM="${UPDATE_FROM:-$(as_passhport "git -C '${CODE}' describe --tags --always '${OLD_COMMIT}'")}"
    ARCHIVE="$(CODE_COMMIT="${OLD_COMMIT}" PASSHPORT_DIR="${CODE}" PASSHPORT_RUN_ENV="${VENV}" \
               bash "${CODE}/tools/bin/passhport-backup.sh")" || die "backup failed"
    echo "Backup: ${ARCHIVE}"
fi

###############################################################################
step "Python requirements"
PACKAGES="$(as_passhport "'${VENV}/bin/pip' freeze" 2>/dev/null || true)"
as_passhport "'${VENV}/bin/pip' install --quiet -r '${CODE}/requirements.txt'"
if [ "${PACKAGES}" != "$(as_passhport "'${VENV}/bin/pip' freeze" 2>/dev/null || true)" ]
then
    DONE+=("Python packages updated")
fi

###############################################################################
step "Database migrations"
if [ -n "${FOUND}" ]
then
    as_passhport "cd '${CODE}/passhportd' && '${PYTHON}' -c \
        'from app import app; from flask_migrate import stamp; \
         app.app_context().push(); stamp(directory=\"migrations\", revision=\"${FOUND}\")'"
    DONE+=("database repaired: its revision (${FOUND}) was missing")
fi
as_passhport "cd '${CODE}/passhportd' && '${PYTHON}' -c \
    'from app import app; from flask_migrate import upgrade; \
     app.app_context().push(); upgrade(directory=\"migrations\")'"
NEW_REVISION="$(db_revision)"
if [ "${NEW_REVISION}" != "${REVISION}" ]
then
    DONE+=("database migrated: ${REVISION} -> ${NEW_REVISION}")
fi

###############################################################################
step "Version scripts"
SCRIPT_OUTPUT="$(mktemp)"
for script in "${CODE}"/tools/updates_scripts/update[0-9]*.sh
do
    echo "$(basename "${script}"):"
    bash "${script}" 2>&1 | sed '/^Nothing to do/d; s/^/    /' | tee -a "${SCRIPT_OUTPUT}"
done
# Lines of authorized_keys without "restrict" (update202612.sh)
RESTRICTED="$(sed -n 's/^ *\([0-9][0-9]* line(s) restricted .*\)/\1/p' "${SCRIPT_OUTPUT}")"
if [ -n "${RESTRICTED}" ]
then
    DONE+=("SSH forwarding disabled: ${RESTRICTED}")
elif grep -q "WARNING" "${SCRIPT_OUTPUT}"
then
    TODO+=("authorized_keys: $(sed -n 's/^ *WARNING: //p' "${SCRIPT_OUTPUT}" | head -1)")
fi
rm -f "${SCRIPT_OUTPUT}"

###############################################################################
step "Restart"
restart
if as_passhport "'${PYTHON}' '${CODE}/tools/bin/passhportd-call' api/v1/users" >/dev/null
then
    DONE+=("passhportd restarted and answering")
else
    die "passhportd does not answer (see /var/log/apache2/error.log)"
fi
# From here, the bastion runs the new version: a failure is not a reason
# to restore the backup any more
trap - ERR
set +e

###############################################################################
step "Configuration of the new features"

# --- passhweb login ----------------------------------------------------------
if [ -f "${WEB_INI}" ] && [ -e /etc/apache2/sites-enabled/passhweb.conf ]
then
    WEB_LDAP="$(ini_get "${WEB_INI}" LDAP)"
    WEB_ANON="$(ini_get "${WEB_INI}" ANONYMOUS_ADMIN)"
    if is_true "${WEB_LDAP}"
    then
        : # nothing to say
    elif is_true "${WEB_ANON}"
    then
        ADVICE+=("passhweb: ANONYMOUS_ADMIN = True gives superadmin rights to every visitor: configure LDAP or an htaccess file (docs: installation-on-debian.rst, 'Web interface login')")
    else
        echo
        explain "passhweb (web interface): it now REFUSES every login while no authentication"
        explain "is configured. Before, every visitor was superadmin without a password."
        explain "An htaccess file gives logins to PaSSHport users (bcrypt passwords); LDAP is"
        explain "the other choice (see the documentation)."
        if ask "Create an htaccess login for an administrator now? [y/N]" n
        then
            read -r -p "PaSSHport user name of the administrator: " WEB_ADMIN < /dev/tty
            HTACCESS="$(ini_value HTACCESSFILE)"
            case "${HTACCESS}" in /*) ;; *) HTACCESS="${CONF_DIR}/htaccess" ;; esac
            if [ -z "${WEB_ADMIN}" ] || ! helper user-exists "${WEB_ADMIN}"
            then
                TODO+=("passhweb login: \"${WEB_ADMIN}\" is not a PaSSHport user. Create it (passhport-admin user create), then follow installation-on-debian.rst, 'Web interface login'")
            elif ! command -v htpasswd >/dev/null
            then
                TODO+=("passhweb login: htpasswd not found (apt install apache2-utils), then follow installation-on-debian.rst, 'Web interface login'")
            else
                HTFLAGS="-B"
                [ -f "${HTACCESS}" ] || HTFLAGS="-B -c"
                # htpasswd asks the password itself
                # shellcheck disable=SC2086
                if htpasswd ${HTFLAGS} "${HTACCESS}" "${WEB_ADMIN}" < /dev/tty
                then
                    chown passhport:passhport "${HTACCESS}"
                    chmod 600 "${HTACCESS}"
                    helper ini-set "${INI}" MISC HTACCESSFILE "${HTACCESS}"
                    helper ini-set "${WEB_INI}" Modules LDAP True
                    helper superadmin "${WEB_ADMIN}"
                    RESTART_NEEDED=1
                    DONE+=("passhweb: login of ${WEB_ADMIN} in ${HTACCESS} (superadmin). Other logins: ${SUDO}htpasswd -B ${HTACCESS} <name>${AS_ROOT}")
                else
                    TODO+=("passhweb login: htpasswd failed. Follow installation-on-debian.rst, 'Web interface login'")
                fi
            fi
        else
            TODO+=("passhweb refuses every login until LDAP or an htaccess file is configured: installation-on-debian.rst, 'Web interface login'")
        fi
    fi

    # Cookies are HTTPS only
    if ! grep -qiE '^[[:space:]]*SSLEngine[[:space:]]+on' /etc/apache2/sites-enabled/passhweb.conf && \
       ! [ "$(ini_get "${WEB_INI}" COOKIE_SECURE | tr 'A-Z' 'a-z')" = "false" ]
    then
        TODO+=("passhweb is not served over HTTPS (no SSLEngine on in passhweb.conf): its cookies are now HTTPS only, so logins fail. Serve it over HTTPS (recommended) or set COOKIE_SECURE = False in [Misc] of ${WEB_INI}")
    fi
fi

# --- passhweb: second factor, for everybody since 5.0 -------------------------
# Only once: an admin who changes it afterwards keeps their choice
MFA_NEWS="# Second factor for everybody since PaSSHport 5.0. Locked out? off"
if [ -f "${WEB_INI}" ] && is_true "$(ini_get "${WEB_INI}" LDAP)" && \
   ! grep -qF "${MFA_NEWS}" "${WEB_INI}"
then
    if [ "$(ini_get "${WEB_INI}" WEB_MFA | tr 'A-Z' 'a-z')" != "all" ]
    then
        echo
        explain "BREAKING NEWS - A second factor is now mandatory to log in to the website, for everybody."
        explain "Don't worry, it can be the SSH key they already have: after the password, the page gives"
        explain "the command to type, 'ssh passhport@bastion passh-login'. Or the code of their phone."
        explain "Your company has a SSO (Keycloak...) with a second factor? It is enough:"
        explain "${SUDO}${CODE}/tools/bin/passhport-sso.sh on${AS_ROOT}"
        DONE+=("website: a second factor is now MANDATORY for everybody (their SSH key is enough, with passh-login): tell your users. Locked out? Set WEB_MFA = off in ${WEB_INI} and restart apache2")
        RESTART_NEEDED=1
    fi
    helper ini-set "${WEB_INI}" Modules WEB_MFA all
    sed -i "s/^[[:space:]]*WEB_MFA[[:space:]]*=/${MFA_NEWS}\n&/" "${WEB_INI}"
fi

# --- passhweb: own sessions ---------------------------------------------------
if [ -f "${WEB_INI}" ] && is_true "$(ini_get "${WEB_INI}" LDAP)" && \
   is_new "${WEB_INI}" OWN_SESSIONS && [ "${YES}" -ne 1 ]
then
    echo
    explain "NEW - Each user can read their own sessions in the website: list, replay, search."
    explain "Never the ones of the others."
    new_setting "${WEB_INI}" Modules OWN_SESSIONS True False \
        "website: the users can read their own sessions (OWN_SESSIONS)"
fi

# --- Users who left the LDAP --------------------------------------------------
LDAP_URL="$(ini_value LDAP_PROVIDER_URL)"
if is_true "$(ini_get "${WEB_INI}" LDAP)" && is_new "${INI}" LDAP_CHECK && \
   [[ "$(ini_value HTACCESSFILE)" =~ ^(None)?$ ]] && [ "${YES}" -ne 1 ]
then
    case "${LDAP_URL}" in
        ""|undefined|ldap.passhport.org) ;;
        *)
            echo
            explain "NEW - PaSSHport can look at your LDAP twice an hour. Who is not there any more, or is"
            explain "disabled there, loses every access at once, SSH too. Nobody is deleted: they are shown"
            explain "on the dashboard, to keep as local accounts or to delete. Who was never in the LDAP"
            explain "(scripts...) and the local accounts don't change."
            new_setting "${INI}" LDAP LDAP_CHECK True False \
                "the users who leave the LDAP lose their accesses (LDAP_CHECK)" ;;
    esac
fi

# --- passhweb: SSH in the browser ---------------------------------------------
WEBSSH="${CODE}/tools/bin/passhport-webssh.sh"
if [ -f "${WEB_INI}" ] && is_true "$(ini_get "${WEB_INI}" LDAP)" && \
   is_new "${WEB_INI}" WEB_SSH && [ "${YES}" -ne 1 ]
then
    echo
    explain "NEW - SSH from the browser: a button 'Connect' in passhweb opens a terminal, no SSH"
    explain "client needed. A second factor is always asked: a stolen password doesn't open a server."
    if ask "Allow it? [y/N]" n
    then
        if bash "${WEBSSH}" on
        then
            DONE+=("passhweb: SSH from the browser. To stop it: ${SUDO}${WEBSSH} off${AS_ROOT}")
        else
            TODO+=("SSH from the browser is not started: ${SUDO}${WEBSSH} on${AS_ROOT}")
        fi
    else
        helper ini-set "${WEB_INI}" Modules WEB_SSH False
        ADVICE+=("not enabled: SSH from the browser (${SUDO}${WEBSSH} on${AS_ROOT})")
    fi
fi

# --- Files in the browser: only with SSH in the browser -----------------------
if [ -f "${WEB_INI}" ] && is_true "$(ini_get "${WEB_INI}" WEB_SSH)" && \
   is_new "${WEB_INI}" WEB_FILES && [ "${YES}" -ne 1 ]
then
    echo
    explain "NEW - Files from the browser: a page to open the folders of a server, download and send"
    explain "files. Same second factor as the terminal, each copy is written in the sessions."
    if ask "Allow it? [y/N]" n
    then
        if bash "${WEBSSH}" files on
        then
            DONE+=("passhweb: page Files. To stop it: ${SUDO}${WEBSSH} files off${AS_ROOT}")
        else
            TODO+=("the page Files is not started: ${SUDO}${WEBSSH} files on${AS_ROOT}")
        fi
    else
        helper ini-set "${WEB_INI}" Modules WEB_FILES False
        ADVICE+=("not enabled: files from the browser (${SUDO}${WEBSSH} files on${AS_ROOT})")
    fi
fi

# --- Remote desktop -----------------------------------------------------------
RDP="${CODE}/tools/bin/passhport-rdp.sh"
if is_new "${INI}" RDP && [ "${YES}" -ne 1 ]
then
    echo
    explain "NEW - Remote desktop of the Windows servers, through PaSSHport: same accesses, same second"
    explain "factor, and each session is recorded. A few minutes to install, and the port 3389 to open"
    explain "to your users."
    if ask "Do you have Windows servers? [y/N]" n
    then
        if bash "${RDP}" on
        then
            DONE+=("remote desktop. To stop it: ${SUDO}${RDP} off${AS_ROOT}")
        else
            TODO+=("the remote desktop is not started: ${SUDO}${RDP} on${AS_ROOT}")
        fi
    else
        helper ini-set "${INI}" RDP RDP False
        ADVICE+=("not enabled: remote desktop of the Windows servers (${SUDO}${RDP} on${AS_ROOT})")
    fi
elif is_true "$(ini_get "${INI}" RDP)" && [ -d /run/systemd/system ]
then
    # Its programs come with this version
    if bash "${RDP}" on > /dev/null
    then
        DONE+=("remote desktop: updated, the open ones were closed")
    else
        TODO+=("the remote desktop doesn't start: ${SUDO}${RDP} on${AS_ROOT}")
    fi
fi

# --- MFA: settings ------------------------------------------------------------
if is_new "${INI}" FIDO2_GRACE_MINUTES && [ "${YES}" -ne 1 ]
then
    echo
    explain "NEW - Grace time of the security keys: a user with a YubiKey touches it once, then"
    explain "their usual SSH key works for 60 minutes from the same address."
    new_setting "${INI}" MFA FIDO2_GRACE_MINUTES 60 0 \
        "MFA: grace time of 60 minutes after a security key"
fi
if is_new "${INI}" DEFAULT_MFA_METHOD && [ "${YES}" -ne 1 ]
then
    echo
    explain "NEW - Second factor for the NEW users: each one chooses a phone or a security key at"
    explain "their first connection. The existing users don't change."
    new_setting "${INI}" MFA DEFAULT_MFA_METHOD choice none \
        "MFA: the new users choose a second factor. For an account used by a script: passhport-admin user create ... --mfa=none"
fi

# --- users: age of the SSH keys ----------------------------------------------
# A section added now has the shipped values: the questions are still to ask
NEW_SSHKEYS=0
grep -q "^[[:space:]]*\[SSHKEYS\]" "${INI}" || NEW_SSHKEYS=1
if is_new "${INI}" SSH_KEY_REMINDER
then
    add_section SSHKEYS
    # Not answered yet: a comment, so that the next update asks again
    sed -i 's/^SSH_KEY_REMINDER/#&/' "${INI}"
    if [ "${YES}" -ne 1 ]
    then
        echo
        explain "NEW - Age of the SSH keys: the dashboard lists the keys older than 2 years. PaSSHport"
        explain "can also remind their users when they connect, and send you the list every month."
        new_setting "${INI}" SSHKEYS SSH_KEY_REMINDER True False \
            "SSH keys: reminder for the keys older than 2 years (SSH_KEY_MAX_DAYS in ${INI})"
    else
        ADVICE+=("SSH keys: reminder for the old ones: SSH_KEY_REMINDER = True in ${INI}, section [SSHKEYS]")
    fi
fi
if is_new "${INI}" SSH_KEY_SELF_SERVICE || [ "${NEW_SSHKEYS}" -eq 1 ]
then
    sed -i 's/^SSH_KEY_SELF_SERVICE/#&/' "${INI}"
    if [ "${YES}" -ne 1 ]
    then
        echo
        explain "NEW - The users change their SSH key themselves: 'ssh -t passhport@bastion passh-add-key', then"
        explain "'passh-rm-key' for the old one. Their second factor is asked as for a login, and you get a mail."
        new_setting "${INI}" SSHKEYS SSH_KEY_SELF_SERVICE True False \
            "SSH keys: the users change their key themselves (passh-add-key, passh-rm-key)"
    else
        ADVICE+=("SSH keys: the users can change theirs: SSH_KEY_SELF_SERVICE = True in ${INI}, section [SSHKEYS]")
    fi
fi

# --- unusual connections -----------------------------------------------------
if is_new "${INI}" ALERTS
then
    if [ "${YES}" -ne 1 ]
    then
        echo
        explain "NEW - Alerts: a mail when a user connects after 90 days without connection, and when a"
        explain "user connects to a target for the first time (NOTIF_TO in ${INI})."
        new_setting "${INI}" NOTIFICATIONS ALERTS True False \
            "alerts: mail for the unusual connections (ALERT_UNUSED_DAYS in ${INI})"
    else
        ADVICE+=("alerts: mail for the unusual connections: ALERTS = True in ${INI}, section [NOTIFICATIONS]")
    fi
fi

# --- retention of the logs ---------------------------------------------------
if is_new "${INI}" LOG_RETENTION_DAYS
then
    if [ "${YES}" -ne 1 ]
    then
        echo
        explain "NEW - Retention of the logs (GDPR): the connections and the recordings of the sessions"
        explain "older than one year are deleted FOR GOOD, every day. Without it, they are kept forever."
        new_setting "${INI}" MISC LOG_RETENTION_DAYS 365 0 \
            "logs: deleted after 365 days (LOG_RETENTION_DAYS in ${INI})"
    else
        ADVICE+=("logs kept forever. To delete them after one year (GDPR): LOG_RETENTION_DAYS = 365 in ${INI}, section [MISC]")
    fi
fi

# --- targets: dedicated SSH keys and rescue key ------------------------------
add_section TARGETKEYS
KEY_DAYS="$(ini_value TARGET_KEY_DAYS)"
KEY_DAYS="replaced after ${KEY_DAYS:-30} days (TARGET_KEY_DAYS in ${INI})"
if [ ! -s "${HOME_DIR:-/home/passhport}/.ssh/rescue.pub" ]
then
    if [ "${YES}" -ne 1 ]
    then
        echo
        explain "NEW - One SSH key per target: PaSSHport gives each one its own, changed every month at"
        explain "the end of a session: a stolen key of the bastion no longer opens every target."
        explain "It first needs a RESCUE KEY, shown once, to save OFFLINE: it is your only way"
        explain "to the targets if PaSSHport is lost. Nothing changes on the targets without it."
    fi
    if ask "Create the rescue key now (have your password manager ready)? [y/N]" n && \
       "${CODE}/tools/bin/passhport-rescue-key.sh" < /dev/tty
    then
        DONE+=("targets: rescue key created. Each target gets its own SSH key at the end of its next session, ${KEY_DAYS}. To stop it: passhweb, Targets")
    else
        ADVICE+=("targets: they all share the key of the bastion. For one key per target, create the rescue key: ${SUDO}${CODE}/tools/bin/passhport-rescue-key.sh${AS_ROOT}")
    fi
fi

# --- sshd: no forwarding for the passhport account ---------------------------
if command -v sshd >/dev/null
then
    SSHD_EFFECTIVE="$(sshd -T -C user=passhport,host=localhost,addr=127.0.0.1 2>/dev/null)"
    if [ -z "${SSHD_EFFECTIVE}" ]
    then
        ADVICE+=("sshd configuration not readable by this script: check that forwarding is disabled for passhport: ${SUDO}sshd -T -C user=passhport,host=localhost,addr=127.0.0.1 | grep -i forwarding${AS_ROOT}")
    elif ! echo "${SSHD_EFFECTIVE}" | grep -qiE '^(disableforwarding yes|allowtcpforwarding no)'
    then
        echo
        explain "sshd allows TCP forwarding to the passhport account. The PaSSHport lines of"
        explain "authorized_keys now refuse it (restrict), but a line added by hand would let"
        explain "its owner reach any host the bastion sees (local API included), with no trace"
        explain "in PaSSHport. Adding 'Match User passhport / DisableForwarding yes' at the end"
        explain "of /etc/ssh/sshd_config closes it for good. No impact on PaSSHport."
        if ask "Add it to /etc/ssh/sshd_config and reload sshd? [y/N]" n
        then
            SSHD_BACKUP="/etc/ssh/sshd_config.$(date +%Y%m%d%H%M%S).bak"
            cp -p /etc/ssh/sshd_config "${SSHD_BACKUP}"
            printf '\n# PaSSHport: no forwarding for the bastion account\nMatch User passhport\n    DisableForwarding yes\n' >> /etc/ssh/sshd_config
            if sshd -t
            then
                systemctl reload ssh 2>/dev/null || systemctl reload sshd 2>/dev/null
                DONE+=("sshd: Match User passhport / DisableForwarding yes added (copy: ${SSHD_BACKUP})")
            else
                cp -p "${SSHD_BACKUP}" /etc/ssh/sshd_config
                TODO+=("sshd refused the change (restored): add 'Match User passhport' / 'DisableForwarding yes' by hand at the end of /etc/ssh/sshd_config")
            fi
        else
            ADVICE+=("disable forwarding for passhport in sshd (authorized_keys lines added by hand would allow it):
      printf '\\\\nMatch User passhport\\\\n    DisableForwarding yes\\\\n' | ${SUDO}tee -a /etc/ssh/sshd_config
      ${SUDO}sshd -t && ${SUDO}systemctl reload ssh${AS_ROOT}")
        fi
    fi
fi

# --- MFA: TOTP key file -------------------------------------------------------
KEY_FILE="$(ini_value TOTP_KEY_FILE)"
KEY_FILE="${KEY_FILE:-${CONF_DIR}/mfa.key}"
if [ ! -f "${KEY_FILE}" ]
then
    if [ "${CREATE_KEY}" -ne 1 ]
    then
        echo
        explain "MFA (new, per user, off by default): the totp and choice methods need a key"
        explain "file that encrypts the TOTP secrets (${KEY_FILE}). It is a secret: it is"
        explain "in the backups, and must be the same on every node sharing the database."
        explain "Creating it changes nothing for the users."
        ask "Create it now? [Y/n]" y && CREATE_KEY=1
    fi
    if [ "${CREATE_KEY}" -eq 1 ]
    then
        ( umask 077; "${PYTHON}" -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())" > "${KEY_FILE}" )
        chown passhport:passhport "${KEY_FILE}"
        chmod 600 "${KEY_FILE}"
        RESTART_NEEDED=1
        DONE+=("MFA: TOTP key file created (${KEY_FILE})")
    else
        ADVICE+=("MFA: no TOTP key file, the totp and choice methods are refused until it exists: rerun with -k, or see mfa.rst")
    fi
fi

# --- MFA: users without a method ------------------------------------------------
if [ -f "${KEY_FILE}" ]
then
    [ "${RESTART_NEEDED}" -eq 1 ] && restart
    NO_MFA="$(helper users-without-mfa 2>/dev/null)"
    NO_MFA_COUNT="$(echo "${NO_MFA}" | wc -w)"
    if [ "${NO_MFA_COUNT}" -gt 0 ]
    then
        echo
        explain "${NO_MFA_COUNT} user(s) have no MFA. With the 'choice' method, each one picks TOTP"
        explain "(phone application, QR code in the SSH menu) or a security key at the next"
        explain "interactive login, within TOTP_ENROLL_HOURS. Then: a code at each menu login;"
        explain "scp, rsync and direct commands need a code typed in the menu during the last"
        explain "GRACE_MINUTES. Accounts used by scripts (no menu) must stay 'none'."
        explain "Per user later: passhport-admin user setmfa <method> <names> (or --usergroup)."
        if ask "Enable MFA ('choice') for these ${NO_MFA_COUNT} user(s) now? [y/N]" n
        then
            echo "Users: ${NO_MFA}"
            if ask "Confirm? [y/N]" n && \
               helper mfa-choice ${NO_MFA}
            then
                DONE+=("MFA: method 'choice' for ${NO_MFA_COUNT} user(s)")
            else
                ADVICE+=("MFA not enabled: passhport-admin user setmfa choice --usergroup=<group> (mfa.rst)")
            fi
        else
            ADVICE+=("MFA available: passhport-admin user setmfa choice --usergroup=<group> --dry-run (mfa.rst)")
        fi
    fi
fi

[ "${RESTART_NEEDED}" -eq 1 ] && restart

###############################################################################
step "Checks"

# Certificate of passhportd (checked by passhweb and the passhport script)
if ! CERT_MSG="$(helper cert-check 2>&1)"
then
    TODO+=("${CERT_MSG}. passhweb now checks it: the certificate must name PASSHPORTD_HOSTNAME (docs: renew-certificate.rst)")
fi

# Its end: SSH stops that day. The installers gave it one year
CERT_FILE="${HOME_DIR}/certs/cert.pem"
if [ -f "${CERT_FILE}" ] && \
   ! openssl x509 -in "${CERT_FILE}" -noout -checkend $((366 * 86400)) >/dev/null
then
    CERT_END="$(openssl x509 -in "${CERT_FILE}" -noout -enddate | cut -d= -f2)"
    CERT_NEW="${CODE}/tools/bin/passhport-certificate.sh"
    explain "The certificate of passhportd ends on ${CERT_END}: nobody can connect after it, SSH included."
    if ask "Make a new one for 10 years, with the same key and names? [y/N]" n
    then
        bash "${CERT_NEW}" new && DONE+=("new certificate of passhportd, for 10 years") || \
            TODO+=("the certificate of passhportd ends on ${CERT_END}: renew it, or nobody can connect any more")
    else
        TODO+=("the certificate of passhportd ends on ${CERT_END}, then nobody can connect any more. New one: ${SUDO}${CERT_NEW} new${AS_ROOT}")
    fi
fi

# Passwords of the LDAP and of the database: 4.6 and before left it readable
if [ -f "${INI}" ] && [ -n "$(find "${INI}" -perm /007)" ]
then
    chown root:passhport "${INI}" && chmod 640 "${INI}" && \
        DONE+=("${INI}: only readable by root and passhport")
fi

# LDAP: STARTTLS by default
if is_true "$(ini_get "${WEB_INI}" LDAP)"
then
    if ! LDAP_MSG="$(helper ldap-check 2>&1)"
    then
        TODO+=("${LDAP_MSG}. LDAP connections now start with STARTTLS: set LDAP_TLS = ldaps (port 636) or, if the server has no TLS at all, none (passwords in clear) in [LDAP] of ${INI}")
    fi
fi

# SALT of the stored target passwords
SALT="$(ini_value SALT | tr -d '"')"
SALT_FILE="$(ini_value SALT_FILE)"
SALT_FILE="${SALT_FILE:-$(ini_value SQLALCHEMY_DATABASE_DIR)/passhportd.salt}"
case "${SALT}" in
    thepasshportsafeandsecuresalt|"")
        if [ ! -f "${SALT_FILE}" ]
        then
            ADVICE+=("SALT: the stored target passwords are protected by the public default SALT (see upgrade.rst, 'SALT')")
        fi ;;
esac
if [ "$(as_passhport "cd '${CODE}/passhportd' && '${PYTHON}' '${HELPER}' other-nodes" 2>/dev/null | tail -1)" = "True" ]
then
    ADVICE+=("several nodes sharing the database? Same SALT and TOTP key file everywhere: tools/bin/passhport-sync-secrets.sh <node>...")
fi

# TOTP needs the right time
if [ -f "${KEY_FILE}" ] && \
   [ "$(timedatectl show -p NTPSynchronized --value 2>/dev/null)" = "no" ]
then
    ADVICE+=("the clock is not synchronized (NTP): TOTP codes need the right time")
fi

# Crons copied from an older version call the former addresses with wget
for cron in /etc/cron.d/* /var/spool/cron/crontabs/passhport
do
    if [ -f "${cron}" ] && grep -q "passhport" "${cron}" && grep -q "wget" "${cron}"
    then
        # cron ignores the names with a dot
        cp -p "${cron}" "${cron}.old"
        sed -i -E "s#wget [^|>]*https?://(localhost|127\.0\.0\.1):[0-9]+/((connection|reporting)/[A-Za-z0-9/]+)#${PYTHON} ${CODE}/tools/bin/passhportd-call \2#" "${cron}"
        if grep -q "wget" "${cron}"
        then
            TODO+=("${cron} calls addresses which don't exist any more: compare it with ${CODE}/tools/crons/")
        else
            DONE+=("${cron} updated (previous one: ${cron}.old)")
        fi
    fi
done

# Settings of the new version absent from the local configuration: told once,
# not the ones the previous version already had
for ini in passhportd passhport passhweb passhport-admin
do
    case "${ini}" in
        passhportd) REF_INI="${CODE}/passhportd/passhportd.ini" ;;
        passhport) REF_INI="${CODE}/passhport/passhport.ini" ;;
        passhweb) REF_INI="${CODE}/passhweb/passhweb.ini" ;;
        passhport-admin) REF_INI="${CODE}/passhport-admin/passhport-admin.ini" ;;
    esac
    [ -f "${CONF_DIR}/${ini}.ini" ] && [ -f "${REF_INI}" ] || continue
    KNOWN="$(previous_file "${REF_INI#"${CODE}"/}")"
    MISSING="$(sed -n 's/^\([A-Z_][A-Z0-9_]*\)[[:space:]]*=.*/\1/p' "${REF_INI}" | sort -u | \
               while read -r key; do grep -Eq "^[[:space:]]*#?[[:space:]]*${key}[[:space:]]*=" "${CONF_DIR}/${ini}.ini" || grep -Eq "^${key}[[:space:]]*=" <<< "${KNOWN}" || echo "${key}"; done | tr '\n' ' ')"
    if [ -n "${MISSING}" ]
    then
        ADVICE+=("new settings, default values apply (see ${REF_INI}): ${ini}.ini: ${MISSING}")
    fi
done

# Systems of the targets, and the ones which don't answer any more: several
# minutes with thousands of targets, nobody waits for it
as_passhport "setsid --fork '${PYTHON}' '${CODE}/passhportd/check_targets.py' < /dev/null > /dev/null 2>&1" && \
    DONE+=("check of the targets started in the background: see the home page of passhweb")

summary
exit 0
