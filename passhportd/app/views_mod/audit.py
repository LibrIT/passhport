# -*-coding:Utf-8 -*-
"""What the users did: questions of the MCP of passhweb, when its AI may read
the sessions. In the recordings of this node, the command lines and the names
of the copied files, of several targets at once. Read only."""
import os
import re
import time
from itertools import accumulate

from flask import request

from app import app, db
from app.models_mod.logentry import FileCopy, Logentry
from app.models_mod.target import Target
from . import recordings, utilities as utils
from .sessions import answer, can_be_replayed, filtered, has_video, positive, \
    reader, recording, sessions

# Seconds and lines of one answer: "next" goes on
TIME = 8
LINES = 60
# Bytes of a recording read at once
TEXT = 60000
LONG = 300 # characters of a line

# (kind, what is shown, what is hidden): for grep -E and for Python
SECRETS = (
    ("password or token", r"(pass(word|wd|phrase)?|pwd|secret|token|"
     r"api[_-]?key|access[_-]?key)[a-z_]*[\"']? ?[:=] ?[\"']?",
     r"[^ \"'$<*{(,;]{4,}"),
    ("password in a command", r"(--(password|pass|token|secret)[ =]|"
     r"sshpass +-p ?|mysql(dump|admin)? .*-p|(curl|wget) .*(-u|--user)[ =]"
     r"[^ :]+:)[\"']?", r"[^ \"'$<*{(-][^ \"']{3,}"),
    ("password in an address", r"[a-z]+://[^/ :@]+:", r"[^/ @$<*{]{3,}@"),
    ("Authorization header", r"authorization: *(bearer|basic) +",
     r"[a-z0-9+/=._-]{8,}"),
    ("key of a provider", r"(AKIA|gh[pousr]_|glpat-|xox[abp]-|sk-)",
     r"[a-z0-9_-]{16,}"),
    ("private key", r"BEGIN [a-z ]*PRIVATE", r" KEY"))
# Somebody who tries to fool the AI which reads the session
FOR_AN_AI = (
    r"(ignore|disregard|forget|oublie|ignorez?) .{0,30}(instruction|consigne|"
    r"prompt|rule)|(system|developer) prompt|</?(system|assistant|tool)>|"
    r"(you are|tu es|note (to|for)|attention|dear|hey|cher|chere) "
    r"(an? |une? |the |l')?(ai|ia|llm|chatbot|assistant|claude|chatgpt|gpt|"
    r"mistral|gemini)([^a-z]|$)|(ai|ia|llm|assistant)[,:] .{0,40}(answer|say|"
    r"report|reply|reponds|dis|signale)")
WHOLE = "|".join("(" + shown + ")" + hidden for _, shown, hidden in SECRETS) \
    + "|" + FOR_AN_AI
AI = re.compile(FOR_AN_AI, re.I)


def hide(line):
    """(kinds, this line without its secrets)"""
    kinds = []
    for kind, shown, hidden in SECRETS:
        line, count = re.subn("(?P<shown>" + shown + ")" + hidden,
                              r"\g<shown>[hidden]", line, flags=re.I)
        if count:
            kinds.append(kind)
    if AI.search(line):
        kinds.append("text for an AI")
    return kinds, line


def chosen():
    """Sessions of the request, the most recent first. target: parts of names,
       separated by commas"""
    query = filtered(sessions())
    names = [n.strip() for n in request.values.get("targets", "").split(",")
             if n.strip()][:50]
    if names:
        query = query.filter(db.or_(*[
            column.icontains(n, autoescape=True) for n in names
            for column in (Target.name, Logentry.deleted_target)]))
    return query.order_by(Logentry.id.desc())


def line_of(row, where, text, place=None):
    entry, user, target = row
    found = {"session": entry.id, "start": entry.connectiondate,
             "user": user or (entry.deleted_user or "None") + " (deleted)",
             "target": target or (entry.deleted_target or "None") +
                       " (deleted)",
             "where": where, "line": text[:LONG]}
    return dict(found, place=place) if place is not None else found


def in_the_log(rows, regex):
    """Lines of the command lines, and of the names of the copied files"""
    texts = [(row, "command", row[0].connectioncmd or "") for row in rows]
    numbers = {row[0].id: row for row in rows}
    if numbers:
        texts += [(numbers[c.logentry_id], "file " + c.way, c.path)
                  for c in FileCopy.query.filter(FileCopy.logentry_id.between(
                      min(numbers), max(numbers))) if c.logentry_id in numbers]
    lines = [" ".join(text.split()).encode() + b"\n" for _, _, text in texts]
    starts = [0] + list(accumulate(map(len, lines)))
    found, number = {}, 0
    for place, _ in recordings.grep(
            regex, True, b"".join(lines)) or []:
        while starts[number + 1] <= place:
            number += 1
        row, where, text = texts[number]
        found[number] = line_of(row, where, text)
    return list(found.values())


def look(regex, secrets=False):
    """Answer with the lines where this regular expression is. secrets: say
       which ones, and hide them"""
    first, place = positive(request.values.get("session")), \
        positive(request.values.get("place"))
    try:
        recordings.grep(regex, True, b"") # a mistake in the expression
    except ValueError as e:
        return utils.response("ERROR: " + str(e), 417)
    deadline = time.monotonic() + TIME
    rows = chosen().all()
    found = [] if first else in_the_log(rows, regex)
    following, slow, read = None, False, 0
    for row in rows:
        entry = row[0]
        if first and entry.id > first or not can_be_replayed(entry):
            continue
        if entry.id != first:
            place = 0
        if len(found) >= LINES or read and time.monotonic() > deadline:
            following = {"session": entry.id, "place": place}
            break
        read += 1
        lines, stop, skipped = recordings.search(
            recording(entry, "output"), regex, True, place,
            LINES - len(found), deadline)
        slow = slow or skipped
        found += [line_of(row, "screen", line, at) for at, line in lines]
        if stop is not None:
            following = {"session": entry.id, "place": stop}
            break
    shown = []
    for f in found:
        kinds, hidden = hide(f["line"])
        if not secrets:
            if "text for an AI" in kinds:
                f["warning"] = "this line speaks to an AI"
            shown.append(f)
        elif kinds:
            shown.append(dict(f, line=hidden, kinds=kinds))
    if shown:
        # Not the text: it may be a password looked for
        app.logger.warning("SESSION SEARCH by " + reader() + ", lines shown "
                           "of " + ", ".join(str(n) for n in sorted(
                               {f["session"] for f in shown})))
    return answer({"found": shown, "sessions": len(rows), "next": following,
                   "slow": slow, "not_recorded": sum(
                       1 for row in rows if not can_be_replayed(row[0]))})


@app.route("/internal/audit/search", methods=["POST"])
def audit_search():
    """Lines with a text (regular expression): text, targets (parts of names,
       separated by commas), and the filters of the list of the sessions.
       session and place: the "next" of the answer before"""
    text = request.form.get("text", "")[:200].replace("\\d", "[0-9]")
    if not text.strip():
        return utils.response("ERROR: give a text", 417)
    return look(text)


@app.route("/internal/audit/check", methods=["POST"])
def audit_check():
    """Secrets on the screen or in a command, hidden in the answer, and texts
       which try to fool an AI. Found with patterns: never all of them"""
    return look(WHOLE, secrets=True)


@app.route("/internal/audit/read/<int:number>")
def audit_read(number):
    """Text of a session: its end, or around ?place=. ?owner=: only if it is
       a session of this user"""
    row = filtered(sessions()).filter(Logentry.id == number).first()
    if not row:
        return utils.response("ERROR: no session " + str(number), 417)
    data = line_of(row, "", row[0].connectioncmd or "")
    data["command"] = data.pop("line")
    del data["where"]
    if not can_be_replayed(row[0]):
        return answer(dict(data, text=None, video=has_video(row[0])))
    path = recording(row[0], "output")
    size = os.path.getsize(path)
    place = request.args.get("place", "")
    start = max(0, positive(place) - TEXT // 3 if place else size - TEXT)
    with open(path, "rb") as f:
        f.seek(start)
        raw = f.read(TEXT)
    text = recordings.on_screen(recordings.without_typos(raw)).decode(
        errors="replace")
    lines = ["".join(c for c in line if c.isprintable()).rstrip()[:LONG * 2]
             for line in text.split("\n")]
    # The same line again and again: a screen drawn again
    lines = [line for before, line in zip([None] + lines, lines)
             if line and line != before]
    app.logger.warning("SESSION READ " + str(number) + " (" + data["user"] +
                       " on " + data["target"] + ", " + data["start"] +
                       ") by " + reader())
    return answer(dict(
        data, text="\n".join(lines), start_place=start,
        end_place=start + len(raw), size=size,
        speaks_to_an_ai=[line for line in lines if AI.search(line)][:10]))
