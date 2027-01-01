#!/bin/bash
# This program is free software: you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation, either version 3 of the License, or
# (at your option) any later version.
#
# This program is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
# GNU General Public License for more details.
#
# You should have received a copy of the GNU General Public License
# along with this program.  If not, see <https://www.gnu.org/licenses/>.

# Here and not in the first line: it is not read by "bash <(curl ...)"
set -e

# Should we run as interactive mode ? (-s non interactive mode)
INTERACTIVE=1
# Database: postgresql (production) or sqlite (-q, quick test). Asked if empty
DATABASE=
# Logo of the login page: address or file (-l). Asked if interactive
LOGO=
LOGO_WARNING=
PASSHPORTDO="su - passhport -c"
POSTGRESDO="su - postgres -c"
POSTGRESPASS=$(cat /dev/urandom | tr -dc A-Za-z0-9 | head -c 22) # or force it
RED='\033[0;31m'
GREEN='\033[0;32m'
LGREEN='\033[1;32m'
BLUE='\033[0;34m'
NC='\033[0m' # No Color


purge()
{
  if [ ${INTERACTIVE} -eq 1 ]
  then
    echo -e "${RED}Be warned that ALL your installation will be erased. You will LOST DATA. ALL appache conf and postgresql databases will be erased by apt... this function should be used by devs only${NC}"
    echo -e "${RED}Last chance! Type yes if you accept to lose data and configuration, or exit with 'CTRL+C' :${NC}"
    read ANSWER;
  else
    ANSWER='yes'
  fi

  while [ "${ANSWER}" != 'yes' ]
  do
    echo 'Please type excatly "yes" or exit by pressing "CTRL+C".'
    read ANSWER
  done

  echo -e "${BLUE}Purge database/apache and dependances… ${NC}"
  apt purge -f python3-pip python3-venv git openssl libpython3-dev postgresql apache2 libapache2-mod-wsgi-py3 libpq-dev
  echo

  echo -e "${BLUE}Remove services${NC}"
  for SERVICE in passhport-rdp passhport-webssh
  do
    systemctl disable --now ${SERVICE} 2>/dev/null || true
    rm -f /etc/systemd/system/${SERVICE}.service
  done
  systemctl daemon-reload || true

  # The key of the bastion, added to root for the target root@localhost
  for KEY in /home/passhport/.ssh/id_*.pub
  do
    if [ -f "${KEY}" ] && [ -f /root/.ssh/authorized_keys ]
    then
      sed -i "\#$(cut -d' ' -f2 "${KEY}")#d" /root/.ssh/authorized_keys
    fi
  done

  echo -e "${BLUE}Remove directories${NC}"
  rm -rf /etc/passhport/ /var/log/passhport/ /home/passhport /etc/bash_completion.d/passhport-admin /usr/local/bin/passhport-admin /var/lib/passhport /opt/passhport-rdp
  # /var/backups/passhport is kept: it may be the only copy

  echo -e "${BLUE}Remove user${NC}"
  # -f: the shared connections of ssh may still be open
  userdel -f passhport || true
}

install_packages()
{
  # Install dependances
  echo -e "${BLUE}Installing dependances via APT… ${NC}"
  apt update
  if [ "${DATABASE}" = "postgresql" ]
  then
    apt install -y curl build-essential libffi-dev pkg-config python3-pip python3-venv git openssl libpython3-dev postgresql apache2 libapache2-mod-wsgi-py3 libpq-dev
  else
    apt install -y curl build-essential libffi-dev pkg-config python3-pip python3-venv git openssl libpython3-dev apache2 libapache2-mod-wsgi-py3 libpq-dev
  fi
  echo
}

create_passhport_user()
{
  # Passhport user creation
  echo -e "${BLUE}Create passhport user...${NC}"
  id passhport >/dev/null 2>&1 || /usr/sbin/useradd --home-dir /home/passhport --shell /bin/bash --create-home passhport
  #in case the user exists but the homedir didn't... (happens if the purge is launched from a passhport ssh session)
  [ ! -e "/home/passhport/" ] && mkdir -p /home/passhport && chown passhport:passhport /home/passhport
  # Needed for Apache WSGI
  chmod o+rx /home/passhport/
  # Needed for authorized keys
  ${PASSHPORTDO} 'mkdir ~/.ssh && chmod 700 ~/.ssh'
  echo
}

download_sources()
{
  # Download passhport code
  echo -e "${BLUE}Cloning passhport git from github from branch ${GITBRANCH:-master}...${NC}"
  if [ ! -z "${GITBRANCH}" ]
  then
    ${PASSHPORTDO} "git clone --single-branch --branch ${GITBRANCH} https://github.com/LibrIT/passhport.git"
  else
    ${PASSHPORTDO} "git clone https://github.com/LibrIT/passhport.git"
  fi
  echo
}

bootstrap_config()
{
  # Configure initial system and create env
  echo -e "${BLUE}Create conf and log directories...${NC}"
  mkdir -p /var/log/passhport/
  chown passhport:passhport /var/log/passhport/
  mkdir -p /etc/passhport
  mkdir -p /var/lib/passhport/
  chown passhport:passhport /var/lib/passhport
  cp /home/passhport/passhport/passhportd/passhportd.ini /etc/passhport/.
  cp /home/passhport/passhport/passhport/passhport.ini /etc/passhport/.
  cp /home/passhport/passhport/passhport-admin/passhport-admin.ini /etc/passhport/.
  cp /home/passhport/passhport/passhportd/passhportd.ini /etc/passhport/.
  # It can hold passwords (database, LDAP)
  chown root:passhport /etc/passhport/passhportd.ini
  chmod 640 /etc/passhport/passhportd.ini
  #sed -i -e 's#SQLALCHEMY_DATABASE_DIR\s*=.*#SQLALCHEMY_DATABASE_DIR        = /var/lib/passhport/#' /etc/passhport/passhportd.ini
  #sed -i -e 's#LISTENING_IP\s*=.*#LISTENING_IP = 0.0.0.0#' /etc/passhport/passhportd.ini
  #sed -i -e 's#SQLALCHEMY_MIGRATE_REPO\s*=.*#SQLALCHEMY_MIGRATE_REPO        = /var/lib/passhport/db_repository#' /etc/passhport/passhportd.ini
  #sed -i -e "s#PASSHPORTD_HOSTNAME\s*=.*#PASSHPORTD_HOSTNAME = localhost#" /etc/passhport/passhport-admin.ini
  #sed -i -e "s#PASSHPORTD_HOSTNAME\s*=.*#PASSHPORTD_HOSTNAME = localhost#" /etc/passhport/passhport.ini
  echo
}

create_python_venv()
{
  # Prepare venv
  echo -e "${BLUE}Installing mandatory packages in a new python3 venv...${NC}"
  ${PASSHPORTDO} "python3 -m venv passhport-run-env"
  ${PASSHPORTDO} "/home/passhport/passhport-run-env/bin/pip install -r /home/passhport/passhport/requirements.txt"
  # Key which encrypts the TOTP secrets (MFA with a phone)
  if [ ! -e /etc/passhport/mfa.key ]
  then
    ( umask 077; /home/passhport/passhport-run-env/bin/python3 -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())" > /etc/passhport/mfa.key )
    chown passhport:passhport /etc/passhport/mfa.key
  fi
  echo
}

generate_ssh_keys()
{
  # Generate keys to be put on targes
  echo -e "${BLUE}Generating PaSSHport Legacy RSA (avoid to use it), legacy ecdsa (avoid to use it) and the modern ed25519 keys you will have to put on target…${NC}"
  ${PASSHPORTDO} '/usr/bin/ssh-keygen -t rsa -b 4096 -N "" -f "/home/passhport/.ssh/id_legacy_rsa"'
  ${PASSHPORTDO} '/usr/bin/ssh-keygen -t ecdsa -b 521 -N "" -f "/home/passhport/.ssh/id_legacy_ecdsa"'
  ${PASSHPORTDO} '/usr/bin/ssh-keygen -t ed25519 -b 521 -N "" -f "/home/passhport/.ssh/id_ed25519"'
  echo
}

install_bash_completion()
{
  # Bash completion and binaries paths
  echo -e "${BLUE}Add passhport-admin in the pash and activate completion…${NC}"
  if [ ! -d "/etc/bash_completion.d/" ]
  then
    mkdir -p "/etc/bash_completion.d/"
  fi
  cp /home/passhport/passhport/tools/confs/passhport-admin.bash_completion /etc/bash_completion.d/passhport-admin
  . /etc/bash_completion.d/passhport-admin
  echo
}

generate_ssl_certs()
{
  # SSL Certificates time!
  echo -e "${BLUE}Creating some http certificates for the passhportd service${NC}"
  bash /home/passhport/passhport/tools/bin/passhport-certificate.sh new
  echo
}

configure_database()
{
  echo -e "${BLUE}Create the ${DATABASE} database...${NC}"
  if [ "${DATABASE}" = "postgresql" ]
  then
    ${POSTGRESDO} "createuser -D -S -R passhport && createdb -O passhport 'passhport'" && \
    ${POSTGRESDO} "psql -q -U postgres -d passhport -c \"alter user passhport with password '${POSTGRESPASS}';\"" || \
    { echo -e "${RED}PostgreSQL doesn't answer, the installation is stopped.${NC}"; exit 1; }
    sed -i -e "s#^SQLALCHEMY_DATABASE_URI\s*=.*#SQLALCHEMY_DATABASE_URI        = postgresql://passhport:${POSTGRESPASS}@localhost/passhport#" /etc/passhport/passhportd.ini
  fi
  ${PASSHPORTDO} "cd /home/passhport/passhport/passhportd && /home/passhport/passhport-run-env/bin/python /home/passhport/passhport/passhportd/db_create.py"
  echo
}

configure_apache_for_passhportd()
{
  echo -e "${BLUE}Create apache2 configuration for passhport and restart apache2...${NC}"
  echo "Listen 5000
<VirtualHost *:5000>
  ServerName passhport

  SSLEngine               on
  SSLCertificateFile      /home/passhport/certs/cert.pem
  SSLCertificatekeyFile   /home/passhport/certs/key.pem

  WSGIDaemonProcess passhport user=passhport group=passhport threads=5  python-home=/home/passhport/passhport-run-env/
  WSGIScriptAlias / /home/passhport/passhport/tools/bin/passhportd.wsgi
  <Directory /home/passhport/ >
    WSGIProcessGroup passhport
    WSGIApplicationGroup %{GLOBAL}
    # passhportd don't provides authentication, please filter by IP
    Require ip 127.0.0.1/8 ::1/128
  </Directory>
</VirtualHost>" > /etc/apache2/sites-available/passhport.conf

  a2dissite 000-default
  a2enmod wsgi ssl
  a2ensite passhport
  echo
}

picture_size()
{
  # Width and height of a png or jpg, nothing for the others
  python3 - "$1" << 'EOF' 2>/dev/null || true
import struct, sys
d = open(sys.argv[1], "rb").read()
if d[:4] == b"\x89PNG":
    print(*struct.unpack(">II", d[16:24]))
i = 2
while d[:2] == b"\xff\xd8" and i + 9 < len(d):
    if d[i] == 0xff and 0xc0 <= d[i + 1] <= 0xcf and d[i + 1] not in (0xc4, 0xc8, 0xcc):
        print(*reversed(struct.unpack(">HH", d[i + 5:i + 9])))
        break
    i += 1 if d[i] != 0xff or d[i + 1] == 0xff else 2 + struct.unpack(">H", d[i + 2:i + 4])[0]
EOF
}

install_logo()
{
  # Never stops the installation: what is wrong is told at the end
  [ -n "${LOGO}" ] || return 0
  local dir type dest width height tool
  dir=$(mktemp -d)
  case "${LOGO}" in
    http://*|https://*) curl -fsSL --max-time 30 --max-filesize 20000000 -o "${dir}/logo" "${LOGO}" || true ;;
    *) cp -- "${LOGO}" "${dir}/logo" 2>/dev/null || true ;;
  esac
  touch "${dir}/logo"
  case "$(head -c 12 "${dir}/logo" | od -An -tx1 | tr -d ' \n')" in
    89504e470d0a1a0a*) type=png ;;
    ffd8ff*) type=jpg ;;
    52494646????????57454250) type=webp ;;
    *) head -c 2000 "${dir}/logo" | tr -d '\0' | grep -qi '<svg' && type=svg || type= ;;
  esac
  if [ -z "${type}" ]
  then
    LOGO_WARNING="no png, jpg, webp or svg picture at ${LOGO}. To add your logo: LOGO in /etc/passhport/passhweb.ini, then systemctl restart apache2"
    return 0
  fi

  # The page shows it in 170x46: 3 times more is enough for every screen
  dest="/etc/passhport/logo.${type}"
  read -r width height <<< "$(picture_size "${dir}/logo")" || true
  if [ -n "${height}" ] && { [ "${width}" -gt 1020 ] || [ "${height}" -gt 276 ]; }
  then
    tool=$(command -v magick || command -v convert || true)
    if [ -n "${tool}" ] && "${tool}" "${type}:${dir}/logo" -resize '510x138>' "${type}:${dir}/small" 2>/dev/null && [ -s "${dir}/small" ]
    then
      mv "${dir}/small" "${dir}/logo"
    else
      LOGO_WARNING="your logo is too big (${width}x${height}). Resize it to about 510x138 and put it in ${dest}"
    fi
  elif [ -n "${height}" ] && [ "${width}" -lt 170 ] && [ "${height}" -lt 46 ]
  then
    LOGO_WARNING="your logo is too small (${width}x${height}). Put a bigger one, about 510x138, in ${dest}"
  fi
  cp "${dir}/logo" "${dest}"
  chmod 644 "${dest}"
  sed -i -e "s#^LOGO\s*=.*#LOGO = ${dest}#" /etc/passhport/passhweb.ini
}

configure_apache_for_passhweb()
{
  ################################################## PASSHWEB ##################################################
  # Note that to perform a standalone passhweb installation you can work with this part...
  # but you'll have to install some pip dependancies before
  echo -e "${BLUE}Install PaSSHWeb interface...${NC}"
  sed -e 's/^DEBUG\s*=.*/DEBUG = false/g' '/home/passhport/passhport/passhweb/passhweb.ini' > '/etc/passhport/passhweb.ini'
  if [ ${DOCKER_INSTALL} -ne 1 ]
  then
    # Name at the bottom of the login page
    [ "${DATABASE}" = "postgresql" ] && ENVIRONMENT=production || ENVIRONMENT=test
    sed -i -e "s#^ENVIRONMENT\s*=.*#ENVIRONMENT = ${ENVIRONMENT}#" /etc/passhport/passhweb.ini
    install_logo
  fi

  echo "<VirtualHost *:443>
  servername	passhweb

  SSLEngine               on
  SSLCertificateFile      /home/passhport/certs/cert.pem
  SSLCertificatekeyFile   /home/passhport/certs/key.pem

  WSGIDaemonProcess passhweb user=passhport group=passhport threads=5 python-home=/home/passhport/passhport-run-env/
  WSGIScriptAlias / /home/passhport/passhport/tools/bin/passhweb.wsgi

<Directory /home/passhport>
  WSGIProcessGroup passhweb
  WSGIApplicationGroup %{GLOBAL}
  Require all granted
  Order deny,allow
  Allow from all
</Directory>

  LogLevel warn
  CustomLog /var/log/apache2/passhweb-access.log combined
  ErrorLog /var/log/apache2/passhweb-error.log
</VirtualHost>" > /etc/apache2/sites-available/passhweb.conf

  a2ensite passhweb

  if [ $DOCKER_INSTALL -ne 1 ]
  then
    systemctl restart apache2
  fi
  # Sleep 2 seconds so apache has enough time to start
  sleep 2
  echo
}

initial_configuration()
{
  echo -e "${BLUE}Adding root@localhost target…${NC}"
  [ ! -d "/root/.ssh" ] && mkdir -p "/root/.ssh" && chmod 700 "/root/.ssh"
  # Only from this machine
  echo "from=\"127.0.0.1,::1\" $(cat /home/passhport/.ssh/id_ed25519.pub)" >> "/root/.ssh/authorized_keys"
  chmod 600 "/root/.ssh/authorized_keys"
  ${PASSHPORTDO} 'passhport-admin target create root@localhost 127.0.0.1 --comment="Localhost target added during the PaSSHport installation process."'
  echo -e "${BLUE}PaSSHport should be installed on your system.${NC}"
  echo 'We test it with this command: curl -s --insecure https://localhost:5000'
  echo -ne "${GREEN}"
  curl -s --insecure https://localhost:5000
  echo 'Installation is now done.'
}

install()
{
  echo -e "This script will install ${GREEN}PaSSHport${NC} on a fresh Debian 13 (Trixie)."
  echo
  echo 'This script will:'
  echo '- install PaSSHport Python dependancies'
  echo '- install a venv (virtualenv for PaSSHport dependancies execution)'
  echo '- add a "passhport" system user'
  echo '- create a database: PostgreSQL, or SQLite for a quick test'
  echo '- add a local apache with wsgi to run passhport service'
  echo '- create various directories to store conf, log and databases'
  echo
  echo -e "${RED}Be warned that this script needs to be run on a fresh system, no guarantees here"
  echo
  echo -e "${BLUE}If you want to ${RED}remove${BLUE} passhportd from this system, run this script with option '-p'.${NC}"
  echo ''

  if [ ${INTERACTIVE} -eq 1 ]
  then
    echo -e "${BLUE}Once you read and understood the above lines, you may proceed by typing"
    echo -e "'${GREEN}yes${BLUE}', or exit by the famous '${RED}CTRL+C${BLUE}' :${NC}"
    read ANSWER;
  else
    ANSWER='yes'
  fi

  while [ "${ANSWER}" != 'yes' ]
  do
    echo -e "${BLUE}Please type excatly "${GREEN}yes${BLUE}" or exit by pressing '${RED}CTRL+C${BLUE}'.${NC}"
    read ANSWER
  done

  if [ -z "${DATABASE}" ] && [ ${INTERACTIVE} -eq 1 ]
  then
    echo
    echo "Which installation?"
    echo "  1) production, with PostgreSQL"
    echo "  2) quick test, with SQLite"
    read -r -p "Your choice [1]: " ANSWER
    [ "${ANSWER}" = "2" ] && DATABASE=sqlite
  fi
  DATABASE=${DATABASE:-postgresql}

  if [ -z "${LOGO}" ] && [ ${INTERACTIVE} -eq 1 ]
  then
    echo
    read -r -p "Your logo on the login page, address or file (Enter: none): " LOGO
  fi

  # First we install packages
  install_packages
  # We create the passhport user
  create_passhport_user

  # If we're building a docker image we directly copy passhport files,
  # otherwise we'll need to download the sources
  if [ ${DOCKER_INSTALL} -eq 1 ]
  then
    ${PASSHPORTDO} "cp -r /tmp/passhport /home/passhport/."
  else
    download_sources
  fi

  # Configure the initial system
  bootstrap_config

  # Creating Python virtual-env
  create_python_venv

  # Link passhport-admin into system
  ln -s /home/passhport/passhport/tools/bin/passhport-admin.sh /usr/local/bin/passhport-admin

  # Unless we're building a docker image, we'll need to
  # - generate SSH keys (to be put later into all targets)
  # - configure bash_completion
  # - create SSL certs
  # - populate database
  if [ $DOCKER_INSTALL -ne 1 ]
  then
    generate_ssh_keys
    install_bash_completion
    generate_ssl_certs
    configure_database
  fi

  # Configure apache
  configure_apache_for_passhportd
  configure_apache_for_passhweb

  # Initial configuration
  if [ $DOCKER_INSTALL -ne 1 ]
  then
    initial_configuration
  fi
}


##### MAIN #####
DOCKER_INSTALL=0
while getopts "sqdb:l:p" OPTION
do
  case ${OPTION} in
    s)
      INTERACTIVE=0
      ;;
    q)
      DATABASE=sqlite
      ;;
    b)
      GITBRANCH=${OPTARG}
      ;;
    l)
      LOGO=${OPTARG}
      ;;
    p)
      purge
      exit 0
      ;;
    d)
      DOCKER_INSTALL=1
      DATABASE=sqlite
      ;;
    *)
      echo "Unknown option, exiting..."
      exit 1
      ;;   # DEFAULT
  esac
done

install

# First administrator, then the rescue key of the targets (shown once). Both
# need a terminal.
TOOLS=/home/passhport/passhport/tools/bin
if [ "${INTERACTIVE}" = "1" ] && [ -t 0 ] && [ -t 1 ] && [ "${DOCKER_INSTALL:-0}" != "1" ]
then
  bash "${TOOLS}/passhport-first-admin.sh"
  bash "${TOOLS}/passhport-rescue-key.sh" || true
else
  echo "Then: ${TOOLS}/passhport-first-admin.sh and ${TOOLS}/passhport-rescue-key.sh"
fi

[ -z "${LOGO_WARNING}" ] || echo -e "${RED}Logo of the login page: ${LOGO_WARNING}${NC}"
