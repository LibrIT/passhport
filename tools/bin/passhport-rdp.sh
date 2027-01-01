#!/bin/bash
# Remote desktop of the Windows servers (targets of type rdp).
#
#   passhport-rdp.sh on [FILE]   build and start the relay. The first time, it
#                                takes a few minutes: FreeRDP is downloaded, or
#                                read from FILE (no access to Internet)
#   passhport-rdp.sh off         stop it. The open remote desktops are closed
#   passhport-rdp.sh build [FILE]
#                                only build, to have it ready (Docker)
#
# The rules are the ones of SSH, second factor included. Open its port (3389, see [RDP] in
# passhportd.ini) to your users only, never to the whole Internet. Run as root.
# apache2 is restarted.
set -Eeuo pipefail
umask 022 # the installation has a stricter one: passhport must read what is built

HOME_DIR=/home/passhport
CODE="${HOME_DIR}/passhport"
VENV="${HOME_DIR}/passhport-run-env"
INI=/etc/passhport/passhportd.ini
WEB_INI=/etc/passhport/passhweb.ini
NAME=passhport-rdp
UNIT="/etc/systemd/system/${NAME}.service"
PREFIX=/opt/passhport-rdp
VERSION=3.35.1
SHA256=c9d237918f6ddb0823710ecb9e1e4ff3a4ccf6d0125a444dbf4dac7f0f20fbdb
URL="https://github.com/FreeRDP/FreeRDP/releases/download/${VERSION}/freerdp-${VERSION}.tar.gz"
TMP=

die() { echo -e "\033[0;31mERROR: $*\033[0m" >&2; exit 1; }
trap '[ -z "${TMP}" ] || rm -rf "${TMP:?}"' EXIT
set_ini() {
    "${VENV}/bin/python3" "${CODE}/tools/updates_scripts/update_helper.py" \
        ini-set "${INI}" RDP RDP "$1"
    [ ! -f "${WEB_INI}" ] || \
        "${VENV}/bin/python3" "${CODE}/tools/updates_scripts/update_helper.py" \
            ini-set "${WEB_INI}" Modules RDP "$1"
    # The desktops in the browser are with the terminals
    systemctl try-restart passhport-webssh 2>/dev/null || true
}

build_freerdp() {
    [ "$(cat "${PREFIX}/version" 2>/dev/null)" = "${VERSION}" ] && return 0
    local file="$1"
    echo "Packages..."
    export DEBIAN_FRONTEND=noninteractive
    apt-get update -q > /dev/null
    apt-get install -y -q --no-install-recommends ca-certificates curl cmake \
        ninja-build g++ pkg-config libssl-dev zlib1g-dev libavcodec-dev \
        libavutil-dev libswscale-dev libicu-dev libcjson-dev libjpeg-dev \
        libxkbcommon0 \
        xkb-data ffmpeg > "${TMP}/apt.log" 2>&1 || \
        { tail -5 "${TMP}/apt.log"; die "packages not installed"; }
    if [ -z "${file}" ]
    then
        file="${TMP}/freerdp.tar.gz"
        curl -fsSL --max-time 300 -o "${file}" "${URL}" || \
            die "FreeRDP not downloaded. Without Internet, copy ${URL} here, then: $0 on FILE"
    fi
    echo "${SHA256}  ${file}" | sha256sum -c --quiet - > /dev/null 2>&1 || \
        die "${file} is not FreeRDP ${VERSION} (wrong SHA-256)"
    echo "FreeRDP ${VERSION}, a few minutes..."
    mkdir "${TMP}/src"
    tar -xzf "${file}" -C "${TMP}/src" --strip-components=1 --no-same-owner
    local new="${PREFIX}.new"
    rm -rf "${new:?}"
    cmake -GNinja -S "${TMP}/src" -B "${TMP}/build" \
        -DCMAKE_BUILD_TYPE=Release -DCMAKE_INSTALL_PREFIX="${PREFIX}" \
        -DCMAKE_INSTALL_LIBDIR=lib -DCMAKE_INSTALL_RPATH="${PREFIX}/lib" \
        -DWITH_SERVER=ON -DWITH_PROXY=ON -DWITH_PROXY_MODULES=OFF \
        -DWITH_SHADOW=OFF -DWITH_SAMPLE=OFF -DWITH_X11=OFF \
        -DWITH_WAYLAND=OFF -DWITH_CLIENT_SDL=OFF -DWITH_KRB5=OFF \
        -DWITH_FUSE=OFF -DWITH_CUPS=OFF -DWITH_ALSA=OFF -DWITH_PULSE=OFF \
        -DWITH_OSS=OFF -DWITH_PCSC=OFF -DWITH_MANPAGES=OFF \
        -DCHANNEL_URBDRC=OFF -DCHANNEL_RDPECAM=OFF -DWITH_FFMPEG=ON \
        -DWITH_SWSCALE=ON -DBUILD_TESTING=OFF \
        -DWITH_VERBOSE_WINPR_ASSERT=OFF > "${TMP}/cmake.log" 2>&1 || \
        { grep -A8 "CMake Error" "${TMP}/cmake.log" | head -20; die "FreeRDP not configured"; }
    nice ninja -C "${TMP}/build" > "${TMP}/ninja.log" 2>&1 || \
        { tail -20 "${TMP}/ninja.log"; die "FreeRDP not built"; }
    DESTDIR="${new}" ninja -C "${TMP}/build" install > "${TMP}/install.log" 2>&1 || \
        { tail -5 "${TMP}/install.log"; die "FreeRDP not installed"; }
    systemctl stop "${NAME}" 2>/dev/null || true
    rm -rf "${PREFIX:?}"
    mv "${new}${PREFIX}" "${PREFIX}"
    rm -rf "${new:?}"
    echo "${VERSION}" > "${PREFIX}/version"
}

build_ours() {
    # The programs of PaSSHport, with this FreeRDP
    export PKG_CONFIG_PATH="${PREFIX}/lib/pkgconfig"
    local flags=(-O2 -Wall -Wno-deprecated-declarations -fstack-protector-strong
                 -D_FORTIFY_SOURCE=2 "-Wl,-rpath,${PREFIX}/lib" -Wl,-z,relro,-z,now)
    local new="${PREFIX}/ours.new"
    mkdir -p "${PREFIX}/lib/freerdp3/proxy" "${new}"
    # shellcheck disable=SC2046
    gcc "${flags[@]}" -shared -fPIC "${CODE}/rdp/relay.c" -o "${new}/relay.so" \
        $(pkg-config --cflags --libs freerdp3 freerdp-client3 freerdp-server3 freerdp-server-proxy3 winpr3)
    # shellcheck disable=SC2046
    gcc "${flags[@]}" "${CODE}/rdp/lobby.c" -o "${new}/lobby" \
        $(pkg-config --cflags --libs freerdp3 freerdp-server3 winpr3)
    local program
    for program in video browser
    do
        [ -f "${CODE}/rdp/${program}.c" ] || continue
        # shellcheck disable=SC2046
        gcc "${flags[@]}" "${CODE}/rdp/${program}.c" -o "${new}/${program}" \
            $(pkg-config --cflags --libs freerdp3 freerdp-client3 winpr3) \
            -ljpeg -lz
    done
    # Replaced at once: the programs which run keep the old ones
    mv -f "${new}/relay.so" "${PREFIX}/lib/freerdp3/proxy/proxy-passhport-plugin.so"
    mv -f "${new}"/* "${PREFIX}/bin/"
    rmdir "${new}"
    "${VENV}/bin/python3" -c "import PIL" 2>/dev/null || \
        su -s /bin/bash passhport -c "'${VENV}/bin/pip' install -q -r '${CODE}/rdp/requirements.txt'" || \
        die "Pillow not installed"
}

case "${1:-}" in
    on|off|build) ;;
    *) sed -n '2,15p' "$0" | sed 's/^# \{0,1\}//'; exit 1 ;;
esac
[ "$(id -u)" -eq 0 ] || die "run as root"
if [ "$1" = "build" ]
then
    TMP="$(mktemp -d)"
    build_freerdp "${2:-}"
    build_ours
    exit 0
fi
[ -f "${INI}" ] || die "${INI} not found"
[ -d /run/systemd/system ] || die "systemd is needed"

if [ "$1" = "off" ]
then
    set_ini False
    systemctl disable --quiet --now "${NAME}" 2>/dev/null || true
    rm -f "${UNIT}"
    systemctl daemon-reload
    systemctl restart apache2
    echo "The remote desktop is off."
    exit 0
fi

TMP="$(mktemp -d)"
# In a container, everything is in the image
if [ ! -e "${PREFIX}/image" ]
then
    build_freerdp "${2:-}"
    build_ours
fi

LOGS="$(sed -n 's/^SCRIPT_LOGS_PATH[[:space:]]*=[[:space:]]*//p' /etc/passhport/passhport.ini | tail -1 | sed 's/[[:space:]]*$//')"
cat > "${UNIT}" <<TEXT
# Written by ${CODE}/tools/bin/passhport-rdp.sh
[Unit]
Description=PaSSHport: remote desktop
After=network.target

[Service]
User=passhport
WorkingDirectory=${HOME_DIR}
ExecStart=${VENV}/bin/python3 ${CODE}/rdp/service.py
Environment=LANG=C.UTF-8 WLOG_LEVEL=FATAL PASSHPORT_RDP_RUN=/run/${NAME} PASSHPORT_RDP_BIN=${PREFIX}/bin
RuntimeDirectory=${NAME}
RuntimeDirectoryMode=0700
NoNewPrivileges=yes
PrivateTmp=yes
# The relay reads what strangers send, with the account of the SSH keys: only
# what it needs, see also rdp/sandbox.py
ProtectSystem=strict
ProtectHome=read-only
ReadWritePaths=-${LOGS:-/var/log/passhport}
InaccessiblePaths=-${HOME_DIR}/.ssh -${HOME_DIR}/var -/etc/passhport/mfa.key -/run/postgresql -/run/mysqld
PrivateUsers=yes
PrivateDevices=yes
ProtectKernelTunables=yes
ProtectKernelModules=yes
ProtectControlGroups=yes
RestrictAddressFamilies=AF_UNIX AF_INET AF_INET6 AF_NETLINK
RestrictNamespaces=yes
RestrictSUIDSGID=yes
RestrictRealtime=yes
LockPersonality=yes
SystemCallArchitectures=native
CapabilityBoundingSet=
LimitNOFILE=16384
# Never the memory of these programs in a file: it has passwords
LimitCORE=0
# Too many clients: SSH and the rest of the bastion go on
MemoryMax=75%
OOMPolicy=continue
Restart=on-failure
RestartSec=2
TimeoutStopSec=10

[Install]
WantedBy=multi-user.target
TEXT
systemctl daemon-reload
systemctl enable --quiet "${NAME}"
systemctl restart "${NAME}"
port() { sed -n "/^\[RDP\]/,/^\[/s/^$1[[:space:]]*=[[:space:]]*\([0-9]*\).*/\1/p" "${INI}"; }
PORT="$(port PORT)"
HERE="$(port LISTENING_PORT)"
HERE="${HERE:-${PORT:-3389}}"
for _ in 1 2 3 4 5 6 7 8 9 10
do
    sleep 1
    timeout 2 bash -c "exec 3<> /dev/tcp/127.0.0.1/${HERE}" 2>/dev/null && break
done
if ! systemctl is-active --quiet "${NAME}" || \
   ! timeout 2 bash -c "exec 3<> /dev/tcp/127.0.0.1/${HERE}" 2>/dev/null
then
    systemctl disable --quiet --now "${NAME}" || true
    die "the service doesn't start: journalctl -u ${NAME}"
fi
set_ini True
systemctl restart apache2
echo "The remote desktop is on, port ${PORT:-3389}. Add your Windows servers with the type rdp."
[ -f /etc/systemd/system/passhport-webssh.service ] || \
    echo "In the browser too: ${CODE}/tools/bin/passhport-webssh.sh on"
