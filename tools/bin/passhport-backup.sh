#!/bin/bash
# Back up a PaSSHport bastion: database, configuration, keys, certificates.
#
#   passhport-backup.sh [-o <directory>]       (default: /var/backups/passhport)
#
# The archive contains secrets (target passwords key, TOTP key file, private
# SSH keys of the bastion): it is created 0600, owner root. Restore it with
# passhport-restore.sh. Run as root.
#
# Saved:
#   - the database: SQLite (consistent copy, sqlite3 backup API) or
#     PostgreSQL (pg_dump), as configured in /etc/passhport/passhportd.ini
#   - /etc/passhport (ini files: a SALT set in passhportd.ini is saved with
#     them; TOTP key file, htaccess file)
#   - every file named by the configuration, wherever it is: generated SALT
#     file, TOTP key file, authorized_keys, htaccess file, LDAP CA file,
#     certificates and keys, passhweb session key
#   - /home/passhport/.ssh (keys of the bastion towards the targets) and
#     /home/passhport/certs
#   - the Apache sites of PaSSHport
#   - MANIFEST: date, code version (git), database revision (Alembic)
set -euo pipefail
umask 077

CONF_DIR="${PASSHPORT_CONF_DIR:-/etc/passhport}"
INI="${CONF_DIR}/passhportd.ini"
HOME_DIR="${PASSHPORT_HOME:-/home/passhport}"
CODE="${PASSHPORT_DIR:-${HOME_DIR}/passhport}"
VENV="${PASSHPORT_RUN_ENV:-${HOME_DIR}/passhport-run-env}"
HELPER="$(cd "$(dirname "$0")" && pwd)/../updates_scripts/update_helper.py"
OUTPUT=/var/backups/passhport

usage() { sed -n '2,8p' "$0" | sed 's/^# \{0,1\}//'; exit "${1:-0}"; }

while getopts "o:h" OPTION
do
    case "${OPTION}" in
        o) OUTPUT="${OPTARG}" ;;
        h) usage 0 ;;
        *) usage 1 ;;
    esac
done

die() { echo "ERROR: $*" >&2; exit 1; }
[ "$(id -u)" -eq 0 ] || die "run as root"
[ -f "${INI}" ] || die "${INI} not found"
[ -x "${VENV}/bin/python3" ] || die "${VENV}/bin/python3 not found"

# Last value of a key in an ini file (comments ignored)
ini_get() {
    [ -f "$1" ] || return 0
    tr -d '\r' < "$1" | \
        sed -n "s/^[[:space:]]*$2[[:space:]]*=[[:space:]]*//p" | tail -1 | \
        sed 's/[[:space:]]*$//'
}
ini_value() { ini_get "${INI}" "$1"; }
WEB_INI="${CONF_DIR}/passhweb.ini"

DB_URI="$(ini_value SQLALCHEMY_DATABASE_URI)"
DB_DIR="$(ini_value SQLALCHEMY_DATABASE_DIR)"
SALT_FILE="$(ini_value SALT_FILE)"
SALT_FILE="${SALT_FILE:-${DB_DIR}/passhportd.salt}"
KEY_FILE="$(ini_value TOTP_KEY_FILE)"
KEY_FILE="${KEY_FILE:-${CONF_DIR}/mfa.key}"
SSH_KEY_FILE="$(ini_value SSH_KEY_FILE)"
SSH_KEY_FILE="${SSH_KEY_FILE:-${HOME_DIR}/.ssh/authorized_keys}"
WEB_SECRET="$(ini_get "${WEB_INI}" SECRET_FILE)"
WEB_SECRET="${WEB_SECRET:-${HOME_DIR}/var/passhweb.secret}"
# Other files named by the configuration (only absolute paths that exist:
# "None", "system" or an empty value are skipped below)
OTHER_FILES=( "$(ini_value HTACCESSFILE)" "$(ini_value LDAP_CA_FILE)"
              "$(ini_value SSL_CERTIFICAT)" "$(ini_value SSL_KEY)"
              "${WEB_SECRET}" "$(ini_get "${WEB_INI}" SSL_CERTIFICAT)"
              "$(ini_get "${WEB_INI}" PRIVSSH)" "$(ini_get "${WEB_INI}" SSLCERT)"
              "$(ini_get "${WEB_INI}" SSLKEY)"
              "$(ini_get "${CONF_DIR}/passhport.ini" SSL_CERTIFICAT)"
              "$(ini_value CERTIFICATE)" "$(ini_value KEY)" # [RDP]
              "$(ini_get "${WEB_INI}" LOGO)" "$(ini_get "${WEB_INI}" CA_FILE)" )

STAMP="$(date +%Y%m%d-%H%M%S)"
DB_FILE=""
STAGE="$(mktemp -d)"
trap 'rm -rf "${STAGE}"' EXIT
mkdir -p "${STAGE}/files" "${STAGE}/db"
# Not the mode of a directory which was there, /tmp for example: the archive
# itself is only for root
[ -d "${OUTPUT}" ] || mkdir -p -m 700 "${OUTPUT}"

# Files, kept with their absolute path, owner and mode
SAVED=()
saved() {
    local s
    for s in "${SAVED[@]+"${SAVED[@]}"}"
    do
        # Already saved, or inside a saved directory
        case "$1" in "${s}"|"${s}"/*) return 0 ;; esac
    done
    return 1
}
for path in "${CONF_DIR}" "${HOME_DIR}/.ssh" "${HOME_DIR}/certs" \
            "${SALT_FILE}" "${KEY_FILE}" "${SSH_KEY_FILE}" "${OTHER_FILES[@]}" \
            /etc/apache2/sites-available/passhport.conf \
            /etc/apache2/sites-available/passhweb.conf
do
    case "${path}" in /*) ;; *) continue ;; esac
    if [ -e "${path}" ] && [ "${path}" != /dev/null ] && ! saved "${path}"
    then
        SAVED+=( "${path}" )
        cp -a --parents "${path}" "${STAGE}/files/"
        # Restored one by one: the parent directories are never touched
        echo "${path}" >> "${STAGE}/PATHS"
    fi
done

# Database
case "${DB_URI}" in
    sqlite:///*)
        DB_FILE="${DB_URI#sqlite:///}"
        [ -f "${DB_FILE}" ] || die "database ${DB_FILE} not found"
        "${VENV}/bin/python3" - "${DB_FILE}" "${STAGE}/db/passhport.sqlite" <<'EOF'
import sqlite3, sys
src = sqlite3.connect(sys.argv[1])
dst = sqlite3.connect(sys.argv[2])
with dst:
    src.backup(dst)
EOF
        DB_KIND=sqlite
        ;;
    postgresql://*|postgresql+psycopg2://*|postgres://*)
        command -v pg_dump >/dev/null || die "pg_dump not found (apt install postgresql-client)"
        # In a subshell: these variables are only for pg_dump
        PG_ENV="$("${VENV}/bin/python3" "${HELPER}" pg-env "${INI}")"
        ( eval "${PG_ENV}"; pg_dump --format=custom --no-owner \
                                    --file="${STAGE}/db/passhport.dump" )
        DB_KIND=postgresql
        ;;
    *)
        die "unsupported database URI in ${INI} (sqlite or postgresql expected)"
        ;;
esac

# Database revision (Alembic), code version
REVISION="$(DB_URI="${DB_URI}" "${VENV}/bin/python3" - <<'EOF' 2>/dev/null || true
import os
from sqlalchemy import create_engine, inspect, text
engine = create_engine(os.environ["DB_URI"])
with engine.connect() as c:
    if "alembic_version" in inspect(c).get_table_names():
        print(",".join(r[0] for r in c.execute(text("select version_num from alembic_version"))))
    else:
        print("none")
EOF
)"
# CODE_COMMIT: the code matching the database, when the new code is already
# checked out (update-latest.sh run after a git pull)
COMMIT="${CODE_COMMIT:-$(su - passhport -c "git -C '${CODE}' rev-parse HEAD" 2>/dev/null || echo unknown)}"
DESCRIBE="$(su - passhport -c "git -C '${CODE}' describe --tags --always '${COMMIT}'" 2>/dev/null || echo unknown)"

cat > "${STAGE}/MANIFEST" <<EOF
date=${STAMP}
host=$(hostname -f 2>/dev/null || hostname)
code_dir=${CODE}
code_commit=${COMMIT}
code_version=${DESCRIBE}
db_kind=${DB_KIND}
db_file=${DB_FILE:-}
db_revision=${REVISION}
EOF

ARCHIVE="${OUTPUT}/passhport-${STAMP}.tar.gz"
tar -czf "${ARCHIVE}" -C "${STAGE}" MANIFEST PATHS files db
chmod 600 "${ARCHIVE}"
echo "${ARCHIVE}"
