from __future__ import annotations

from ... import validate
from ...domain import lounges, visibility
from ...domain.mail import ai
from ...storage import db
from ...storage import settings_keys as sk
from ..common import ApiError, row_id
from ..contract import LoungeCorrection, LoungeCorrectionBody, LoungeLookup, LoungeSettings, LoungeSettingsBody, SegmentLounges
from .. import jobs
from .trips import NO_SEGMENT, viewer

_v = validate.Validator(ApiError, too_long="The {label} is too long (at most {limit} characters)")


def api_lounge_settings(conn, _q, _b) -> LoungeSettings:
    return lounges.settings(conn)


def api_lounge_settings_save(conn, _q, body: LoungeSettingsBody) -> LoungeSettings:
    url, chosen = body.get("searxng_url"), body.get("networks")
    if url is not None:
        if not isinstance(url, str):
            raise ApiError("Send “searxng_url” as text")
        text = _v.text(url, "SearXNG address", 200)
        url = ai.clean_url(text) if text else ""
        if url is None:
            raise ApiError("The SearXNG address must be a web address, such as http://searxng.local:8080, with no sign-in in it")
    if chosen is not None and (not isinstance(chosen, list) or any(n not in lounges.NETWORKS for n in chosen)):
        raise ApiError("Choose networks from the list")
    if url is not None:
        db.set_setting(conn, sk.LOUNGES_SEARXNG_URL, url or None)
    if chosen is not None:
        lounges.save_household(conn, chosen)
    return lounges.settings(conn)


def api_lounges_refresh(conn, _q, _b) -> LoungeLookup:
    if lounges.ready(conn) is None:
        raise ApiError("Lounge lookups need an Ollama address and model (Mail & review → AI) and a SearXNG address.")
    if not jobs.refresh_lounges_now():
        raise ApiError("A lounge lookup is already running.", 409)
    return {"started": True}


def api_lounge_correct(conn, _q, body: LoungeCorrectionBody) -> LoungeCorrection:
    iata, name, terminal, chosen = body.get("iata"), body.get("name"), body.get("terminal"), body.get("networks")
    if not isinstance(iata, str) or not isinstance(name, str) or not (terminal is None or isinstance(terminal, str)):
        raise ApiError("Send “iata” and “name” as text, and “terminal” as text or null")
    if chosen is not None and (not isinstance(chosen, list) or any(n not in lounges.NETWORKS for n in chosen)):
        raise ApiError("Choose networks from the list")
    code = iata.strip().upper()
    if not any(code in ((seg.origin or "").strip().upper(), (seg.destination or "").strip().upper())
               for seg in visibility.visible_segments(conn, viewer(conn)) if seg.kind == "flight"):
        raise ApiError("That lounge isn’t in the list for this airport.", 404)
    try:
        kept = lounges.correct(conn, iata, _v.text(name, "lounge name", lounges.NAME_LIMIT, required=True) or "",
                               _v.text(terminal, "terminal", lounges.SHORT_LIMIT), chosen)
    except lounges.NotListed:
        raise ApiError("That lounge isn’t in the list for this airport.", 404) from None
    return {"iata": iata, "name": name, "terminal": terminal or None, "networks": kept}


def api_segment_lounges(conn, _q, _b, segment_id) -> SegmentLounges:
    found = lounges.for_segment(conn, viewer(conn), row_id(segment_id, NO_SEGMENT), jobs.now())
    if found is None:
        raise ApiError(NO_SEGMENT, 404)
    return found

