#!/usr/bin/env bash
# End of an interactive session, started detached by passhport-connect.sh:
# read the distribution of the target for the dashboard, then ask passhportd to
# change its SSH key.
#
# If the target has no key of PaSSHport yet (the user typed a password), put
# the one of the bastion there first. The password is not known: the
# connection of the user is used, ssh keeps it 60 seconds after the end of the
# session (ControlPersist). Then the key is changed like the other ones.
URL="$1"
CERT="$2"
TARGETNAME="$3"
PORT="$4"
LOGIN="$5"
HOST="$6"
CONTROLPATH="$7"
USERNAME="$8"
PASSHHOMEDIR="/home/passhport"
PUBLIC="${PASSHHOMEDIR}/.ssh/id_ed25519.pub"

call_passhportd() {
    "${PASSHHOMEDIR}/passhport-run-env/bin/python3" \
        "${PASSHHOMEDIR}/passhport/tools/bin/passhportd-call" \
        --url "${URL}" --cert "${CERT}" "$@"
}

change_key() { call_passhportd "target/rotatekey/${TARGETNAME}/${USERNAME}"; }

# Only through the connection of the user: never a new one
through_session() {
    ssh -o ControlMaster=no -o "ControlPath=${CONTROLPATH}" \
        -o BatchMode=yes -o ProxyCommand=false \
        -p "${PORT}" -l "${LOGIN}" -- "${HOST}" "$1"
}

# Only read, nothing is written on the target
SYSTEM="$(timeout 15 bash -c "$(declare -p PORT LOGIN HOST CONTROLPATH; declare -f through_session)
    through_session 'cat /etc/os-release'" < /dev/null 2> /dev/null | head -c 9000 | tr -d '\0')"
[ -z "${SYSTEM}" ] || call_passhportd --stdin content "target/system/${TARGETNAME}" <<< "${SYSTEM}"

ANSWER="$(change_key)"
case "${ANSWER}" in
    *"can't connect with an SSH key"*) ;;
    *) exit 0 ;;
esac
[ -s "${PUBLIC}" ] || exit 0
KEY="$(cut -d' ' -f1,2 "${PUBLIC}")"

through_session 'sh -c '\''umask 077; mkdir -p "$HOME/.ssh" && f="$HOME/.ssh/authorized_keys" && { [ ! -s "$f" ] || [ -z "$(tail -c 1 "$f")" ] || echo >> "$f"; } && cat >> "$f"'\' \
    <<< "${KEY} passhport@bastion" || exit 0
ANSWER="$(change_key)"
case "${ANSWER}" in
    *"can't connect with an SSH key"*)
        # sshd doesn't accept it: leave the file as it was
        BLOB="${KEY#* }"
        through_session "sh -c 'f=\"\$HOME/.ssh/authorized_keys\"; cp -p \"\$f\" \"\$f.passhport\" && { grep -vF ${BLOB} \"\$f\" > \"\$f.passhport\"; mv -f \"\$f.passhport\" \"\$f\"; }'" ;;
esac
