# -*-coding:Utf-8 -*-
"""Search in the recordings of "script", with grep, and replay by parts: they
can be of several GB. Small pieces: the SSH logins use the same process."""
import os
import re
import subprocess
import time
from datetime import datetime, timedelta

CHUNK = 2 * 1024 * 1024
TIMEOUT = 5 # seconds for a piece
MATCHES = 10000 # read from one grep
# A longer recording is replayed in parts: a browser can't load several GB
PART = 10 * 1024 * 1024
# Bytes shown before and after the text, if the line is longer
BEFORE, AFTER = 200, 300
# The text goes on elsewhere on the screen: another line
MOVE = re.compile(rb"\x1b\[[0-9;]*[ABEFGHJdf]")
# Colors, title of the window...: nothing on the screen
CODES = re.compile(rb"\x1b(?:(\[[0-9;]*[ABEFGHJdf])|\[[0-?]*[ -/]*[@-~]"
                   rb"|\][^\x07\x1b\n]*(?:\x07|\x1b\\)|[()*+].|[^\[\]\n])"
                   rb"|\x07")
# Backspace: answer of bash, or of the simpler shells
ERASE = re.compile(rb"\x08(?:\x1b\[K| \x08)")
ERASES = re.compile(rb"(?:" + ERASE.pattern + rb")+")


def header(path):
    """First line, written by "script": it is not in the timing file"""
    with open(path, "rb") as f:
        line = f.readline(65536)
    return line if line.startswith(b"Script started") else b""


def parts(path):
    """Number of parts of the replay, without the lines of "script" """
    with open(path, "rb") as f:
        size = f.seek(0, os.SEEK_END)
        f.seek(max(0, size - 300))
        end = f.read()
    last = end.rfind(b"\nScript done on ")
    size -= len(header(path)) + (len(end) - last if last >= 0 else 0)
    return max(size - 1, 0) // PART + 1


def without_typos(raw):
    """The same with \\x07, which is not shown, instead of the characters
       erased while typing: "hy\\b\\x1b[Ktop" is "htop". Same length: the places
       don't change"""
    if b"\x08" not in raw:
        return raw
    text = bytearray(raw)
    # {end: start} of what is erased, to jump over it at once: somebody could
    # write a recording which takes hours
    zones = {}
    for erases in ERASES.finditer(raw):
        start, end = erases.span()
        text[start:end] = b"\x07" * (end - start)
        for _ in ERASE.findall(erases[0]):
            while start and text[start - 1] == 7: # already erased
                start = zones.pop(start, start - 1)
            last = start
            while start and 0x80 <= text[start - 1] < 0xc0: # end of "é"
                start -= 1
            if not start or text[start - 1] < 32:
                text[start:last] = b"\x07" * (last - start)
                break
            start -= 1
            text[start:last] = b"\x07" * (last - start)
        zones[end] = start
    return bytes(text)


def on_screen(raw):
    """The text without the codes of the terminal"""
    # "^" and "$" work: the terminal ends the lines with \r\n
    if b"\x1b" in raw or b"\x07" in raw:
        raw = CODES.sub(b"", MOVE.sub(b"\n", raw))
    return raw.replace(b"\r", b"\n")


def raw_places(raw, places):
    """Places in the recording of these places of its text, in order"""
    found, codes = [], CODES.finditer(raw)
    removed, code = 0, next(codes, None)
    for place in places:
        while code and code.start() - removed <= place:
            removed += code.end() - code.start() - (1 if code[1] else 0)
            code = next(codes, None)
        found.append(place + removed)
    return found


def grep(regex, ignore_case, data):
    """[(place, length)] of the regular expression in these bytes, None if it
       is too slow or takes too much memory. In another process: it can't
       block the connections"""
    process = subprocess.run(
        ["sh", "-c", 'ulimit -v 1000000; { timeout -s KILL "$1" grep "$2" '
         '-e "$3"; echo "status $?" >&2; } | head -n "$4"', "sh",
         str(TIMEOUT), "-aobE" + ("i" if ignore_case else ""), regex,
         str(MATCHES)],
        input=data, capture_output=True, env=dict(os.environ,
                                                  LC_ALL="C.UTF-8"))
    errors = process.stderr.decode(errors="replace")
    if "status 2\n" in errors and not data:
        raise ValueError("this expression is too heavy, make it simpler"
                         if "emory exhausted" in errors else
                         errors.split("grep: ")[-1].split("\n")[0])
    if "status 2\n" in errors or "status 137\n" in errors:
        return None
    return [(int(place), len(text)) for place, _, text in
            (line.partition(b":") for line in process.stdout.split(b"\n"))
            if place.isdigit()]


def line_at(text, place, length):
    """The line at this place, to show"""
    start = max(text.rfind(b"\n", 0, place) + 1, place - BEFORE)
    line = text[start:place + min(length, AFTER) + AFTER].split(b"\n")[0]
    # Character erased while typing
    line = re.sub(r"[^\x08]\x08", "", line.decode(errors="replace"))
    return "".join(c if c.isprintable() else " " for c in line).strip()


def search(path, regex, ignore_case, place, most, deadline):
    """Lines with this regular expression, from this place of the recording:
       ([(place, line)], place where to go on or None at the end, True if a
       piece was too slow to be searched)"""
    found, slow = [], False
    place = max(place, len(header(path)))
    with open(path, "rb") as f:
        while True:
            f.seek(place)
            raw = f.read(CHUNK)
            last = len(raw) < CHUNK
            if last:
                # Last line, written by "script"
                raw = re.sub(rb"\nScript done on [^\n]*\n?$", b"", raw)
            else:
                # Not in the middle of a line, nor of a code
                raw = raw[:raw.rfind(b"\n") + 1 or
                          max(raw.rfind(b"\x1b"), 0) or None]
            raw = without_typos(raw)
            text = on_screen(raw)
            matches = grep(regex, ignore_case, text)
            slow = slow or matches is None
            matches = matches or []
            done, lines = 0, []
            for at, length in matches:
                if at < done:
                    continue # already shown
                line = line_at(text, at, length)
                done = text.find(b"\n", at + length)
                done = min(done if done >= 0 else len(text),
                           at + length + AFTER)
                # The same line again and again: only once
                if line and line != (lines or found or [(0, "")])[-1][1]:
                    lines.append((at, line))
                if len(found) + len(lines) == most:
                    break
            full = len(found) + len(lines) == most
            # There may be others in this piece
            again = full or len(matches) == MATCHES
            places = raw_places(raw, [at for at, _ in lines] + [done])
            found += [(place + at, line) for at, (_, line)
                      in zip(places, lines)]
            if last and not again:
                return found, None, slow
            place += places[-1] if again else len(raw)
            if full or time.monotonic() > deadline:
                return found, place, slow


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


def moment(path, timing, place):
    """(part, seconds since its beginning) of a place of the recording"""
    place -= len(header(path))
    part, elapsed, written = 0, 0.0, 0
    for delay, size in outputs(timing):
        elapsed += delay
        if written // PART > part:
            part, elapsed = written // PART, 0.0
        written += size
        if written > place:
            break
    return part, round(elapsed, 1)


def part(path, timing, number, what):
    """The "output" or the "timing" of a part, as if "script" had started
       there. None: no such part"""
    before, written, first, lines = 0.0, 0, None, bytearray()
    for delay, size in outputs(timing):
        if written // PART > number:
            break
        if first is None and number:
            # The clock starts with the first output of the part
            before, delay = before + delay, 0.0
        if written // PART == number:
            first = written if first is None else first
            if what == "timing":
                lines += b"%f %d\n" % (delay, size)
        written += size
    if first is None:
        return None
    if what == "timing":
        return bytes(lines)
    title = header(path)
    with open(path, "rb") as f:
        f.seek(len(title) + first)
        output = f.read(written - first)
    # The page shows the time of the bastion from this date
    date = re.search(rb"\d{4}-\d\d-\d\d \d\d:\d\d:\d\d", title)
    if date:
        start = datetime.strptime(date[0].decode(), "%Y-%m-%d %H:%M:%S") + \
                timedelta(seconds=before)
        title = title.replace(date[0], str(start)[:19].encode(), 1)
    return title + output
