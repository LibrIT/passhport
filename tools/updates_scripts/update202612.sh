#!/bin/bash
# Forbid port, agent and X11 forwarding to the PaSSHport users (OpenSSH >= 7.2)
#
# Lines written by passhportd now start with "restrict,pty,command=...".
# This script adds these options to the lines written before: without them,
# any user could run "ssh -N -L ... passhport@bastion" (or -D) and reach any
# host the bastion sees, the local passhportd API included, without any
# trace in PaSSHport. Only the lines starting with command="<PYTHON_PATH>
# <PASSHPORT_PATH> are changed; other lines (added by hand) are kept as is.
# A copy of the file is kept next to it. Can be run several times.
#
# Run as root (or as passhport) once the new code is installed.
set -euo pipefail

INI=/etc/passhport/passhportd.ini
# Last value of a key, without the spaces around it nor a CR (like
# configparser, used by passhportd)
ini_value() {
    tr -d '\r' < "${INI}" | \
        sed -n "s/^[[:space:]]*$1[[:space:]]*=[[:space:]]*//p" | tail -1 | \
        sed 's/[[:space:]]*$//'
}

KEYFILE="$(ini_value SSH_KEY_FILE)"
PYTHON_PATH="$(ini_value PYTHON_PATH)"
PASSHPORT_PATH="$(ini_value PASSHPORT_PATH)"
KEYFILE="${KEYFILE:-/home/passhport/.ssh/authorized_keys}"

if [ ! -f "${KEYFILE}" ]
then
    echo "${KEYFILE} not found: no user with an SSH key yet, nothing to change"
    exit 0
fi
if [ -z "${PYTHON_PATH}" ] || [ -z "${PASSHPORT_PATH}" ]
then
    echo "ERROR: PYTHON_PATH or PASSHPORT_PATH missing in ${INI}" >&2
    exit 1
fi

# Fixed string comparison (paths may contain regex characters)
PREFIX="command=\"${PYTHON_PATH} ${PASSHPORT_PATH} "
TMP="$(mktemp "${KEYFILE}.new.XXXXXX")"
COUNT="$(mktemp)"
trap 'rm -f "${TMP}" "${COUNT}"' EXIT
PREFIX="${PREFIX}" awk -v count="${COUNT}" '
    index($0, ENVIRON["PREFIX"]) == 1 { print "restrict,pty," $0; n++; next }
    { print }
    END { print n + 0 > count }
' "${KEYFILE}" > "${TMP}"
CHANGED="$(cat "${COUNT}")"

if [ "${CHANGED}" -eq 0 ]
then
    # Lines with a forced command but no restrict: written with other paths
    OTHERS="$(grep -c '^command="' "${KEYFILE}" || true)"
    if [ "${OTHERS}" -gt 0 ]
    then
        echo "WARNING: ${OTHERS} line(s) of ${KEYFILE} start with command=\" but not with ${PREFIX}" >&2
        echo "(PYTHON_PATH or PASSHPORT_PATH changed?). Check them: they allow ssh forwarding." >&2
    fi
    echo "Nothing to do: every PaSSHport line of ${KEYFILE} is restricted"
    exit 0
fi

# Unique copy: never overwrite the copy of a previous run
BACKUP="$(mktemp "${KEYFILE}.$(date +%Y%m%d%H%M%S).XXXXXX.bak")"
cp -p "${KEYFILE}" "${BACKUP}"

# Same owner and mode as the original file
chown --reference="${KEYFILE}" "${TMP}"
chmod --reference="${KEYFILE}" "${TMP}"
mv "${TMP}" "${KEYFILE}"

echo "${CHANGED} line(s) restricted in ${KEYFILE} (copy: ${BACKUP})"
echo "Also recommended in sshd_config: Match User passhport / DisableForwarding yes"
