#!/bin/bash
# Install PaSSHport with Docker, or update it (run it again). As root:
#
#   bash <(curl -fsSL https://raw.githubusercontent.com/LibrIT/passhport/master/tools/docker/install.sh)
#
#   install.sh [-b <branch or tag>] [-d <directory>]    (default: /opt/passhport)
#
# It installs Docker if it is missing (Debian 13, Ubuntu), asks the name and the
# ports of the bastion, starts the two containers and creates the first
# administrator. If the port 22 is taken by the SSH server of this machine, it
# offers to exchange: 22 for PaSSHport, another port for this machine.
set -Eeuo pipefail

REPOSITORY="${PASSHPORT_REPOSITORY:-https://github.com/LibrIT/passhport.git}"
BRANCH=master
DIRECTORY=/opt/passhport
BOLD=$'\033[1m'; END=$'\033[0m'

die() { echo -e "\033[0;31mERROR: $*\033[0m" >&2; exit 1; }
used() { [ -n "$(ss -Hltn "sport = :$1")" ]; }
ask_port() {
    # ask_port <what> <default>: the answer is in PORT
    while true
    do
        read -r -p "$1 [$2] " PORT || die "cancelled"
        PORT="${PORT:-$2}"
        if ! [[ "${PORT}" =~ ^[0-9]{1,5}$ ]] || [ "${PORT}" -lt 1 ] || [ "${PORT}" -gt 65535 ]
        then echo "A number between 1 and 65535."
        elif used "${PORT}"
        then echo "The port ${PORT} is already used on this machine."
        else return 0
        fi
    done
}

# Exchange of the ports: the SSH server of this machine leaves 22
SWAP=/etc/ssh/sshd_config.d/00-passhport-docker.conf
sshd_ports() {
    # sshd_ports <port>...: the SSH server of this machine listens there
    printf '# Written by PaSSHport: its container has the port 22\n' > "${SWAP}"
    printf 'Port %s\n' "$@" >> "${SWAP}"
    sshd_reload
}
sshd_reload() {
    sshd -t || return 1
    if systemctl is-active --quiet ssh.socket
    then systemctl daemon-reload && systemctl restart ssh.socket
    else systemctl reload ssh
    fi
    sleep 2
}
swap_cancel() { rm -f "${SWAP}"; sshd_reload || true; echo "Nothing is changed: this machine keeps the port 22."; }
swap_ports() {
    # Return 0 once the port 22 is free
    if [ ! -d /etc/ssh/sshd_config.d ] || \
       ! grep -qiE '^\s*Include\s+/etc/ssh/sshd_config\.d/' /etc/ssh/sshd_config || \
       grep -rqiE '^\s*(Port|ListenAddress)\s' /etc/ssh/sshd_config /etc/ssh/sshd_config.d
    then
        echo "The ports are already set in /etc/ssh/sshd_config: change them yourself, then"
        echo "run this script again."
        return 1
    fi
    ask_port "New SSH port of this machine" 2222
    trap 'echo; swap_cancel; exit 1' INT TERM
    if ! sshd_ports 22 "${PORT}" || ! used "${PORT}"
    then
        swap_cancel
        return 1
    fi
    echo
    echo "This machine now answers on 22 ${BOLD}and${END} ${PORT}. Keep this window open, and try from"
    echo "your computer (open the port ${PORT} if there is a firewall):"
    echo "    ${BOLD}ssh -p ${PORT} ${SUDO_USER:-root}@${NAME}${END}"
    read -r -p "Does it work? Without it, you would lose this machine. [y/N] " ANSWER || ANSWER=n
    case "${ANSWER,,}" in
        y|yes|o|oui) ;;
        *) swap_cancel; return 1 ;;
    esac
    if ! sshd_ports "${PORT}" || used 22
    then
        swap_cancel
        return 1
    fi
    trap - INT TERM
    echo "Done. For this machine: ssh -p ${PORT}. Your SSH client will warn once about a new"
    echo "key on the port 22: it is PaSSHport."
}

while getopts "b:d:h" OPTION
do
    case "${OPTION}" in
        b) BRANCH="${OPTARG}" ;;
        d) DIRECTORY="${OPTARG}" ;;
        *) sed -n '2,12p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//'; exit 1 ;;
    esac
done
[ "$(id -u)" -eq 0 ] || die "run as root"
[ -t 0 ] || die "a terminal is needed"

# Docker, its compose command and git
if ! docker compose version > /dev/null 2>&1 || ! command -v git > /dev/null
then
    command -v apt-get > /dev/null || \
        die "install Docker, docker compose and git first: https://docs.docker.com/engine/install/"
    echo "${BOLD}Installation of Docker${END}"
    PACKAGES=(git)
    command -v docker > /dev/null || PACKAGES+=(docker.io)
    apt-get update -q
    # The command is apart on Debian 13
    command -v docker > /dev/null || ! apt-cache show docker-cli > /dev/null 2>&1 || \
        PACKAGES+=(docker-cli)
    if ! docker compose version > /dev/null 2>&1
    then
        # Not the same names on Debian and Ubuntu
        for name in docker-compose-v2 docker-compose
        do
            apt-cache show "${name}" > /dev/null 2>&1 && { PACKAGES+=("${name}"); break; }
        done
        apt-cache show docker-buildx > /dev/null 2>&1 && PACKAGES+=(docker-buildx)
    fi
    DEBIAN_FRONTEND=noninteractive apt-get install -y -q "${PACKAGES[@]}"
    docker compose version > /dev/null || die "docker compose is missing: https://docs.docker.com/compose/install/"
fi
docker info > /dev/null 2>&1 || die "Docker doesn't answer: systemctl start docker"

# Code
if [ -d "${DIRECTORY}/.git" ]
then
    echo "${BOLD}Update of ${DIRECTORY}${END}"
    git -C "${DIRECTORY}" fetch -q --tags origin "${BRANCH}"
    git -C "${DIRECTORY}" checkout -q --detach FETCH_HEAD || \
        die "files were changed in ${DIRECTORY}: git -C ${DIRECTORY} status"
else
    git clone -q --branch "${BRANCH}" "${REPOSITORY}" "${DIRECTORY}"
fi
cd "${DIRECTORY}"

# Settings
if [ ! -e .env ]
then
    echo
    read -r -p "Name of the bastion, typed by the users [$(hostname -f)] " NAME || die "cancelled"
    NAME="${NAME:-$(hostname -f)}"
    [[ "${NAME}" =~ ^[A-Za-z0-9.-]+$ ]] || die "a name or an IP address is needed"
    DEFAULT=22
    if used 22
    then
        DEFAULT=2222
        echo
        echo "The port 22 is used by the SSH server of this machine. Without exchange, your"
        echo "users type: ssh -p 2222 passhport@${NAME}"
        read -r -p "Give 22 to PaSSHport, and another port to this machine? [y/N] " ANSWER || ANSWER=n
        case "${ANSWER,,}" in
            y|yes|o|oui) swap_ports && DEFAULT=22 || true ;;
        esac
    fi
    ask_port "SSH port of PaSSHport" "${DEFAULT}"
    SSH="${PORT}"
    DEFAULT=443
    used 443 && DEFAULT=8443
    ask_port "Web port" "${DEFAULT}"
    printf 'BASTION=%s\nSSH_PORT=%s\nWEB_PORT=%s\nTZ=%s\n' "${NAME}" "${SSH}" "${PORT}" \
           "$(timedatectl show -p Timezone --value 2>/dev/null || cat /etc/timezone 2>/dev/null || echo UTC)" > .env
fi

install -d -m 700 backups
# Everything again, for the security updates of Debian too
OLD_DB="$(docker compose images -q db)"
docker compose pull -q db
docker compose build -q --pull --no-cache
docker compose up -d
echo "Waiting for PaSSHport..."
for i in $(seq 60)
do
    docker compose exec -T passhport test -e /run/passhport-ready 2>/dev/null && break
    [ "${i}" -lt 60 ] || { docker compose logs --tail 20; die "PaSSHport doesn't start"; }
    sleep 2
done
# The images of the previous versions
docker image prune -f --filter label=passhport=1 > /dev/null
[ -z "${OLD_DB}" ] || [ "${OLD_DB}" = "$(docker compose images -q db)" ] || \
    docker image rm "${OLD_DB}" > /dev/null 2>&1 || true

if docker compose exec -T passhport test -s /etc/passhport/htaccess
then
    echo "${BOLD}PaSSHport is up to date.${END}"
else
    docker compose exec passhport setup
fi
