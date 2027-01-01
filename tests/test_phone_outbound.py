import base64
import json
import threading

from tests.shared import scratch_dir
from tests.test_phone import rows
from tests.test_phone_restore import OURS, RestoreCase, packed, unpacked
from waypoint.server.routes import ROUTES
from waypoint.storage import settings_keys as sk

SAVED = {sk.AI_OLLAMA_URL: "http://ollama.household.example:11434", sk.AI_OLLAMA_MODEL: "a-made-up-model", sk.LOUNGES_SEARXNG_URL: "http://searxng.household.example",
         sk.FLIGHTAWARE_KEY: "made-up-flightaware-key", sk.AERODATABOX_KEY: "made-up-aerodatabox-key", sk.RETIRED_MARKET_KEY: "made-up-market-key", sk.FLIGHT_ALERT_TOKEN: "a" * 40}
SEALED = {"mailboxes": {"token": "a-made-up-refresh-token", "status": "connected", "owner_sub": "local"},
          "photo_sources": {"api_key": "a-made-up-library-key", "url": "https://immich.household.example", "owner_sub": "local", "status": "ok"}}
AREAS = {"trips": "trips", "segments": "segments", "flight-status": "segments", "people": "people", "loyalty": "loyalty_ids", "mailboxes": "mailboxes", "review": "review_items",
         "photos": "photos", "photo-sources": "photo_sources", "photo-sharing-prefs": "people"}
QUERIES = {"/api/trip-summaries": "?trip=1", "/api/driving-routes": "?trip=1", "/api/map-snapshots": "?trip=1&w=300&h=200&lang=en"}
STAY = {"kind": "hotel", "provider": "Made-up Hotel", "confirmation": "MADEUP1", "origin": "Lisbon", "destination": None, "start_local": "2027-03-04T15:00",
        "end_local": "2027-03-06T11:00", "start_zone": "Europe/Lisbon", "end_zone": "Europe/Lisbon"}
PICTURED = ("From: bookings@booking.com\nSubject: Your booking is confirmed\nContent-Type: text/html\n\n"
            "<p>Confirmation number: MADEUP1</p><img src='https://pictures.example/made-up.png' width='300' height='300'>")
BODIES = {"/api/review/share": {"kind": "file", "name": "Booking.eml", "file": base64.b64encode(PICTURED.encode()).decode()},
          "/api/review/{id}/same": STAY, "/api/review/{id}/attach": STAY}
FINISHING = ("?suggestion=1", "?only=1&keep_matches=1", "?keep=1&segment=1")
APART = {"/api/restore", "/api/backup/inspect", "/api/account/deletion", "/api/reminders/ntfy", "/api/reminders/ntfy/test"}


class OutboundTests(RestoreCase):
    def everything_a_server_can_have(self) -> tuple[bytes, dict[str, list[int]]]:
        old = self.new_phone()
        old.ask("seed_demo")
        data = unpacked(self.backup_of(old))
        settings = data["tables"]["settings"]
        key = settings["columns"].index("key")
        settings["rows"] = [row for row in settings["rows"] if row[key] not in SAVED]
        settings["rows"] += [[{"key": name, "value": value}[column] for column in settings["columns"]] for name, value in SAVED.items()]
        for name, given in SEALED.items():
            saved = data["tables"][name]
            self.assertTrue(saved["rows"], name)
            for row in saved["rows"]:
                for column, value in given.items():
                    row[saved["columns"].index(column)] = value
        ids = {name: [row[saved["columns"].index("id")] for row in saved["rows"]] for name, saved in data["tables"].items() if "id" in saved["columns"]}
        return packed(data), ids

    def asks(self, ids: dict[str, list[int]]):
        for method, path, _ in sorted(ROUTES, key=lambda route: ("DELETE", "POST", "PUT", "GET").index(route[0]), reverse=True):
            if path in APART or not path.startswith("/api/"):
                continue
            known = ids.get(AREAS.get(path.split("/")[2], ""), [1])
            for one in (known if path.split("/")[2] in ("flight-status", "mailboxes") else known[:3]) if "{id}" in path else [None]:
                yield method, path.replace("{id}", str(one), 1).replace("{id}", "1") + QUERIES.get(path, ""), BODIES.get(path, {})

    def test_what_a_server_saved_makes_the_phone_connect_to_nothing_at_start_or_on_any_route(self):
        raw, ids = self.everything_a_server_can_have()
        app = self.new_phone()
        self.assertEqual(self.restored(app, raw)["unreadable_secrets"], [])
        self.assertEqual(app.ask("sockets"), [])
        self.shut(app)
        app = self.opened(app.folder)
        threading.Thread(target=lambda: app.process.stderr.read(), daemon=True).start()
        self.assertEqual({name for name, in rows(app.folder, "SELECT key FROM settings")} & set(SAVED), set(SAVED))
        self.assertEqual(app.ask("sockets"), [])
        asked = set()
        for method, path, body in self.asks(ids):
            status, _, _ = app.handle(method, path, OURS, b"" if method == "GET" else json.dumps(body).encode())
            asked.add((method, status))
            self.assertEqual((method, path, app.ask("sockets")), (method, path, []))
        self.assertTrue({("GET", 200), ("POST", 200), ("DELETE", 200)} <= asked)
        self.assertEqual(rows(app.folder, "SELECT count(*) FROM mailboxes WHERE address != 'This iPhone'"), [(0,)])

    def test_sharing_an_email_and_finishing_it_on_its_page_connects_to_nothing(self):
        app = self.new_phone()
        self.restored(app, self.everything_a_server_can_have()[0])
        app.ask("read_as", {"bookings": [{name: value for name, value in STAY.items() if value and not name.endswith("_zone")}]})
        trip = self.ok(app, "POST", "/api/trips", {"name": "Made up"})["id"]
        segment = self.ok(app, "POST", "/api/segments", {**STAY, "trip_id": trip})["id"]
        for finishing in FINISHING:
            shared = self.ok(app, "POST", "/api/review/share", BODIES["/api/review/share"])["on_phone"]
            item = f"/api/review/{shared['item_id']}"
            self.assertEqual((len(shared["suggestions"]), "pictures.example" in json.dumps(shared["email"])), (1, False))
            self.ok(app, "POST", f"{item}/same", STAY)
            self.ok(app, "DELETE", item + finishing.replace("segment=1", f"segment={segment}"))
        self.assertEqual(app.ask("sockets"), [])

    def test_what_a_person_sets_up_on_the_phone_itself_still_connects(self):
        app = self.new_phone()
        status, reply = app.req("POST", "/api/reminders/ntfy", {"server": "http://127.0.0.1:9", "topic": "a-made-up-topic", "details": False})
        self.assertEqual((status, "socket.connect" in app.ask("sockets")), (400, True), reply)

    def test_the_made_up_flights_still_show_a_status_that_was_never_asked_for(self):
        app = self.opened(scratch_dir(self))
        app.ask("seed_demo")
        first = self.ok(app, "GET", "/api/flight-status")["statuses"][0]
        self.ok(app, "POST", f"/api/flight-status/{first['segment_id']}", {})
        self.assertEqual(app.ask("sockets"), [])
        self.assertNotIn("made-up", json.dumps(first))
