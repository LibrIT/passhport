#!/bin/bash
# Install PaSSHport with Docker, or update it (run it again). As root:
#
#   bash <(curl -fsSL https://raw.githubusercontent.com/LibrIT/passhport/master/tools/docker/install.sh)
#
#   install.sh [-b <branch or tag>] [-d <directory>]    (default: /opt/passhport)
#
# It installs Docker if it is missing (Debian, Ubuntu), asks the name and the
# ports of the bastion, starts the two containers and creates the first
# administrator. The SSH server of this machine is never changed.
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
        else return
        fi
    done
}

while getopts "b:d:h" OPTION
do
    case "${OPTION}" in
        b) BRANCH="${OPTARG}" ;;
        d) DIRECTORY="${OPTARG}" ;;
        *) sed -n '2,11p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//'; exit 1 ;;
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
        echo "The port 22 is used by the SSH server of this machine. Two choices:"
        echo "  - another port for PaSSHport: the users type ssh -p 2222 passhport@${NAME}"
        echo "  - 22 for PaSSHport: stop here (Ctrl-C), give another port to the SSH"
        echo "    server of this machine (Port in /etc/ssh/sshd_config), check that you"
        echo "    can still log in, then run this script again"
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
docker compose up -d --build
echo "Waiting for PaSSHport..."
for i in $(seq 60)
do
    docker compose logs --no-log-prefix --since 5m passhport 2>/dev/null | grep -q "^passhport: ready" && \
        docker compose exec -T passhport pgrep sshd > /dev/null 2>&1 && break
    [ "${i}" -lt 60 ] || { docker compose logs --tail 20; die "PaSSHport doesn't start"; }
    sleep 2
done

if docker compose exec -T passhport test -s /etc/passhport/htaccess
then
    echo "${BOLD}PaSSHport is up to date.${END}"
else
    docker compose exec passhport setup
fi
