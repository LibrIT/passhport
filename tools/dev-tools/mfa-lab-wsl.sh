#!/usr/bin/env bash
# Development lab (fork only):
# PaSSHport bastion in a WSL Debian distribution, to test a branch of the
# Windows checkout end to end (MFA, KEEPCONNECT, scp...).
#
# Usage (inside WSL Debian):
#   sudo bash /mnt/c/<path to checkout>/tools/dev-tools/mfa-lab-wsl.sh install [branch]
#   sudo bash /mnt/c/<path to checkout>/tools/dev-tools/mfa-lab-wsl.sh update  [branch]
#
# install: openssh-server + official install script, then "update".
# update : deploy the branch (default: feature/mfa) of the Windows checkout,
#          install requirements, upgrade the database, restart apache2.
#          Only committed changes are deployed.
#
# Files of the Windows checkout have CRLF line endings (core.autocrlf):
# everything is read through git (LF), never from the working tree. This
# script itself is forced to LF by .gitattributes.
#
# DEV ONLY: never run this on a real bastion.
set -euo pipefail

ACTION="${1:-}"
BRANCH="${2:-feature/mfa}"
# The Windows checkout this script belongs to (seen through /mnt/c), or
# PASSHPORT_SRC when the script is run from a copy
SRC_REPO="${PASSHPORT_SRC:-$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)}"
PASSHHOME="/home/passhport"
CODE="${PASSHHOME}/passhport"
PYTHON="${PASSHHOME}/passhport-run-env/bin/python"
LAB_SSH_PORT=2222

GREEN='\033[0;32m'; RED='\033[0;31m'; BLUE='\033[0;34m'; NC='\033[0m'
info() { echo -e "${BLUE}$*${NC}"; }
ok()   { echo -e "${GREEN}$*${NC}"; }
die()  { echo -e "${RED}$*${NC}" >&2; exit 1; }
as_passhport() { su - passhport -s /bin/bash -c "$*"; }
# git refuses repositories owned by another user without safe.directory
git_safe() { git -c 'safe.directory=*' "$@"; }

check_env()
{
  [ "$(id -u)" -eq 0 ] || die "Run it as root (sudo)."
  grep -qi microsoft /proc/version || die "This lab script is meant for WSL only."
  grep -q "^ID=debian" /etc/os-release || die "Debian is required."
  command -v git > /dev/null || { apt update && apt install -y git; }
  git_safe -C "${SRC_REPO}" rev-parse --verify -q "${BRANCH}" > /dev/null || \
    die "No branch ${BRANCH} in ${SRC_REPO}."
  if [ "$(cat /proc/1/comm)" != "systemd" ]
  then
    info "systemd is not running: enabling it in /etc/wsl.conf"
    if ! grep -q "^systemd *= *true" /etc/wsl.conf 2>/dev/null
    then
      printf '[boot]\nsystemd=true\n' >> /etc/wsl.conf
    fi
    die "Now run 'wsl --shutdown' in PowerShell, reopen Debian and run this script again."
  fi
}

install_lab()
{
  local version installer
  version="$(cut -d. -f1 /etc/debian_version)"
  installer="/tmp/install_debian_${version}.sh"
  # LF copy of the official installer, read from the branch through git
  git_safe -C "${SRC_REPO}" show \
    "${BRANCH}:tools/install/install_debian_${version}.sh" > "${installer}" \
    || die "No install script for Debian ${version}."

  info "Installing openssh-server (bastion on ports 22 and ${LAB_SSH_PORT})..."
  apt update
  apt install -y openssh-server curl
  # Port 22 for the root@localhost target, LAB_SSH_PORT for Windows clients,
  # PASSHPORT_TARGET for scp/sftp/rsync without the target//path syntax
  printf 'Port 22\nPort %s\nAcceptEnv PASSHPORT_TARGET\n' "${LAB_SSH_PORT}" \
    > /etc/ssh/sshd_config.d/passhport-lab.conf
  systemctl enable --now ssh
  systemctl restart ssh

  if [ -d "${CODE}" ]
  then
    info "PaSSHport is already installed, skipping the official installer."
  else
    info "Running the official installer (Debian ${version}, non interactive)..."
    bash "${installer}" -s
  fi

  update_lab
}

update_lab()
{
  [ -d "${CODE}" ] || die "PaSSHport is not installed: run '$0 install' first."

  info "Deploying branch ${BRANCH} from ${SRC_REPO}..."
  # The Windows checkout belongs to another uid: the local fetch runs
  # git-upload-pack, which ignores "-c safe.directory", hence the global
  # setting (lab machine only).
  as_passhport "git config --global --get-all safe.directory | grep -qx '\*' \
    || git config --global --add safe.directory '*'"
  as_passhport "cd ${CODE} && \
    git fetch -q '${SRC_REPO}' '${BRANCH}' && \
    git checkout -q -B lab FETCH_HEAD && git log --oneline -1"

  info "Installing python requirements..."
  as_passhport "${PYTHON} -m pip install -q -r ${CODE}/requirements.txt"

  info "Upgrading the database..."
  as_passhport "cd ${CODE}/passhportd && ${PYTHON} -c \
    'from app import app; from flask_migrate import upgrade; \
     app.app_context().push(); upgrade(directory=\"migrations\")'"

  info "Restarting apache2 (passhportd and passhweb)..."
  systemctl restart apache2
  sleep 2

  ok "Lab ready on branch ${BRANCH}."
  echo "  From Windows: ssh -p ${LAB_SSH_PORT} passhport@localhost"
  echo "  Admin (WSL) : sudo -u passhport passhport-admin user list"
  echo "  API (WSL)   : curl -sk https://localhost:5000/user/list"
}

case "${ACTION}" in
  install) check_env; install_lab ;;
  update)  check_env; update_lab ;;
  *) echo "Usage: $0 install|update [branch]"; exit 1 ;;
esac
