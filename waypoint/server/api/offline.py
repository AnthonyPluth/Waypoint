from __future__ import annotations

from datetime import date

from ...domain import offline, reminders
from ..common import _current
from ..contract import Offline, OfflineAirport, OfflineLounge, OfflineLoungeAirport, OfflineMessages, OfflinePicture, OfflineTrip, StoredEmail
from .mailboxes import owner
from .trips import _trip, viewer


def _saved(c: offline.SavedTrip, with_codes: bool) -> OfflineTrip:
    messages = [OfflineMessages(segment_id=m["segment_id"], emails=[StoredEmail(**e) for e in m["emails"]]) for m in c["messages"]]
    saved = OfflineTrip(trip=_trip(c["trip"]), messages=messages, cities=c["cities"],
                       airports=[OfflineAirport(**a) for a in c["airports"]])
    if "lounges" in c:
        saved["lounges"] = [OfflineLoungeAirport(segment_id=a["segment_id"], iata=a["iata"], connection=a["connection"],
                                                 lounges=[OfflineLounge(**each) for each in a["lounges"]]) for a in c["lounges"]]
    if with_codes:
        saved["codes"] = [OfflinePicture(**p) for p in c["codes"]]
    return saved


def api_offline(conn, _q, _b) -> Offline:
    with_codes = bool((getattr(_current, "user", None) or {}).get("app"))
    app = bool((getattr(_current, "user", None) or {}).get("app"))
    found = offline.projection(conn, viewer(conn), date.today(), with_codes, with_lounges=app and reminders.lounge_on(conn, owner()))
    return {"version": offline.VERSION, "trips": [_saved(c, with_codes) for c in found["trips"]]}
