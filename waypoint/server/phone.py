from __future__ import annotations

import io
import json
import os
import shutil
import threading
import time
from collections.abc import Callable
from dataclasses import replace
from datetime import datetime

from sqlalchemy import select

from .. import monitoring
from ..domain import demo, phone_reminders
from ..domain.mail import applemodel, shared
from ..storage import backup, db, lockedkey, phone_database, secretbox
from ..storage.models import User
from .api import backups
from .common import Response
from .handler import Handler, settle_saved_data

HOST = "waypoint.local"
NO_KEY = "Waypoint needs its key from the iPhone's Keychain to open its data."
NOT_STARTED = "Start Waypoint before asking it for anything."
ANOTHER = "Waypoint is already open in this process with another folder or key."
OURS = frozenset({"host", "content-length", "transfer-encoding", "connection", "expect"})
ROOM = 100 * 1024 * 1024
_starting = threading.Lock()
_open: tuple[str, str] | None = None

Answer = tuple[int, list[tuple[str, str]], bytes]


def start(data_dir: str, secret_key: str) -> None:
    global _open
    wanted = (os.path.realpath(data_dir), secret_key)
    with _starting:
        if _open == wanted:
            return
        if _open is not None:
            raise RuntimeError(ANOTHER)
        if not secret_key:
            raise ValueError(NO_KEY)
        os.environ["WAYPOINT_DATA"], os.environ["WAYPOINT_SECRET_KEY"] = wanted
        problems = secretbox.check_config()
        if problems:
            raise ValueError("\n".join(problems))
        phone_database.open_in(wanted[0])
        backup.tidy_phone_copies(wanted[0])
        try:
            settle_saved_data()
            with db.session() as conn:
                shared.keep_on_phone(conn, time.time())
        except BaseException:
            db.leave_phone()
            raise
        _open = wanted


def use_reader(reader: Callable[[str], str]) -> None:
    applemodel.use(reader)


def stop() -> None:
    global _open
    with _starting:
        db.leave_phone()
        _open = None
        os.environ.pop("WAYPOINT_SECRET_KEY", None)


def has_room(data_dir: str) -> bool:
    return os.path.exists(os.path.join(data_dir, phone_database.FILE)) or shutil.disk_usage(data_dir).free >= ROOM


def seed_demo() -> bool:
    _started()
    with db.session() as conn:
        if conn.execute(select(User.sub).where(User.sub == demo.MEMBERS[0][0])).fetchone():
            return False
        demo.seed(conn)
    return True


def _started() -> None:
    if _open is None:
        raise RuntimeError(NOT_STARTED)


class _Reply(io.BufferedIOBase):
    def __init__(self):
        self.parts: list[bytes] = []

    def write(self, part) -> int:
        self.parts.append(bytes(part))
        return len(part)


class _InProcess(Handler):
    def __init__(self, request: bytes, body: bytes):
        self.reply = _Reply()
        self.rfile, self.wfile = io.BytesIO(request), self.reply
        self.body = body
        self.client_address = ("phone", 0)
        self.close_connection = True
        self.handle_one_request()

    def _deadline(self, seconds: float | None) -> None:
        pass

    def _read_body(self, n: int) -> bytes:
        return self.body

    def _respond(self, r: Response) -> None:
        super()._respond(replace(r, sent=None))


def _request(method: str, target: str, headers: dict[str, str], length: int) -> bytes | None:
    sent = [(name, value) for name, value in headers.items() if name.lower() not in OURS]
    if any(c in "\r\n\0" for part in (method, target, *(text for pair in sent for text in pair)) for c in part):
        return None
    lines = [f"{method} {target} HTTP/1.1", f"Host: {HOST}", *(f"{name}: {value}" for name, value in sent), f"Content-Length: {length}"]
    try:
        return "\r\n".join([*lines, "", ""]).encode("latin-1")
    except UnicodeEncodeError:
        return None


def _plainly(status: int, error: str) -> Answer:
    return status, [("Content-Type", "application/json"), ("Cache-Control", "no-store")], json.dumps({"error": error}).encode()


def _answer(parts: list[bytes]) -> Answer:
    head, _, rest = parts[0].partition(b"\r\n\r\n")
    body = b"".join(part for part in (rest, *parts[1:]) if part)
    status, *lines = head.decode("latin-1").split("\r\n")
    fields = [line.partition(": ") for line in lines]
    return int(status.split(" ", 2)[1]), [(name, value) for name, _, value in fields], body


def handle(method: str, target: str, headers: dict[str, str], body: bytes) -> Answer:
    _started()
    request = _request(method, target, headers, len(body))
    if request is None:
        return _plainly(400, "Bad request.")
    try:
        return _answer(_InProcess(request, body).reply.parts)
    except Exception as e:
        monitoring.report(e, values=False)
        return _plainly(500, "Something went wrong in Waypoint; the details are in its log.")


def make_backup(password: str) -> tuple[str, bytes]:
    _started()
    locked = lockedkey.lock(password)
    with db.session() as conn:
        data = backup.export(conn)
    return backups.file_name(), backup.pack(data, locked)


def backup_saved() -> None:
    _started()
    backups.record_backup()


def coming_reminders(clock: str, waiting: str, room: int) -> str:
    _started()
    with db.session() as conn:
        return json.dumps(phone_reminders.plan(conn, datetime.fromisoformat(clock), json.loads(waiting), room))


def reminders_handed(clock: str, handed: str) -> None:
    _started()
    with db.session() as conn:
        phone_reminders.keep_handed(conn, datetime.fromisoformat(clock), json.loads(handed))
