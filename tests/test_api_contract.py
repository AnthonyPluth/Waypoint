import ast
import importlib.util
import json
import os
import tempfile
import unittest
from datetime import date
from pathlib import Path

from tests.test_gate_codes import png
from waypoint.storage import backup, db, secretbox, stored_mail
from waypoint.storage.models import IgnoredSender, LoyaltyId, Mailbox
from waypoint.storage import settings_keys as sk
from unittest import mock

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec
from sqlalchemy import insert, select

from waypoint import oidc
from waypoint.providers import faa, gmail, ntfy
from waypoint.domain import flightstatus as flightstatus_domain
from waypoint.domain import airportdelays as airportdelays_domain
from waypoint.domain import map_snapshots
from waypoint.domain import people as people_domain
from waypoint.domain import trips
from waypoint.domain.mail import review, scan
from waypoint.domain.visibility import Viewer
from waypoint.server import jobs
from waypoint.server.api import account as account_api
from waypoint.server.api import ai as ai_api
from waypoint.server.api import airportdelays as airportdelays_api
from waypoint.server.api import backups, flight_import as flight_import_api, flightstatus as flightstatus_api, mailboxes, people, state, stats as stats_api
from waypoint.server.api import driving_routes as driving_routes_api
from waypoint.server.api import map_snapshots as map_snapshots_api
from waypoint.server.api import home as home_api
from waypoint.server.api import mcp as mcp_api
from waypoint.server.api import review as review_api
from waypoint.server.api import assistant as assistant_api
from waypoint.server import mcp_oauth
from waypoint.storage.models import OAuthGrant, OAuthToken
from waypoint.providers import flightstatus as flight_service
from waypoint.providers import immich
from waypoint.server.api import offline as offline_api
from waypoint.server.api import trips as trips_api
from waypoint.server.api import photos as photos_api
from waypoint.storage.models import AirportLounges, Photo, PhotoGrant, PhotoSource
from waypoint.server.api import loyalty
from waypoint.server.api import lounges as lounges_api
from waypoint.server.api import reminders as reminders_api
from waypoint.server.common import _current
from tests.shared import DbCase, empty_immich

ROOT = Path(__file__).resolve().parent.parent
_spec = importlib.util.spec_from_file_location("api_contract", ROOT / "tools" / "api_contract.py")
assert _spec and _spec.loader
contract = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(contract)

OPENAPI = json.loads((ROOT / "docs/openapi.json").read_text())


def problems(value, schema, at="reply") -> list[str]:
    if "$ref" in schema:
        return problems(value, OPENAPI["components"]["schemas"][schema["$ref"].rsplit("/", 1)[1]], at)
    if "anyOf" in schema:
        found = [problems(value, s, at) for s in schema["anyOf"]]
        if not all(found):
            return []
        not_null = [f for s, f in zip(schema["anyOf"], found, strict=True) if s != {"type": "null"}]
        if len(not_null) == 1:
            return not_null[0]
        return [f"{at}: {json.dumps(value)[:80]} is none of the types it can be"]
    if "enum" in schema or "const" in schema:
        allowed = schema["enum"] if "enum" in schema else [schema["const"]]
        return [] if any(value == v and type(value) is type(v) for v in allowed) else [f"{at}: {value!r} isn't one of {allowed}"]
    kinds = schema.get("type")
    if kinds is None:
        return []
    kinds = kinds if isinstance(kinds, list) else [kinds]
    is_a = {"string": lambda v: isinstance(v, str), "integer": lambda v: isinstance(v, int) and not isinstance(v, bool),
            "number": lambda v: isinstance(v, int | float) and not isinstance(v, bool), "boolean": lambda v: isinstance(v, bool),
            "null": lambda v: v is None, "array": lambda v: isinstance(v, list), "object": lambda v: isinstance(v, dict)}
    kind = next((k for k in kinds if is_a[k](value)), None)
    if kind is None:
        return [f"{at}: {json.dumps(value)[:80]} isn't {' or '.join(kinds)}"]
    if kind == "array":
        return [p for i, v in enumerate(value) for p in problems(v, schema["items"], f"{at}[{i}]")]
    if kind == "object":
        props = schema.get("properties", {})
        found = [f"{at}: no {k!r}" for k in schema.get("required", []) if k not in value]
        for k, v in value.items():
            if k in props:
                found += problems(v, props[k], f"{at}.{k}")
            elif schema.get("additionalProperties") is False:
                found.append(f"{at}: {k!r} isn't in the contract")
            elif isinstance(schema.get("additionalProperties"), dict):
                found += problems(v, schema["additionalProperties"], f"{at}.{k}")
        return found
    return []


def reply_schema(route: str) -> dict:
    method, path = route.split(" ", 1)
    address = contract.openapi_path(path)[0]
    return OPENAPI["paths"][address][method.lower()]["responses"]["200"]["content"]["application/json"]["schema"]


def covered() -> set[str]:
    return {f"{m.upper()} {'/'.join('{id}' if s.startswith('{') else s for s in p.split('/'))}"
            for p, ops in OPENAPI["paths"].items() for m in ops}


class Replies(DbCase):

    def setUp(self):
        super().setUp()
        empty_immich(self)
        self.addCleanup(setattr, _current, "user", getattr(_current, "user", None))
        self.checked: set[str] = set()

    def check(self, route: str, reply) -> None:
        self.checked.add(route)
        found = problems(json.loads(json.dumps(reply, allow_nan=False)), reply_schema(route))
        self.assertEqual(found, [], route)

    def test_every_covered_route_is_checked(self):
        self.test_state()
        self.test_backups()
        self.test_mailboxes()
        self.test_review()
        self.test_ai()
        self.test_people()
        self.test_trips()
        self.test_offline()
        self.test_stats()
        self.test_import()
        self.test_flight_status()
        self.test_lounges()
        self.test_loyalty()
        self.test_reminders()
        self.test_mapkit()
        self.test_mcp_settings()
        self.test_assistant()
        self.test_photos()
        self.test_photo_sources()
        self.test_account()
        self.assertEqual(self.checked, covered(), "check each route the contract covers here")

    def test_offline(self):
        _current.user = {"name": None, "email": None, "local": True}
        self.check("GET /api/offline", offline_api.api_offline(self.c, {}, {}))
        today = date.today()
        seg = trips_api.api_segment_add(self.c, {}, {"kind": "flight", "origin": "AKL", "destination": "LAX",
                                                      "start_local": f"{today:%Y-%m-%d}T22:15", "end_local": f"{today:%Y-%m-%d}T23:50",
                                                      "travelers": [{"name": "DOE/JANE MS"}]})
        self.check("GET /api/driving-routes", driving_routes_api.api_driving_routes_for_trips(self.c, {"trip": [str(seg["trip_id"])]}, {}))
        sample = {"trip_id": seg["trip_id"], "url": "https://snapshot.example/x", "center": {"latitude": 39.74, "longitude": -104.99}, "zoom": 9, "width": 358, "height": 168}
        with mock.patch.object(map_snapshots, "for_trips", return_value=[sample]):
            self.check("GET /api/map-snapshots", map_snapshots_api.api_map_snapshots(self.c, {"trip": [str(seg["trip_id"])], "w": ["358"], "h": ["168"]}, {}))
        box = self.c.execute(insert(Mailbox).values(owner_sub="u8", address="joan@gmail.example", token=secretbox.encrypt("t"), status="connected",
                                                    created=1.0)).lastrowid
        stored_mail.put(self.c, box, "m8", {"subject": "Your itinerary", "sender_domain": "air.example", "received": "2026-02-20", "text": "Hello.",
                                            "html": None, "truncated": False}, 1.0)   # type: ignore[arg-type]
        stored_mail.link(self.c, seg["id"], box, "m8")   # type: ignore[arg-type]
        found = offline_api.api_offline(self.c, {}, {})
        self.assertEqual([m["segment_id"] for m in found["trips"][0]["messages"]], [seg["id"]])
        self.check("GET /api/offline", found)

    def test_state(self):
        _current.user = {"name": None, "email": None, "local": True}
        self.check("GET /api/state", state.api_state(self.c, {}, {}))
        self.check("POST /api/show-costs", state.api_show_costs_save(self.c, {}, {"show_costs": False}))
        _current.user = {"sub": "u1", "name": "Rosa Example", "email": "rosa@example.com"}
        db.set_setting(self.c, sk.LAST_BACKUP, "2026-09-30T07:02:00")
        self.check("GET /api/state", state.api_state(self.c, {}, {}))
        _current.user = None
        self.check("GET /api/state", state.api_state(self.c, {}, {}))

    def test_backups(self):
        self.c.commit()
        with db.session() as conn:
            raw = backup.dump(conn)
        self.check("POST /api/backup/inspect", backups.api_backup_inspect(db.session, {}, raw))
        restored = backups.api_restore(db.session, {}, raw)
        self.assertTrue(restored["ok"])
        self.check("POST /api/restore", restored)

    def test_mailboxes(self):
        _current.user = {"sub": "u1", "name": "Rosa Example", "email": "rosa@example.com"}
        env = {"GOOGLE_CLIENT_ID": "client.example", "GOOGLE_CLIENT_SECRET": "secret"}
        with mock.patch.dict("os.environ", env):
            self.check("GET /api/mailboxes", mailboxes.api_mailboxes(self.c, {}, {}))
            self.check("POST /api/mailboxes/connect", mailboxes.api_mailbox_connect(self.c, {}, {}))
        for status in ("connected", "reconnect", "error"):
            self.c.execute(insert(Mailbox).values(owner_sub="u1", address=f"{status}@gmail.example", token=secretbox.encrypt("t"),
                                                  status=status, last_error=None if status == "connected" else "Said so.",
                                                  last_scan=1790000000.0, created=1.0,
                                                  scan_summary='{"found":3,"read":2,"bookings":1,"review":1,"skipped":1,"capped":false}' if status == "connected" else None))
        reply = mailboxes.api_mailboxes(self.c, {}, {})
        self.assertEqual(reply["mailboxes"][0]["scan_summary"], {"found": 3, "read": 2, "bookings": 1, "review": 1, "skipped": 1, "capped": False, "labels_dropped": 0, "triaged": 0, "total": 0, "not_travel": 0, "followups": 0, "with_facts": 0, "attached": 0, "ai_asked": 0, "dismissed_known": 0, "dismissed_older": 0})
        self.assertIsNone(reply["mailboxes"][1]["scan_summary"])
        self.assertEqual([m["status"] for m in reply["mailboxes"]], ["connected", "reconnect", "error"])
        self.check("GET /api/mailboxes", reply)
        with mock.patch.object(jobs, "scan_now", return_value=True):
            self.check("POST /api/mailboxes/{id}/scan", mailboxes.api_mailbox_scan(self.c, {}, {}, str(reply["mailboxes"][0]["id"])))
            self.check("POST /api/mailboxes/{id}/reread", mailboxes.api_mailbox_reread(self.c, {}, {}, str(reply["mailboxes"][0]["id"])))
            self.check("POST /api/mailboxes/{id}/backfill", mailboxes.api_mailbox_backfill(self.c, {}, {}, str(reply["mailboxes"][0]["id"])))
        self.check("POST /api/mailboxes/{id}/share", mailboxes.api_mailbox_share(self.c, {}, {"share": True}, str(reply["mailboxes"][0]["id"])))
        first = reply["mailboxes"][0]["id"]
        self.c.execute(insert(IgnoredSender).values(mailbox_id=first, domain="example-air.example"))
        self.check("GET /api/mailboxes/{id}/ignored", mailboxes.api_mailbox_ignored(self.c, {}, {}, str(first)))
        review.add(self.c, first, "m1", "example-air.example", "2026-10-01", "incomplete", 1.0, None, "no place")
        self.check("GET /api/mailboxes/{id}/review-glance", mailboxes.api_mailbox_review_glance(self.c, {}, {}, str(first)))
        with mock.patch.object(jobs, "scan_now", return_value=True):
            self.check("POST /api/mailboxes/{id}/unignore", mailboxes.api_mailbox_unignore(self.c, {}, {"domain": "example-air.example"}, str(first)))
        live = [{"id": "Label_1", "name": "Japan 2026", "count": 12}]
        with mock.patch.object(gmail, "labels", return_value=live), mock.patch.object(gmail, "access_token", return_value="t"):
            box = str(reply["mailboxes"][0]["id"])
            self.check("POST /api/mailboxes/{id}/labels", mailboxes.api_mailbox_labels_save(self.c, {}, {"labels": ["Label_1"]}, box))
            self.check("GET /api/mailboxes/{id}/labels", mailboxes.api_mailbox_labels(self.c, {}, {}, box))
        with mock.patch.object(gmail, "_post", return_value={}):
            self.check("DELETE /api/mailboxes/{id}", mailboxes.api_mailbox_disconnect(self.c, {}, {}, str(reply["mailboxes"][0]["id"])))

    def test_review_dismiss_trusts_the_sender_only_when_asked(self):
        _current.user = {"sub": "u1", "name": "Rosa Example", "email": "rosa@example.com"}
        oidc.remember_user(self.c, "u1", "rosa@example.com", "Rosa Example")
        box = self.c.execute(insert(Mailbox).values(owner_sub="u1", address="rosa@gmail.example", token=secretbox.encrypt("t"),
                                                    status="connected", created=1.0)).lastrowid
        me = Viewer(people_domain.person_for_sub(self.c, "u1"))
        for n, domain in enumerate(("once.example", "always.example")):
            review.add(self.c, box, f"t{n}", domain, "2026-01-01", "generic", 1.0)   # type: ignore[arg-type]
        ids = {i["sender_domain"]: str(i["id"]) for i in review_api.api_review(self.c, {}, {})["items"]}
        for domain, query in (("once.example", {}), ("always.example", {"trust": ["1"]})):
            made = trips.add_segment(self.c, me, {"kind": "hotel", "origin": "Seaside Inn", "start_local": "2026-11-21T15:00", "end_local": "2026-11-25T11:00",
                                           "start_zone": "Europe/London", "end_zone": "Europe/London"}, source="email")
            self.c.commit()
            review_api.api_review_dismiss(db.session, {"segment": [str(made["id"])], **query}, {}, ids[domain])
        self.assertFalse(review.trusted(self.c, box, "once.example"))
        self.assertTrue(review.trusted(self.c, box, "always.example"))

    def test_review(self):
        _current.user = {"sub": "u1", "name": "Rosa Example", "email": "rosa@example.com"}
        oidc.remember_user(self.c, "u1", "rosa@example.com", "Rosa Example")
        self.check("GET /api/review", review_api.api_review(self.c, {}, {}))
        box = self.c.execute(insert(Mailbox).values(owner_sub="u1", address="rosa@gmail.example", token=secretbox.encrypt("t"),
                                                    status="connected", created=1.0)).lastrowid
        for n, reason in enumerate(("no_markup", "incomplete", "broken", "generic")):
            review.add(self.c, box, f"m{n}", f"air{n}.example", "2026-10-17" if reason != "generic" else "2026-01-01", reason, 1.0)   # type: ignore[arg-type]
        review.set_suggestions(self.c, box, "m0", [{"kind": "flight", "origin": "BOS", "destination": "DEN", "start_local": "2026-12-02T07:15",
                                                   "end_local": "2026-12-02T10:05", "flight_number": "EX 204", "cabin": "Economy"},
                                                  {"kind": "flight", "origin": "DEN", "destination": "BOS", "start_local": "2026-12-08T16:20",
                                                   "end_local": "2026-12-08T21:50", "flight_number": "EX 205"}], None)
        review.set_suggestions(self.c, box, "m3", [{"kind": "hotel", "origin": "Seaside Inn", "start_local": "2026-11-21T15:00", "end_local": "2026-11-25T11:00",
                                                   "address": "12 Beach Road, Brighton, UK", "sources": {"origin": "property", "start_local": "check-in"}}], None)
        review.set_suggestions(self.c, box, "m1", [], "The AI didn’t find a booking in this message.")
        me = Viewer(people_domain.person_for_sub(self.c, "u1"))
        trips.add_segment(self.c, me, {"kind": "flight", "origin": "JFK", "destination": "SFO", "start_local": "2026-12-08T08:00",
                                       "end_local": "2026-12-08T11:20", "travelers": [{"person_id": None, "name": "DOE/MIA MISS"}]}, source="email")
        listed = review_api.api_review(self.c, {}, {})
        self.assertEqual((len(listed["items"]), len(listed["who"])), (4, 1))
        self.check("GET /api/review", listed)
        self.check("POST /api/review/who/{id}", review_api.api_review_who(self.c, {}, {"person_id": me.person_id}, str(listed["who"][0]["id"])))
        self.c.commit()
        self.check("POST /api/review/share", review_api.api_review_share(db.session, {}, {"kind": "text", "text": "Hotel in Lisbon"}))
        self.check("POST /api/review/{id}/ignore", review_api.api_review_ignore(self.c, {}, {}, str(listed["items"][0]["id"])))
        self.c.commit()
        stored_mail.put(self.c, box, "m1", {"subject": "Your itinerary", "sender_domain": "air1.example", "received": "2026-10-17", "text": "Hello.",
                                            "html": "<p>Hello.</p>", "truncated": False}, 1.0)
        self.c.commit()
        self.check("GET /api/review/{id}/preview", review_api.api_review_preview(db.session, {}, {}, str(listed["items"][1]["id"])))
        with mock.patch.object(scan, "preview", return_value={"subject": None, "sender_domain": None, "received": None, "text": "Hello.",
                                                                  "html": "<p>Hello.</p>", "truncated": False, "original": True, "images": 0}):
            self.check("GET /api/review/{id}/preview", review_api.api_review_preview(db.session, {}, {}, str(listed["items"][2]["id"])))
        self.c.commit()
        self.check("DELETE /api/review/{id}", review_api.api_review_dismiss(db.session, {}, {}, str(listed["items"][1]["id"])))
        stay = {"kind": "hotel", "origin": "Harbour Hotel", "destination": None, "start_local": "2026-11-21T15:00", "end_local": "2026-11-27T10:00",
                "start_zone": "Europe/London", "end_zone": "Europe/London"}
        pair = [trips.add_segment(self.c, me, stay)["id"] for _ in range(2)]   # type: ignore[index]
        review.add(self.c, box, "m9", "hotel.example", "2026-10-18", "match", 1.0, [({**stay, "confirmation": "H88231", "provider": "Example Hotels"}, pair)])
        held = review_api.api_review(self.c, {}, {})
        self.assertEqual([len(m["candidates"]) for m in held["matches"]], [2])
        self.check("GET /api/review", held)
        self.c.commit()
        self.check("POST /api/review/{id}/match", review_api.api_review_match(db.session, {}, {"entry": 1, "segment_id": pair[0]}, str(held["matches"][0]["item_id"])))
        review.add(self.c, box, "m10", "hotel.example", "2026-10-19", "no_markup", 1.0)
        item = str(next(i["id"] for i in review_api.api_review(self.c, {}, {})["items"] if i["reason"] == "no_markup" and i["received"] == "2026-10-19"))
        same = {**stay, "confirmation": "H88231", "provider": "Example Hotels"}
        found = review_api.api_review_same(self.c, {}, same, item)
        self.assertEqual(found["booking"]["segment_id"], pair[0])   # type: ignore[index]
        self.check("POST /api/review/{id}/same", found)
        self.check("POST /api/review/{id}/same", review_api.api_review_same(self.c, {}, {**same, "confirmation": "OTHER1"}, item))
        self.c.commit()
        self.check("POST /api/review/{id}/attach", review_api.api_review_attach(db.session, {}, same, item))

    def test_ai(self):
        self.check("GET /api/ai", ai_api.api_ai(self.c, {}, {}))
        for env in ({"WAYPOINT_OLLAMA_URL": "http://ollama.example:1234", "WAYPOINT_OLLAMA_MODEL": "llama3"}, {"WAYPOINT_OLLAMA_URL": "not an address"}):
            with self.subTest(env), mock.patch.dict(os.environ, env):
                self.check("GET /api/ai", ai_api.api_ai(self.c, {}, {}))

    def test_people(self):
        self.check("GET /api/people", people.api_people(self.c, {}, {}))
        self.check("POST /api/people", people.api_person_add(self.c, {}, {"display_name": "Mia Doe", "aliases": ["DOE/MIA MISS"]}))
        oidc.remember_user(self.c, "u1", "jane.doe@example.com", "Jane Doe")
        listed = people.api_people(self.c, {}, {})
        self.check("GET /api/people", listed)
        self.assertEqual([p["member"] for p in listed["people"]], [True, False])
        pid = listed["people"][1]["id"]
        self.check("POST /api/people/{id}", people.api_person_edit(self.c, {}, {"display_name": "Mia D.", "legal_name": "Mia Rose Doe"}, str(pid)))
        self.check("DELETE /api/people/{id}", people.api_person_remove(self.c, {}, {}, str(pid)))
        oidc.remember_user(self.c, "u9", "nell@example.com", "Nell Example")
        _current.user = {"sub": "u9", "name": "Nell Example", "email": "nell@example.com"}
        people.api_person_add(self.c, {}, {"display_name": "Nell Example"})
        self.check("GET /api/people/claim-suggestions", people.api_claim_suggestions(self.c, {}, {}))
        found = people.api_claim_suggestions(self.c, {}, {})["guests"]
        self.assertEqual(len(found), 1)
        self.check("POST /api/people/claim-suggestions/dismiss", people.api_claim_dismiss(self.c, {}, {}))
        self.check("POST /api/people/{id}/claim", people.api_person_claim(self.c, {}, {}, str(found[0]["id"])))

    def test_import(self):
        _current.user = {"name": None, "email": None, "local": True}
        csv = (ROOT / "tests/fixtures/flight_import/flighty.csv").read_bytes()
        shown = flight_import_api.api_import_preview(self.c, {}, csv)
        self.assertEqual({r["status"] for r in shown["rows"]}, {"new", "unreadable"})
        self.check("POST /api/import/preview", shown)
        flights = [{k: r[k] for k in ("day", "origin", "destination", "flight_number", "start_local", "end_local")}
                   for r in shown["rows"] if r["status"] == "new"]
        self.check("POST /api/import", flight_import_api.api_import(self.c, {}, {"flights": flights}))

    def test_loyalty(self):
        self.check("GET /api/loyalty", loyalty.api_loyalty(self.c, {}, {}))
        who = people.api_person_add(self.c, {}, {"display_name": "Mia Doe"})["id"]
        body = {"person_id": who, "kind": "airline", "program": "American AAdvantage", "number": "DEMO1234567"}
        added = loyalty.api_loyalty_add(self.c, {}, body)
        self.check("POST /api/loyalty", added)
        self.check("GET /api/loyalty", loyalty.api_loyalty(self.c, {}, {}))
        self.c.orm.add(LoyaltyId(person_id=who, kind="airline", program="American AAdvantage", number=secretbox.encrypt("DEMO7654321") or ""))
        self.c.orm.flush()
        self.assertEqual(len(loyalty.api_loyalty(self.c, {}, {})["conflicts"]), 1)
        self.check("GET /api/loyalty", loyalty.api_loyalty(self.c, {}, {}))
        self.check("POST /api/loyalty/{id}", loyalty.api_loyalty_edit(self.c, {}, {**body, "number": None}, str(added["id"])))
        self.check("POST /api/loyalty/{id}/reveal", loyalty.api_loyalty_reveal(self.c, {}, {}, str(added["id"])))
        self.check("DELETE /api/loyalty/{id}", loyalty.api_loyalty_remove(self.c, {}, {}, str(added["id"])))


    def test_reminders(self):
        from tests.test_reminders import subscription
        _current.user = {"name": None, "email": None, "local": True}
        self.check("GET /api/reminders", reminders_api.api_reminders(self.c, {}, {}))
        self.check("POST /api/reminders", reminders_api.api_reminders_set(self.c, {}, {"check_in": False, "day_of": True, "lounge": False}))
        endpoint, p256dh, auth = subscription()
        added = reminders_api.api_device_add(self.c, {}, {"endpoint": endpoint, "p256dh": p256dh, "auth": auth})
        self.check("POST /api/reminders/devices", added)
        self.check("POST /api/feed", reminders_api.api_feed_make(self.c, {}, {}))
        self.check("GET /api/reminders", reminders_api.api_reminders(self.c, {}, {}))
        self.check("DELETE /api/reminders/devices/{id}", reminders_api.api_device_remove(self.c, {}, {}, str(added["id"])))
        self.check("DELETE /api/feed", reminders_api.api_feed_off(self.c, {}, {}))
        with mock.patch.object(ntfy, "send"):
            self.check("POST /api/reminders/ntfy", reminders_api.api_ntfy_save(self.c, {}, {"server": "http://ntfy.lan", "topic": "made-up-topic", "details": True, "token": "tk_madeup"}))
        self.check("GET /api/reminders", reminders_api.api_reminders(self.c, {}, {}))
        self.check("DELETE /api/reminders/ntfy", reminders_api.api_ntfy_off(self.c, {}, {}))
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        key_path = os.path.join(folder.name, "AuthKey.p8")
        with open(key_path, "wb") as f:
            f.write(ec.generate_private_key(ec.SECP256R1()).private_bytes(
                serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
        env = {"WAYPOINT_APNS_KEY_FILE": key_path, "WAYPOINT_APNS_KEY_ID": "ABC123DEFG", "WAYPOINT_APNS_TEAM_ID": "TEAM123456", "WAYPOINT_APNS_TOPIC": "com.example.waypoint"}
        with mock.patch.dict(os.environ, env):
            phone = reminders_api.api_app_device_add(self.c, {}, {"token": "ab12" * 16, "environment": "production"})
            self.check("POST /api/reminders/app/devices", phone)
            self.check("GET /api/reminders/app", reminders_api.api_app_push(self.c, {}, {}))
            self.check("DELETE /api/reminders/app/devices/{id}", reminders_api.api_app_device_remove(self.c, {}, {}, str(phone["id"])))

    def test_mapkit(self):
        from waypoint.server.api import mapkit as mapkit_api
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        key_path = os.path.join(folder.name, "AuthKey.p8")
        with open(key_path, "wb") as f:
            f.write(ec.generate_private_key(ec.SECP256R1()).private_bytes(
                serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
        env = {"WAYPOINT_MAPKIT_KEY_FILE": key_path, "WAYPOINT_MAPKIT_KEY_ID": "ABC123DEFG", "WAYPOINT_MAPKIT_TEAM_ID": "TEAM123456", "WAYPOINT_PUBLIC_URL": "https://waypoint.example.test"}
        with mock.patch.dict(os.environ, env):
            self.check("GET /api/mapkit/token", mapkit_api.api_mapkit_token(self.c, {}, {}))
            self.assertTrue(mapkit_api.api_mapkit_token(self.c, {}, {})["enabled"])
        with mock.patch.dict(os.environ, {"WAYPOINT_MAPKIT_ENABLED": "off"}):
            self.assertEqual(mapkit_api.api_mapkit_token(self.c, {}, {}), {"enabled": False})

    def test_mcp_settings(self):
        _current.host = "localhost:8765"
        self.check("GET /api/mcp-settings", mcp_api.api_mcp_settings(self.c, {}, {}))
        self.check("POST /api/mcp-settings/writes", mcp_api.api_mcp_writes(self.c, {}, {"allow": True}))
        client = mcp_oauth.register(self.c, {"client_name": "Claude", "redirect_uris": ["http://127.0.0.1:1/cb"]})
        mcp_oauth.approve(self.c, {"client_id": client["client_id"], "redirect_uri": "http://127.0.0.1:1/cb", "code_challenge": "c" * 43,
                                   "resource": "http://localhost:8765/mcp"}, frozenset({"read", "write"}), None, "ana@example.com")
        grant = self.c.execute(select(OAuthGrant.id)).scalar()
        self.c.execute(insert(OAuthToken).values(token_hash="h" * 64, kind="access", grant_id=grant, created=1.0, expires=9e12))
        listed = mcp_api.api_mcp_settings(self.c, {}, {})
        self.assertEqual(len(listed["connections"]), 1)
        self.check("GET /api/mcp-settings", listed)
        self.check("POST /api/mcp-settings/connections/{id}/mail", mcp_api.api_mcp_mail(self.c, {}, {"allow": True}, str(grant)))
        self.check("GET /api/mcp-settings", mcp_api.api_mcp_settings(self.c, {}, {}))
        self.check("DELETE /api/mcp-settings/connections/{id}", mcp_api.api_mcp_revoke(self.c, {}, {}, str(grant)))

    def test_assistant(self):
        _current.user = {"sub": "u2", "name": "Ana Example", "email": "ana@example.com"}
        oidc.remember_user(self.c, "u2", "ana@example.com", "Ana Example")
        box = self.c.execute(insert(Mailbox).values(owner_sub="u2", address="ana@gmail.example", token=secretbox.encrypt("t"),
                                                    status="connected", created=1.0)).lastrowid
        me = Viewer(people_domain.person_for_sub(self.c, "u2"))
        stay = {"kind": "hotel", "origin": "Harbour Hotel", "destination": None, "start_local": "2026-11-21T15:00", "end_local": "2026-11-27T10:00",
                "start_zone": "Europe/London", "end_zone": "Europe/London"}
        seg = trips.add_segment(self.c, me, stay)
        assert seg is not None
        review.add(self.c, box, "a1", "hotel.example", "2026-10-18", "match", 1.0, [({**stay, "confirmation": "H88231", "provider": "Example Hotels"}, [seg["id"]])])
        review.add(self.c, box, "a2", "inn.example", "2026-10-17", "generic", 1.0)
        review.set_suggestions(self.c, box, "a2", [{"kind": "hotel", "origin": "Seaside Inn", "start_local": "2026-12-21T15:00", "end_local": "2026-12-25T11:00",
                                                  "start_zone": "America/New_York", "address": "12 Beach Road", "sources": {"origin": "property"}}], None)
        review.add(self.c, box, "a3", "air.example", "2026-10-16", "broken", 1.0)
        review.add(self.c, box, "a4", "tour.example", "2026-10-15", "broken", 1.0)
        for message in ("a1", "a2", "a3"):
            stored_mail.put(self.c, box, message, {"subject": "Your itinerary", "sender_domain": "air.example", "received": "2026-10-17",
                                                   "text": "Hello.", "html": None, "truncated": False, "original": False, "images": 0}, 1.0)
        listed = assistant_api.api_assistant_review(self.c, {}, {})
        self.assertEqual(len(listed["items"]), 4)
        self.check("GET /api/assistant/review", listed)
        self.check("GET /api/assistant/review", assistant_api.api_assistant_review(self.c, {"limit": ["2"], "has_match": ["false"], "since": ["2026-01-01"]}, {}))
        ids = {i["reason"]: i["id"] for i in listed["items"]}
        for reason in ("match", "generic", "broken"):
            self.check("GET /api/assistant/review/{id}", assistant_api.api_assistant_review_item(self.c, {}, {}, str(ids[reason])))
        self.check("GET /api/assistant/review/{id}/email", assistant_api.api_assistant_review_email(self.c, {}, {}, str(ids["match"])))
        self.c.commit()
        self.check("POST /api/assistant/review/{id}/match", assistant_api.api_assistant_review_match(db.session, {}, {"segment_id": seg["id"]}, str(ids["match"])))
        self.c.commit()
        self.check("POST /api/assistant/review/{id}/create", assistant_api.api_assistant_review_create(
            db.session, {}, {"details": {"room": "204"}}, str(ids["generic"])))
        stored_mail.link(self.c, seg["id"], box, "a3")
        self.check("GET /api/assistant/segments/{id}/email", assistant_api.api_assistant_segment_emails(self.c, {}, {}, str(seg["id"])))
        self.check("POST /api/assistant/review/{id}/dismiss", assistant_api.api_assistant_review_dismiss(self.c, {}, {"reason": "other", "note": "x"}, str(ids["broken"])))

    def test_trips(self):
        _current.user = {"name": None, "email": None, "local": True}
        self.check("GET /api/trips", trips_api.api_trips(self.c, {}, {}))
        made = trips_api.api_trip_add(self.c, {}, {"name": "Cabin weekend"})
        self.check("POST /api/trips", made)
        seg = trips_api.api_segment_add(self.c, {}, {"kind": "flight", "origin": "AKL", "destination": "LAX",
                                                      "start_local": "2026-03-01T22:15", "end_local": "2026-03-01T15:10",
                                                      "details": {"seat": "34K"}, "travelers": [{"name": "DOE/JANE MS"}]})
        self.check("POST /api/segments", seg)
        self.check("GET /api/segments/{id}", trips_api.api_segment(self.c, {}, {}, str(seg["id"])))
        self.check("GET /api/trips/{id}/places", trips_api.api_trip_places(self.c, {}, {}, str(seg["trip_id"])))
        self.check("GET /api/trips/{id}/summary", trips_api.api_trip_summary(self.c, {}, {}, str(seg["trip_id"])))
        self.check("GET /api/trip-summaries", trips_api.api_trip_summaries(self.c, {"trip": [str(seg["trip_id"])]}, {}))
        first, second = trips_api.api_trip_places(self.c, {}, {}, str(seg["trip_id"]))["airports"][:2]
        start, end = ({"latitude": p["latitude"], "longitude": p["longitude"]} for p in (first, second))
        self.check("PUT /api/trips/{id}/driving-routes", driving_routes_api.api_driving_route_store(
            self.c, {}, {"start": start, "end": end, "path": [[start["latitude"], start["longitude"]], [end["latitude"], end["longitude"]]]}, str(seg["trip_id"])))
        self.check("GET /api/trips/{id}/driving-routes", driving_routes_api.api_driving_routes(
            self.c, {"drive": [f"{start['latitude']},{start['longitude']},{end['latitude']},{end['longitude']}"]}, {}, str(seg["trip_id"])))
        box = self.c.execute(insert(Mailbox).values(owner_sub="u9", address="jane@gmail.example", token=secretbox.encrypt("t"), status="connected",
                                                    created=1.0)).lastrowid
        stored_mail.put(self.c, box, "m9", {"subject": "Your itinerary", "sender_domain": "air.example", "received": "2026-02-20", "text": "Hello.",
                                            "html": None, "truncated": False}, 1.0)   # type: ignore[arg-type]
        stored_mail.link(self.c, seg["id"], box, "m9")   # type: ignore[arg-type]
        self.check("GET /api/segments/{id}/emails", trips_api.api_segment_emails(self.c, {}, {}, str(seg["id"])))
        lot = trips_api.api_segment_add(self.c, {}, {"kind": "parking", "origin": "Lot", "start_local": "2026-03-01T05:00", "end_local": "2026-03-02T05:00", "start_zone": "America/New_York"})
        stored_mail.put(self.c, box, "m10", {"subject": "Parking", "sender_domain": "air.example", "received": "2026-02-20", "text": "Hello.",
                                             "html": None, "truncated": False}, 2.0, [{"type": "image/png", "data": png(290, 290)}])   # type: ignore[arg-type]
        stored_mail.link(self.c, lot["id"], box, "m10")   # type: ignore[arg-type]
        self.check("POST /api/segments/{id}/code", trips_api.api_segment_code_choose(self.c, {}, {"email": 0, "image": 0}, str(lot["id"])))
        self.check("POST /api/segments/{id}", trips_api.api_segment_edit(self.c, {}, {"status": "changed"}, str(seg["id"])))
        self.check("GET /api/trips", trips_api.api_trips(self.c, {}, {}))
        self.check("GET /api/trips/{id}", trips_api.api_trip(self.c, {}, {}, str(seg["trip_id"])))
        self.check("POST /api/trips/{id}", trips_api.api_trip_edit(self.c, {}, {"notes": "Skates"}, str(made["id"])))
        self.check("POST /api/trips/{id}/emails/clear", trips_api.api_trip_emails_clear(self.c, {}, {}, str(seg["trip_id"])))
        self.check("POST /api/trips/{id}/merge", trips_api.api_trip_merge(self.c, {}, {"merge": seg["trip_id"]}, str(made["id"])))
        other = trips_api.api_segment_add(self.c, {}, {"kind": "hotel", "origin": "Harbour Hotel", "start_zone": "Europe/London",
                                                        "end_zone": "Europe/London", "start_local": "2026-06-02T15:00",
                                                        "end_local": "2026-06-08T10:00", "trip_id": made["id"]})
        self.check("POST /api/trips/{id}/split", trips_api.api_trip_split(self.c, {}, {"segment_ids": [other["id"]]}, str(made["id"])))
        for key, value in ((sk.AI_OLLAMA_URL, "http://ollama.example:1234"), (sk.AI_OLLAMA_MODEL, "llama3")):
            db.set_setting(self.c, key, value)
        self.c.commit()
        with mock.patch.object(trips_api.ai, "destination", return_value="Colorado & Texas"):
            self.check("POST /api/trips/{id}/destination/suggest", trips_api.api_trip_destination_suggest(db.session, {}, {}, str(made["id"])))
        self.check("POST /api/segments/{id}/move", trips_api.api_segment_move(self.c, {}, {"trip_id": made["id"]}, str(other["id"])))
        self.check("DELETE /api/segments/{id}", trips_api.api_segment_remove(self.c, {}, {}, str(other["id"])))
        self.check("DELETE /api/trips/{id}", trips_api.api_trip_remove(self.c, {}, {}, str(made["id"])))
        self.check("GET /api/airports/{id}", trips_api.api_airport(self.c, {}, {}, "AKL"))
        self.check("GET /api/airports", trips_api.api_airport_search(self.c, {"q": ["auckland"]}, {}))

    def test_two_flights_on_one_booking_are_separate_segments_with_no_journey(self):
        _current.user = {"name": None, "email": None, "local": True}
        leg = {"kind": "flight", "provider": "Aurora Air", "confirmation": "QZXW74", "start_zone": None}
        first = trips_api.api_segment_add(self.c, {}, {**leg, "origin": "BOS", "destination": "JFK", "start_local": "2026-03-09T06:10",
                                                       "end_local": "2026-03-09T07:28", "details": {"flight_number": "AU1402"}}, )
        second = trips_api.api_segment_add(self.c, {}, {**leg, "origin": "JFK", "destination": "LIS", "start_local": "2026-03-09T09:40",
                                                        "end_local": "2026-03-09T21:15", "details": {"flight_number": "AU212"},
                                                        "trip_id": first["trip_id"]})
        self.check("GET /api/segments/{id}", trips_api.api_segment(self.c, {}, {}, str(second["id"])))
        self.assertNotIn("journey", trips_api.api_segment(self.c, {}, {}, str(second["id"])))
        trip = trips_api.api_trip(self.c, {}, {}, str(first["trip_id"]))
        self.check("GET /api/trips/{id}", trip)
        self.assertEqual([s["id"] for s in trip["segments"]], [first["id"], second["id"]])
        self.assertTrue(all("journey" not in s for s in trip["segments"]))
        self.assertNotIn("journey", OPENAPI["components"]["schemas"]["Segment"]["properties"])
        self.assertNotIn("Journey", OPENAPI["components"]["schemas"])

    def test_photos(self):
        _current.user = {"sub": "u7", "name": "Ana Example", "email": "ana7@example.com"}
        oidc.remember_user(self.c, "u7", "ana7@example.com", "Ana Example")
        me = people_domain.person_for_sub(self.c, "u7")
        assert me is not None
        seg = trips_api.api_segment_add(self.c, {}, {"kind": "flight", "origin": "JFK", "destination": "LHR", "start_local": "2026-06-01T19:00",
                                                      "end_local": "2026-06-02T07:10", "travelers": [{"person_id": me}]})
        source = PhotoSource(person_id=me, owner_sub="u7", url="https://photos.example", immich_user_id="u", api_key=secretbox.encrypt("k") or "", status="ok", created=1.0)
        self.c.orm.add(source)
        self.c.orm.flush()
        placed = Photo(source_id=source.id, asset_id="a1", asset_updated="2026-06-02T00:00:00Z", kind="image", taken_utc="2026-06-02T09:00:00+00:00",
                       taken_local="2026-06-02T10:00", taken_offset=None, latitude=51.5, longitude=-0.12, location_source="exif", state=None, country=None,
                       trip_id=seg["trip_id"], segment_id=seg["id"], match="place", distance_km=23.0, decided_by=None, seen=1.0)
        torn = Photo(source_id=source.id, asset_id="a2", asset_updated="2026-06-02T00:00:00Z", kind="video", taken_utc="2026-06-02T10:00:00+00:00",
                     taken_local="2026-06-02T11:00", taken_offset=60, latitude=None, longitude=None, location_source=None, state=None, country=None,
                     trip_id=None, segment_id=None, match="ambiguous", distance_km=None, decided_by=None, seen=1.0)
        self.c.orm.add_all([placed, torn, PhotoGrant(person_id=me, trip_id=seg["trip_id"], scope="trip", revoked=None, changed=1.0, granted_by="u7")])
        self.c.orm.flush()
        trip = str(seg["trip_id"])
        self.check("GET /api/trips/{id}/photos", photos_api.api_trip_photos(self.c, {}, {}, trip))
        self.check("GET /api/photos/review", photos_api.api_photo_review(self.c, {}, {}))
        self.check("GET /api/photos/trip-covers", photos_api.api_photo_trip_covers(self.c, {}, {}))
        placed_now = photos_api.api_photo_decide(self.c, {}, {"trip_id": seg["trip_id"]}, str(torn.id))
        self.check("POST /api/photos/{id}", placed_now)
        self.check("POST /api/photos/{id}/undo", photos_api.api_photo_undo(self.c, {}, {"trip_id": seg["trip_id"], "decided_at": placed_now["decided_at"]}, str(torn.id)))
        self.check("GET /api/trips/{id}/photos", photos_api.api_trip_photos(self.c, {}, {}, trip))
        self.check("GET /api/photos/review", photos_api.api_photo_review(self.c, {}, {}))
        self.check("GET /api/trips/{id}/photo-sharing", photos_api.api_photo_sharing(self.c, {}, {}, trip))
        self.check("POST /api/trips/{id}/photo-exclusions", photos_api.api_photo_exclude(self.c, {}, {"photo_ids": [placed.id]}, trip))
        self.check("DELETE /api/trips/{id}/photo-exclusions/{id}", photos_api.api_photo_put_back(self.c, {}, {}, trip, str(placed.id)))
        self.check("POST /api/trips/{id}/photo-sharing", photos_api.api_photo_sharing_set(self.c, {}, {"scope": "only_me"}, trip))
        self.check("DELETE /api/trips/{id}/photo-sharing", photos_api.api_photo_sharing_stop(self.c, {}, {}, trip))
        self.check("POST /api/trips/{id}/photo-sharing", photos_api.api_photo_sharing_set(self.c, {}, {"declined": True}, trip))
        self.check("GET /api/photo-grants", photos_api.api_photo_grants(self.c, {}, {}))
        seen = photos_api.api_photo_sharing(self.c, {}, {}, trip)
        token = next(g["count_token"] for g in photos_api.api_photo_grants(self.c, {}, {})["people"] if g["person_id"] == me)
        self.check("POST /api/photo-sharing-prefs/{id}", photos_api.api_photo_prefs_set(self.c, {}, {"default_scope": "trip", "share_all": True, "windows": {trip: seen["window"]},
                                                                                                    "audiences": {trip: seen["audience"]}, "sources": seen["sources"],
                                                                                                    "count_token": token}, str(me)))
        self.check("GET /api/photo-grants", photos_api.api_photo_grants(self.c, {}, {}))

    def test_photo_sources(self):
        _current.user = {"sub": "u7", "name": "Ana Example", "email": "ana7@example.com"}
        oidc.remember_user(self.c, "u7", "ana7@example.com", "Ana Example")
        account = immich.Account(user_id="immich-u7", name="Ana Example", email=None)
        with mock.patch.object(immich, "ping", return_value=account):
            self.check("POST /api/photo-sources/test", photos_api.api_photo_source_test_new(self.c, {}, {"url": "https://photos.example:2283", "key": "k-7"}))
            made = photos_api.api_photo_source_add(self.c, {}, {"url": "https://photos.example:2283", "key": "k-7", "label": "Ana’s library"})
            self.check("POST /api/photo-sources", made)
            self.check("POST /api/photo-sources/{id}/test", photos_api.api_photo_source_test(self.c, {}, {}, str(made["id"])))
            self.check("POST /api/photo-sources/{id}/test", photos_api.api_photo_source_test(self.c, {}, {"key": "k-8"}, str(made["id"])))
            self.check("POST /api/photo-sources/{id}", photos_api.api_photo_source_edit(self.c, {}, {"key": "k-8", "label": None, "paused": True}, str(made["id"])))
        self.check("GET /api/photo-sources", photos_api.api_photo_sources(self.c, {}, {}))
        empty = immich.Page(assets=(), next_page=None)
        with mock.patch.object(immich, "search", return_value=empty):
            self.check("GET /api/photo-sources/{id}/resume", photos_api.api_photo_source_resume(self.c, {}, {}, str(made["id"])))
        self.check("POST /api/photo-sources/{id}/sync", photos_api.api_photo_source_sync(self.c, {}, {}, str(made["id"])))
        self.check("DELETE /api/photo-sources/{id}", photos_api.api_photo_source_remove(self.c, {}, {}, str(made["id"])))

    def test_account(self):
        self.addCleanup(setattr, _current, "signed_out", getattr(_current, "signed_out", False))
        for sub, name in (("u8", "Cam Example"), ("u9", "Dee Example")):
            oidc.remember_user(self.c, sub, f"{sub}@example.com", name)
        _current.user = {"sub": "u8", "name": "Cam Example", "email": "u8@example.com"}
        me = people_domain.person_for_sub(self.c, "u8")
        trips.add_segment(self.c, Viewer(me), {"kind": "hotel", "provider": "Example Inn", "start_local": "2026-10-01T15:00", "end_local": "2026-10-02T11:00",
                                               "start_zone": "America/New_York", "end_zone": "America/New_York", "travelers": [{"person_id": me}]})
        self.c.commit()
        seen = account_api.api_account_deletion(self.c, {}, {})
        self.assertEqual(len(seen["deleted_trips"]), 1)
        self.check("GET /api/account/deletion", seen)
        self.c.commit()
        self.check("POST /api/account/deletion", account_api.api_account_delete(self.c, {}, {"confirm": True, "snapshot": seen["snapshot"]}))

    def test_stats(self):
        _current.user = {"name": None, "email": None, "local": True}
        trips_api.api_segment_add(self.c, {}, {"kind": "flight", "origin": "JFK", "destination": "LHR",
                                                "start_local": "2026-06-01T19:00", "end_local": "2026-06-02T07:10",
                                                "details": {"flight_number": "BA 112", "seat": "12A", "cabin": "Business"}})
        trips_api.api_segment_add(self.c, {}, {"kind": "hotel", "origin": "Harbour Hotel", "destination": "London",
                                                "provider": "Example Hotels", "start_zone": "Europe/London",
                                                "end_zone": "Europe/London", "start_local": "2026-06-02T15:00",
                                                "end_local": "2026-06-08T10:00"})
        self.check("GET /api/stats", stats_api.api_stats(self.c, {}, {}))
        self.check("GET /api/stats", stats_api.api_stats(self.c, {"person": ["all"], "year": ["2026"]}, {}))
        self.check("GET /api/distance-unit", stats_api.api_distance_unit(self.c, {}, {}))
        self.check("POST /api/distance-unit", stats_api.api_distance_unit_save(self.c, {}, {"distance_unit": "km"}))
        self.check("GET /api/home", home_api.api_home(self.c, {}, {}))
        self.check("POST /api/home", home_api.api_home_save(self.c, {}, {"city": "Springfield", "state": "IL", "zip": "62701", "country": "US"}))
        self.check("GET /api/home", home_api.api_home(self.c, {}, {}))
        self.check("DELETE /api/home", home_api.api_home_clear(self.c, {}, {}))

    def test_lounges(self):
        _current.user = {"name": None, "email": None, "local": True}
        self.check("GET /api/lounge-settings", lounges_api.api_lounge_settings(self.c, {}, {}))
        self.check("POST /api/lounge-settings", lounges_api.api_lounge_settings_save(self.c, {}, {"networks": ["Priority Pass"]}))
        with mock.patch.dict(os.environ, {"WAYPOINT_SEARXNG_URL": "not an address"}):
            self.check("GET /api/lounge-settings", lounges_api.api_lounge_settings(self.c, {}, {}))
        with mock.patch.object(lounges_api.lounges, "ready", return_value=(object(), "k")), mock.patch.object(jobs, "refresh_lounges_now", return_value=True):
            self.check("POST /api/lounges/refresh", lounges_api.api_lounges_refresh(self.c, {}, {}))
        seg = trips_api.api_segment_add(self.c, {}, {"kind": "flight", "origin": "AKL", "destination": "LAX",
                                                      "start_local": "2026-03-01T22:15", "end_local": "2026-03-01T15:10", "travelers": [{"name": "DOE/JANE MS"}]})
        self.check("GET /api/segments/{id}/lounges", lounges_api.api_segment_lounges(self.c, {}, {}, str(seg["id"])))
        db.set_setting(self.c, sk.AI_OLLAMA_URL, "http://ollama.home.example")
        db.set_setting(self.c, sk.AI_OLLAMA_MODEL, "llama3.1")
        db.set_setting(self.c, sk.LOUNGES_SEARXNG_URL, "http://searxng.home.example:8080")
        lounge = {"name": "Koru Lounge", "terminal": "I", "side": "airside", "location": None, "gates": ["1", "2"], "networks": ["Priority Pass"], "hours": None}
        self.c.orm.add(AirportLounges(iata="AKL", fetched_at=1.0, attempted_at=1.0, failed=False, sources='["https://example.com/akl"]', lounges=json.dumps([lounge])))
        self.c.commit()
        found = lounges_api.api_segment_lounges(self.c, {}, {}, str(seg["id"]))
        self.assertTrue(found["enabled"])
        self.check("GET /api/segments/{id}/lounges", found)
        self.check("POST /api/lounges/corrections", lounges_api.api_lounge_correct(
            self.c, {}, {"iata": "AKL", "name": "Koru Lounge", "terminal": "I", "networks": ["Amex Centurion"]}))

    def test_flight_status(self):
        _current.user = {"name": None, "email": None, "local": True}
        db.set_setting(self.c, sk.AERODATABOX_KEY, "test-key-12345678")
        self.check("GET /api/flight-status", flightstatus_api.api_flight_statuses(self.c, {}, {}))
        seg = trips_api.api_segment_add(self.c, {}, {"kind": "flight", "origin": "JFK", "destination": "LHR",
                                                      "start_local": "2026-11-20T19:00", "end_local": "2026-11-21T07:10",
                                                      "details": {"flight_number": "EX 101"}})
        found = flight_service.Status(state="delayed", origin="JFK", destination="LHR", dep_scheduled="2026-11-20T19:00",
                                      dep_estimated="2026-11-20T19:50", dep_gate="B24", arr_scheduled="2026-11-21T07:10")
        with mock.patch.object(flight_service, "fetch", return_value=found):
            refreshed = flightstatus_api.api_flight_status_refresh(self.c, {}, {}, str(seg["id"]))
        self.assertEqual([s["state"] for s in refreshed["statuses"]], ["delayed"])
        self.check("POST /api/flight-status/{id}", refreshed)
        with mock.patch.object(flightstatus_domain, "arrived", return_value=True):
            self.check("POST /api/flight-status/{id}/arrived", flightstatus_api.api_flight_arrived(self.c, {}, {}, str(seg["id"])))
        self.check("GET /api/flight-status", flightstatus_api.api_flight_statuses(self.c, {}, {}))
        self.check("GET /api/airport-delays", airportdelays_api.api_airport_delays(self.c, {}, {}))
        delays = [airportdelays_domain._out(delay) for delay in (faa.Delay("JFK", "ground_stop", "thunderstorms", until="9:45 pm EST"),
                                                                 faa.Delay("JFK", "departures", shortest=16, longest=30, trend="worse"))]
        listed = {"flights": [{"segment_id": seg["id"], "as_of": "2026-11-20T20:05:12+00:00", "delays": delays}]}
        with mock.patch.object(airportdelays_domain, "overview", return_value=listed):
            self.check("GET /api/airport-delays", airportdelays_api.api_airport_delays(self.c, {}, {}))
        db.set_setting(self.c, sk.FLIGHT_STATUS_PAUSED, '{"until": 4102444800, "reason": "rate"}')
        paused = flightstatus_api.api_flight_statuses(self.c, {}, {})
        self.assertEqual(paused["paused"]["reason"], "rate")   # type: ignore[index]
        self.check("GET /api/flight-status", paused)
        self.check("GET /api/flightaware-settings", flightstatus_api.api_flightaware(self.c, {}, {}))
        self.check("POST /api/flightaware-settings", flightstatus_api.api_flightaware_save(self.c, {}, {"limit": 50}))
        self.check("GET /api/aerodatabox-settings", flightstatus_api.api_aerodatabox(self.c, {}, {}))
        self.check("POST /api/aerodatabox-settings", flightstatus_api.api_aerodatabox_save(self.c, {}, {"limit": 60}))


class Mismatches(unittest.TestCase):

    def test_a_renamed_field_a_wrong_type_and_a_missing_one(self):
        st = {"version": "dev", "database": "postgres", "user": {"name": None, "email": None, "local": True},
              "last_backup": None, "review_count": 0, "person_id": None, "ai": False, "show_costs": True}
        schema = reply_schema("GET /api/state")
        self.assertEqual(problems(st, schema), [])
        renamed = {("backed_up" if k == "last_backup" else k): v for k, v in st.items()}
        self.assertEqual(problems(renamed, schema), ["reply: no 'last_backup'", "reply: 'backed_up' isn't in the contract"])
        self.assertEqual(problems({**st, "version": 3}, schema), ["reply.version: 3 isn't string"])
        self.assertEqual(problems({**st, "database": "mysql"}, schema), ["reply.database: 'mysql' isn't one of ['postgres']"])
        self.assertEqual(problems({**st, "user": {"name": None, "email": None, "local": "yes"}}, schema),
                         ['reply.user.local: "yes" isn\'t boolean'])
        self.assertEqual(problems({**st, "last_backup": 5}, schema), ["reply.last_backup: 5 isn't string or null"])


class Generated(unittest.TestCase):
    def test_only_routes_typed_with_the_contract_s_types_are_covered(self):
        self.assertEqual(covered(), {"GET /api/account/deletion", "POST /api/account/deletion", "GET /api/state", "POST /api/show-costs", "POST /api/backup/inspect", "POST /api/restore", "GET /api/mailboxes",
                                     "POST /api/mailboxes/connect", "DELETE /api/mailboxes/{id}", "POST /api/mailboxes/{id}/scan", "GET /api/mailboxes/{id}/labels", "POST /api/mailboxes/{id}/labels", "GET /api/mailboxes/{id}/ignored", "GET /api/mailboxes/{id}/review-glance", "POST /api/mailboxes/{id}/unignore",
                                     "POST /api/mailboxes/{id}/reread", "POST /api/mailboxes/{id}/backfill", "POST /api/mailboxes/{id}/share",
                                     "GET /api/ai",
                                     "GET /api/review", "POST /api/review/share", "POST /api/review/who/{id}", "POST /api/review/{id}/ignore", "POST /api/review/{id}/match", "DELETE /api/review/{id}",
                                     "GET /api/review/{id}/preview", "POST /api/review/{id}/same", "POST /api/review/{id}/attach",
                                     "GET /api/people", "POST /api/people",
                                     "POST /api/people/{id}", "DELETE /api/people/{id}", "POST /api/people/{id}/claim",
                                     "GET /api/people/claim-suggestions", "POST /api/people/claim-suggestions/dismiss",
                                     "GET /api/trips", "POST /api/trips", "GET /api/trips/{id}", "POST /api/trips/{id}",
                                     "DELETE /api/trips/{id}", "POST /api/trips/{id}/emails/clear", "POST /api/trips/{id}/merge", "POST /api/trips/{id}/split", "POST /api/trips/{id}/destination/suggest",
                                     "POST /api/segments", "GET /api/segments/{id}", "POST /api/segments/{id}", "POST /api/segments/{id}/code",
                                     "DELETE /api/segments/{id}", "POST /api/segments/{id}/move", "GET /api/segments/{id}/emails", "GET /api/segments/{id}/lounges", "GET /api/flightaware-settings", "POST /api/flightaware-settings", "GET /api/aerodatabox-settings", "POST /api/aerodatabox-settings", "GET /api/lounge-settings", "POST /api/lounge-settings", "POST /api/lounges/corrections", "POST /api/lounges/refresh", "GET /api/airports", "GET /api/airports/{id}", "GET /api/trips/{id}/places", "GET /api/trips/{id}/driving-routes", "PUT /api/trips/{id}/driving-routes", "GET /api/driving-routes", "GET /api/map-snapshots", "GET /api/trips/{id}/summary", "GET /api/trip-summaries", "GET /api/offline",
                                     "POST /api/import/preview", "POST /api/import",
                                     "GET /api/stats", "GET /api/distance-unit", "POST /api/distance-unit", "GET /api/home", "POST /api/home", "DELETE /api/home", "GET /api/flight-status", "POST /api/flight-status/{id}", "POST /api/flight-status/{id}/arrived", "GET /api/airport-delays",
                                     "GET /api/loyalty", "POST /api/loyalty", "POST /api/loyalty/{id}", "DELETE /api/loyalty/{id}",
                                     "POST /api/loyalty/{id}/reveal",
                                     "GET /api/reminders", "POST /api/reminders", "POST /api/reminders/devices",
                                     "DELETE /api/reminders/devices/{id}", "POST /api/feed", "DELETE /api/feed",
                                     "GET /api/reminders/app", "POST /api/reminders/app/devices", "DELETE /api/reminders/app/devices/{id}", "POST /api/reminders/ntfy", "DELETE /api/reminders/ntfy", "GET /api/mapkit/token",
                                     "GET /api/mcp-settings", "POST /api/mcp-settings/writes", "POST /api/mcp-settings/connections/{id}/mail",
                                     "DELETE /api/mcp-settings/connections/{id}",
                                     "GET /api/assistant/review", "GET /api/assistant/review/{id}", "GET /api/assistant/review/{id}/email",
                                     "POST /api/assistant/review/{id}/match", "POST /api/assistant/review/{id}/create",
                                     "POST /api/assistant/review/{id}/dismiss", "GET /api/assistant/segments/{id}/email",
                                     "GET /api/trips/{id}/photos", "GET /api/photos/review", "GET /api/photos/trip-covers", "POST /api/photos/{id}", "POST /api/photos/{id}/undo",
                                     "GET /api/photo-sources", "POST /api/photo-sources", "POST /api/photo-sources/test", "POST /api/photo-sources/{id}",
                                     "DELETE /api/photo-sources/{id}", "POST /api/photo-sources/{id}/test", "POST /api/photo-sources/{id}/sync",
                                     "GET /api/photo-sources/{id}/resume",
                                     "GET /api/trips/{id}/photo-sharing", "POST /api/trips/{id}/photo-sharing", "DELETE /api/trips/{id}/photo-sharing",
                                     "POST /api/trips/{id}/photo-exclusions", "DELETE /api/trips/{id}/photo-exclusions/{id}", "GET /api/photo-grants",
                                     "POST /api/photo-sharing-prefs/{id}"})
        self.assertNotIn("GET /api/backup", covered())
        self.assertNotIn("GET /api/mailboxes/callback", covered())

    def describe(self, annotation: str) -> str:
        types = {"Thing": {"doc": None, "fields": []}}
        return contract.ts_type(contract.schema(ast.parse(annotation, mode="eval").body, types, set(), "test"))

    def test_types(self):
        self.assertEqual(self.describe("str | None"), "string | null")
        self.assertEqual(self.describe("int | float"), "number")
        self.assertEqual(self.describe('Literal["a", "b"] | None'), '"a" | "b" | null')
        self.assertEqual(self.describe("list[Thing | None]"), "(Thing | null)[]")
        self.assertEqual(self.describe("dict[str, list[float]]"), "Record<string, number[]>")
        self.assertEqual(self.describe("'Thing'"), "Thing")
        self.assertEqual(self.describe("Any"), "unknown")
        with self.assertRaises(contract.ContractError):
            self.describe("set[str]")

    def test_paths_number_their_ids(self):
        self.assertEqual(contract.openapi_path("/api/things/{id}/parts/{id}/remove"),
                         ("/api/things/{id}/parts/{id2}/remove", ["id", "id2"]))


if __name__ == "__main__":
    unittest.main()
