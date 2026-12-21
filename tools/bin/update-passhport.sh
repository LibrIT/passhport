#!/bin/bash
# Update a PaSSHport bastion installed by tools/install/install_debian_*.sh
# (code in /home/passhport/passhport, venv in /home/passhport/passhport-run-env).
#
#   update-passhport.sh [options] [<passhport dir> [<venv dir>]]
#     -r <ref>   git branch or tag to install (default: the current branch,
#                fast-forward only)
#     -n         no backup before the update (not recommended)
#     -k         create the TOTP key file if missing ([MFA] TOTP_KEY_FILE,
#                needed by the totp and choice MFA methods)
#     -y         don't ask for confirmation
#
# Steps: checks, backup (passhport-backup.sh), code, Python requirements,
# database migrations, update scripts (authorized_keys hardening), Apache
# restart, smoke test. On failure, the backup can be restored with
# passhport-restore.sh -c <archive>. Run as root. Supported: updates from
# PaSSHport 3.0 or later (database managed by migrations).
# -E: the ERR trap (restore hint) also fires inside functions
set -Eeuo pipefail

HOME_DIR=/home/passhport
CODE="${HOME_DIR}/passhport"
VENV="${HOME_DIR}/passhport-run-env"
CONF_DIR=/etc/passhport
REF=""
BACKUP=1
CREATE_KEY=0
YES=0

usage() { sed -n '2,19p' "$0" | sed 's/^# \{0,1\}//'; exit "${1:-0}"; }
die() { echo -e "\033[0;31mERROR: $*\033[0m" >&2; exit 1; }
step() { echo -e "\033[0;34m==> $*\033[0m"; }
as_passhport() { su - passhport -c "$1"; }

while getopts "r:nkyh" OPTION
do
    case "${OPTION}" in
        r) REF="${OPTARG}" ;;
        n) BACKUP=0 ;;
        k) CREATE_KEY=1 ;;
        y) YES=1 ;;
        h) usage 0 ;;
        *) usage 1 ;;
    esac
done
shift $((OPTIND - 1))
# Positional arguments of the previous versions of this script
CODE="${1:-${CODE}}"
VENV="${2:-${VENV}}"
PYTHON="${VENV}/bin/python3"
INI="${CONF_DIR}/passhportd.ini"
ini_value() {
    tr -d '\r' < "${INI}" | \
        sed -n "s/^[[:space:]]*$1[[:space:]]*=[[:space:]]*//p" | tail -1 | \
        sed 's/[[:space:]]*$//'
}

###############################################################################
step "Checks"
[ "$(id -u)" -eq 0 ] || die "run as root"
[ -d "${CODE}/.git" ] || die "${CODE} is not a git clone of PaSSHport"
[ -x "${PYTHON}" ] || die "${PYTHON} not found"
[ -f "${INI}" ] || die "${INI} not found"

if [ -n "$(as_passhport "git -C '${CODE}' status --porcelain --untracked-files=no")" ]
then
    as_passhport "git -C '${CODE}' status --short --untracked-files=no" >&2
    die "local changes in ${CODE}: commit or stash them first (git stash)"
fi

# The database must be managed by the migrations (PaSSHport >= 3.0)
DB_URI="$(ini_value SQLALCHEMY_DATABASE_URI)"
REVISION="$("${PYTHON}" - "${DB_URI}" <<'EOF'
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
)" || die "cannot read the database (${INI}: SQLALCHEMY_DATABASE_URI)"
case "${REVISION}" in
    unmanaged|empty)
        die "the database is not managed by the migrations (PaSSHport older than 3.0?).
See docs/installation-and-configuration/upgrade.rst, 'Older versions'." ;;
    nodatabase)
        die "no PaSSHport database found: install it first" ;;
esac
OLD_COMMIT="$(as_passhport "git -C '${CODE}' rev-parse --short HEAD")"
OLD_VERSION="$(as_passhport "git -C '${CODE}' describe --tags --always")"
echo "Installed: ${OLD_VERSION} (${OLD_COMMIT}), database revision ${REVISION}"

if [ "${YES}" -ne 1 ]
then
    read -r -p "Update PaSSHport${REF:+ to ${REF}}? [y/N] " ANSWER
    case "${ANSWER}" in
        y|Y|yes) ;;
        *) echo "Aborted."; exit 1 ;;
    esac
fi

###############################################################################
step "Fetching the new code"
# A clone of one tag (install script with -b <tag>) doesn't follow the
# branches: add the usual refspec so that "-r master" works
if ! as_passhport "git -C '${CODE}' config --get-all remote.origin.fetch" | \
     grep -qxF '+refs/heads/*:refs/remotes/origin/*'
then
    as_passhport "git -C '${CODE}' config --add remote.origin.fetch '+refs/heads/*:refs/remotes/origin/*'"
fi
as_passhport "git -C '${CODE}' fetch --tags --quiet origin"
if [ -n "${REF}" ]
then
    if as_passhport "git -C '${CODE}' rev-parse -q --verify 'origin/${REF}^{commit}'" >/dev/null
    then
        TARGET="origin/${REF}"
    else
        TARGET="${REF}"
    fi
elif as_passhport "git -C '${CODE}' symbolic-ref -q HEAD" >/dev/null
then
    TARGET="@{upstream}"
else
    die "the code is not on a branch (installed from a tag?): give the version to install with -r <branch or tag>"
fi
as_passhport "git -C '${CODE}' rev-parse -q --verify '${TARGET}^{commit}'" >/dev/null || \
    die "unknown version: ${REF:-${TARGET}}"

ARCHIVE=""
if [ "${BACKUP}" -eq 1 ]
then
    step "Backup"
    # The backup script of the new version (the installed one may not have it)
    BACKUP_SCRIPT="$(mktemp)"
    as_passhport "git -C '${CODE}' show '${TARGET}:tools/bin/passhport-backup.sh'" \
        > "${BACKUP_SCRIPT}" || die "passhport-backup.sh not found in ${TARGET}"
    ARCHIVE="$(PASSHPORT_DIR="${CODE}" PASSHPORT_RUN_ENV="${VENV}" \
               bash "${BACKUP_SCRIPT}")" || die "backup failed"
    rm -f "${BACKUP_SCRIPT}"
    echo "Backup: ${ARCHIVE}"
fi
restore_hint() {
    if [ -n "${ARCHIVE}" ]
    then
        echo "To go back: bash ${CODE}/tools/bin/passhport-restore.sh -c ${ARCHIVE}" >&2
    fi
}
trap 'echo "Update failed." >&2; restore_hint' ERR

###############################################################################
step "Code"
if [ -n "${REF}" ]
then
    as_passhport "git -C '${CODE}' checkout --quiet '${REF}'"
fi
if as_passhport "git -C '${CODE}' symbolic-ref -q HEAD" >/dev/null
then
    # On a branch: follow it (fast-forward only, never a merge)
    as_passhport "git -C '${CODE}' merge --ff-only --quiet '@{upstream}'"
fi
NEW_VERSION="$(as_passhport "git -C '${CODE}' describe --tags --always")"
echo "Code: ${OLD_VERSION} -> ${NEW_VERSION}"

###############################################################################
step "Python requirements"
as_passhport "'${VENV}/bin/pip' install --quiet -r '${CODE}/requirements.txt'"

###############################################################################
step "Database migrations"
as_passhport "cd '${CODE}/passhportd' && '${PYTHON}' -c \
    'from app import app; from flask_migrate import upgrade; \
     app.app_context().push(); upgrade(directory=\"migrations\")'"

###############################################################################
step "Update scripts"
# Idempotent: restrict,pty in front of the PaSSHport authorized_keys lines
bash "${CODE}/tools/updates_scripts/update202612.sh"

KEY_FILE="$(ini_value TOTP_KEY_FILE)"
KEY_FILE="${KEY_FILE:-${CONF_DIR}/mfa.key}"
if [ ! -f "${KEY_FILE}" ]
then
    if [ "${CREATE_KEY}" -eq 1 ]
    then
        ( umask 077; "${PYTHON}" -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())" > "${KEY_FILE}" )
        chown passhport:passhport "${KEY_FILE}"
        chmod 600 "${KEY_FILE}"
        echo "TOTP key file created: ${KEY_FILE}. Back it up; copy the same file on every node sharing the database."
    else
        echo "Note: no TOTP key file (${KEY_FILE}): the totp and choice MFA methods are refused until it exists (option -k, or see the MFA documentation)."
    fi
fi

# Crons copied from an older version may still call wget
for cron in /etc/cron.d/* /var/spool/cron/crontabs/passhport
do
    if [ -f "${cron}" ] && grep -q "passhport" "${cron}" && grep -q "wget" "${cron}"
    then
        echo "Note: ${cron} uses wget: compare it with ${CODE}/tools/crons/ (wget is no longer needed)."
    fi
done

# Settings of the new version absent from the local configuration: their
# default value applies (nothing to do unless you want another value)
for ini in passhportd passhport passhweb passhport-admin
do
    case "${ini}" in
        passhportd) REF_INI="${CODE}/passhportd/passhportd.ini" ;;
        passhport) REF_INI="${CODE}/passhport/passhport.ini" ;;
        passhweb) REF_INI="${CODE}/passhweb/passhweb.ini" ;;
        passhport-admin) REF_INI="${CODE}/passhport-admin/passhport-admin.ini" ;;
    esac
    [ -f "${CONF_DIR}/${ini}.ini" ] && [ -f "${REF_INI}" ] || continue
    MISSING="$(sed -n 's/^\([A-Z_][A-Z0-9_]*\)[[:space:]]*=.*/\1/p' "${REF_INI}" | sort -u | \
               while read -r key; do grep -Eq "^[[:space:]]*#?[[:space:]]*${key}[[:space:]]*=" "${CONF_DIR}/${ini}.ini" || echo "${key}"; done | tr '\n' ' ')"
    if [ -n "${MISSING}" ]
    then
        echo "New settings for ${CONF_DIR}/${ini}.ini (defaults apply, see ${REF_INI}): ${MISSING}"
    fi
done

###############################################################################
step "Restart"
if systemctl is-active --quiet apache2 2>/dev/null
then
    systemctl restart apache2
    sleep 2
else
    echo "apache2 is not running: restart passhportd and passhweb yourself."
fi

step "Smoke test"
if as_passhport "'${PYTHON}' '${CODE}/tools/bin/passhportd-call' user/list" >/dev/null
then
    echo "passhportd answers."
else
    die "passhportd does not answer (see /var/log/apache2/error.log)"
fi

trap - ERR
echo -e "\033[0;32mPaSSHport updated: ${OLD_VERSION} -> ${NEW_VERSION}.\033[0m"
[ -n "${ARCHIVE}" ] && echo "Backup kept in ${ARCHIVE}"
exit 0
