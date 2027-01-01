#!/bin/bash
# Start of the container: creates what is missing in the volumes (first
# start), updates the database, then runs sshd, apache2 and the service of the
# browser terminals.
set -Eeuo pipefail
rm -f /run/passhport-ready

HOME_DIR=/home/passhport
CODE="${HOME_DIR}/passhport"
PYTHON="${HOME_DIR}/passhport-run-env/bin/python3"
CONF=/etc/passhport
CERTS="${HOME_DIR}/certs"

say() { echo "passhport: $*"; }
as_passhport() { su passhport -s /bin/bash -c "cd ${CODE}/passhportd && $*"; }
set_ini() { "${PYTHON}" "${CODE}/tools/updates_scripts/update_helper.py" ini-set "$@"; }

# Time zone of the logs and of the end of the accesses. The sessions don't
# have the environment of the container
ln -sf "/usr/share/zoneinfo/${TZ:=UTC}" /etc/localtime
[ -e /etc/localtime ] || { say "unknown time zone ${TZ}"; exit 1; }
unset TZ

# Database: the password stays out of passhportd.ini, a backup can be restored
# in another installation
for home in /root "${HOME_DIR}"
do
    ( umask 077; echo "db:5432:*:passhport:$(cat /run/secret/db)" > "${home}/.pgpass" )
done
chown passhport "${HOME_DIR}/.pgpass"

# Configuration
for ini in passhportd/passhportd.ini passhport/passhport.ini \
           passhport-admin/passhport-admin.ini passhweb/passhweb.ini
do
    [ -e "${CONF}/${ini#*/}" ] || cp "${CODE}/${ini}" "${CONF}/"
done
if grep -q "^SQLALCHEMY_DATABASE_URI.*sqlite:////home/passhport/var/app.db" "${CONF}/passhportd.ini" && \
   [ ! -e "${HOME_DIR}/var/app.db" ]
then
    set_ini "${CONF}/passhportd.ini" Database SQLALCHEMY_DATABASE_URI \
            postgresql://passhport@db/passhport
fi
set_ini "${CONF}/passhport.ini" MISC SSH_CONFIG_PORT "${SSH_PORT:-22}"
set_ini "${CONF}/passhweb.ini" Misc SSH_PORT "${SSH_PORT:-22}"
set_ini "${CONF}/passhportd.ini" RDP PORT "${RDP_PORT:-3389}"
set_ini "${CONF}/passhportd.ini" RDP LISTENING_PORT 3389
if [ -n "${BASTION:-}" ]
then
    set_ini "${CONF}/passhport.ini" MISC SSH_CONFIG_HOSTNAME "${BASTION}"
    set_ini "${CONF}/passhweb.ini" Misc SSH_HOSTNAME "${BASTION}"
fi

# Keys and certificate
if [ ! -s "${CONF}/mfa.key" ]
then
    ( umask 077; "${PYTHON}" -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())" > "${CONF}/mfa.key" )
    chown passhport:passhport "${CONF}/mfa.key"
fi
install -d -m 700 "${CONF}/ssh_host"
for type in ed25519 rsa
do
    [ -s "${CONF}/ssh_host/ssh_host_${type}_key" ] || \
        ssh-keygen -q -t "${type}" -N "" -C "" -f "${CONF}/ssh_host/ssh_host_${type}_key"
done
[ -s "${HOME_DIR}/.ssh/id_ed25519" ] || \
    as_passhport "ssh-keygen -q -t ed25519 -N '' -C passhport -f ${HOME_DIR}/.ssh/id_ed25519"
as_passhport "touch ${HOME_DIR}/.ssh/authorized_keys && chmod 600 ${HOME_DIR}/.ssh/authorized_keys"
if [ ! -s "${CERTS}/cert.pem" ]
then
    say "new certificate for $(hostname)"
    sed "s/^DNS.7.*/DNS.7 = $(hostname)/" "${CODE}/tools/confs/openssl-for-passhportd.cnf" > /tmp/openssl.cnf
    ( umask 077; openssl req -new -x509 -newkey rsa:4096 -nodes -sha256 -days 3650 \
        -config /tmp/openssl.cnf -extensions v3_req -subj "/CN=$(hostname)" \
        -keyout "${CERTS}/key.pem" -out "${CERTS}/cert.pem" 2>/dev/null )
    chown passhport:passhport "${CERTS}/key.pem" "${CERTS}/cert.pem"
fi

# Database: created, or brought to the version of this image after a backup
case "$(as_passhport "${PYTHON} ${CODE}/tools/docker/database.py")" in
    *empty) say "new database"; as_passhport "${PYTHON} db_create.py" ;;
    *old)
        ARCHIVE="$(bash "${CODE}/tools/bin/passhport-backup.sh")"
        say "the database is updated, backup: ${ARCHIVE}"
        if ! as_passhport "${PYTHON} ${CODE}/tools/docker/database.py upgrade"
        then
            # Not again and again, with a new backup each time
            say "the database can't be updated, PaSSHport is stopped"
            exec sleep infinity
        fi ;;
    *current) ;;
    *) say "the database doesn't answer"; exit 1 ;;
esac

rm -f /run/apache2/apache2.pid /run/apache2-stopped
install -d /run/sshd
apache2ctl start
# The sessions cut by the stop of the container
as_passhport "${PYTHON} ${CODE}/tools/bin/passhportd-call connection/ssh/checkandterminate" > /dev/null || \
    { say "passhportd doesn't answer"; exit 1; }
/usr/sbin/sshd -D -e &
SSHD=$!

# SSH in the browser, on or off with passhport-webssh.sh
while true
do
    if grep -qiE "^\s*WEB_SSH\s*=\s*(true|yes|1|on)\s*$" "${CONF}/passhweb.ini"
    then
        su passhport -s /bin/bash -c "cd ${CODE}/passhweb && exec ${PYTHON} ${CODE}/passhweb/webssh.py" || true
    fi
    sleep 1
done &

# Remote desktop, on or off with passhport-rdp.sh
while [ -x /opt/passhport-rdp/bin/freerdp-proxy ]
do
    if grep -qiE "^\s*RDP\s*=\s*(true|yes|1|on)\s*$" "${CONF}/passhportd.ini" || [ -e /run/passhport-rdp.start ]
    then
        rm -f /run/passhport-rdp.start
        install -d -m 700 -o passhport -g passhport /run/passhport-rdp
        su passhport -s /bin/bash -c "cd && ulimit -c 0 && WLOG_LEVEL=FATAL PASSHPORT_RDP_RUN=/run/passhport-rdp exec ${PYTHON} ${CODE}/rdp/service.py" || true
    fi
    sleep 1
done &

trap 'say "stop"; apache2ctl stop; kill "${SSHD}"; exit 0' TERM INT
touch /run/passhport-ready
say "ready"
while kill -0 "${SSHD}" 2>/dev/null && \
      { [ -e /run/apache2-stopped ] || pgrep -x apache2 > /dev/null; }
do
    sleep 2 &
    wait $! || true
done
say "sshd or apache2 stopped"
exit 1
