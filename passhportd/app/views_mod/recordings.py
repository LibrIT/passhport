# -*-coding:Utf-8 -*-
"""Search in the recordings of "script", like grep, and replay by parts: they
can be of several GB."""
import os
import re
import subprocess
import time
from datetime import datetime, timedelta

CHUNK = 16 * 1024 * 1024
TIMEOUT = 10 # seconds for a piece
MATCHES = 50000 # read from one grep
# A longer recording is replayed in parts: a browser can't load several GB
PART = 10 * 1024 * 1024
# Bytes shown before and after the text, if the line is longer
BEFORE, AFTER = 200, 300
# Colors, title of the window...: nothing on the screen
CODES = re.compile(r"\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)"
                   r"|\x1b\[[0-?]*[ -/]*[@-~]|\x1b[()*+].|\x1b[^\[\]]")


def header(path):
    """First line, written by "script": it is not in the timing file"""
    with open(path, "rb") as f:
        line = f.readline(65536)
    return line if line.startswith(b"Script started") else b""


def line_at(data, place, length):
    """The line at this place, without the codes of the terminal"""
    start = max(0, place - BEFORE)
    before = data[start:place]
    cut = before.rfind(b"\n") + 1
    if not cut and start:
        # Not in the middle of a code
        cut = max(before.find(b"\x1b"), 0)
    after = data[place:place + min(length, AFTER) + AFTER].split(b"\n")[0]
    text = CODES.sub("", (before[cut:] + after).decode(errors="replace"))
    # Character erased while typing
    text = re.sub(r"[^\x08]\x08", "", text)
    return "".join(c if c.isprintable() else " " for c in text).strip()


def grep(regex, ignore_case, data):
    """Places of the regular expression in these bytes. In another process:
       an expression which takes forever doesn't block the connections"""
    options = "-aobE" + ("i" if ignore_case else "")
    process = subprocess.run(
        ["sh", "-c", 'grep "$1" -e "$2" | head -n "$3"', "sh", options,
         regex, str(MATCHES)], input=data, capture_output=True, timeout=TIMEOUT,
        env=dict(os.environ, LC_ALL="C.UTF-8"))
    if process.stderr:
        raise ValueError(process.stderr.decode(errors="replace")
                         .strip().split("grep: ")[-1])
    return [(int(place), len(text)) for place, _, text in
            (line.partition(b":") for line in process.stdout.split(b"\n"))
            if place.isdigit()]


def search(path, regex, ignore_case, place, most, deadline):
    """Lines with this regular expression, from this place of the recording:
       ([(place, line)], place where to go on, None at the end)"""
    found, previous = [], None
    place = max(place, len(header(path)))
    with open(path, "rb") as f:
        while True:
            f.seek(place)
            # "^" and "$" work: the terminal ends the lines with \r\n
            data = f.read(CHUNK).replace(b"\r", b"\n")
            last = len(data) < CHUNK
            if last:
                # Last line, written by "script"
                data = re.sub(rb"\nScript done on [^\n]*\n?$", b"", data)
            end = len(data) if last else data.rfind(b"\n") + 1 or len(data)
            done = 0
            places = grep(regex, ignore_case, data[:end])
            for at, length in places:
                if at < done:
                    continue # same line
                done = data.find(b"\n", at + length)
                done = done if done >= 0 else end
                # The same line again and again: only once
                raw = data[max(data.rfind(b"\n", 0, at) + 1, at - BEFORE):
                           min(done, at + length + AFTER)]
                if raw == previous:
                    continue
                previous = raw
                line = line_at(data, at, length)
                if line and (not found or found[-1][1] != line):
                    found.append((place + at, line))
                if len(found) == most:
                    return found, place + done
            if len(places) == MATCHES:
                end = done # there may be others
            elif last:
                return found, None
            place += end
            if time.monotonic() > deadline:
                return found, place


def outputs(timing):
    """Yield (delay, bytes) of the timing file"""
    with open(timing, "rb") as f:
        for line in f:
            # "0.5 12", or "O 0.5 12" with the other formats of "script"
            fields = line.split()
            try:
                size = int(fields[-1]) if len(fields) == 2 or \
                       fields[0] == b"O" else 0
                yield float(fields[-2]), size
            except (IndexError, ValueError):
                continue


def moments(path, timing, places):
    """[(part, seconds since its beginning)] of these places, in order"""
    head, found = len(header(path)), []
    part, elapsed, written = 0, 0.0, 0
    for delay, size in outputs(timing):
        if len(found) == len(places):
            break
        elapsed += delay
        if written // PART > part:
            part, elapsed = written // PART, 0.0
        written += size
        while len(found) < len(places) and \
                head + written > places[len(found)]:
            found.append((part, round(elapsed, 1)))
    return found + [(part, round(elapsed, 1))] * (len(places) - len(found))


def part(path, timing, number):
    """(output, timing) of a part, as if "script" had started there"""
    title, before, written, first, lines = header(path), 0.0, 0, None, []
    for delay, size in outputs(timing):
        if written // PART > number:
            break
        if first is None and number:
            # The clock starts with the first output of the part
            before, delay = before + delay, 0.0
        if written // PART == number:
            first = written if first is None else first
            lines.append("%f %d\n" % (delay, size))
        written += size
    if first is None:
        return None
    with open(path, "rb") as f:
        f.seek(len(title) + first)
        output = f.read(written - first)
    # The page shows the time of the bastion from this date
    date = re.search(rb"\d{4}-\d\d-\d\d \d\d:\d\d:\d\d", title)
    if date:
        start = datetime.strptime(date[0].decode(), "%Y-%m-%d %H:%M:%S") + \
                timedelta(seconds=before)
        title = title.replace(date[0], str(start)[:19].encode(), 1)
    return title + output, "".join(lines).encode()
