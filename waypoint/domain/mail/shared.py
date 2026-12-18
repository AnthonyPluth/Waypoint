from __future__ import annotations

import base64
import email.message
import email.parser
import email.policy
import email.utils
import secrets
import time
from typing import Any

from sqlalchemy import select

from ...providers import gmail
from ...storage import db
from ...storage.models import Mailbox
from ..visibility import Viewer
from . import extract, scan

MAX_TEXT = 200_000
MAX_FILE = 600_000
SUBJECT = "Shared from the Waypoint app"
KINDS = ("text", "url", "file")
EML, ICS, TXT, HTML = "eml", "ics", "txt", "html"
FILE_TYPES = {".eml": EML, ".ics": ICS, ".txt": TXT, ".text": TXT, ".html": HTML, ".htm": HTML}


class Unreadable(ValueError):
    pass


class NoMailbox(LookupError):
    pass


def file_type(name: str | None) -> str | None:
    lowered = (name or "").lower()
    return next((kind for suffix, kind in FILE_TYPES.items() if lowered.endswith(suffix)), None)


def _wrap(subject: str, body: str, subtype: str, now: float) -> bytes:
    msg = email.message.EmailMessage()
    msg["Subject"] = subject
    msg["Date"] = email.utils.formatdate(now, usegmt=True)
    msg.set_content(body, subtype=subtype)
    return msg.as_bytes()


def build(kind: str, text: str | None, url: str | None, name: str | None, data: bytes | None, now: float) -> bytes:
    if kind in ("text", "url"):
        parts = [p for p in (text, url) if p and p.strip()]
        if not parts:
            raise Unreadable("There was nothing to read in what you shared.")
        return _wrap(SUBJECT, "\n\n".join(parts), "plain", now)
    if not data:
        raise Unreadable("That file was empty.")
    found = file_type(name)
    if found is None:
        raise Unreadable("Waypoint can read a shared email (.eml), a calendar file (.ics), a web page (.html) or text (.txt).")
    if found == EML:
        parsed = email.parser.BytesParser(policy=email.policy.default).parsebytes(data, headersonly=True)
        if not parsed.keys():
            raise Unreadable("That file doesn’t look like an email.")
        if parsed.get("Date") is None:
            data = b"Date: " + email.utils.formatdate(now, usegmt=True).encode() + b"\r\n" + data
        return data
    body = data.decode("utf-8", "replace")
    if found == ICS:
        msg = email.message.EmailMessage()
        msg["Subject"] = SUBJECT
        msg["Date"] = email.utils.formatdate(now, usegmt=True)
        msg.set_content("A calendar file was shared.")
        msg.add_attachment(body, subtype="calendar", filename="invite.ics")
        return msg.as_bytes()
    return _wrap(SUBJECT, body, "html" if found == HTML else "plain", now)


def mailbox_for(conn: db.Connection, owner: str) -> int:
    found = conn.execute(select(Mailbox.id).where(Mailbox.owner_sub == owner, Mailbox.status != gmail.RECONNECT).order_by(Mailbox.id).limit(1)).scalar()
    if found is None:
        raise NoMailbox
    return int(found)


def file_into(mailbox_id: int, viewer: Viewer, raw: bytes, now: float | None = None) -> scan.SharedResult:
    now = time.time() if now is None else now
    envelope: dict[str, Any] = {"raw": base64.urlsafe_b64encode(raw).decode().rstrip("="), "internalDate": str(int(now * 1000))}
    message = extract.read(envelope)
    return scan.file_shared(mailbox_id, viewer, f"shared-{secrets.token_hex(12)}", envelope, message, now)
