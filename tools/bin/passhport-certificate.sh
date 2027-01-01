#!/bin/bash
# Certificate of passhportd and of the website, signed by this bastion. After
# its end, nobody can connect any more.
#
#   passhport-certificate.sh       show its end and its names
#   passhport-certificate.sh new   make a new one for 10 years, with the same
#                                  key and the same names. Nobody is
#                                  disconnected
#
# A certificate given by an authority is never replaced. Run as root.
set -euo pipefail
umask 077

HOME_DIR="${PASSHPORT_HOME:-/home/passhport}"
CERT="${HOME_DIR}/certs/cert.pem"
KEY="${HOME_DIR}/certs/key.pem"
DAYS=3650

die() { echo -e "\033[0;31mERROR: $*\033[0m" >&2; exit 1; }
field() { openssl x509 -in "${CERT}" -noout "-$1" | sed 's/^[a-zA-Z]*= *//'; }
# DNS:a,IP:b
names() {
    openssl x509 -in "${CERT}" -noout -ext subjectAltName 2>/dev/null | \
        sed -n '2,$p' | tr ',' '\n' | \
        sed -n 's/^ *IP Address:/IP:/p; s/^ *\(DNS:.*\)/\1/p'
}

case "$*" in
    ""|new) ;;
    *) sed -n '2,10p' "$0" | sed 's/^# \{0,1\}//'; exit 1 ;;
esac
[ "$(id -u)" -eq 0 ] || die "run as root"

if [ -z "${1:-}" ]
then
    [ -f "${CERT}" ] || die "${CERT} not found"
    echo "${CERT}"
    echo "  end:   $(field enddate)"
    echo "  names: $(names | paste -sd ' ')"
    exit 0
fi

STAGE="$(mktemp -d)"
trap 'rm -rf "${STAGE}"' EXIT
NAMES="DNS:localhost"
if [ -f "${CERT}" ]
then
    [ "$(field subject)" = "$(field issuer)" ] || \
        die "${CERT} was given by an authority: ask it for the new one"
    NAMES="$(printf '%s\n' "${NAMES}" "$(names)")"
fi
NAME="$(hostname -f 2>/dev/null || hostname)"
if [[ "${NAME}" =~ ^[A-Za-z0-9.-]+$ ]]
then
    NAMES="$(printf '%s\n' "${NAMES}" "DNS:${NAME}")"
else
    NAME=bastion
fi
NAMES="$(sed '/^$/d' <<< "${NAMES}" | awk '!seen[$0]++' | paste -sd ,)"

if [ -f "${KEY}" ]
then
    cp "${KEY}" "${STAGE}/key.pem"
else
    openssl genrsa -out "${STAGE}/key.pem" 4096 2>/dev/null
fi
cat > "${STAGE}/conf" <<TEXT
[req]
distinguished_name   = name
x509_extensions      = v3
prompt               = no
[name]
O                    = PaSSHport
CN                   = ${NAME:0:64}
[v3]
subjectAltName       = ${NAMES}
basicConstraints     = critical, CA:TRUE
keyUsage             = critical, digitalSignature, keyEncipherment, keyCertSign
subjectKeyIdentifier = hash
TEXT
openssl req -new -x509 -sha256 -days "${DAYS}" -config "${STAGE}/conf" \
        -key "${STAGE}/key.pem" -out "${STAGE}/cert.pem" || \
    die "openssl refuses it, nothing is changed"

install -d -o passhport -g passhport -m 700 "$(dirname "${CERT}")"
[ -f "${CERT}" ] && cp -p "${CERT}" "${CERT}.old"
[ -f "${KEY}" ] || install -o passhport -g passhport -m 600 "${STAGE}/key.pem" "${KEY}"
install -o passhport -g passhport -m 644 "${STAGE}/cert.pem" "${CERT}"
if systemctl is-active --quiet apache2 2>/dev/null
then
    systemctl reload apache2
fi
echo "New certificate, until $(field enddate). Another machine checks the former one"
echo "(website elsewhere, other nodes)? Copy ${CERT} there."
