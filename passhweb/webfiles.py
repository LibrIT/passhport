# -*-coding:Utf-8 -*-
"""Page Files of passhweb: folders of a target, files to download and to send.
Part of the terminal service (webssh.py), as a copy can be long.

The passhport script opens the connection, as for "sftp" through the bastion:
same accesses, same log. paramiko only speaks the SFTP protocol over it. The
files go through the bastion, they are never written on it."""
import asyncio
import json
import logging
import os
import secrets
import signal
import socket
import stat
import subprocess
import tempfile
import time
import zipfile
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import quote

import requests
from paramiko import (Message, SFTPAttributes, SFTPClient, SSHException,
                      sftp_client)
from paramiko.sftp import (CMD_CLOSE, CMD_HANDLE, CMD_NAME, CMD_OPENDIR,
                           CMD_READDIR)
from tornado.iostream import StreamClosedError
from tornado.web import HTTPError, RequestHandler, stream_request_body
from tornado.websocket import WebSocketHandler

import config
import tickets

WINDOW = 2097152 # asked or sent at once: the network delay counts once
LAST = 32768
MAX_FILES = 5000 # read in a folder
MAX_NAMES = 4000000 # and size of their names
MAX_ARCHIVE = 20000 # files and folders in a downloaded folder
MAX_WANTED = 20 # commands of a page waiting for the server
MAX_LINKS = 500 # followed in a folder, to know if they are folders
MAX_ANSWER = 524288 # OpenSSH: 256 KB at most
CHECK_SECONDS = 60 # is the access still open?
LINK_SECONDS = 60 # to start a copy, once it is accepted
# Copies accepted, not started yet: {token: Copy}
copies = {}


# The script is over: page closed, session stopped by an admin, network...
CUT = (EOFError, SSHException, ConnectionError)


class Text(Message):
    """The names of old files may not be in UTF-8: kept as they are, one of
       them must not hide its folder"""
    def get_text(self):
        return self.get_string().decode("utf-8", "surrogateescape")

    def get_bytes(self, n):
        """paramiko reads zeros after the end: a wrong server could announce
           billions of attributes"""
        data = self.packet.read(n)
        if len(data) < n:
            raise SSHException("wrong answer")
        return data


class Client(SFTPClient):
    """paramiko accepts answers of 16 MB, for the 32 KB asked"""
    def _read_all(self, n):
        if n > MAX_ANSWER:
            raise SSHException("answer too long")
        return super()._read_all(n)


sftp_client.Message = Text


def raw(path):
    """Name for the server"""
    return path.encode("utf-8", "surrogateescape")


def in_archive(name):
    """Name for any computer, which stays in its folder"""
    return raw(name).decode(errors="replace").replace("\\", "_")


def zip_date(seconds):
    """A zip file knows 1980 to 2107"""
    try:
        date = time.localtime(seconds)[:6]
    except (OverflowError, OSError, TypeError, ValueError):
        date = (1980, 1, 1, 0, 0, 0)
    return min(max(date, (1980, 1, 1, 0, 0, 0)), (2107, 12, 31, 23, 59, 58))


class Refused(Exception):
    """Message for the user"""


class Copy(object):
    def __init__(self, page, way, path, size, overwrite=False):
        self.page, self.way, self.path, self.size = page, way, path, size
        self.overwrite = overwrite
        self.content = self.left = None # folder: files, and what is not taken
        self.name = path.rstrip("/").split("/")[-1] # for the browser
        self.end = time.monotonic() + LINK_SECONDS


def new_copy(copy):
    for token in [t for t, c in copies.items() if c.end < time.monotonic()]:
        del copies[token]
    token = secrets.token_urlsafe(32)
    copies[token] = copy
    return token


def take_copy(token, way):
    """The copy of this token, once"""
    copy = copies.get(token)
    if copy is None or copy.way != way or copy.end < time.monotonic() or \
       copy.page.sftp is None:
        raise HTTPError(404)
    del copies[token]
    return copy


def message(error):
    """What the user reads"""
    if isinstance(error, Refused):
        return str(error)
    if isinstance(error, FileExistsError):
        return "This file already exists."
    if isinstance(error, UnicodeError):
        return "Wrong name."
    if isinstance(error, CUT):
        return "The connection to the server is closed."
    text = {2: "No such file or folder.", 13: "Permission denied on the server."
            }.get(getattr(error, "errno", None))
    return text or "The server refuses: " + (str(error) or "error")[:200]


class Pieces(object):
    """Archive being written: what is not sent yet"""
    def __init__(self):
        self.data, self.size = [], 0

    def write(self, data):
        self.data.append(bytes(data))
        self.size += len(data)
        return len(data)

    def flush(self):
        pass

    def take(self):
        data = b"".join(self.data)
        self.__init__()
        return data


class Wire(object):
    """What paramiko expects of its own SSH connections: here, the script"""
    def __init__(self, sock):
        self.send, self.recv, self.close = sock.send, sock.recv, sock.close

    def get_name(self):
        return "passhport"


class Files(WebSocketHandler):
    """An open page: one connection to the target, its commands one by one in
       their own thread (paramiko waits for the server)"""
    # Replaced by the service: command of the passhport script
    command = []

    def initialize(self):
        self.sftp = self.process = self.wanted = self.socket = None
        self.closed = False
        self.commands = asyncio.Queue(MAX_WANTED)
        self.task = self.watcher = self.username = self.sent = None
        self.worker = ThreadPoolExecutor(max_workers=1)

    def run(self, function, *args):
        return asyncio.get_running_loop().run_in_executor(self.worker,
                                                          function, *args)

    async def open(self, ticket):
        self.wanted = tickets.read_ticket(ticket, "files")
        if not self.wanted:
            logging.warning("webfiles: ticket refused")
            self.close(4403, "ticket refused")
            return
        if not tickets.enter(self.wanted[0]):
            logging.warning("webfiles: too many pages, %s refused",
                            self.wanted[0])
            self.close(4429, "too many pages")
            return
        self.username = self.wanted[0]
        logging.warning("webfiles: %s on %s from %s", *self.wanted)
        # tornado reads nothing else, answers to its pings included, while
        # open() and on_message() run: a slow server would close the page
        self.task = asyncio.ensure_future(self.work())
        self.watcher = asyncio.ensure_future(self.watch())

    def allowed(self):
        """False once the access is removed or expired"""
        username, target, _ = self.wanted
        try:
            r = requests.get(
                config.url_passhportd + "api/v1/users/" +
                quote(username, safe="") + "/access",
                timeout=20, verify=config.certificate_path)
            if r.status_code != 404: # deleted user
                return r.status_code != 200 or any(
                    a["target"] == target for a in r.json()["items"])
            return False
        except (requests.exceptions.RequestException, ValueError, KeyError):
            return True # restart of passhportd: checked again soon

    async def watch(self):
        """The page can stay open for hours, the access may end before"""
        while not self.closed:
            await asyncio.sleep(CHECK_SECONDS)
            if not await asyncio.get_running_loop().run_in_executor(
                    None, self.allowed):
                logging.warning("webfiles: end of the access of %s to %s",
                                *self.wanted[:2])
                self.close(4403, "end of the access")

    async def work(self):
        """Connection, then the commands of the page, one by one"""
        try:
            home = await self.run(self.connect)
            await self.show(home)
        except Exception as e:
            self.say(error=message(e))
            self.close(1000)
            return
        while not self.closed:
            await self.obey(*await self.commands.get())
            # A browser which reads nothing must not fill the memory
            try:
                await self.sent
            except Exception: # closed page
                pass

    def connect(self):
        """Return the folder of the login"""
        username, target, address = self.wanted
        ours, theirs = socket.socketpair()
        self.socket = ours
        if self.closed: # on_close() may have seen no socket yet
            theirs.close()
            raise EOFError
        errors = tempfile.TemporaryFile()
        environment = dict(os.environ, PASSHPORT_TARGET=target,
                           SSH_ORIGINAL_COMMAND="internal-sftp",
                           SSH_CONNECTION=address + " 0 127.0.0.1 443")
        self.process = subprocess.Popen(
            self.command + [username, "web"], stdin=theirs, stdout=theirs,
            stderr=errors, env=environment, start_new_session=True)
        theirs.close()
        try:
            sftp = Client(Wire(ours))
            home = sftp.normalize(".")
        except (EOFError, SSHException, OSError):
            ours.close()
            self.process.wait(10)
            errors.seek(0)
            text = errors.read(2000).decode(errors="replace").strip()
            raise Refused(text or "The server doesn't accept file copies.")
        finally:
            errors.close()
        self.sftp = None if self.closed else sftp
        return home

    def say(self, **content):
        try:
            self.sent = asyncio.ensure_future(
                self.write_message(json.dumps(content)))
        except Exception: # closed page
            pass

    def on_message(self, text):
        try:
            wanted = json.loads(text)
            action, path = wanted["do"], wanted["path"]
            size = int(wanted.get("size", 0))
            if not path.startswith("/") or size < 0:
                raise ValueError
            self.commands.put_nowait((action, path, size,
                                      wanted.get("overwrite") is True))
        except (AttributeError, KeyError, TypeError, ValueError):
            self.close(4400, "wrong request")
        except asyncio.QueueFull:
            self.close(4413, "too many requests")

    async def obey(self, action, path, size, overwrite):
        try:
            if "\0" in path or len(path) > 4096:
                raise Refused("Wrong path.")
            if action == "list":
                await self.show(path)
            elif action == "get":
                await self.prepare_get(path)
            elif action == "put":
                await self.prepare_put(path, size, overwrite)
            elif action == "folder":
                await self.run(self.make_folder, path)
                self.say(made=path)
            elif action == "archive":
                await self.prepare_archive(path)
        except CUT:
            self.close(1000) # the page proposes to connect again
        except Exception as e:
            self.say(error=message(e),
                     path=path if action in ("put", "folder") else None)

    async def show(self, path):
        path, files, more = await self.run(self.read_folder, path)
        self.say(path=path, files=files, more=more)

    def entries(self, path, most=None):
        """As listdir_attr(), which has no limit: a wrong server could fill
           the memory. Return (entries, True if there are more)"""
        kind, answer = self.sftp._request(CMD_OPENDIR, raw(path))
        if kind != CMD_HANDLE:
            raise SSHException("no folder")
        handle = answer.get_binary()
        most = MAX_FILES if most is None else most
        found, names = [], 0 # + 3: one too many, "." and ".."
        try:
            while len(found) <= most and names < MAX_NAMES:
                kind, answer = self.sftp._request(CMD_READDIR, handle)
                if kind != CMD_NAME:
                    raise SSHException("no list")
                names += len(answer.asbytes()) + 100
                for _ in range(min(answer.get_int(), most + 3)):
                    name, text = answer.get_text(), answer.get_text()
                    a = SFTPAttributes._from_msg(answer, name, text)
                    if name not in (".", ".."):
                        found.append(a)
            more = True
        except EOFError: # end of the folder
            more = False
        self.sftp._request(CMD_CLOSE, handle)
        return found[:most], more or len(found) > most

    def read_folder(self, path):
        path = self.sftp.normalize(raw(path))
        found, links = [], 0
        entries, more = self.entries(path)
        for a in entries:
            mode, size = a.st_mode or 0, a.st_size
            if stat.S_ISLNK(mode) and links < MAX_LINKS:
                links += 1
                try:
                    target = self.sftp.stat(raw(path.rstrip("/") + "/" +
                                                a.filename))
                    mode, size = target.st_mode or 0, target.st_size
                except IOError: # broken link
                    pass
            kind = "folder" if stat.S_ISDIR(mode) else \
                "file" if stat.S_ISREG(mode) else "other"
            found.append({"name": a.filename, "kind": kind,
                          "size": size if kind == "file" else None,
                          "date": a.st_mtime})
        found.sort(key=lambda f: (f["kind"] != "folder", f["name"].lower()))
        return path, found, more

    def file_size(self, path):
        a = self.sftp.stat(raw(path))
        # Never a device (/dev/zero has no end)
        if not stat.S_ISREG(a.st_mode or 0):
            raise Refused("This is not a file.")
        return a.st_size or 0

    async def prepare_get(self, path):
        def look():
            # The log says which file is read, not the name of a link
            real = self.sftp.normalize(raw(path))
            return real, self.file_size(real)
        real, size = await self.run(look)
        copy = Copy(self, "download", real, size)
        copy.name = path.split("/")[-1]
        self.say(get="/webfiles/" + new_copy(copy))

    async def prepare_archive(self, path):
        """Folder downloaded as one zip file. Its content is listed first: the
           log needs its size, and /proc must be refused before the download"""
        path = await self.run(self.sftp.normalize, raw(path))
        top = in_archive(path.rstrip("/").split("/")[-1])
        if top in ("", ".", ".."):
            top = "files"
        content, left, names, size = [], [], 0, 0
        folders = [(path, top)]
        while folders:
            where, name = folders.pop()
            try:
                found, more = await self.run(self.entries, where, MAX_ARCHIVE)
            except CUT:
                raise
            except Exception as e:
                if where == path:
                    raise
                left.append((where, message(e)))
                continue
            content.append((where, name + "/", None, None))
            for a in found:
                file = where.rstrip("/") + "/" + a.filename
                mode = a.st_mode or 0
                names += len(file)
                if "/" in a.filename: # wrong server
                    continue
                if stat.S_ISDIR(mode):
                    folders.append((file, name + "/" + in_archive(a.filename)))
                elif stat.S_ISREG(mode):
                    content.append((file, name + "/" + in_archive(a.filename),
                                    a.st_size or 0, a))
                    size += a.st_size or 0
                else: # never followed: the log says which folder is copied
                    left.append((file, "link" if stat.S_ISLNK(mode)
                                 else "not a file"))
            if more or names > 4 * MAX_NAMES or \
               len(content) + len(folders) + len(left) > MAX_ARCHIVE:
                raise Refused("Too many files in this folder (%d at most): "
                              "use scp or rsync." % MAX_ARCHIVE)
        # One folder at a time for a page: the list takes memory
        for token in [t for t, c in copies.items()
                      if c.page is self and c.content]:
            del copies[token]
        copy = Copy(self, "download", path.rstrip("/") + "/", size)
        copy.content, copy.left, copy.name = content, left, top + ".zip"
        self.say(get="/webfiles/" + new_copy(copy))

    def make_folder(self, path):
        """Folder of an upload, which may already be there"""
        try:
            a = self.sftp.stat(raw(path))
        except IOError as e:
            if getattr(e, "errno", None) != 2:
                raise
            self.log(Copy(self, "upload", path.rstrip("/") + "/", None))
            self.sftp.mkdir(raw(path))
            return
        if not stat.S_ISDIR(a.st_mode or 0):
            raise Refused("There is already something else with this name.")

    async def prepare_put(self, path, size, overwrite):
        def look():
            """Real path, and if there is already a file"""
            try:
                a = self.sftp.stat(raw(path))
            except IOError as e:
                if getattr(e, "errno", None) == 2:
                    where, name = path.rsplit("/", 1)
                    return self.sftp.normalize(raw(where or "/")
                                               ).rstrip("/") + "/" + name, \
                        False
                raise
            if not stat.S_ISREG(a.st_mode or 0):
                raise Refused("There is already something else with this name.")
            return self.sftp.normalize(raw(path)), True
        real, exists = await self.run(look)
        if exists and not overwrite:
            self.say(exists=path)
            return
        self.say(put="/webfiles/" + new_copy(Copy(self, "upload", real, size,
                                                  overwrite)), path=path)

    def log(self, copy):
        """Written in the log of PaSSHport, which checks the access again.
           Refused without it"""
        username, target, address = self.wanted
        try:
            r = requests.post(
                config.url_passhportd + "internal/logentry/file", timeout=20,
                verify=config.certificate_path, data={
                    "pid": self.process.pid, "user": username,
                    "target": target, "ip": address, "way": copy.way,
                    "path": raw(copy.path).decode(errors="replace"),
                    "size": copy.size})
        except requests.exceptions.RequestException:
            raise Refused("PaSSHport can't log this copy: refused.")
        if r.status_code != 200:
            raise Refused(r.text.replace("ERROR: ", "").strip()[:200] or
                          "Refused.")

    def on_close(self):
        self.sftp = None
        self.closed = True
        if self.username:
            tickets.leave(self.username)
            self.username = None
        for task in (self.task, self.watcher):
            if task:
                task.cancel()
        try:
            if self.socket:
                self.socket.shutdown(socket.SHUT_RDWR) # wakes the thread up
        except OSError:
            pass
        self.worker.submit(self.end)
        self.worker.shutdown(wait=False)

    # Each call below leaves no answer of the server waiting: a folder can be
    # opened during a copy
    @staticmethod
    def read_part(file, start, size):
        """Part of a file. size None: unknown (/proc)"""
        if size is None:
            return file.read(WINDOW)
        # paramiko keeps there the answers it received too late, for ever
        file._prefetch_data.clear()
        size = min(WINDOW, size - start)
        return b"".join(file.readv([(start, size)])) if size else b""

    @staticmethod
    def write_part(file, data):
        """The last write waits for the answers to all the others"""
        file.set_pipelined(True)
        file.write(data[:-LAST])
        file.set_pipelined(False)
        file.write(data[-LAST:])

    def end(self):
        """The script ends by itself and writes the end of the session"""
        if self.socket:
            self.socket.close()
        if self.process is None:
            return
        try:
            self.process.wait(10)
        except subprocess.TimeoutExpired:
            os.killpg(self.process.pid, signal.SIGTERM)
            try:
                self.process.wait(5)
            except subprocess.TimeoutExpired:
                os.killpg(self.process.pid, signal.SIGKILL)
                self.process.wait()


@stream_request_body
class Transfer(RequestHandler):
    """The file itself. The address is given by the open page, for one copy"""
    copy = file = None
    received = 0
    username = None
    waiting = b""
    problem = None

    def set_default_headers(self):
        self.set_header("Cache-Control", "no-store")
        self.set_header("X-Content-Type-Options", "nosniff")
        # Never a page of this site, whatever the file contains
        self.set_header("Content-Security-Policy", "sandbox; default-src 'none'")

    async def prepare(self):
        way = {"GET": "download", "PUT": "upload"}.get(self.request.method)
        if way is None:
            raise HTTPError(405)
        self.copy = take_copy(self.path_args[0], way)
        self.page = self.copy.page
        if not tickets.enter(self.page.wanted[0]):
            self.problem = "Too many copies at the same time."
            self.page.say(error=self.problem)
            raise HTTPError(429)
        self.username = self.page.wanted[0]
        if way == "upload":
            self.request.connection.set_max_body_size(self.copy.size + 1)
            await self.attempt(self.start_upload)

    async def attempt(self, function, *args):
        """Once the copy failed, the rest of the file is read for nothing: the
           browser only reads the answer at the end"""
        if self.problem is None:
            try:
                return await self.page.run(function, *args)
            except Exception as e:
                self.problem = message(e)

    # Download
    async def get(self, token):
        if self.copy.content:
            await self.get_archive()
            return
        data = await self.attempt(self.start_download)
        path, size = self.copy.path, self.copy.size
        if self.problem:
            self.page.say(error=self.problem)
            raise HTTPError(409)
        self.attached(self.copy.name)
        # Files of /proc say 0: sent without size
        if size:
            self.set_header("Content-Length", str(size))
        sent = 0
        try:
            while data:
                self.write(data)
                await self.flush()
                sent += len(data)
                if size and sent >= size:
                    break
                data = await self.page.run(self.page.read_part, self.file, sent,
                                           size or None)
        except (StreamClosedError, Exception) as e:
            if not isinstance(e, StreamClosedError):
                self.page.say(error=path + ": " + message(e))
            self.request.connection.close()
            return
        finally:
            self.close_file()
        if size and sent < size: # shorter than promised
            self.page.say(error=path + ": the file changed, try again.")
            self.request.connection.close()

    def attached(self, name):
        """The browser saves it with this name"""
        plain = "".join(c if c.isascii() and (c.isalnum() or c in "._-")
                        else "_" for c in name)
        self.set_header("Content-Type", "application/octet-stream")
        self.set_header("Content-Disposition", "attachment; filename=\"" +
                        plain + "\"; filename*=UTF-8''" +
                        quote(name, safe="", errors="replace"))

    async def get_archive(self):
        """Folder: zip file made while it is sent"""
        await self.attempt(self.page.log, self.copy)
        if self.problem:
            self.page.say(error=self.problem)
            raise HTTPError(409)
        self.attached(self.copy.name)
        parts = self.archive()
        try:
            while True:
                data = await self.page.run(next, parts, None)
                if data is None:
                    break
                self.write(data)
                await self.flush()
        except (StreamClosedError, Exception) as e:
            if not isinstance(e, StreamClosedError):
                self.page.say(error=self.copy.path + ": " + message(e))
            # Never a file which looks complete
            self.request.connection.close()
            return
        finally:
            self.close_file()
        left = self.copy.left
        if left:
            self.page.say(error="Not in the archive of " + self.copy.path +
                          ":" + "".join("\n%s (%s)" % l for l in left[:5]) +
                          ("\n... and %d more." % (len(left) - 5)
                           if len(left) > 5 else ""))

    def archive(self):
        """Parts of the zip file, one for each call of next(). Not compressed:
           faster, and the size of a part is known"""
        out, sftp, start = Pieces(), self.page.sftp, time.monotonic()
        with zipfile.ZipFile(out, "w") as archive:
            for path, name, size, a in self.copy.content:
                # Small or refused files: the page can also use the connection
                if time.monotonic() - start > 0.3:
                    yield out.take()
                    start = time.monotonic()
                if a is None:
                    archive.writestr(zipfile.ZipInfo(name,
                                                     time.localtime()[:6]), b"")
                    continue
                info = zipfile.ZipInfo(name, zip_date(a.st_mtime))
                info.external_attr = (a.st_mode & 0o777 | stat.S_IFREG) << 16
                info.file_size = size # known by zipfile above 2 GB
                try:
                    self.file = sftp.open(raw(path), "rb")
                except CUT:
                    raise
                except Exception as e:
                    sftp.stat(".") # still connected?
                    self.copy.left.append((path, message(e)))
                    continue
                with archive.open(info, "w") as entry:
                    done = 0
                    while done < size:
                        data = self.next_part(sftp, path, done, size)
                        if not data:
                            break
                        entry.write(data)
                        done += len(data)
                        if out.size >= WINDOW:
                            yield out.take()
                file, self.file = self.file, None
                self.close_quietly(file)
        yield out.take()

    def next_part(self, sftp, path, done, size):
        """Empty at the end: a log may be shorter since its size was read"""
        try:
            data = self.page.read_part(self.file, done, size)
            if data:
                return data
            problem = "the file changed, not complete"
        except Exception as e: # EOFError: end of the file, or no connection
            sftp.stat(".")
            problem = "the file changed, not complete" \
                if isinstance(e, EOFError) else message(e)
        self.copy.left.append((path, problem))
        return b""

    def start_download(self):
        # It may have grown since the click
        self.copy.size = self.page.file_size(self.copy.path)
        self.page.log(self.copy)
        self.file = self.page.sftp.open(raw(self.copy.path), "rb")
        return self.page.read_part(self.file, 0, self.copy.size or None)

    # Upload
    def start_upload(self):
        self.page.log(self.copy)
        # x: never on a file which has just been created
        self.file = self.page.sftp.open(raw(self.copy.path),
                                        "wb" if self.copy.overwrite else "wxb")

    async def data_received(self, chunk):
        self.received += len(chunk)
        if self.file and self.problem is None:
            self.waiting += chunk
            if len(self.waiting) >= WINDOW:
                data, self.waiting = self.waiting, b""
                await self.attempt(self.page.write_part, self.file, data)

    async def put(self, token):
        def finish():
            if self.waiting:
                self.page.write_part(self.file, self.waiting)
            self.file.close()
            self.file = None
            size = self.page.sftp.stat(raw(self.copy.path)).st_size
            if size != self.copy.size or self.received != self.copy.size:
                raise Refused("The file is not complete, send it again.")
        await self.attempt(finish)
        if self.problem:
            self.close_file()
            self.set_status(409)
            self.set_header("Content-Type", "text/plain; charset=utf-8")
            self.finish(self.problem)
            return
        self.finish("OK")

    def close_file(self):
        """In the thread of the page, which may be over"""
        if self.file:
            try:
                self.page.worker.submit(self.close_quietly, self.file)
            except RuntimeError:
                pass
            self.file = None

    @staticmethod
    def close_quietly(file):
        try:
            file.close()
        except Exception:
            pass

    def leave(self):
        if self.username:
            tickets.leave(self.username)
            self.username = None

    def on_finish(self):
        self.leave()

    def on_connection_close(self):
        self.leave()
        # Upload interrupted by the browser: get() closes its own file
        if self.request.method == "PUT":
            self.close_file()
        super().on_connection_close()

    def write_error(self, status, **kwargs):
        self.set_header("Content-Type", "text/plain; charset=utf-8")
        self.finish(self.problem or "This copy is refused, open the page again.")
