#!/bin/bash
# Video of a recorded remote desktop: video.sh RECORDING, writes RECORDING.mp4.
# Called by passhportd the first time somebody wants to see it. Slowly: the
# sessions come first.
BIN="${PASSHPORT_RDP_BIN:-/opt/passhport-rdp/bin}"
FILE="$1"
FPS=5
umask 027
set -o pipefail # a video cut short is not a video
[ -f "${FILE}" ] || exit 1
exec 9< "${FILE}.channels" || exit 1
flock -n 9 || exit 0 # somebody else has asked for it
[ -s "${FILE}.mp4" ] && exit 0
export WLOG_LEVEL=OFF
read -r WIDTH HEIGHT < <(nice "${BIN}/video" size "${FILE}" 2>/dev/null)
if [ "${WIDTH:-0}" -gt 0 ] && [ "${HEIGHT:-0}" -gt 0 ]
then
    nice "${BIN}/video" play "${FILE}" "${WIDTH}" "${HEIGHT}" "${FPS}" 2>/dev/null | \
        nice ffmpeg -loglevel error -y -f rawvideo -pixel_format bgr0 \
            -video_size "${WIDTH}x${HEIGHT}" -framerate "${FPS}" -i - \
            -c:v libx264 -preset veryfast -pix_fmt yuv420p \
            -movflags +faststart -f mp4 "${FILE}.mp4.part" && \
        [ -s "${FILE}.mp4.part" ] && mv "${FILE}.mp4.part" "${FILE}.mp4" && \
        rm -f "${FILE}.mp4.failed" && exit 0
fi
rm -f "${FILE}.mp4.part"
: > "${FILE}.mp4.failed" # tried again one hour later, see sessions.py
exit 1
