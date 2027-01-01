#!/bin/bash
# Restore a backup made by passhport-backup.sh (same machine, or a new one
# installed with the same paths).
#
#   passhport-restore.sh [-y] [-c] <archive.tar.gz>
#     -y  don't ask for confirmation
#     -c  also put the code back at the version of the backup (git checkout
#         of the saved commit, then pip install of its requirements)
#
# Apache is stopped during the restore. The current database and files are
# first saved with passhport-backup.sh (unless the database is missing).
# Run as root.
set -euo pipefail
umask 077

HOME_DIR="${PASSHPORT_HOME:-/home/passhport}"
VENV="${PASSHPORT_RUN_ENV:-${HOME_DIR}/passhport-run-env}"
CONF_DIR="${PASSHPORT_CONF_DIR:-/etc/passhport}"
HERE="$(cd "$(dirname "$0")" && pwd)"
YES=0
CODE_TOO=0
HELPER="${HERE}/../updates_scripts/update_helper.py"

usage() { sed -n '2,12p' "$0" | sed 's/^# \{0,1\}//'; exit "${1:-0}"; }
die() { echo "ERROR: $*" >&2; exit 1; }

while getopts "ych" OPTION
do
    case "${OPTION}" in
        y) YES=1 ;;
        c) CODE_TOO=1 ;;
        h) usage 0 ;;
        *) usage 1 ;;
    esac
done
shift $((OPTIND - 1))
ARCHIVE="${1:-}"
[ -n "${ARCHIVE}" ] || usage 1
[ "$(id -u)" -eq 0 ] || die "run as root"
[ -f "${ARCHIVE}" ] || die "${ARCHIVE} not found"

STAGE="$(mktemp -d)"
trap 'rm -rf "${STAGE}"' EXIT
tar -xzf "${ARCHIVE}" -C "${STAGE}"
[ -f "${STAGE}/MANIFEST" ] && [ -f "${STAGE}/PATHS" ] || \
    die "not a PaSSHport backup (no MANIFEST or PATHS)"
manifest() { sed -n "s/^$1=//p" "${STAGE}/MANIFEST"; }

echo "Backup of $(manifest host), $(manifest date)"
echo "  code:     $(manifest code_version) ($(manifest code_commit))"
echo "  database: $(manifest db_kind), revision $(manifest db_revision)"
if [ "${YES}" -ne 1 ]
then
    read -r -p "Replace the current database and configuration? [y/N] " ANSWER
    case "${ANSWER}" in
        y|Y|yes) ;;
        *) echo "Aborted."; exit 1 ;;
    esac
fi

# Safety copy of the current state
if [ -f "${CONF_DIR}/passhportd.ini" ]
then
    echo "Saving the current state first..."
    "${HERE}/passhport-backup.sh" || \
        echo "WARNING: the current state could not be saved" >&2
fi

# PostgreSQL: checked before anything is replaced
if [ "$(manifest db_kind)" = "postgresql" ]
then
    command -v pg_restore >/dev/null || die "pg_restore not found (apt install postgresql-client)"
    SAVED_INI="${STAGE}/files${CONF_DIR}/passhportd.ini"
    [ -f "${SAVED_INI}" ] || die "no passhportd.ini in this backup"
    PG_ENV="$("${VENV}/bin/python3" "${HELPER}" pg-env "${SAVED_INI}")"
    pg() { ( eval "${PG_ENV}"; "$@" ); }
    if ! pg psql -qw -c "SELECT 1" >/dev/null 2>&1
    then
        # New machine: its installer chose another password
        echo "PostgreSQL refuses the password of the backup: set it for this user..."
        SQL="$("${VENV}/bin/python3" "${HELPER}" pg-role "${SAVED_INI}")" || \
            die "PostgreSQL refuses the user of the backup, nothing is changed"
        PORT="$(pg printenv PGPORT || echo 5432)"
        su - postgres -c "psql -q -v ON_ERROR_STOP=1 -p '${PORT}'" <<< "${SQL}" || \
            die "PostgreSQL refuses it, nothing is changed: create the user and the database first"
        pg psql -qw -c "SELECT 1" >/dev/null || \
            die "the database of the backup doesn't answer: create it first (createdb), the files are not changed"
    fi
fi

APACHE_WAS_ACTIVE=0
if systemctl is-active --quiet apache2 2>/dev/null
then
    APACHE_WAS_ACTIVE=1
    systemctl stop apache2
    # Started again even if the restore fails
    trap 'rm -rf "${STAGE}"; systemctl start apache2' EXIT
fi

# Files and directories that were saved, at their absolute path, with their
# owner and mode (the parent directories are left as they are)
while IFS= read -r path
do
    case "${path}" in
        /*) ;;
        *) continue ;;
    esac
    if [ -d "${STAGE}/files${path}" ]
    then
        mkdir -p "${path}"
        cp -a "${STAGE}/files${path}/." "${path}/"
        chown --reference="${STAGE}/files${path}" "${path}"
        chmod --reference="${STAGE}/files${path}" "${path}"
    elif [ -e "${STAGE}/files${path}" ]
    then
        mkdir -p "$(dirname "${path}")"
        cp -a "${STAGE}/files${path}" "${path}"
    fi
done < "${STAGE}/PATHS"

# Database (read the restored configuration)
INI="${CONF_DIR}/passhportd.ini"
DB_URI="$(sed -n 's/^[[:space:]]*SQLALCHEMY_DATABASE_URI[[:space:]]*=[[:space:]]*//p' "${INI}" | tail -1)"
case "$(manifest db_kind)" in
    sqlite)
        DB_FILE="$(manifest db_file)"
        [ -n "${DB_FILE}" ] || DB_FILE="${DB_URI#sqlite:///}"
        mkdir -p "$(dirname "${DB_FILE}")"
        install -o passhport -g passhport -m 640 \
                "${STAGE}/db/passhport.sqlite" "${DB_FILE}"
        ;;
    postgresql)
        # Empty the database first: tables of a newer version reference the
        # restored ones, "pg_restore --clean" can't drop them
        pg psql -q -v ON_ERROR_STOP=1 <<'SQL'
SET client_min_messages TO warning;
DO $$ DECLARE r record; BEGIN
  FOR r IN SELECT tablename FROM pg_tables WHERE schemaname = 'public' LOOP
    EXECUTE 'DROP TABLE IF EXISTS public.' || quote_ident(r.tablename) || ' CASCADE';
  END LOOP;
END $$;
SQL
        # -d: without it, pg_restore only writes the SQL
        ( eval "${PG_ENV}"; pg_restore --no-owner --exit-on-error \
              -d "${PGDATABASE}" "${STAGE}/db/passhport.dump" )
        ;;
    *)
        die "unknown database kind in MANIFEST"
        ;;
esac

if [ "${CODE_TOO}" -eq 1 ]
then
    COMMIT="$(manifest code_commit)"
    CODE="$(manifest code_dir)"
    echo "Code back to ${COMMIT}..."
    su - passhport -c "git -C '${CODE}' checkout -q '${COMMIT}' && \
        '${VENV}/bin/pip' install -q -r '${CODE}/requirements.txt'"
    # Version without the remote desktop
    [ -e "${CODE}/rdp/service.py" ] || \
        systemctl disable --quiet --now passhport-rdp 2>/dev/null || true
fi

# The other services: same code as the website, and absent of a new machine
systemctl try-restart passhport-webssh passhport-rdp 2>/dev/null || true
missing() { # option, service, name
    if grep -qiE "^[[:space:]]*$1[[:space:]]*=[[:space:]]*(true|yes|1|on)" "${CONF_DIR}/passhweb.ini" 2>/dev/null && \
       [ ! -f "/etc/systemd/system/$2.service" ]
    then
        echo "$3 was on, switch it on again: ${HERE}/$2.sh on"
    fi
}
missing WEB_SSH passhport-webssh "SSH in the browser"
missing RDP passhport-rdp "The remote desktop"

echo "Restore done."
