#/usr/bin/env bash 
# Part of the passhport connection script

###### INITIALIZATION ########
FILELOG=$1
PORT=$2
LOGIN=$3
TARGET=$4
PID=$5
URL=$6
CERT=$7
USERNAME="$8"
TARGETNAME="$9"
EXPIRES_AT="${10}"
# Given back to PaSSHport after the connection (see ui_utils/mfa.py)
ORIGIN="${11}"
export EXPIRES_AT
# Not in /tmp: another local user could create the socket first
MUXDIR="/home/passhport/.ssh/mux"
mkdir -p "${MUXDIR}" && chmod 700 "${MUXDIR}"
CONTROLPATH="${MUXDIR}/%C"
# SSH in the browser: its service stops its connections with it, never the ones
# of the other sessions
[ "${ORIGIN}" = "web" ] && CONTROLPATH="${MUXDIR}/web-%C"
# No "~C": it would open a port on this machine
OPTIONS="-C -o EscapeChar=none -o ControlMaster=auto -o ControlPersist=60s -o ControlPath=${CONTROLPATH}"
KEEPCONNECT="$(grep '^KEEPCONNECT[[:space:]]=[[:space:]]True$' /etc/passhport/passhport.ini | wc -l)"
PASSHHOMEDIR="/home/passhport"
PYTHONBIN="${PASSHHOMEDIR}/passhport-run-env/bin/python3"
PASSHPORTBIN="${PASSHHOMEDIR}/passhport/passhport/passhport"

# GET on passhportd (end of session, password change...) with the python
# of PaSSHport (tools/bin/passhportd-call): neither wget nor curl may be
# installed, and a missing tool silently left the sessions open.
call_passhportd() {
    "${PYTHONBIN}" "${PASSHHOMEDIR}/passhport/tools/bin/passhportd-call" \
        --url "${URL}" --cert "${CERT}" "$1" &> /dev/null
}



###### We trap a manual window close to let the script to end ######
trap "echo 'You are not allowed to stop disconnection. Consider Ctrl-D.'" SIGHUP SIGINT SIGKILL SIGTERM SIGSTOP

#Remove 11 first arguments and put the others in the OPTIONS variable
shift 11
OPTIONS="${OPTIONS} $*"

# script gives its command to a shell: quote the values
quote() { printf "'%s'" "${1//\'/\'\\\'\'}"; }

# Not in /tmp: a local user could create it first (symlink to another file)
EXPIRED_NOTICE="${PASSHHOMEDIR}/var/passhport-expired-${USERNAME//\//_}"
# Not created by every installation (database in /var/lib/passhport)
mkdir -p "${PASSHHOMEDIR}/var" 2>/dev/null
# Seconds before the date $1, in local time
remaining() {
    "${PYTHONBIN}" - "$1" <<'PY'
import sys
from datetime import datetime

try:
    end = datetime.strptime(sys.argv[1], "%Y-%m-%dT%H:%M:%S")
    left = (end - datetime.now()).total_seconds()
    # Rounded up: never before the end
    print(int(left) + 1 if left > 0 else 0)
except Exception:
    print(0)
PY
}

close_at_the_end() {
    local remain answer
    while remain="$(remaining "${EXPIRES_AT}")"; [ "${remain}" -gt 0 ]
    do
        sleep "${remain}"
        # An admin may have changed it
        answer="$("${PYTHONBIN}" "${PASSHHOMEDIR}/passhport/tools/bin/passhportd-call" \
                  --url "${URL}" --cert "${CERT}" --timeout 20 "${EXPIRATION}")" || break
        [ "${answer}" = "unlimited" ] && return
        EXPIRES_AT="${answer}"
    done
    # Mark expiration for the next prompt.
    echo "Session expired for ${TARGETNAME} at ${EXPIRES_AT}." > "${EXPIRED_NOTICE}"
    # Kill the local session first (passhportd may be remote).
    kill -TERM -"${PID}" 2>/dev/null
    sleep 2
    kill -KILL -"${PID}" 2>/dev/null
    # Log the end of session in passhportd.
    call_passhportd "connection/ssh/disconnect/${PID}"
}

TIMER=""
if [ -n "${EXPIRES_AT}" ] && [ "${EXPIRES_AT}" != "unlimited" ]
then
    EXPIRATION="user/access_expiration/${USERNAME}/$("${PYTHONBIN}" -c \
        'import sys, urllib.parse; print(urllib.parse.quote(sys.argv[1], safe=""))' \
        "${TARGETNAME}")"
    # Without the terminal: it would stay open after the session
    close_at_the_end < /dev/null &> /dev/null &
    TIMER=$!
fi

###### SSH CONNECTION ########
# --flush: written at once, the open sessions can be replayed
script -q -e --flush --timing="${FILELOG}.timing" "${FILELOG}" -c "ssh -t -p $(quote "${PORT}") $(quote "${LOGIN}@${TARGET}") ${OPTIONS}"
STATUS=$?
[ -n "${TIMER}" ] && kill ${TIMER} $(pgrep -P "${TIMER}") 2>/dev/null
###### CALL PASSHPORTD TO END SESSION ######
call_passhportd "connection/ssh/endsession/${PID}"
call_passhportd "target/changepassword/${TARGETNAME}"
# New SSH key for this target. The user doesn't wait for it: --fork gives it its
# own session before it returns ("&" is killed when the terminal closes)
setsid --fork /bin/bash "${PASSHHOMEDIR}/passhport/passhport/passhport-targetkey.sh" \
    "${URL}" "${CERT}" "${TARGETNAME}" "${PORT}" "${LOGIN}" "${TARGET}" \
    "${CONTROLPATH}" "${USERNAME}" < /dev/null &> /dev/null

# Launch PaSSHport with the same user after the connection
# If it's a direct connection, we don't connect again
if [ "${KEEPCONNECT}" -eq "1" ] && [ -z "${SSH_ORIGINAL_COMMAND}" ] && [ -z "${PASSHPORT_TARGET}" ]
then
    # The reminders were already shown. 255: ssh failed, the user must see why
    export PASSHPORT_BACK="${STATUS}"
    exec ${PYTHONBIN} ${PASSHPORTBIN} "${USERNAME}" "${ORIGIN}"
fi
