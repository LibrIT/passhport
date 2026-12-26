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
MAX_WANTED = 20 # commands of a page waiting for the server
MAX_LINKS = 500 # followed in a folder, to know if they are folders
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


sftp_client.Message = Text


def raw(path):
    """Name for the server"""
    return path.encode("utf-8", "surrogateescape")


class Refused(Exception):
    """Message for the user"""


class Copy(object):
    def __init__(self, page, way, path, size, overwrite=False):
        self.page, self.way, self.path, self.size = page, way, path, size
        self.overwrite = overwrite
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
        self.task = None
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
        logging.warning("webfiles: %s on %s from %s", *self.wanted)
        # tornado reads nothing else, answers to its pings included, while
        # open() and on_message() run: a slow server would close the page
        self.task = asyncio.ensure_future(self.work())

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
            sftp = SFTPClient(Wire(ours))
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
            self.write_message(json.dumps(content))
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
        except CUT:
            self.close(1000) # the page proposes to connect again
        except Exception as e:
            self.say(error=message(e),
                     path=path if action == "put" else None)

    async def show(self, path):
        path, files, more = await self.run(self.read_folder, path)
        self.say(path=path, files=files, more=more)

    def entries(self, path):
        """As listdir_attr(), which has no limit: a wrong server could fill
           the memory. Return (entries, True if there are more)"""
        kind, answer = self.sftp._request(CMD_OPENDIR, raw(path))
        if kind != CMD_HANDLE:
            raise SSHException("no folder")
        handle = answer.get_binary()
        found, names = [], 0
        try:
            while len(found) <= MAX_FILES and names < MAX_NAMES:
                kind, answer = self.sftp._request(CMD_READDIR, handle)
                if kind != CMD_NAME:
                    raise SSHException("no list")
                names += len(answer.asbytes()) + 100
                for _ in range(min(answer.get_int(), MAX_FILES + 1)):
                    name, text = answer.get_text(), answer.get_text()
                    a = SFTPAttributes._from_msg(answer, name, text)
                    if name not in (".", ".."):
                        found.append(a)
            more = True
        except EOFError: # end of the folder
            more = False
        self.sftp._request(CMD_CLOSE, handle)
        return found[:MAX_FILES], more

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

    async def prepare_get(self, path):
        def look():
            a = self.sftp.stat(raw(path))
            # Never a device (/dev/zero has no end)
            if not stat.S_ISREG(a.st_mode or 0):
                raise Refused("This is not a file.")
            return a.st_size or 0
        size = await self.run(look)
        self.say(get="/webfiles/" + new_copy(Copy(self, "download", path,
                                                  size)))

    async def prepare_put(self, path, size, overwrite):
        def look():
            try:
                a = self.sftp.stat(raw(path))
            except IOError as e:
                if getattr(e, "errno", None) == 2:
                    return False
                raise
            if not stat.S_ISREG(a.st_mode or 0):
                raise Refused("There is already something else with this name.")
            return True
        if await self.run(look) and not overwrite:
            self.say(exists=path)
            return
        self.say(put="/webfiles/" + new_copy(Copy(self, "upload", path, size,
                                                  overwrite)), path=path)

    def log(self, copy):
        """Written in the log of PaSSHport, which checks the access again.
           Refused without it"""
        username, target, address = self.wanted
        try:
            r = requests.post(
                config.url_passhportd + "logentry/file", timeout=20,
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
        if self.task:
            self.task.cancel()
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
        path, size = self.copy.path, self.copy.size
        data = await self.attempt(self.start_download)
        if self.problem:
            self.page.say(error=self.problem)
            raise HTTPError(409)
        name = path.split("/")[-1]
        plain = "".join(c if c.isascii() and (c.isalnum() or c in "._-")
                        else "_" for c in name)
        self.set_header("Content-Type", "application/octet-stream")
        self.set_header("Content-Disposition", "attachment; filename=\"" +
                        plain + "\"; filename*=UTF-8''" +
                        quote(name, safe="", errors="replace"))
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

    def start_download(self):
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

    def on_connection_close(self):
        # Upload interrupted by the browser: get() closes its own file
        if self.request.method == "PUT":
            self.close_file()
        super().on_connection_close()

    def write_error(self, status, **kwargs):
        self.set_header("Content-Type", "text/plain; charset=utf-8")
        self.finish(self.problem or "This copy is refused, open the page again.")
