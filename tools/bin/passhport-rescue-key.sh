#!/bin/bash
# Create the rescue key of the targets.
#
#   passhport-rescue-key.sh [-f] [-s]
#     -f   replace the existing rescue key (the old one stays on the targets
#          which already have it)
#     -s   only say if there is a rescue key (exit status 0: yes, 1: no)
#
# PaSSHport gives each target its own SSH key and changes it every
# month. The public part of the rescue key stays on every target. Its
# private part is shown ONCE, here, and is not kept on the bastion: it is the
# only way to the targets if the database of PaSSHport is lost, or restored
# from a backup older than the last key changes. Run as root.
set -Eeuo pipefail
umask 077

PUBLIC=/home/passhport/.ssh/rescue.pub
FORCE=0
RED=$'\033[1;37;41m'; BOLD=$'\033[1m'; END=$'\033[0m'

die() { echo -e "\033[0;31mERROR: $*${END}" >&2; exit 1; }

while getopts "fsh" OPTION
do
    case "${OPTION}" in
        f) FORCE=1 ;;
        s) [ -s "${PUBLIC}" ]; exit ;;
        *) sed -n '2,15p' "$0" | sed 's/^# \{0,1\}//'; exit 1 ;;
    esac
done

[ "$(id -u)" -eq 0 ] || die "run as root"
[ -d /home/passhport/.ssh ] || die "/home/passhport/.ssh not found"
# The private key is only shown on a terminal, never in a log
[ -t 0 ] && [ -t 1 ] || die "a terminal is needed: the key is shown once"
[ ! -s "${PUBLIC}" ] || [ "${FORCE}" -eq 1 ] || \
    die "there is already a rescue key (${PUBLIC}). -f to replace it"

# In memory: the private key is never written on the disk
WORK="$(mktemp -d /dev/shm/passhport-rescue.XXXXXX)"
trap 'rm -rf "${WORK}"' EXIT
ssh-keygen -q -t ed25519 -N "" -C "passhport-rescue" -f "${WORK}/rescue"

echo
echo "${RED}                                                                      ${END}"
echo "${RED}   SAVE THIS KEY NOW, OFFLINE. IT WILL NEVER BE SHOWN AGAIN.          ${END}"
echo "${RED}                                                                      ${END}"
echo
echo "It is your ${BOLD}only way to your targets${END} if PaSSHport is lost, or restored from"
echo "an old backup. It opens ALL of them: whoever has it doesn't need PaSSHport."
echo
echo "  - Copy it to a password manager or an offline safe, ${BOLD}not on this server${END}."
echo "  - Copy every line, BEGIN and END included."
echo "  - Never use it for anything else."
echo
cat "${WORK}/rescue"
echo
echo "To use it one day: save it in a file (chmod 600), then"
echo "  ssh -i <file> <login>@<target>"
echo
ANSWER=""
while [ "${ANSWER}" != "SAVED" ]
do
    read -r -p "Type SAVED once the key is in a safe place (Ctrl-C: cancel, nothing is changed): " ANSWER || die "cancelled, no rescue key"
done

install -o passhport -g passhport -m 644 "${WORK}/rescue.pub" "${PUBLIC}"
clear 2>/dev/null || true
echo "Rescue key registered. Clear the scrollback of your terminal too."
echo "Each target gets its own key at the end of its next session, then every month."
