# -*-coding:Utf-8 -*-
"""Menu of the servers: a list which shrinks while the user types. They type at
the bottom, as in a shell, and the best answer is just above.
Only the standard library. The terminal is given back as it was: nothing shown
before is lost, but it can't be seen while the menu is open, see notes."""
import difflib
import os
import re
import select
import shutil
import signal
import sys
import termios
import textwrap
import time
import tty
import unicodedata
from datetime import datetime

# Name, rank which opens it, colours: page, text, soft text, main, chosen line,
# lines, warning. The themes of passhweb (news.py, theme.css)
RANKS = ["Noob", "Silver", "Gold", "Platinum", "Diamond"]
THEMES = {
    "light": ("Light", 0,
        "#f4f6f9 #212529 #56616b #215d7f #dce9f1 #c3ccd3 #8a4a00"),
    "dark": ("Dark", 0,
        "#161c22 #e3e9ee #a3b2be #62b0dc #2a3946 #37444f #f0a830"),
    "nord": ("Nord", 1,
        "#2e3440 #eceff4 #b9c3d4 #88c0d0 #3b4252 #4c566a #ebcb8b"),
    "gruvbox": ("Gruvbox", 2,
        "#282828 #ebdbb2 #bdae93 #fabd2f #3c3836 #504945 #fe8019"),
    "catppuccin-latte": ("Catppuccin Latte", 3,
        "#e9ecf2 #4c4f69 #5c5f77 #6c22cc #ded7f4 #acb0be #8a4300"),
    "catppuccin": ("Catppuccin Mocha", 3,
        "#181825 #cdd6f4 #a6adc8 #cba6f7 #313244 #45475a #fab387"),
    "diamond": ("Diamond", 4,
        "#0a1020 #e6f4fb #9db7cc #7de3f4 #1c2b4a #28395c #ffc46b")}
# Not in the list before it is found
HIDDEN = {"phosphor": ("Phosphor", 0,
        "#020a04 #3dff7c #25b856 #b6ffcd #0a2b15 #0f4a22 #ffd23d")}
SECRET = ["up", "up", "down", "down", "left", "right", "left", "right",
          "b", "a"]
ALL = dict(THEMES, **HIDDEN)
RECENT = 5      # servers in "Last used"
ENDS_SOON = 15  # days
KEYS = {"[A": "up", "OA": "up", "[B": "down", "OB": "down", "[5~": "pageup",
        "[6~": "pagedown", "[H": "home", "OH": "home", "[1~": "home",
        "[C": "right", "OC": "right", "[D": "left", "OD": "left",
        "[F": "end", "OF": "end", "[4~": "end", "[Z": "up"}


def clean(text):
    """Nothing in a name or a comment may drive the terminal"""
    return "".join(c if c.isprintable() else " " for c in str(text or ""))


def size(text):
    """Columns used by this text"""
    return sum(0 if unicodedata.combining(c) else
               2 if unicodedata.east_asian_width(c) in "WF" else 1
               for c in text)


def fit(text, width):
    """This text on exactly this width"""
    if size(text) > width:
        # Fast, for a long comment: an accent apart may count for two
        text = text[:width + 1]
        while text and size(text) > width - 1:
            text = text[:-1]
        text += "…" if width > 0 else ""
    return text + " " * (width - size(text))


def ago(date, now):
    """When, as somebody would say it"""
    if not date:
        return ""
    minutes, days = (now - date).total_seconds() / 60, \
        (now.date() - date.date()).days
    if minutes < 2:
        return "just now"
    if minutes < 60:
        return "%d min ago" % minutes
    if days < 1 or minutes < 360:
        return "%d h ago" % (minutes / 60)
    if days == 1:
        return "yesterday"
    return "%d days ago" % days if days < 60 else "%d months ago" % (days / 30)


def ends(date, now):
    days = (date.date() - now.date()).days if date else ENDS_SOON + 1
    return "" if days > ENDS_SOON else "ends today" if days < 1 else \
        "ends tomorrow" if days == 1 else "ends in %d days" % days


class Server(object):
    def __init__(self, number, name, host="", comment="", groups=(),
                 last=None, end=None):
        self.key, self.address = name, host     # as passhportd knows them
        self.number, self.name = str(number), clean(name)
        self.host, self.comment = clean(host), clean(comment)
        self.groups = [clean(g) for g in groups]
        self.last, self.end = last, end


def match(server, words, query):
    """How well it answers: 0 is the best, None if it doesn't"""
    name, host = server.name.lower(), server.host.lower()
    if query in (name, server.number, host):
        return (name, server.number, host).index(query)
    texts = (name, host, server.comment.lower(),
             " ".join(server.groups).lower())
    if not all(any(w in t for t in texts) for w in words):
        return None
    if name.startswith(query):
        return 3
    if all(w in name for w in words):
        return 4 if all(re.search(r"(^|[^a-z0-9])" + re.escape(w), name)
                        for w in words) else 5
    return 6


def search(servers, query):
    """The servers which answer, the best first, then the last used"""
    query = query.strip().lower()
    words, found = query.split(), []
    for s in servers:
        rank = match(s, words, query)
        if rank is not None:
            found.append((rank, -s.last.timestamp() if s.last else 0,
                          s.name.lower(), len(found), s))
    return [f[-1] for f in sorted(found)]


def complete(servers, query):
    """Tab: the query, as long as the names which begin with it agree"""
    names = [s.name for s in servers
             if s.name.lower().startswith(query.lower())]
    if not names or not query:
        return query
    common = os.path.commonprefix([n.lower() for n in names])
    return names[0][:len(common)]


def color(code, background, full):
    r, g, b = (int(code[i:i + 2], 16) for i in (1, 3, 5))
    if full:
        return "%d;2;%d;%d;%d" % (48 if background else 38, r, g, b)
    steps = (0, 95, 135, 175, 215, 255)
    near = [min(range(6), key=lambda i: abs(steps[i] - v)) for v in (r, g, b)]
    gray = min(23, max(0, round((r + g + b) / 3 / 10 - .8)))
    choices = [(16 + 36 * near[0] + 6 * near[1] + near[2],
                [steps[i] for i in near]), (232 + gray, [8 + 10 * gray] * 3)]
    best = min(choices, key=lambda c: sum((a - v) ** 2
                                          for a, v in zip(c[1], (r, g, b))))
    return "%d;5;%d" % (48 if background else 38, best[0])


class Paint(object):
    """Colours of a theme. Without one: those of the terminal, in bold, dim
       and reversed"""
    PLAIN = {"ink": "0", "soft": "0;2", "main": "0;1", "line": "0;2",
             "warn": "0;1", "+ink": "0;7", "+soft": "0;7", "+main": "0;7;1",
             "+warn": "0;7;1"}

    def __init__(self, theme, environ):
        self.codes = self.PLAIN
        if theme not in ALL or environ.get("NO_COLOR"):
            return
        full = environ.get("COLORTERM") in ("truecolor", "24bit")
        page, ink, soft, main, tint, line, warn = ALL[theme][2].split()
        self.codes = {}
        for mark, behind in (("", page), ("+", tint)):
            for kind, c in (("ink", ink), ("soft", soft), ("main", main),
                            ("line", line), ("warn", warn)):
                self.codes[mark + kind] = "0;%s%s;%s" % (
                    "1;" if kind == "main" else "", color(c, False, full),
                    color(behind, True, full))

    def __call__(self, kind, text, chosen=False):
        return "\033[%sm%s" % (self.codes[("+" if chosen else "") + kind],
                               text)


class Menu(object):
    """run() gives the chosen server, None if the user leaves"""

    def __init__(self, user, servers, theme="", unlocked=None, save=None,
                 locked=None, environ=os.environ, now=None, notes=(),
                 groups=()):
        self.user, self.servers = clean(user), servers
        self.theme, self.save, self.environ = theme, save, environ
        self.unlocked = [""] + list(unlocked or [])
        self.locked = locked or {}      # theme: rank which opens it
        self.now, self.message = now or datetime.now(), ""
        self.notes = [clean(line) for note in notes
                      for line in note.splitlines() if line.strip()]
        self.groups = ", ".join(clean(g) for g in groups)
        self.query, self.chosen, self.top = "", 0, 0
        self.themes = None              # the list of the themes is open
        self.refresh()

    # What is shown ###########################################################
    def refresh(self):
        """Lines of the list, from the bottom: a title (str) or a server"""
        self.chosen = self.top = 0
        self.close = False
        found = search(self.servers, self.query) if self.query.strip() else []
        if self.query.strip():
            self.lines = list(found)
            if not found:
                names = {s.name.lower(): s for s in self.servers}
                near = difflib.get_close_matches(self.query.strip().lower(),
                                                 names, 5, .6)
                self.close = True
                self.lines = [names[n] for n in near] + \
                    ["Nothing found. Close names:" if near else
                     "Nothing found"]
                self.chosen = -1        # never by mistake
        else:
            used = sorted((s for s in self.servers if s.last),
                          key=lambda s: s.last, reverse=True)[:RECENT]
            rest = sorted((s for s in self.servers if s not in used),
                          key=lambda s: s.name.lower())
            self.lines = used + (["Last used"] if used else []) + \
                ([""] if used and rest else []) + rest + \
                (["All the others" if used else "All"] if rest else [])
        if self.chosen == 0:
            self.chosen = next((i for i, l in enumerate(self.lines)
                                if not isinstance(l, str)), -1)

    def count(self):
        n = sum(not isinstance(l, str) for l in self.lines)
        total = len(self.servers)
        text = "%d server%s" % (total, "s" * (total > 1))
        return text if not self.query.strip() or self.close else \
            "%d of %s" % (n, text)

    def columns(self, width):
        """Widths of the columns: what matters least goes away first"""
        servers = self.servers          # all: nothing moves while typing
        number = max(len(s.number) for s in self.servers)
        name = min(max(size(s.name) for s in servers), 34, width - number - 6)
        left = width - number - name - 8
        last = 15 if left >= 15 else 0
        left -= last + 2 * bool(last)
        host = min(max(size(s.host) for s in servers), 24)
        host = host if left >= host else 0
        left -= host + 2 * bool(host)
        return number, name, host, left if left >= 12 else 0, last

    def marked(self, text, width, kind, chosen):
        """A name, with what was typed in evidence"""
        text, paint = fit(text, width), self.paint
        words = [re.escape(w) for w in self.query.split()]
        if not words or self.close:
            return paint(kind, text, chosen)
        out, at = "", 0
        for m in re.finditer("|".join(sorted(words, key=len, reverse=True)),
                             text, re.I):
            out += paint(kind, text[at:m.start()], chosen)
            out += paint("main", "\033[4m" + m.group() + "\033[24m", chosen)
            at = m.end()
        return out + paint(kind, text[at:], chosen)

    def server(self, s, widths, width, chosen):
        number, name, host, comment, last = widths
        paint, words = self.paint, self.query.lower().split()
        out = paint("main", " ❯ " if chosen else "   ", chosen) + \
            paint("soft", fit(" " * (number - len(s.number)) + s.number,
                              number) + "  ", chosen) + \
            self.marked(s.name, name, "ink", chosen)
        used = 3 + number + 2 + name
        if host:
            out += paint("soft", "  ", chosen) + \
                self.marked(s.host, host, "soft", chosen)
            used += 2 + host
        if comment:
            text = s.comment
            # Why is it here? The group says it
            group = next((g for g in s.groups for w in words if w in g.lower()
                          and not any(w in t.lower() for t in
                                      (s.name, s.host, s.comment))), None)
            if group:
                text = "group " + group + (", " + text if text else "")
            out += paint("soft", "  ", chosen) + \
                self.marked(text, comment, "soft", chosen)
            used += 2 + comment
        if last:
            end = ends(s.end, self.now)
            text = end or ago(s.last, self.now)
            out += paint("warn" if end else "soft", "  " +
                         " " * (last - len(text)) + text, chosen)
            used += 2 + last
        return out + paint("ink", " " * (width - used), chosen)

    def frame(self, width, height):
        """The whole screen, and where the cursor is"""
        self.paint = paint = Paint(self.theme, self.environ)
        blank = paint("ink", " " * width)
        title, count = " " + self.user + "  ", self.count() + " "
        title = fit(title, min(size(title), width - len(count)))
        out = [paint("main", title) + paint("soft", fit(
                   self.groups, width - len(count) - size(title)) + count),
               paint("line", "─" * width)]
        # What the user must know, one third of the screen at most
        out += [paint("warn", fit(" " + line, width)) for note in self.notes
                for line in textwrap.wrap(note, width - 2)][:height // 3]
        if self.themes is None:
            typed = paint("main", " > ") + (
                paint("ink", fit(self.query, width - 3)) if self.query else
                paint("soft", fit("name, address, comment or group",
                                  width - 3)))
            lines = self.lines
            help_ = [("Enter", "connect"), ("↑↓", "choose"),
                     ("Tab", "complete"), ("/theme", "colours"),
                     ("Esc", "clear" if self.query else "leave")]
        else:
            typed = paint("main", fit(" Theme", width))
            lines = self.themes
            help_ = [("↑↓", "try"), ("Enter", "keep"), ("Esc", "back")]
        room = max(1, height - len(out) - 3)
        # The chosen line, and the title just above, can be seen
        if self.chosen >= 0:
            above = self.chosen + (isinstance(
                (lines + [None])[self.chosen + 1], str))
            self.top = max(min(self.top, self.chosen), above - room + 1)
        self.top, self.room = max(0, min(self.top, len(lines) - room)), room
        widths = self.columns(width) if self.themes is None else None
        for i in reversed(range(self.top, self.top + room)):
            if i >= len(lines):
                out.append(blank)
            elif self.themes is not None:
                name, text, rank = lines[i]
                here = i == self.chosen
                out.append(paint("main", " ❯ " if here else "   ", here) +
                           paint("soft" if rank else "ink",
                                 fit(text + "   rank " * bool(rank) + rank,
                                     width - 3), here))
            elif isinstance(lines[i], str):
                out.append(paint("soft", fit("   " + lines[i].upper()
                                             if not self.close else
                                             "   " + lines[i], width)))
            else:
                out.append(self.server(lines[i], widths, width,
                                       i == self.chosen))
        out += [paint("line", "─" * width), typed]
        if self.message:
            help_ = [(self.message, "")]
        used = 1
        line = paint("ink", " ")
        for key, text in help_:
            if used + len(key + text) + 4 > width:
                break
            line += paint("main", key) + paint("soft", " " + text + "   ")
            used += len(key + text) + 4
        out.append(line + paint("soft", " " * (width - used)))
        column = min(4 + size(self.query), width) if self.themes is None else 1
        return out[:height], column

    def draw(self):
        width, height = shutil.get_terminal_size()
        lines, column = self.frame(max(width, 20), max(height, 8))
        self.write("\033[?25l\033[H" + "\r\n".join(lines) + "\033[0m" +
                   ("\033[%d;%dH\033[?25h" % (len(lines) - 1, column)
                    if self.themes is None
                    else ""))

    # Keys ####################################################################
    def move(self, step):
        lines = self.lines if self.themes is None else self.themes
        can = [i for i, l in enumerate(lines)
               if (not isinstance(l, str) if self.themes is None
                   else not l[2])]
        if not can:
            return
        at = can.index(self.chosen) if self.chosen in can else -1
        self.chosen = can[max(0, min(len(can) - 1, at + step))]
        if self.themes is not None:
            self.theme = self.themes[self.chosen][0]

    def open_themes(self):
        self.before = self.theme
        self.last = []                  # keys
        self.themes = [(n, ALL[n][0] if n else "Colours of the terminal",
                        "") for n in self.unlocked] + \
            [(n, THEMES[n][0], rank) for n, rank in self.locked.items()]
        self.themes.reverse()           # from the bottom, as the servers
        self.query, self.top = "", 0
        self.chosen = [t[0] for t in self.themes].index(
            self.theme if self.theme in self.unlocked else "")

    def close_themes(self, keep):
        if keep and self.save and self.theme != self.before:
            self.save(self.theme)
        if not keep:
            self.theme = self.before
        self.themes = None
        self.refresh()

    def key(self, key):
        """True: it is over, see self.result"""
        self.message = ""
        if self.themes is not None:
            self.last = (self.last + [key.lower()])[-len(SECRET):]
            if self.last == SECRET:
                self.secret()
                return False
        moves = {"up": 1, "down": -1, "pageup": self.room,
                 "pagedown": -self.room, "home": 10 ** 6, "end": -10 ** 6}
        if key == "\x03":
            self.result = None
            return True
        if key in moves:
            self.move(moves[key])
        elif self.themes is not None:
            if key in ("\r", "\n", "esc"):
                self.close_themes(key != "esc")
        elif key in ("\r", "\n"):
            if self.query.strip().lower() == "/theme":
                self.open_themes()
            elif self.chosen >= 0:
                self.result = self.lines[self.chosen]
                return True
        elif key == "esc" or key == "\x04":
            if not self.query:
                self.result = None
                return True
            if key == "esc":
                self.query = ""
                self.refresh()
        elif key == "\t":
            self.query = "/theme" if self.query[:1] == "/" and \
                "/theme".startswith(self.query) else \
                complete(self.servers, self.query)
            self.refresh()
        elif key in ("\x7f", "\x08", "\x15", "\x17") or key.isprintable() and \
                len(key) == 1:
            self.query = self.query[:-1] if key in "\x7f\x08" else \
                "" if key == "\x15" else \
                re.sub(r"\S*\s*$", "", self.query) if key == "\x17" else \
                (self.query + key)[:80]
            self.refresh()
        return False

    def secret(self):
        if "phosphor" not in self.unlocked:
            self.unlocked.append("phosphor")
        self.theme, self.themes, self.query = "phosphor", None, ""
        self.message = "30 lives"
        if self.save:
            self.save(self.theme)
        self.refresh()
        # The screen is drawn again, line after line, by a band of light
        width, height = (max(v, least) for v, least in
                         zip(shutil.get_terminal_size(), (20, 8)))
        lines = self.frame(width, height)[0]
        light = self.paint("main", "█" * width)
        self.write("\033[?25l\033[0m\033[2J")
        for i, line in enumerate(lines):
            self.write("\033[%d;1H%s" % (i + 1, line) + (
                "\033[%d;1H%s" % (i + 2, light) if i + 1 < len(lines)
                else ""))
            time.sleep(min(.03, .9 / height))

    def keys(self):
        """The next keys. [] when only the size of the window changed"""
        ready = select.select([self.fd, self.wake], [], [])[0]
        if self.wake in ready:
            os.read(self.wake, 100)
            if self.fd not in ready:
                return []
        data = os.read(self.fd, 1024)
        if not data:
            return ["\x03"]             # the connection is closed
        # The end of an arrow, or of an accent, may come just after
        while (data[-1:] == b"\033" or
               re.search(rb"\033[\[O][0-9;]*$", data) or
               re.search(rb"[\xc0-\xff][\x80-\xbf]*$", data) and
               not self.whole(data)) and \
                select.select([self.fd], [], [], .05)[0]:
            more = os.read(self.fd, 1024)
            if not more:
                break
            data += more
        found = []
        for part in re.findall(r"\033(?:\[[0-9;?]*[ -/]*[@-~]|O.)|.",
                               data.decode("utf8", "ignore"), re.S):
            found.append("esc" if part == "\033" else
                         KEYS.get(part[1:], "") if part[0] == "\033" else part)
        return [k for k in found if k]

    @staticmethod
    def whole(data):
        try:
            data.decode("utf8")
            return True
        except UnicodeDecodeError:
            return False

    def write(self, text):
        data = text.encode("utf8", "replace")
        while data:
            data = data[os.write(self.out, data):]

    def run(self):
        self.fd, self.out, self.result = sys.stdin.fileno(), \
            sys.stdout.fileno(), None
        sys.stdout.flush()
        before = termios.tcgetattr(self.fd)
        self.wake, tell = os.pipe()
        os.set_blocking(tell, False)
        handler = signal.signal(signal.SIGWINCH, lambda *_: None)
        wakeup = signal.set_wakeup_fd(tell, warn_on_full_buffer=False)
        try:
            # What was typed before the menu is kept
            tty.setraw(self.fd, termios.TCSADRAIN)
            self.write("\033[?1049h\033[?7l")
            while True:
                self.draw()
                for key in self.keys():
                    if self.key(key):
                        return self.result
        finally:
            self.write("\033[0m\033[?25h\033[?7h\033[?1049l")
            termios.tcsetattr(self.fd, termios.TCSADRAIN, before)
            signal.set_wakeup_fd(wakeup)
            signal.signal(signal.SIGWINCH, handler)
            os.close(self.wake)
            os.close(tell)


def possible(environ, isatty):
    """Can this terminal show it? Else: the list, and a question"""
    words = next((environ[k] for k in ("LC_ALL", "LC_CTYPE", "LANG")
                  if environ.get(k)), "")
    return bool(isatty) and \
        environ.get("TERM", "dumb") not in ("dumb", "unknown", "") and \
        ("." not in words or "utf" in words.lower())


def themes_of(rank):
    """(themes of this rank, {the others: name of their rank}). None: no
       rank on this bastion, all of them"""
    rank = len(RANKS) if rank is None else rank
    return [n for n, t in THEMES.items() if t[1] <= rank], \
        {n: RANKS[t[1]] for n, t in THEMES.items() if t[1] > rank}


def from_answer(data, numbered=False):
    """The servers of /internal/user/menu. numbered: 1, 2, 3... instead of
       their ID"""
    def date(text):
        try:
            return datetime.strptime(text, "%Y%m%dT%H%M%S")
        except ValueError: # never, or unreadable
            return None
    return [Server(i + 1 if numbered else t["id"], t["name"], t["hostname"],
                   t["comment"], t["groups"], date(t["last"]),
                   date(t["expires"]))
            for i, t in enumerate(data["targets"])]
