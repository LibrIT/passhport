# -*-coding:Utf-8 -*-
"""Screens shown before the desktop of a server, the same as the login page of
passhweb: password, second factor, list of the servers.

Only the pictures, the keys and the clicks: what is asked to passhportd is in
session.py, and lobby.c gives the pictures to the client."""
import ctypes
import functools
import os
import struct
import time
import unicodedata
from datetime import datetime

from PIL import Image, ImageChops, ImageDraw, ImageFont

FONTS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..",
                     "passhweb", "app", "static", "librit", "fonts")

INK, SOFT, LINE, MAIN, TINT, NIGHT = (
    "#212529", "#5f6b76", "#aebac4", "#2a759f", "#eef4f8", "#22303c")


def last_time(date, now=None):
    """20261231T091200 -> "today 09:12", "yesterday", "28 Dec" """
    try:
        date = datetime.strptime(date, "%Y%m%dT%H%M%S")
    except ValueError:
        return ""
    now = now or datetime.now()
    days = (now.date() - date.date()).days
    if days < 2:
        return "yesterday" if days == 1 else date.strftime("today %H:%M")
    return "%d %s" % (date.day, "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec"
                      .split()[date.month - 1]) + \
        ("" if date.year == now.year else " %d" % date.year)


### Keyboard ###
class Keyboard(object):
    """Keys of the client, with its own layout -> letters"""
    LAYOUTS = {0x40c: "fr", 0x80c: "be", 0x100c: "ch(fr)", 0x807: "ch",
               0xc0c: "ca", 0x409: "us", 0x809: "gb", 0x407: "de",
               0x40a: "es", 0x410: "it", 0x413: "us", 0x416: "br",
               0x816: "pt", 0x41d: "se", 0x406: "dk", 0x414: "no",
               0x40b: "fi", 0x415: "pl", 0x405: "cz", 0x40e: "hu"}
    # Keys with a prefix (E0): number of the key for Linux
    EXTENDED = {0x1c: 96, 0x1d: 97, 0x35: 98, 0x38: 100, 0x47: 102, 0x48: 103,
                0x49: 104, 0x4b: 105, 0x4d: 106, 0x4f: 107, 0x50: 108,
                0x51: 109, 0x52: 110, 0x53: 111}
    # Accents typed before the letter: ^ then e. Number of the key: accent
    ACCENTS = {0xfe50: "\u0300", 0xfe51: "\u0301", 0xfe52: "\u0302",
               0xfe53: "\u0303", 0xfe54: "\u0304", 0xfe56: "\u0307",
               0xfe57: "\u0308", 0xfe58: "\u030a", 0xfe59: "\u030b",
               0xfe5a: "\u030c", 0xfe5b: "\u0327", 0xfe5c: "\u0328"}
    ALONE = {"\u0300": "`", "\u0301": "'", "\u0302": "^", "\u0303": "~",
             "\u0308": '"'}

    def __init__(self, layout):
        self.lib = ctypes.CDLL("libxkbcommon.so.0")
        for f in ("xkb_context_new", "xkb_keymap_new_from_names",
                  "xkb_state_new"):
            getattr(self.lib, f).restype = ctypes.c_void_p
        self.accent = ""

        class Names(ctypes.Structure):
            _fields_ = [(n, ctypes.c_char_p) for n in
                        ("rules", "model", "layout", "variant", "options")]
        xkb = self.LAYOUTS.get(layout & 0xffff, "us")
        name, _, variant = xkb.partition("(")
        self.context = ctypes.c_void_p(self.lib.xkb_context_new(0))
        self.map = ctypes.c_void_p(self.lib.xkb_keymap_new_from_names(
            self.context, ctypes.byref(Names(b"evdev", b"pc105", name.encode(),
                                             variant.rstrip(")").encode(), None)), 0))
        self.state = ctypes.c_void_p(self.lib.xkb_state_new(self.map))
        # Num Lock, until the client says how it is
        self.locks(2)

    def locks(self, flags):
        """State of the client: 2 Num Lock, 4 Caps Lock"""
        mods = 0
        for flag, name in ((2, b"Mod2"), (4, b"Lock")):
            if flags & flag:
                mods |= 1 << self.lib.xkb_keymap_mod_get_index(self.map, name)
        self.lib.xkb_state_update_mask(self.state, 0, 0, mods, 0, 0, 0)

    def key(self, flags, code):
        """Text of the key, "" if it is released or without text"""
        number = 8 + (self.EXTENDED.get(code, 0) if flags & 0x100 else code)
        up = bool(flags & 0x8000)
        text, symbol = ctypes.create_string_buffer(16), 0
        if not up:
            self.lib.xkb_state_key_get_utf8(self.state, number, text, 16)
            symbol = self.lib.xkb_state_key_get_one_sym(self.state, number)
        self.lib.xkb_state_update_key(self.state, number, 0 if up else 1)
        if symbol in self.ACCENTS:
            self.accent = self.ACCENTS[symbol]
            return ""
        text = text.value.decode("utf-8", "ignore")
        if not text or not text.isprintable():
            return ""
        accent, self.accent = self.accent, ""
        if accent:
            both = unicodedata.normalize("NFC", text + accent)
            text = both if len(both) == 1 else \
                self.ALONE.get(accent, "") + ("" if text == " " else text)
        return text


### Drawing ###
@functools.lru_cache(100)
def font(size, weight=400, alphabet="latin"):
    return ImageFont.truetype(os.path.join(
        FONTS, "source-sans-pro-%s-%d-normal.woff2" % (alphabet, weight)), size)


def pieces(text):
    """[(alphabet, part of the text)]: a font only has a part of the letters"""
    found = []
    for c in text:
        alphabet = "latin" if ord(c) < 0x100 or 0x2000 <= ord(c) < 0x2100 \
            else "latin-ext"
        if found and found[-1][0] == alphabet:
            found[-1][1] += c
        else:
            found.append([alphabet, c])
    return found


def length(text, size, weight=400):
    return sum(font(size * 4, weight, a).getlength(t)
               for a, t in pieces(text)) / 4


@functools.lru_cache(4000)
def stamp(text, size, weight):
    """Mask of a text, drawn 4 times bigger: regular spaces between letters"""
    up, down = font(size * 4, weight).getmetrics()
    w, h = max(1, int(length(text, size, weight) + 1)), (up + down) // 4 + 1
    big, x = Image.new("L", (w * 4, h * 4)), 0
    for alphabet, part in pieces(text):
        f = font(size * 4, weight, alphabet)
        ImageDraw.Draw(big).text((x, up), part, font=f, fill=255, anchor="ls")
        x += f.getlength(part)
    return big.resize((w, h), Image.BOX)


class Screen(object):
    """desk: what answers, see session.py. send(data): to lobby.c. look: texts
    of the side (notice, where, contact, logo). known: ticket or name given by
    the client"""

    def __init__(self, desk, send, look, width, height, scale, layout, known):
        self.desk, self.send, self.look = desk, send, look
        self.w, self.h = width, height
        if scale < 100: # not given by the client: guessed from the height
            scale = max(100, height * 100 // 1080)
        # Scale of the PC (4K screens), if there is room for it
        self.s = max(0.6, min(1, width / 640, height / 480),
                     min(scale / 100, width / 1100, height / 720))
        self.keyboard = Keyboard(layout)
        self.fields, self.focus, self.error = [], "", ""
        self.name, self.password, self.home = "", "", None
        self.why, self.done = "", False
        self.row, self.top = 0, 0
        self.shown = None
        self.base = self.background()
        if known.startswith("t-"):
            self.welcome(*desk.enter(known), "login")
        else:
            # What people type in their client: DOMAIN\\name, or nothing
            name = known.rpartition("\\")[2]
            self.name = "" if name in ("-", "PaSSHport") else name
            self.go("login")

    ## Tools
    def px(self, n):
        return int(round(n * self.s))

    def write(self, x, y, text, size, weight, fill, middle=False):
        """At this place. middle: y is the middle of the line"""
        mask = stamp(text, size, weight)
        self.d.bitmap((round(x), round(y - mask.height / 2 if middle else y)), mask, fill=fill)
        return length(text, size, weight)

    def text(self, x, y, text, size=17, weight=400, fill=INK, right=None, room=None):
        """Return the width. right: aligned there. room: cut if longer"""
        size = self.px(size)
        if room:
            while text and length(text, size, weight) > room:
                text = text[:-2] + "…" if len(text) > 2 else ""
        if not text:
            return 0
        if right is not None:
            x = right - length(text, size, weight)
        return self.write(x, y, text, size, weight, fill)

    def lines(self, text, size, width):
        out = [""]
        for word in text.split():
            if out[-1] and length(out[-1] + " " + word, self.px(size)) > width:
                out.append("")
            out[-1] = (out[-1] + " " + word).strip()
        return out if text.strip() else []

    def logo(self):
        """Pillow doesn't read the svg files"""
        path = self.look["logo"]
        if path.lower().endswith(".svg") or not os.path.isfile(path):
            return False
        try:
            Image.open(path).verify()
            return True
        except (OSError, SyntaxError, ValueError):
            return False

    def background(self):
        """Side of the bastion, the same on all the screens"""
        p, img = self.px, Image.new("RGB", (self.w, self.h), "#ffffff")
        self.side = min(int(self.w * 0.4), p(620)) if self.w >= p(860) else 0
        if not self.side:
            return img
        # Drawn twice bigger, for smooth lines
        side = Image.new("RGB", (self.side * 2, self.h * 2), NIGHT)
        d = ImageDraw.Draw(side)
        top, bottom = p(130), self.h - p(210 if self.logo() else 140)
        if bottom - top > p(180):
            middle, half = (top + bottom) // 2, min((bottom - top) // 2, p(200))
            gate, end = int(self.side * 0.42), int(self.side * 0.84)
            d.line((0, middle * 2, gate * 2, middle * 2), fill="#35566d", width=max(2, p(2.6)))
            for i in range(11):
                y = middle - half + i * half // 5
                points = []
                for t in (n / 40 for n in range(41)):
                    # Curve: starts flat at the gate, ends flat at the server
                    a, b, c, e = (1 - t) ** 3, 3 * (1 - t) ** 2 * t, 3 * (1 - t) * t * t, t ** 3
                    points.append((2 * (a * gate + b * (gate + (end - gate) * .36) + c * (gate + (end - gate) * .4) + e * end),
                                   2 * ((a + b) * middle + (c + e) * y)))
                d.line(points, fill="#35566d", width=max(2, p(2.6)), joint="curve")
                r = p(8)
                d.ellipse((end * 2 - r, y * 2 - r, end * 2 + r, y * 2 + r), fill="#35566d")
            d.rectangle((gate * 2 - p(13), middle * 2 - p(28), gate * 2 + p(13), middle * 2 + p(28)), fill="#a9bac7")
        img.paste(side.resize((self.side, self.h), Image.LANCZOS), (0, 0))
        self.d = ImageDraw.Draw(img)
        x = p(52)
        for part, weight in (("Pa", 300), ("SSH", 700), ("port", 300)):
            x += self.text(x, p(40), part, 30, weight, "#ffffff")
        x, room = p(52), self.side - p(80)
        y = self.h - p(66)
        self.text(x, y, self.look["where"], 15, fill="#a9bac7", room=room)
        for line in reversed(self.lines(self.look["notice"], 16, room)):
            y -= p(24)
            self.text(x, y, line, 16, fill="#d5dfe6")
        if self.logo():
            logo = Image.open(self.look["logo"]).convert("RGBA")
            logo.thumbnail((p(170), p(46)), Image.LANCZOS)
            w, h, b = logo.width + p(24), logo.height + p(16), p(4)
            y -= h + b * 2 + p(16)
            self.d.rectangle((x, y, x + w + 2 * b - 1, y + h + 2 * b - 1), fill="#16212a")
            self.d.rectangle((x + b, y + b, x + b + w - 1, y + b + h - 1), fill="#f4f6f9")
            img.paste(logo, (x + b + p(12), y + b + p(8)), logo)
        return img

    ## Steps
    def go(self, step, error=""):
        self.step, self.error = step, error
        self.fields = {"login": ["name", "password"], "code": ["code"],
                       "targets": ["search"]}.get(step, [])
        self.focus = self.fields[0] if self.fields else ""
        self.values = {f: "" for f in self.fields}
        if step == "login":
            self.password = ""
            if self.name:
                self.values["name"], self.focus = self.name, "password"
        if step == "targets":
            self.row = self.top = 0
        self.draw()

    def refuse(self, why):
        self.why = why
        self.go("closed")

    def welcome(self, home, error, step):
        """Answer of desk.enter() or desk.login(): the servers, or an error
           shown on this step"""
        if home is None:
            return self.go(step, error)
        self.password, self.home, self.name = "", home, home["name"]
        for t in home["targets"]:
            t["when"] = last_time(t["last"])
        one = home["target"] or (len(home["targets"]) == 1 and
                                 home["targets"][0]["name"])
        if not home["targets"]:
            return self.refuse("You can't access any remote desktop.")
        self.go("targets")
        if one:
            self.open(one)

    def submit(self):
        if self.step == "login":
            self.name = self.values["name"].strip()
            password = self.values["password"]
            if not self.name or not password:
                self.focus = "password" if self.name else "name"
                return self.draw()
            answer, why = self.desk.check_password(self.name, password)
            if answer == "closed":
                return self.refuse(why)
            if answer != "ok":
                return self.go("login", why)
            self.phone = self.desk.has_phone(self.name)
            self.go("code")
            self.password = password
        elif self.step == "code":
            if not self.values["code"].strip():
                return
            password = self.password
            self.welcome(*self.desk.login(self.name, password,
                                          self.values["code"]), "code")
            if self.step == "code":
                self.password = password
        elif self.step == "targets":
            found = self.found()
            if found:
                self.open(found[self.row]["name"])

    def back(self):
        self.name, self.home = "", None
        self.go("login")

    def open(self, target):
        """The desktop, or why not"""
        self.error = "Opening " + target + "..."
        self.draw()
        number, why = self.desk.open(target)
        if number:
            self.done = True
            return self.send(b"G" + number.encode())
        self.error = why
        self.draw()

    def found(self):
        search = " ".join(self.values["search"].casefold().split())
        found = [t for t in self.home["targets"]
                 if all(w in " ".join((t["name"], t["hostname"], t["comment"]))
                        .casefold() for w in search.split())]
        # Enter opens the first one: the names before the addresses
        return sorted(found, key=lambda t: (
            t["name"].casefold() != search,
            not t["name"].casefold().startswith(search)))

    ## Pictures
    def draw(self):
        if self.done:
            return
        p, img = self.px, self.base.copy()
        self.d, self.places = ImageDraw.Draw(img), []
        area = self.w - self.side
        width = min(p(560 if self.step == "targets" else 460), area - p(48))
        x = self.side + (area - width) // 2
        height = p(620 if self.step == "targets" else 410)
        y = max(p(24), (self.h - height) // 2)
        if not self.side:
            for part, weight in (("Pa", 300), ("SSH", 700), ("port", 300)):
                x += self.text(x, y, part, 26, weight)
            x, y = (self.w - width) // 2, y + p(48)
        title = {"login": "Log in", "targets": "Targets",
                 "closed": "You can't log in now",
                 "code": "Code from your phone"
                         if self.step == "code" and self.phone else
                         "Run this in your terminal"}[self.step]
        self.text(x, y - p(6), title, 31, 700, room=width)
        y += p(40)
        if self.step == "login":
            y += p(8)
        else:
            who = self.name + " · "
            w = self.text(x, y, who, fill=SOFT)
            link = self.text(x + w, y, "Not you?", fill=MAIN)
            self.places.append(((x + w, y, x + w + link, y + p(26)), "back", None))
            y += p(45)
        if self.error:
            good = self.error.endswith("...") # opening
            lines = self.lines(self.error, 17, width - p(36))
            bottom = y + p(20 + 26 * len(lines))
            self.d.rectangle((x, y, x + width, bottom),
                             fill=TINT if good else "#fdf1f0")
            self.d.rectangle((x, y, x + p(4), bottom),
                             fill=MAIN if good else "#c62828")
            for i, line in enumerate(lines):
                self.text(x + p(18), y + p(10 + 26 * i), line)
            y = bottom + p(18)
        getattr(self, "draw_" + self.step)(x, y, width)
        self.update(img)

    def field(self, name, x, y, width, label="", size=18, weight=400, space=0):
        p, value = self.px, self.values[name]
        if label:
            self.text(x, y, label, weight=600)
            y += p(29)
        on = self.focus == name
        self.d.rectangle((x, y, x + width, y + p(50)), fill="#ffffff",
                         outline=MAIN if on else LINE, width=max(1, p(2 if on else 1)))
        self.places.append(((x, y, x + width, y + p(50)), "focus", name))
        big, tx = p(size), x + p(14)
        if name == "password":
            r = p(3.6)
            for i in range(min(len(value), int((width - p(40)) // p(13)))):
                self.d.ellipse((tx, y + p(25) - r, tx + 2 * r, y + p(25) + r), fill=INK)
                tx += p(13)
        else:
            while value and length(value, big, weight) + len(value) * p(space) > width - p(34):
                value = value[1:] # the end is what is being typed
            for c in value if space else [value]:
                if c:
                    tx += self.write(tx, y + p(25), c, big, weight, INK, middle=True) + p(space)
        if on:
            self.d.rectangle((tx + p(1), y + p(13), tx + p(1) + max(1, p(1.4)), y + p(37)), fill=INK)
        return y + p(68)

    def button(self, text, x, y, width):
        p = self.px
        self.d.rounded_rectangle((x, y, x + width, y + p(50)), p(3), fill=MAIN)
        self.write(x + (width - length(text, p(18), 600)) / 2, y + p(25), text, p(18), 600, "#ffffff", middle=True)
        self.places.append(((x, y, x + width, y + p(50)), "submit", None))
        return y + p(68)

    def draw_login(self, x, y, width):
        y = self.field("name", x, y, width, "Name")
        y = self.field("password", x, y, width, "Password")
        self.button("Log in", x, y, width)

    def draw_code(self, x, y, width):
        p = self.px
        if not self.phone:
            self.d.rounded_rectangle((x, y, x + width, y + p(46)), p(3),
                                     fill=NIGHT)
            self.text(x + p(14), y + p(11), self.look["web_login"], 16,
                      fill="#ffffff", room=width - p(28))
            y += p(64)
        y = self.field("code", x, y, width,
                       "" if self.phone else "Code it gives you",
                       size=26, weight=600, space=7)
        y = self.button("Continue", x, y, width)
        if not self.phone and self.look["website"]:
            for line in self.lines("No SSH key? Open your desktop from " +
                                   self.look["website"], 17, width):
                self.text(x, y, line)
                y += p(26)

    def draw_closed(self, x, y, width):
        for line in self.lines(self.why, 17, width):
            self.text(x, y, line)
            y += self.px(26)
        if self.look["contact"]:
            y += self.px(14)
            self.text(x + self.text(x, y, "Need help? "), y,
                      self.look["contact"], fill=MAIN)

    ROWS = 10

    def draw_targets(self, x, y, width):
        p, found = self.px, self.found()
        y = self.field("search", x, y, width) - p(6)
        self.row = max(0, min(self.row, len(found) - 1))
        rows = max(3, min(self.ROWS, (self.h - y - p(56)) // p(42)))
        self.rows = rows
        self.top = max(0, min(max(self.top, self.row - rows + 1), self.row, max(0, len(found) - rows)))
        if self.row < self.top or self.row >= self.top + rows:
            self.top = max(0, self.row - rows + 1)
        for i, t in enumerate(found[self.top:self.top + rows]):
            on, box = self.top + i == self.row, (x, y, x + width, y + p(42))
            if on:
                self.d.rectangle(box, fill=MAIN)
            else:
                self.d.line((x, y + p(42), x + width, y + p(42)), fill="#edf0f2")
            self.places.append((box, "open", self.top + i))
            ink, soft = ("#ffffff", "#d9e8f1") if on else (INK, SOFT)
            w = self.text(x + p(13), y + p(8), t["name"], weight=600, fill=ink, room=width * 0.6)
            date = self.text(0, y + p(8), t["when"], fill=soft, right=x + width - p(16))
            self.text(x + p(26) + w, y + p(8), " ".join(t["comment"].split()), fill=soft, room=max(1, width - w - date - p(60)))
            y += p(42)
        if len(found) > rows: # where we are in the list
            all_, bar = rows * p(42), max(p(24), rows * rows * p(42) // len(found))
            at = y - all_ + (all_ - bar) * self.top // (len(found) - rows)
            self.d.rectangle((x + width + p(6), at, x + width + p(9), at + bar), fill=LINE)
        n = len(self.home["targets"])
        self.text(x, y + p(12), "%d of %d targets" % (len(found), n)
                  if len(found) < n else "%d targets" % n, 15, fill=SOFT)

    def update(self, img):
        """Send only what has changed"""
        box = (0, 0, self.w, self.h) if self.shown is None else \
            ImageChops.difference(img, self.shown).getbbox()
        self.shown = img
        if box:
            part = img.crop(box)
            self.send(b"F" + struct.pack("<4H", box[0], box[1], part.width,
                                         part.height) +
                      part.tobytes("raw", "BGRX"))

    ## Events
    def type(self, text):
        if not self.focus or not text:
            return
        value = self.values[self.focus]
        if self.focus == "code":
            text = "".join(c for c in text if c.isalnum())
        self.values[self.focus] = (value + text)[:20 if self.focus == "code" else 128]
        self.changed()

    def changed(self):
        self.row = self.top = 0
        # As in the browser: the last digit sends the code
        if self.focus == "code" and self.phone and self.values["code"].isdigit() and len(self.values["code"]) == 6:
            self.draw()
            return self.submit()
        self.draw()

    def move(self, n):
        self.row = max(0, min(self.row + n, len(self.found()) - 1))
        self.draw()

    def key(self, flags, code):
        text, up, extended = self.keyboard.key(flags, code), flags & 0x8000, flags & 0x100
        if up:
            return
        if code == 0x1c:
            if self.step == "login" and self.focus == "name":
                self.focus = "password"
                return self.draw()
            return self.submit()
        if code == 0x0e and self.focus:
            self.values[self.focus] = self.values[self.focus][:-1]
            return self.changed()
        if code == 0x01:
            if self.step == "targets" and self.values["search"]:
                self.values["search"] = ""
                return self.changed()
            return
        if code == 0x0f and len(self.fields) > 1:
            self.focus = self.fields[1 - self.fields.index(self.focus)]
            return self.draw()
        if self.step == "targets" and extended:
            n = {0x48: -1, 0x50: 1, 0x49: -self.rows, 0x51: self.rows,
                 0x47: -10 ** 6, 0x4f: 10 ** 6}.get(code)
            if n:
                return self.move(n)
        self.type(text)

    def mouse(self, flags, x, y):
        if flags & 0x200 and self.step == "targets": # wheel
            return self.move(3 if flags & 0x100 else -3)
        if not flags & 0x8000 or not flags & 0x1000:
            return
        for (left, top, right, bottom), action, value in self.places:
            if left <= x <= right and top <= y <= bottom:
                if action == "focus":
                    self.focus = value
                    return self.draw()
                if action == "open":
                    self.row = value
                    return self.submit()
                return getattr(self, action)()
