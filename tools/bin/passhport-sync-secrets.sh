#!/bin/bash
# Copy to the other nodes of a high availability setup the secrets that must
# be identical on every node sharing the PaSSHport database.
#
#   passhport-sync-secrets.sh [-n] [-f] [-R] <node> [<node>...]
#     -n   dry run: compare only, change nothing
#     -f   overwrite a file that is different on a node (refused otherwise)
#     -R   don't restart Apache on the nodes after a copy
#
# Run as root on the reference node (the one whose secrets are used), with
# root SSH access to the other nodes (ssh <node>: a ~/.ssh/config Host
# works). The paths are read in /etc/passhport on each node.
#
# Secrets:
#   - SALT: the generated SALT file ([Database] SALT_FILE) is copied; a SALT
#     set in passhportd.ini ([Database] SALT) is compared, never copied
#   - TOTP key file ([MFA] TOTP_KEY_FILE): TOTP secrets of the database
#   - htaccess file ([MISC] HTACCESSFILE): same passhweb logins on every node
#   - passhweb session key ([Misc] SECRET_FILE in passhweb.ini): sessions
#     valid on every node behind a load balancer
#   - secret and authority of the SSO (passhport-sso.sh). The settings of [SSO]
#     in passhweb.ini are compared, never copied
#
# A file that is different on a node is not overwritten without -f: only one
# of the two decrypts the stored passwords and TOTP secrets of a shared
# database. The overwritten file is kept as <file>.<date>.bak on the node.
set -euo pipefail

CONF_DIR=/etc/passhport
DRY_RUN=0
FORCE=0
RESTART=1

usage() { sed -n '2,8p' "$0" | sed 's/^# \{0,1\}//'; exit "${1:-0}"; }

while getopts "nfRh" OPTION
do
    case "${OPTION}" in
        n) DRY_RUN=1 ;;
        f) FORCE=1 ;;
        R) RESTART=0 ;;
        h) usage 0 ;;
        *) usage 1 ;;
    esac
done
shift $((OPTIND - 1))
[ "$#" -ge 1 ] || usage 1

die() { echo "ERROR: $*" >&2; exit 1; }
[ "$(id -u)" -eq 0 ] || die "run as root"
[ -f "${CONF_DIR}/passhportd.ini" ] || die "${CONF_DIR}/passhportd.ini not found"

# Last value of a key in an ini file (comments ignored)
ini_get() {
    [ -f "$1" ] || return 0
    tr -d '\r' < "$1" | \
        sed -n "s/^[[:space:]]*$2[[:space:]]*=[[:space:]]*//p" | tail -1 | \
        sed 's/[[:space:]]*$//'
}

# Paths of the secrets in a copy of /etc/passhport: "label|path" lines
secret_paths() {
    local dir="$1" salt_file key_file htaccess secret db_dir sso_ca
    db_dir="$(ini_get "${dir}/passhportd.ini" SQLALCHEMY_DATABASE_DIR)"
    salt_file="$(ini_get "${dir}/passhportd.ini" SALT_FILE)"
    key_file="$(ini_get "${dir}/passhportd.ini" TOTP_KEY_FILE)"
    htaccess="$(ini_get "${dir}/passhportd.ini" HTACCESSFILE)"
    secret="$(ini_get "${dir}/passhweb.ini" SECRET_FILE)"
    echo "SALT file|${salt_file:-${db_dir%/}/passhportd.salt}"
    echo "TOTP key file|${key_file:-/etc/passhport/mfa.key}"
    case "${htaccess}" in /*) echo "htaccess file|${htaccess}" ;; esac
    if [ -f "${dir}/passhweb.ini" ]
    then
        echo "passhweb session key|${secret:-/home/passhport/var/passhweb.secret}"
        echo "SSO secret|${CONF_DIR}/passhweb-sso.secret"
        sso_ca="$(ini_get "${dir}/passhweb.ini" CA_FILE)"
        [ -z "${sso_ca}" ] || echo "SSO authority|${sso_ca}"
    fi
}

# Settings of a section, without the comments
section() {
    [ -f "$1" ] || return 0
    tr -d '\r' < "$1" | sed -n "/^\[$2\]/,/^\[/p" | sed '/^[[:space:]]*[#;[]/d; s/[[:space:]]//g; /^$/d' | sort
}

hash_of() { printf '%s' "$1" | sha256sum | cut -c1-16; }

ERRORS=0
LOCAL="$(mktemp -d)"
trap 'rm -rf "${LOCAL}"' EXIT
cp "${CONF_DIR}"/*.ini "${LOCAL}/"
mapfile -t LOCAL_SECRETS < <(secret_paths "${LOCAL}")
LOCAL_SALT="$(ini_get "${LOCAL}/passhportd.ini" SALT)"
LOCAL_URI="$(ini_get "${LOCAL}/passhportd.ini" SQLALCHEMY_DATABASE_URI)"
LOCAL_NODE="$(ini_get "${LOCAL}/passhport.ini" NODE_NAME)"

for node in "$@"
do
    echo "== ${node}"
    REMOTE="${LOCAL}/${node//\//_}"
    mkdir -p "${REMOTE}"
    for ini in passhportd passhweb passhport
    do
        # shellcheck disable=SC2029
        ssh -o BatchMode=yes "${node}" "cat ${CONF_DIR}/${ini}.ini 2>/dev/null" \
            > "${REMOTE}/${ini}.ini" || true
        [ -s "${REMOTE}/${ini}.ini" ] || rm -f "${REMOTE}/${ini}.ini"
    done
    if [ ! -f "${REMOTE}/passhportd.ini" ]
    then
        echo "ERROR: cannot read ${CONF_DIR}/passhportd.ini on ${node} (ssh as root?)" >&2
        ERRORS=$((ERRORS + 1))
        continue
    fi

    # Checks of the configuration
    if [ "$(ini_get "${REMOTE}/passhportd.ini" SQLALCHEMY_DATABASE_URI)" != "${LOCAL_URI}" ]
    then
        echo "  note: SQLALCHEMY_DATABASE_URI differs: the nodes don't share the database"
        echo "        (a different file on the node is then expected: don't use -f)"
    fi
    if [ "$(hash_of "$(ini_get "${REMOTE}/passhportd.ini" SALT)")" != "$(hash_of "${LOCAL_SALT}")" ]
    then
        echo "ERROR: [Database] SALT of passhportd.ini differs on ${node}: copy the value" >&2
        echo "       of this node into ${CONF_DIR}/passhportd.ini on ${node}, then restart Apache there" >&2
        ERRORS=$((ERRORS + 1))
    else
        echo "  [Database] SALT: identical"
    fi
    if [ -n "${LOCAL_NODE}" ] && \
       [ "$(ini_get "${REMOTE}/passhport.ini" NODE_NAME)" = "${LOCAL_NODE}" ]
    then
        echo "  WARNING: same NODE_NAME (${LOCAL_NODE}) in passhport.ini: give each node its own name"
    fi

    if [ -f "${REMOTE}/passhweb.ini" ] && \
       [ "$(section "${REMOTE}/passhweb.ini" SSO)" != "$(section "${LOCAL}/passhweb.ini" SSO)" ]
    then
        echo "  WARNING: [SSO] of passhweb.ini differs: copy it by hand, then restart Apache there"
    fi

    # Files
    mapfile -t REMOTE_SECRETS < <(secret_paths "${REMOTE}")
    COPIED=0
    for i in "${!LOCAL_SECRETS[@]}"
    do
        label="${LOCAL_SECRETS[$i]%%|*}"
        src="${LOCAL_SECRETS[$i]#*|}"
        dst=""
        for r in "${REMOTE_SECRETS[@]+"${REMOTE_SECRETS[@]}"}"
        do
            [ "${r%%|*}" = "${label}" ] && dst="${r#*|}"
        done
        if [ ! -f "${src}" ]
        then
            echo "  ${label}: none on this node (${src}), nothing to copy"
            continue
        fi
        if [ -z "${dst}" ]
        then
            echo "  ${label}: not configured on ${node}, skipped"
            continue
        fi
        qdst="$(printf '%q' "${dst}")"
        local_sum="$(sha256sum < "${src}" | cut -d' ' -f1)"
        # shellcheck disable=SC2029
        remote_sum="$(ssh -o BatchMode=yes "${node}" \
                      "test -f ${qdst} && sha256sum < ${qdst} | cut -d' ' -f1" || true)"
        if [ "${remote_sum}" = "${local_sum}" ]
        then
            echo "  ${label}: identical"
            continue
        fi
        if [ -n "${remote_sum}" ] && [ "${FORCE}" -ne 1 ]
        then
            echo "ERROR: ${label} ${dst} is different on ${node}. Keep the file that decrypts" >&2
            echo "       the database (upgrade.rst, 'Several nodes'), then use -f" >&2
            ERRORS=$((ERRORS + 1))
            continue
        fi
        if [ "${DRY_RUN}" -eq 1 ]
        then
            echo "  ${label}: would be copied to ${node}:${dst}${remote_sum:+ (different, -f)}"
            continue
        fi
        mode="$(stat -c %a "${src}")"
        # The website can't change what root gives it
        case "${label}" in SSO*) owner=root:passhport ;; *) owner=passhport:passhport ;; esac
        # shellcheck disable=SC2029
        ssh -o BatchMode=yes "${node}" "set -e
            mkdir -p \"\$(dirname ${qdst})\"
            if [ -f ${qdst} ]; then cp -p ${qdst} ${qdst}.\$(date +%Y%m%d%H%M%S).bak; fi
            umask 077
            cat > ${qdst}.new
            chown ${owner} ${qdst}.new
            chmod ${mode} ${qdst}.new
            mv ${qdst}.new ${qdst}" < "${src}"
        echo "  ${label}: copied to ${node}:${dst}"
        COPIED=$((COPIED + 1))
    done

    if [ "${COPIED}" -gt 0 ]
    then
        if [ "${RESTART}" -eq 1 ]
        then
            # passhportd and passhweb read their secrets at start
            # shellcheck disable=SC2029
            ssh -o BatchMode=yes "${node}" \
                "if systemctl is-active --quiet apache2; then systemctl restart apache2; fi" && \
                echo "  Apache restarted on ${node}"
        else
            echo "  restart Apache on ${node} to use the new secrets"
        fi
    fi
done

if [ "${ERRORS}" -gt 0 ]
then
    echo "${ERRORS} error(s)." >&2
    exit 1
fi
echo "Done."
