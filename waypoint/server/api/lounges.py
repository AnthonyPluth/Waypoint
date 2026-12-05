from __future__ import annotations

import time

from ...domain import lounges
from ...storage import db
from ...storage import settings_keys as sk
from ..common import ApiError, row_id
from ..contract import LoungeRefresh, LoungeSettings, LoungeSettingsBody, SegmentLounges
from .. import jobs
from .trips import NO_SEGMENT, viewer

NOT_READY = "Airport lounges need an Ollama address and model (Settings → Mail & review → AI) and an ollama.com key (Settings → Travel preferences)."
NO_AIRPORT = "No such airport"
KEY_LIMIT = 200


def api_lounge_settings(conn, _q, _b) -> LoungeSettings:
    return lounges.settings(conn)


def api_lounge_settings_save(conn, _q, body: LoungeSettingsBody) -> LoungeSettings:
    key, chosen = body.get("web_key"), body.get("networks")
    if key is not None:
        if not isinstance(key, str):
            raise ApiError("Send “web_key” as text")
        key = key.strip()
        if len(key) > KEY_LIMIT or any(c.isspace() for c in key):
            raise ApiError(f"The ollama.com key can’t hold spaces and is at most {KEY_LIMIT} characters")
    if chosen is not None and (not isinstance(chosen, list) or any(n not in lounges.NETWORKS for n in chosen)):
        raise ApiError("Choose networks from the list")
    if key is not None:
        db.set_setting(conn, sk.LOUNGES_WEB_KEY, key or None)
    if chosen is not None:
        lounges.save_household(conn, chosen)
    return lounges.settings(conn)


def api_segment_lounges(conn, _q, _b, segment_id) -> SegmentLounges:
    found = lounges.for_segment(conn, viewer(conn), row_id(segment_id, NO_SEGMENT), jobs.now())
    if found is None:
        raise ApiError(NO_SEGMENT, 404)
    return found


def api_airport_lounges_refresh(conn, _q, _b, iata) -> LoungeRefresh:
    code = iata.strip().upper() if isinstance(iata, str) else ""
    if not lounges.known_airport(conn, code):
        raise ApiError(NO_AIRPORT, 404)
    if lounges.ready(conn) is None:
        raise ApiError(NOT_READY)
    if lounges.refreshing(code):
        return {"iata": code, "started": False}
    if not lounges.may_start(conn, code, time.time()):
        raise ApiError("These lounges were read a moment ago. Try again in a few minutes.", 429)
    return {"iata": code, "started": jobs.refresh_lounges_now(code)}
