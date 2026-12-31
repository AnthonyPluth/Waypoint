from __future__ import annotations

import base64
import binascii
import hashlib
import hmac
import json
from collections.abc import Iterable, Mapping, Sequence
from typing import Any, TypedDict

from sqlalchemy import ColumnElement, delete, exists, select, update

from . import db, secretbox
from .models import ReviewItem, SegmentMessage, StoredMessage


class Content(TypedDict):
    subject: str | None
    sender_domain: str | None
    received: str | None
    text: str
    html: str | None
    truncated: bool
    original: bool
    images: int


class Image(TypedDict):
    type: str
    data: bytes


UNKEPT = "unkept-"
IS_AN_EMAIL = ~StoredMessage.message_id.startswith(UNKEPT)


def _images(found: object) -> list[Image]:
    out: list[Image] = []
    for entry in found if isinstance(found, list) else []:
        try:
            out.append({"type": str(entry["type"]), "data": base64.b64decode(entry["data"], validate=True)})
        except (KeyError, TypeError, ValueError, binascii.Error):
            out.append({"type": "", "data": b""})
    return out


def _parsed(value: str | None) -> dict[str, Any] | None:
    if not value:
        return None
    try:
        found = json.loads(secretbox.decrypt(value) or "null")
    except (secretbox.SecretError, ValueError):
        return None
    return found if isinstance(found, dict) else None


def _open(value: str) -> Content | None:
    found = _parsed(value)
    if found is None:
        return None
    html = found.get("html")
    return {"subject": found.get("subject") if isinstance(found.get("subject"), str) else None,
            "sender_domain": found.get("sender_domain") if isinstance(found.get("sender_domain"), str) else None,
            "received": found.get("received") if isinstance(found.get("received"), str) else None,
            "text": str(found.get("text") or ""), "html": html if isinstance(html, str) else None,
            "truncated": bool(found.get("truncated")), "original": bool(found.get("original")),
            "images": len(found["images"]) if isinstance(found.get("images"), list) else 0}


def _sealed(content: Mapping[str, Any], images: Sequence[Image]) -> str:
    kept = {**content, "images": [{"type": i["type"], "data": base64.b64encode(i["data"]).decode("ascii")} for i in images]}
    return secretbox.encrypt(json.dumps(kept, separators=(",", ":"))) or ""


def note(conn: db.Connection, mailbox_id: int, message_id: str, sender_domain: str | None, received: str | None, now: float,
         code: Sequence[Image] = ()) -> None:
    if not message_id.startswith(UNKEPT):
        raise ValueError("Only a message that isn't kept is noted by its sender's domain and its day.")
    sealed = _sealed({"sender_domain": sender_domain, "received": received}, code)
    db.upsert(conn, StoredMessage, {"mailbox_id": mailbox_id, "message_id": message_id, "content": sealed, "created": now, "subject": None},
              key=["mailbox_id", "message_id"], update=["content"])


def put(conn: db.Connection, mailbox_id: int, message_id: str, content: Mapping[str, Any], now: float,
        images: Sequence[Image] = ()) -> int:
    if message_id.startswith(UNKEPT):
        raise ValueError("A message that isn't kept has no copy.")
    sealed = _sealed(content, images)
    subject = content.get("subject")
    db.upsert(conn, StoredMessage, {"mailbox_id": mailbox_id, "message_id": message_id, "content": sealed, "created": now,
                                    "subject": secretbox.encrypt(subject) if isinstance(subject, str) else None},
              key=["mailbox_id", "message_id"], update=["content", "subject"])
    found = conn.execute(select(StoredMessage.id).where(StoredMessage.mailbox_id == mailbox_id, StoredMessage.message_id == message_id)).scalar()
    return int(found)


def get(conn: db.Connection, mailbox_id: int, message_id: str) -> Content | None:
    value = conn.execute(select(StoredMessage.content).where(StoredMessage.mailbox_id == mailbox_id,
                                                              StoredMessage.message_id == message_id, IS_AN_EMAIL)).scalar()
    return _open(value) if value else None


def _image_in(found: dict[str, Any] | None, index: int) -> Image | None:
    pictures = _images(found.get("images") if found else None)
    image = pictures[index] if 0 <= index < len(pictures) else None
    return image if image and image["data"] else None


def image_of(conn: db.Connection, mailbox_id: int, message_id: str, index: int) -> Image | None:
    value = conn.execute(select(StoredMessage.content).where(StoredMessage.mailbox_id == mailbox_id,
                                                              StoredMessage.message_id == message_id, IS_AN_EMAIL)).scalar()
    return _image_in(_parsed(value), index)


def image_for_segment(conn: db.Connection, segment_id: int, email: int, index: int) -> Image | None:
    rows = conn.execute(select(StoredMessage.content).join(SegmentMessage, SegmentMessage.stored_message_id == StoredMessage.id)
                        .where(SegmentMessage.segment_id == segment_id, IS_AN_EMAIL)
                        .order_by(StoredMessage.created.desc(), StoredMessage.id.desc())).scalars()
    opened = [found for found in (_parsed(v) for v in rows) if found is not None]
    return _image_in(opened[email], index) if 0 <= email < len(opened) else None


def subjects(conn: db.Connection, mailbox_ids: Iterable[int]) -> dict[tuple[int, str], str | None]:
    ids = sorted(set(mailbox_ids))
    if not ids:
        return {}
    found: dict[tuple[int, str], str | None] = {}
    for r in conn.execute(select(StoredMessage.mailbox_id, StoredMessage.message_id, StoredMessage.subject)
                          .where(StoredMessage.mailbox_id.in_(ids), IS_AN_EMAIL)).fetchall():
        try:
            found[(int(r["mailbox_id"]), str(r["message_id"]))] = secretbox.decrypt(r["subject"]) if r["subject"] else None
        except secretbox.SecretError:
            found[(int(r["mailbox_id"]), str(r["message_id"]))] = None
    return found


def held(conn: db.Connection, mailbox_ids: Iterable[int]) -> set[tuple[int, str]]:
    ids = sorted(set(mailbox_ids))
    if not ids:
        return set()
    return {(int(r["mailbox_id"]), str(r["message_id"])) for r in
            conn.execute(select(StoredMessage.mailbox_id, StoredMessage.message_id).where(StoredMessage.mailbox_id.in_(ids), IS_AN_EMAIL)).fetchall()}


def reference_key(code: str) -> str:
    return hmac.new(secretbox.derived_key("review-reference"), code.encode(), hashlib.sha256).hexdigest()[:32]


def senders_for_segment(conn: db.Connection, segment_id: int) -> set[str]:
    rows = conn.execute(select(StoredMessage.content).join(SegmentMessage, SegmentMessage.stored_message_id == StoredMessage.id)
                        .where(SegmentMessage.segment_id == segment_id)).scalars()
    return {c["sender_domain"] for c in (_open(v) for v in rows) if c is not None and c["sender_domain"]}


def link(conn: db.Connection, segment_id: int, mailbox_id: int, message_id: str) -> bool:
    stored = conn.execute(select(StoredMessage.id).where(StoredMessage.mailbox_id == mailbox_id,
                                                          StoredMessage.message_id == message_id)).scalar()
    if stored is None:
        return False
    db.insert_ignore(conn, SegmentMessage, {"segment_id": segment_id, "stored_message_id": stored}, key=["segment_id", "stored_message_id"])
    from . import gate_codes
    gate_codes.offer_stored(conn, segment_id, int(stored))
    return True


class Attached(TypedDict):
    stored_id: int
    mailbox_id: int
    message_id: str
    sender_domain: str | None
    received: str | None


def attached(conn: db.Connection, segment_id: int) -> list[Attached]:
    rows = conn.execute(select(StoredMessage.id, StoredMessage.mailbox_id, StoredMessage.message_id, StoredMessage.content)
                        .join(SegmentMessage, SegmentMessage.stored_message_id == StoredMessage.id)
                        .where(SegmentMessage.segment_id == segment_id).order_by(StoredMessage.id)).fetchall()
    out: list[Attached] = []
    for r in rows:
        opened = _open(r["content"])
        out.append({"stored_id": int(r["id"]), "mailbox_id": int(r["mailbox_id"]), "message_id": str(r["message_id"]),
                    "sender_domain": opened["sender_domain"] if opened else None, "received": opened["received"] if opened else None})
    return out


def drop_older(conn: db.Connection, segment_id: int, mailbox_id: int, sender_domain: str | None, received: str, keeping: str) -> int:
    held = attached(conn, segment_id)
    older = [a["stored_id"] for a in held
             if a["mailbox_id"] == mailbox_id and a["sender_domain"] == sender_domain and a["message_id"] != keeping
             and a["received"] is not None and a["received"] < received]
    if not older or not any(a["mailbox_id"] == mailbox_id and a["message_id"] == keeping for a in held):
        return 0
    conn.execute(delete(SegmentMessage).where(SegmentMessage.segment_id == segment_id, SegmentMessage.stored_message_id.in_(older)))
    return int(conn.execute(delete(StoredMessage).where(StoredMessage.id.in_(older), *_needed())).rowcount)


def for_segment(conn: db.Connection, segment_id: int) -> list[Content]:
    rows = conn.execute(select(StoredMessage.content).join(SegmentMessage, SegmentMessage.stored_message_id == StoredMessage.id)
                        .where(SegmentMessage.segment_id == segment_id, IS_AN_EMAIL)
                        .order_by(StoredMessage.created.desc(), StoredMessage.id.desc())).scalars()
    return [c for c in (_open(v) for v in rows) if c is not None]


def with_messages(conn: db.Connection, segment_ids: Iterable[int]) -> set[int]:
    ids = sorted(set(segment_ids))
    if not ids:
        return set()
    return set(conn.execute(select(SegmentMessage.segment_id).join(StoredMessage, StoredMessage.id == SegmentMessage.stored_message_id)
                            .where(SegmentMessage.segment_id.in_(ids), IS_AN_EMAIL).distinct()).scalars())


def _needed(letting_go: Sequence[int] = ()) -> tuple[ColumnElement[bool], ColumnElement[bool]]:
    held_by_item = exists().where(ReviewItem.mailbox_id == StoredMessage.mailbox_id, ReviewItem.message_id == StoredMessage.message_id)
    held_by_booking = exists().where(SegmentMessage.stored_message_id == StoredMessage.id, SegmentMessage.segment_id.not_in(list(letting_go)))
    return ~held_by_item, ~held_by_booking


def _let_go_of_codes(conn: db.Connection) -> None:
    for row in conn.execute(select(StoredMessage.id, StoredMessage.content).where(~IS_AN_EMAIL, _needed()[0])).fetchall():
        found = _parsed(row["content"])
        if found is not None and found.get("images"):
            conn.execute(update(StoredMessage).where(StoredMessage.id == row["id"]).values(content=_sealed(found, ())))


def prune(conn: db.Connection) -> int:
    if db.on_phone():
        _let_go_of_codes(conn)
    return int(conn.execute(delete(StoredMessage).where(*_needed())).rowcount)


def message_ids(conn: db.Connection, segment_ids: Iterable[int]) -> dict[int, set[int]]:
    ids = sorted(set(segment_ids))
    found: dict[int, set[int]] = {}
    if ids:
        for r in conn.execute(select(SegmentMessage.segment_id, SegmentMessage.stored_message_id).where(SegmentMessage.segment_id.in_(ids))).fetchall():
            found.setdefault(int(r["segment_id"]), set()).add(int(r["stored_message_id"]))
    return found


def deletable_by_group(conn: db.Connection, groups: Mapping[int, Sequence[int]]) -> dict[int, set[int]]:
    every = sorted({s for ids in groups.values() for s in ids})
    kept = message_ids(conn, every)
    linked = sorted({m for found in kept.values() for m in found})
    if not linked:
        return {g: set() for g in groups}
    free = set(conn.execute(select(StoredMessage.id).where(StoredMessage.id.in_(linked), IS_AN_EMAIL, _needed()[0])).scalars())
    linkers: dict[int, set[int]] = {}
    for r in conn.execute(select(SegmentMessage.stored_message_id, SegmentMessage.segment_id)
                          .where(SegmentMessage.stored_message_id.in_(sorted(free)))).fetchall():
        linkers.setdefault(int(r["stored_message_id"]), set()).add(int(r["segment_id"]))
    out: dict[int, set[int]] = {}
    for g, ids in groups.items():
        own = set(ids)
        out[g] = {m for s in own for m in kept.get(s, ()) if m in free and linkers.get(m, set()) <= own}
    return out


def deletable_for_segments(conn: db.Connection, segment_ids: Iterable[int]) -> set[int]:
    return deletable_by_group(conn, {0: sorted(set(segment_ids))})[0]


def clear_for_segments(conn: db.Connection, segment_ids: Iterable[int]) -> int:
    ids = sorted(set(segment_ids))
    if not ids:
        return 0
    gone = deletable_for_segments(conn, ids)
    conn.execute(delete(SegmentMessage).where(SegmentMessage.segment_id.in_(ids)))
    if db.on_phone():
        conn.execute(delete(StoredMessage).where(~IS_AN_EMAIL, *_needed()))
    if not gone:
        return 0
    return int(conn.execute(delete(StoredMessage).where(StoredMessage.id.in_(sorted(gone)), *_needed())).rowcount)
