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
# Steps: checks, backup (passhport-backup.sh), code, then the update
# script of the new code (tools/updates_scripts/update-latest.sh: Python
# requirements, database migrations, version scripts, restart, questions
# about the new features, checks, summary). On failure, the backup can be
# restored with passhport-restore.sh -c <archive>. Run as root. Supported:
# updates from PaSSHport 2.5 or later.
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
die() {
    echo -e "\033[0;31mERROR: $*\033[0m" >&2
    [ "$(type -t restore_hint)" = function ] && restore_hint
    exit 1
}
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
# The Python packages need 3.10 (Debian 11 has 3.9)
"${PYTHON}" -c 'import sys; sys.exit(sys.version_info < (3, 10))' || \
    die "$("${PYTHON}" -V) is too old: PaSSHport needs Python 3.10 or later (Debian 12 or 13).
Nothing was changed. Upgrade Debian, recreate the Python environment, and update again:
  su - passhport -c \"python3 -m venv --clear '${VENV}' && '${VENV}/bin/pip' install -r '${CODE}/requirements.txt'\""
[ -f "${INI}" ] || die "${INI} not found"

if [ -n "$(as_passhport "git -C '${CODE}' status --porcelain --untracked-files=no")" ]
then
    as_passhport "git -C '${CODE}' status --short --untracked-files=no" >&2
    die "local changes in ${CODE}: commit or stash them first (git stash)"
fi

# Database of PaSSHport, and its revision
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
        REVISION="unknown (found during the update)" ;;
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
# The local branch must be able to follow the one of the repository (not the
# case after a change of repository, or with local commits): checked before
# any change
BRANCH="${REF:-$(as_passhport "git -C '${CODE}' symbolic-ref -q --short HEAD")}"
if as_passhport "git -C '${CODE}' show-ref -q --verify 'refs/heads/${BRANCH}'" && \
   ! as_passhport "cd '${CODE}' && { git merge-base --is-ancestor '${BRANCH}' '${BRANCH}@{upstream}' || \
                   git merge-base --is-ancestor '${BRANCH}@{upstream}' '${BRANCH}'; } 2>/dev/null"
then
    die "the local branch ${BRANCH} has its own history, it can't follow the repository.
Nothing was changed. Rename it (its commits are kept), then update again with -r ${BRANCH}:
  su - passhport -c \"git -C '${CODE}' branch -m '${BRANCH}' '${BRANCH}-old'\""
fi

# The Python packages too: without them, the new code would not start
step "Fetching the Python packages"
PACKAGES="$(as_passhport "mktemp -d")"
as_passhport "git -C '${CODE}' show '${TARGET}:requirements.txt' > '${PACKAGES}/requirements.txt' && \
    '${VENV}/bin/pip' download --quiet --disable-pip-version-check -d '${PACKAGES}' -r '${PACKAGES}/requirements.txt'" || {
    rm -rf "${PACKAGES:?}"
    die "the Python packages can't be downloaded. Nothing was changed."
}
rm -rf "${PACKAGES:?}"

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
# The rest is done by the script of the new code (this file may have changed
# with the checkout: bash must not read further in it)
LATEST="${CODE}/tools/updates_scripts/update-latest.sh"
[ -f "${LATEST}" ] || die "${NEW_VERSION} has no tools/updates_scripts/update-latest.sh: follow its own update procedure"
trap - ERR
exec env UPDATE_ARCHIVE="${ARCHIVE}" UPDATE_FROM="${OLD_VERSION}" \
    UPDATE_YES="${YES}" UPDATE_CREATE_KEY="${CREATE_KEY}" UPDATE_VENV="${VENV}" \
    bash "${LATEST}"
