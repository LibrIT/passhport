#!/bin/bash
# Video of a recorded remote desktop: video.sh RECORDING, writes RECORDING.mp4.
# Called by service.py at the end of the session, or before by passhportd when
# somebody wants to see it. Slowly: the sessions come first. Once the video is
# complete, the recording is deleted: it is much bigger.
BIN="${PASSHPORT_RDP_BIN:-/opt/passhport-rdp/bin}"
FILE="$1"
FPS=5
umask 027
set -o pipefail # a video cut short is not a video
[ -s "${FILE}" ] || exit 1
exec 9< "${FILE}.channels" || exit 1
flock -n 9 || exit 0 # somebody else has asked for it
# Complete, but stopped just before the end
[ -s "${FILE}.mp4" ] && rm -f "${FILE}" "${FILE}.channels" && exit 0
# Still written by the relay
[ -z "$(find /proc/[0-9]*/fd -lname "${FILE}" -print -quit 2>/dev/null)" ] || exit 0
export WLOG_LEVEL=OFF
read -r WIDTH HEIGHT < <(nice "${BIN}/video" size "${FILE}" 2>/dev/null)
if [ "${WIDTH:-0}" -gt 0 ] && [ "${HEIGHT:-0}" -gt 0 ]
then
    nice timeout 6h "${BIN}/video" play "${FILE}" "${WIDTH}" "${HEIGHT}" "${FPS}" 2>/dev/null | \
        nice ffmpeg -loglevel error -y -f rawvideo -pixel_format bgr0 \
            -video_size "${WIDTH}x${HEIGHT}" -framerate "${FPS}" -i - \
            -c:v libx264 -crf 28 -preset medium -pix_fmt yuv420p \
            -movflags +faststart -f mp4 "${FILE}.mp4.part" && \
        [ -s "${FILE}.mp4.part" ] && mv "${FILE}.mp4.part" "${FILE}.mp4" && \
        rm -f "${FILE}.mp4.failed" "${FILE}" "${FILE}.channels" && exit 0
fi
rm -f "${FILE}.mp4.part"
: > "${FILE}.mp4.failed" # tried again one hour later, see sessions.py
exit 1
