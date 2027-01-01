from __future__ import annotations

import base64
from collections.abc import Mapping
from typing import Any, cast

from ... import validate
from ...domain import people, trips
import time

from ...domain.mail import applemodel, extract, gatecode, review, scan, shared
from ...providers import gmail
from ...storage import db
from ..common import NO_IMAGE, ApiError, Response, image_response, own_session, position, row_id
from ..contract import AiSuggestion, Attached, Ignoring, Matched, MatchBody, Ok, Preview, Review, ReviewCandidate, ReviewItem, ReviewMatch, SameBooking, SegmentBody, ShareToReviewBody, SharedOnPhone, SharedToReview, WhoBody
from .mailboxes import owner
from .trips import segment_fields, viewer

NO_ITEM = "No such item"
_v = validate.Validator(ApiError, too_long="The {label} is too long (at most {limit} characters)")


def api_review(conn, _q, _b) -> Review:
    gmail.end_lapsed(conn)
    return {"items": [cast(ReviewItem, {**i}) for i in review.listing(conn, owner())],
            "matches": [cast(ReviewMatch, {**m}) for m in review.matches(conn, owner(), viewer(conn))],
            "who": [{"id": t.id, "name": t.name or "", "segment_id": s["id"], "trip_id": s["trip_id"], "kind": s["kind"],
                     "provider": s["provider"], "origin": s["origin"], "destination": s["destination"],
                     "start_local": s["start_local"], "start_zone": s["start_zone"]}
                    for t, s in trips.unmatched(conn, viewer(conn))]}



def _pick(linked: gatecode.Linked | None) -> None:
    gatecode.settle_linked(linked, time.time())


def _asked(q: Mapping[str, Any], name: str) -> bool:
    return bool((q.get(name) or [""])[0] == "1")


@own_session
def api_review_dismiss(session: db.Opener, _q, _b, item_id: str) -> Ok:
    held = (_q.get("entry") or [""])[0]
    made = [a for a in _q.get("suggestion") or [] if a]
    added = [a for a in _q.get("segment") or [] if a]
    with session() as conn:
        if held:
            if not review.drop(conn, owner(), row_id(item_id, NO_ITEM), row_id(held, "No such booking", 400)):
                raise ApiError(NO_ITEM, 404)
            return {"ok": True}
        bookings = (viewer(conn), [row_id(a, "No such segment", 400) for a in added]) if added else None
        if made or _asked(_q, "keep"):
            linked = review.drop_suggestions(conn, owner(), row_id(item_id, NO_ITEM), [row_id(a, "No such suggestion", 400) for a in made], bookings)
        else:
            linked = review.dismiss(conn, owner(), row_id(item_id, NO_ITEM), bookings, trust=_asked(_q, "trust"), only_this=_asked(_q, "only"),
                                    keep_matches=_asked(_q, "keep_matches"))
        if linked is None:
            raise ApiError(NO_ITEM, 404)
    _pick(linked)
    return {"ok": True}


@own_session
def api_review_match(session: db.Opener, _q, body: MatchBody, item_id: str) -> Ok:
    entry = body.get("entry")
    if not isinstance(entry, int) or isinstance(entry, bool):
        raise ApiError('Send "entry" as a whole number')
    segment = body.get("segment_id")
    chosen = None if segment is None else row_id(segment, "No such booking", 400)
    with session() as conn:
        try:
            settled = review.settle(conn, owner(), viewer(conn), row_id(item_id, NO_ITEM), entry, chosen)
        except trips.Invalid as e:
            raise ApiError(str(e)) from e
        if settled is None:
            raise ApiError(NO_ITEM, 404)
    _pick(settled)
    return {"ok": True}


def api_review_same(conn, _q, body: SegmentBody, item_id: str) -> SameBooking:
    fields = segment_fields(body)
    try:
        seen, found = review.same_booking(conn, owner(), viewer(conn), row_id(item_id, NO_ITEM), fields)
    except trips.Invalid as e:
        raise ApiError(str(e)) from e
    if not seen:
        raise ApiError(NO_ITEM, 404)
    return {"booking": cast(ReviewCandidate, found) if found else None}


@own_session
def api_review_attach(session: db.Opener, _q, body: SegmentBody, item_id: str) -> Attached:
    fields = segment_fields(body)
    with session() as conn:
        try:
            attached = review.attach(conn, owner(), viewer(conn), row_id(item_id, NO_ITEM), fields)
        except trips.Invalid as e:
            raise ApiError(str(e)) from e
        if attached is None:
            raise ApiError(NO_ITEM, 404)
    _pick(attached)
    return {"ok": True, "segment_id": int(attached.target or 0)}


def api_review_ignore(conn, _q, _b, item_id: str) -> Ignoring:
    item = row_id(item_id, NO_ITEM)
    sender = review.sender_to_ignore(conn, owner(), item)
    if sender is None or review.ignore_sender(conn, owner(), item) is None:
        raise ApiError(NO_ITEM, 404)
    return {"ok": True, "mailbox_id": sender[0], "domain": sender[1]}


def _who(body: Mapping[str, Any]) -> tuple[int | None, str | None]:
    if body.get("person_id") is not None and body.get("new_guest") is not None:
        raise ApiError("Choose a person, or add a guest, not both")
    if body.get("new_guest") is not None and not isinstance(body["new_guest"], str):
        raise ApiError('Send "new_guest" as text')
    guest = _v.text(body.get("new_guest"), "guest’s name", 100)
    person = row_id(body["person_id"], "Choose someone from People", 400) if body.get("person_id") is not None else None
    if person is None and guest is None:
        raise ApiError("Choose someone from People, or add a guest")
    return person, guest


def api_review_who(conn, _q, body: WhoBody, traveler_id: str) -> Matched:
    person, guest = _who(body)
    who = viewer(conn)
    row = row_id(traveler_id, "No such traveller")
    if not any(t.id == row for t, _ in trips.unmatched(conn, who)):
        raise ApiError("No such traveller", 404)
    if guest is not None:
        person = people.add_guest(conn, {"display_name": guest, "first_name": None, "legal_name": None, "aliases": []})["id"]
    try:
        matched = trips.name_traveler(conn, who, row, person or 0)
    except trips.Invalid as e:
        raise ApiError(str(e)) from e
    if matched is None:
        raise ApiError("No such traveller", 404)
    return {"ok": True, "matched": matched}


GONE = "That message is no longer in Gmail."


NOT_KEPT = "This message wasn’t kept. Its owner can open it in Gmail."
CLOSED_ON_PHONE = "Waypoint was closed on this iPhone while it read this email, so nothing of it was saved. Share it again."
NOT_KEPT_ON_PHONE = "Waypoint doesn’t keep emails on this iPhone, only what it found in them. Open this one in your mail app."


def _preview(kept: Mapping[str, Any]) -> Preview:
    return {"subject": kept["subject"], "text": kept["text"], "html": kept["html"], "truncated": kept["truncated"],
            "original": kept["original"], "images": kept["images"]}


@own_session
def api_review_preview(session: db.Opener, _q, _b, item_id: str) -> Preview:
    item = row_id(item_id, NO_ITEM)
    with session() as conn:
        visible, kept = review.stored_email(conn, owner(), item)
    if not visible:
        raise ApiError(NO_ITEM, 404)
    if kept is not None:
        return _preview(kept)
    if db.on_phone():
        return {"subject": None, "text": NOT_KEPT_ON_PHONE, "html": None, "truncated": False, "original": True, "images": 0}
    try:
        shown = scan.preview(owner(), item)
    except KeyError:
        raise ApiError(NOT_KEPT, 404) from None
    except gmail.MessageGone:
        raise ApiError(GONE, 404) from None
    except gmail.GmailError as e:
        raise ApiError(str(e), 502) from e
    return _preview(shown)


def api_review_image(conn, _q, _b, item_id: str, index: str) -> Response:
    found = review.stored_image(conn, owner(), row_id(item_id, NO_IMAGE), position(index))
    if found is None:
        raise ApiError(NO_IMAGE, 404)
    return image_response(found)


NO_MAILBOX = "Connect a Gmail mailbox in Waypoint first: what you share is read the way a mailbox's mail is, and waits in that mailbox's Review."
BAD_FILE = 'Send "file" as base64 text'


def _shared_text(body: Mapping[str, Any], key: str, limit: int) -> str | None:
    value = body.get(key)
    if value is not None and not isinstance(value, str):
        raise ApiError(f'Send "{key}" as text')
    return _v.text(value, key, limit)


def _shared_file(body: Mapping[str, Any]) -> tuple[str | None, bytes | None]:
    encoded = body.get("file")
    if encoded is None:
        return None, None
    if not isinstance(encoded, str):
        raise ApiError(BAD_FILE)
    data = extract.decode_upload(encoded)
    if data is None:
        raise ApiError(BAD_FILE)
    if len(data) > shared.MAX_FILE:
        raise ApiError("That file is too large to share to Waypoint.", 413)
    return _shared_text(body, "name", 255), data


def _shared_id(body: Mapping[str, Any]) -> str | None:
    value = body.get("id")
    if value is None:
        return None
    if not isinstance(value, str) or not 8 <= len(value) <= 64 or not value.isascii() or not value.replace("-", "").isalnum():
        raise ApiError('Send "id" as the item’s identifier (8 to 64 letters, digits and hyphens)')
    return value


def _on_phone(found: scan.OnPhone) -> SharedOnPhone:
    waiting, email = found.waiting, found.email
    told = applemodel.told(waiting.problem if waiting else None)
    return {"item_id": waiting.id if waiting else None, "suggestions": [cast(AiSuggestion, {**s}) for s in waiting.suggestions] if waiting else [],
            "suggestion_error": waiting.problem if waiting else None, "says": told.says, "left_out": told.left_out, "try_again": told.try_again,
            "in_parts": found.in_parts, "segments": list(found.segments), "matches": waiting.matches if waiting else 0,
            "email": {"subject": email["subject"], "sender_domain": email["sender_domain"], "received": email["received"], "text": email["text"],
                      "html": email["html"], "truncated": email["truncated"],
                      "images": [{"type": i["type"], "data": base64.b64encode(i["data"]).decode("ascii")} for i in found.images]}}


@own_session
def api_review_share(session: db.Opener, _q, body: ShareToReviewBody) -> SharedToReview:
    kind = body.get("kind")
    if kind not in shared.KINDS:
        raise ApiError('Send "kind" as text, url or file')
    text = _shared_text(body, "text", shared.MAX_TEXT)
    link = _shared_text(body, "url", 2000)
    name, data = _shared_file(body)
    now = time.time()
    try:
        raw = shared.build(str(kind), text, link, name, data, now)
        with session() as conn:
            mailbox_id = shared.mailbox_for(conn, owner())
    except shared.Unreadable as e:
        raise ApiError(str(e)) from None
    except shared.NoMailbox:
        raise ApiError(NO_MAILBOX, 409) from None
    try:
        done = shared.file_into(mailbox_id, raw, now, _shared_id(body))
    except scan.ClosedOnPhone:
        raise ApiError(CLOSED_ON_PHONE, 503) from None
    except shared.NoPerson:
        with session():
            raise ApiError(scan.NO_PERSON, 409) from None
    reply: SharedToReview = {"ok": True, "bookings": done.bookings, "review": done.review, "attached": done.attached}
    if done.on_phone is not None:
        reply["on_phone"] = _on_phone(done.on_phone)
    return reply
