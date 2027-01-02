import base64
import gzip
import json
import unittest
from datetime import UTC, date, datetime, timedelta
from unittest import mock
from zoneinfo import ZoneInfo

from sqlalchemy import select

from tests.phone_app import Phone
from tests.privacy import no_leaks
from tests.shared import DbCase, add_database, scratch_dir
from tests.test_mail_scan import eml
from tests.test_phone import PhoneCase, rows
from tests.test_phone_shared_email import STAY, InTheApp, email
from waypoint.domain import loyalty, people, phone_reminders, reminders, trips
from waypoint.domain.visibility import Viewer
from waypoint.server import phone
from waypoint.storage import db
from waypoint.storage.models import ReminderSent

LOCAL = Viewer(None, household=True)
NEW_YORK, LONDON, TOKYO = ZoneInfo("America/New_York"), ZoneInfo("Europe/London"), ZoneInfo("Asia/Tokyo")
LOS_ANGELES, AUCKLAND = ZoneInfo("America/Los_Angeles"), ZoneInfo("Pacific/Auckland")
CODE, NUMBER, NAME = "CANARYCODE7Q", "CANARY-LOYALTY-5550123", "Canary Traveller Quill"
FLIGHT = {"kind": "flight", "origin": "JFK", "destination": "LHR", "start_local": "2026-11-20T19:00", "end_local": "2026-11-21T07:10",
          "confirmation": "MADEUP", "details": {"flight_number": "EX 101"}}
HOTEL = {"kind": "hotel", "origin": "Harbour Hotel", "start_local": "2026-11-21T15:00", "end_local": "2026-11-24T10:00", "start_zone": "Europe/London", "end_zone": "Europe/London"}
BOTH = {"check_in": True, "day_of": True, "review": True}


def at(text: str, zone: ZoneInfo) -> datetime:
    return datetime.fromisoformat(text).replace(tzinfo=zone)


class Iphone:
    def __init__(self, conn, others=0):
        self.conn, self.others = conn, others
        self.waiting: dict[str, phone_reminders.Planned] = {}
        self.came: list[tuple[datetime, str, str, str, str]] = []

    def opened(self, now: datetime) -> list[phone_reminders.Planned]:
        clock = datetime.fromisoformat(now.isoformat(timespec="seconds"))
        plan = phone_reminders.plan(self.conn, clock, [each["ref"] for each in self.waiting.values()], 64 - self.others)
        self.waiting = {each["id"]: each for each in plan}
        phone_reminders.keep_handed(self.conn, clock, {each["ref"]: each["comes"] for each in plan})
        return plan

    def passes(self, now: datetime) -> None:
        for name, each in list(self.waiting.items()):
            if datetime.fromisoformat(each["local"]) <= now.replace(tzinfo=None) if "local" in each else each["comes"] <= now.timestamp():
                self.came.append((now, name, each["title"], each["body"], each["page"]))
                del self.waiting[name]

    def told(self) -> list[tuple[str, str]]:
        return [(f"{now:%m-%d %H:%M}", name) for now, name, *_ in self.came]


class PlanCase(DbCase):
    maxDiff = 6000

    def setUp(self):
        super().setUp()
        reminders.set_prefs(self.c, reminders.LOCAL_OWNER, BOTH)
        self.phone = Iphone(self.c)

    def add(self, fields=FLIGHT, trip_id=None, **over):
        made = trips.add_segment(self.c, LOCAL, {**fields, **over}, trip_id)
        assert made is not None
        return made

    def edit(self, seg, **fields):
        trips.edit_segment(self.c, LOCAL, seg["id"], fields)

    def choose(self, **chosen):
        reminders.set_prefs(self.c, reminders.LOCAL_OWNER, {**BOTH, **chosen})

    def plan(self, now: datetime, waiting=(), room=64):
        return phone_reminders.plan(self.c, datetime.fromisoformat(now.isoformat()), waiting, room)

    def when(self, now: datetime) -> dict[str, object]:
        return {each["id"]: each.get("local") or each["comes"] for each in self.plan(now)}

    def due(self, now: datetime, waiting=()) -> list[str]:
        return [each["id"] for each in self.plan(now, waiting) if each["comes"] == now.timestamp() and "local" not in each]

    def sent_by_a_server(self, now: datetime, zone: ZoneInfo) -> list[str]:
        local, sent = now.astimezone(zone), []
        with mock.patch.object(reminders, "owners", return_value={reminders.LOCAL_OWNER}), \
                mock.patch.object(reminders, "_deliver", lambda _conn, _owner, message, _send: sent.append(message["tag"]) or True):
            reminders.run_due(self.c, now.astimezone(UTC), local.date(), local.hour, lambda *_: None)
        return sent


class PlanTests(PlanCase):
    def test_a_flight_gives_a_check_in_the_day_before_and_a_summary_at_seven_on_the_day(self):
        out = self.add()
        self.assertEqual(self.plan(at("2026-11-01T12:00", LONDON)), [
            {"id": f"check-in-{out['id']}", "ref": f"check_in {out['id']}@2026-11-20T19:00", "title": "Check-in opens", "body": "Flight EX 101 JFK → LHR leaves Fri 20 Nov at 19:00.",
             "page": f"#trip/{out['trip_id']}", "comes": at("2026-11-19T19:00", NEW_YORK).timestamp()},
            {"id": "day-of-2026-11-20", "ref": "day_of 2026-11-20", "title": "Today", "body": "19:00 Flight EX 101 JFK → LHR", "page": f"#trip/{out['trip_id']}",
             "comes": at("2026-11-20T07:00", LONDON).timestamp(), "local": "2026-11-20T07:00"}])

    def test_the_words_are_the_ones_a_server_sends(self):
        out = self.add()
        self.add(HOTEL, out["trip_id"], start_local="2026-11-20T22:00")
        self.add(HOTEL, trips.create_trip(self.c, LOCAL, {"name": "Another trip", "start_date": None, "end_date": None, "destination": None, "notes": None})["id"], origin="Elsewhere Inn", start_local="2026-11-20T15:00")
        by_id = {each["id"]: each for each in self.plan(at("2026-11-01T12:00", LONDON))}
        seg = trips.get_segment(self.c, LOCAL, out["id"])
        messages = [reminders.check_in_message(seg), reminders.day_of_message(reminders.starting_on(trips.listing(self.c, LOCAL), "2026-11-20"), "2026-11-20")]
        self.assertEqual(len(by_id), 2)
        for message in messages:
            planned = by_id[message["tag"]]
            self.assertEqual((planned["title"], planned["body"]), (message["title"], message["body"]))
        self.assertEqual(by_id["day-of-2026-11-20"]["page"], "#upcoming")
        self.assertEqual(len(by_id["day-of-2026-11-20"]["body"].split("\n")), 3)

    def test_what_has_no_reminder_on_a_server_has_none_here(self):
        now = at("2026-11-01T12:00", LONDON)
        unknown = self.add(start_local="2026-11-20T00:00", end_local="2026-11-20T05:00", details={"flight_number": "EX 101", "time_unknown": "yes"})
        self.add({"kind": "visit", "destination": "GB", "start_local": "2026-11-25T00:00", "end_local": "2026-11-26T00:00"})
        self.add(start_local="2026-10-20T19:00", end_local="2026-10-21T07:10")
        [only] = self.plan(now)
        self.assertEqual((only["id"], only["body"]), ("day-of-2026-11-20", "Time not recorded Flight EX 101 JFK → LHR"))
        self.edit(unknown, status="cancelled")
        self.assertEqual(self.plan(now), [])

    def test_a_flight_booked_twice_is_told_once(self):
        first = self.add()
        self.add(trip_id=first["trip_id"], confirmation="OTHER1")
        self.assertEqual([each["id"] for each in self.plan(at("2026-11-01T12:00", LONDON))], [f"check-in-{first['id']}", "day-of-2026-11-20"])

    def test_each_switch_has_its_own_reminder(self):
        out, now = self.add(), at("2026-11-01T12:00", LONDON)
        self.choose(day_of=False)
        self.assertEqual([each["id"] for each in self.plan(now)], [f"check-in-{out['id']}"])
        self.choose(check_in=False)
        self.assertEqual([each["id"] for each in self.plan(now)], ["day-of-2026-11-20"])
        self.choose(check_in=False, day_of=False)
        self.assertEqual(self.plan(now), [])

    def test_only_the_soonest_that_fit_are_planned_and_the_rest_come_as_there_is_room(self):
        for n in range(40):
            day = date(2026, 12, 1) + timedelta(days=n)
            self.add(start_local=f"{day}T19:00", end_local=f"{day + timedelta(days=1)}T07:10")
        now = at("2026-11-15T12:00", LONDON)
        everything = self.plan(now, room=1000)
        self.assertEqual(len(everything), 80)
        self.assertEqual(self.plan(now), everything[:64])
        self.assertEqual(self.plan(now, room=10), everything[:10])
        self.assertEqual((self.plan(now, room=0), self.plan(now, room=-3)), ([], []))
        self.phone.opened(now)
        later = at("2026-12-11T12:00", LONDON)
        self.phone.passes(later)
        self.assertEqual(len(self.phone.waiting), 64 - len(self.phone.came))
        self.assertEqual([each["id"] for each in self.phone.opened(later)], [each["id"] for each in everything[len(self.phone.came):]])

    def test_a_check_in_that_is_open_already_and_todays_summary_are_told_at_once_and_once(self):
        out, now = self.add(), at("2026-11-20T10:00", NEW_YORK)
        self.assertEqual(self.due(now), [f"check-in-{out['id']}", "day-of-2026-11-20"])
        self.phone.opened(now)
        self.phone.passes(now)
        self.assertEqual(len(self.phone.came), 2)
        for later in ("2026-11-20T10:01", "2026-11-20T18:59", "2026-11-20T20:00"):
            self.assertEqual(self.phone.opened(at(later, NEW_YORK)), [])

    def test_a_reminder_that_iphone_never_gave_back_is_told_when_the_app_opens(self):
        out = self.add()
        self.phone.opened(at("2026-11-01T12:00", NEW_YORK))
        waiting = [each["ref"] for each in self.phone.waiting.values()]
        self.assertEqual(self.due(at("2026-11-20T08:00", NEW_YORK), waiting), [f"check-in-{out['id']}", "day-of-2026-11-20"])
        self.assertEqual(self.plan(at("2026-11-20T08:00", NEW_YORK)), [])

    def test_what_was_taken_back_before_its_time_can_be_planned_again(self):
        self.add()
        now = at("2026-11-01T12:00", NEW_YORK)
        plan = self.phone.opened(now)
        self.choose(check_in=False, day_of=False)
        self.assertEqual(self.phone.opened(now), [])
        self.assertEqual(self.c.execute(select(ReminderSent.ref)).fetchall(), [])
        self.choose()
        self.assertEqual(self.phone.opened(now), plan)

    def test_a_change_to_a_trip_changes_the_plan(self):
        now = at("2026-11-01T12:00", NEW_YORK)
        out = self.add()
        hotel = self.add(HOTEL, out["trip_id"])
        name = f"check-in-{out['id']}"
        self.assertEqual(set(self.when(now)), {name, "day-of-2026-11-20", "day-of-2026-11-21"})
        self.edit(out, start_local="2026-11-22T21:30", end_local="2026-11-23T09:10")
        self.assertEqual(self.when(now), {name: at("2026-11-21T21:30", NEW_YORK).timestamp(), "day-of-2026-11-21": "2026-11-21T07:00", "day-of-2026-11-22": "2026-11-22T07:00"})
        self.edit(out, status="cancelled")
        self.assertEqual(set(self.when(now)), {"day-of-2026-11-21"})
        trips.delete_segment(self.c, LOCAL, hotel["id"])
        self.assertEqual(self.when(now), {})

    def test_a_flight_moved_after_its_reminder_came_gets_another(self):
        out = self.add()
        self.phone.opened(at("2026-11-01T12:00", NEW_YORK))
        self.phone.passes(at("2026-11-19T19:00", NEW_YORK))
        self.edit(out, start_local="2026-11-20T21:00", end_local="2026-11-21T09:10")
        self.phone.opened(at("2026-11-19T22:00", NEW_YORK))
        self.phone.passes(at("2026-11-19T22:00", NEW_YORK))
        self.assertEqual(self.phone.told(), [("11-19 19:00", f"check-in-{out['id']}"), ("11-19 22:00", f"check-in-{out['id']}")])
        self.assertIn("at 21:00", self.phone.came[-1][3])


class ClockTests(PlanCase):
    def test_check_in_is_the_same_moment_wherever_the_phone_is(self):
        self.add(origin="AKL", destination="LAX", start_local="2026-12-01T22:15", end_local="2026-12-01T13:10")
        opens = at("2026-11-30T22:15", AUCKLAND)
        for zone in (LONDON, TOKYO, LOS_ANGELES, AUCKLAND, ZoneInfo("Asia/Kathmandu"), ZoneInfo("America/St_Johns"), ZoneInfo("Pacific/Kiritimati")):
            with self.subTest(zone=zone.key):
                plan = self.plan(at("2026-11-02T09:00", zone))
                self.assertEqual((plan[0]["comes"], "local" in plan[0]), (opens.timestamp(), False))
                self.assertEqual(plan[1]["local"], "2026-12-01T07:00")

    def test_check_in_goes_by_the_airports_clock_when_it_changes_as_on_a_server(self):
        cases = {"the clocks go back": ("2026-11-01T19:00", "2026-10-31T19:00", 25), "they go forward": ("2027-03-14T19:00", "2027-03-13T19:00", 23),
                 "the time is skipped": ("2027-03-15T02:30", "2027-03-14T03:30", 23), "the time comes twice": ("2026-11-02T01:30", "2026-11-01T01:30", 25)}
        for name, (leaves, opens, hours) in cases.items():
            with self.subTest(name):
                out = self.add(destination="JFK", origin="BOS", start_local=leaves, end_local=f"{leaves[:10]}T23:50", details={"flight_number": f"EX {len(self.when(at('2026-10-01T09:00', LONDON))) + 1}"})
                moment = at(opens, NEW_YORK).astimezone(UTC)
                self.assertEqual(at(leaves, NEW_YORK).astimezone(UTC) - moment, timedelta(hours=hours))
                [check_in] = [each for each in self.plan(moment - timedelta(days=3)) if each["id"] == f"check-in-{out['id']}"]
                self.assertEqual(check_in["comes"], moment.timestamp())
                tag = f"check-in-{out['id']}"
                self.assertNotIn(tag, self.sent_by_a_server(moment - timedelta(seconds=1), LONDON))
                self.assertIn(tag, self.sent_by_a_server(moment, LONDON))

    def test_the_summary_is_a_time_on_the_phones_own_clock(self):
        self.add(start_local="2027-03-28T19:00", end_local="2027-03-29T07:10")
        for clock in (at("2026-12-01T09:00", LONDON), at("2027-03-28T00:30", LONDON), at("2027-03-27T09:00", TOKYO)):
            day_of = {each["id"]: each for each in self.plan(clock)}["day-of-2027-03-28"]
            self.assertEqual(day_of["local"], "2027-03-28T07:00")

    def test_a_summary_comes_once_on_a_day_that_the_phone_lives_through_twice(self):
        self.add(HOTEL, start_local="2026-11-20T15:00", start_zone="America/Los_Angeles", end_zone="America/Los_Angeles")
        self.phone.opened(at("2026-11-19T20:00", TOKYO))
        self.phone.passes(at("2026-11-20T07:00", TOKYO))
        self.assertEqual(self.phone.told(), [("11-20 07:00", "day-of-2026-11-20")])
        for later in ("2026-11-19T16:00", "2026-11-20T05:00", "2026-11-20T08:00"):
            self.assertEqual(self.phone.opened(at(later, LOS_ANGELES)), [], later)

    def test_a_summary_that_came_earlier_than_was_thought_does_not_come_again(self):
        self.add()
        self.choose(check_in=False)
        self.phone.opened(at("2026-11-19T20:00", NEW_YORK))
        self.phone.passes(at("2026-11-20T07:00", LONDON))
        self.assertEqual(len(self.phone.came), 1)
        for later in (at("2026-11-20T08:00", LONDON), at("2026-11-20T08:01", LONDON), at("2026-11-20T04:30", NEW_YORK), at("2026-11-20T07:30", NEW_YORK)):
            self.assertEqual(self.phone.opened(later), [], later)

    def test_a_morning_that_was_skipped_in_the_air_is_told_when_the_app_opens(self):
        self.add()
        self.choose(check_in=False)
        self.phone.opened(at("2026-11-20T06:00", LOS_ANGELES))
        now = at("2026-11-20T23:30", TOKYO)
        self.assertEqual(self.due(now, [each["ref"] for each in self.phone.waiting.values()]), ["day-of-2026-11-20"])


class AsOnAServerTests(DbCase):
    maxDiff = 6000

    def trips_in(self, conn):
        made = {}

        def add(name, fields, trip=None, **over):
            made[name] = trips.add_segment(conn, LOCAL, {**fields, **over}, made[trip]["trip_id"] if trip else None)
        reminders.set_prefs(conn, reminders.LOCAL_OWNER, BOTH)
        add("out", FLIGHT, start_local="2026-10-31T19:00", end_local="2026-11-01T06:10")
        add("same", FLIGHT, "out", start_local="2026-10-31T19:00", end_local="2026-11-01T06:10", confirmation="OTHER1")
        add("hotel", HOTEL, "out", start_local="2026-11-01T15:00", end_local="2026-11-03T10:00")
        add("back", FLIGHT, "out", origin="LHR", destination="JFK", start_local="2026-11-03T11:00", end_local="2026-11-03T14:05", details={"flight_number": "EX 102"})
        add("early", FLIGHT, origin="AKL", destination="LAX", start_local="2026-11-02T00:20", end_local="2026-11-01T17:10", details={"flight_number": "EX 7"})
        add("dateless", FLIGHT, start_local="2026-11-02T00:00", end_local="2026-11-02T05:00", details={"flight_number": "EX 8", "time_unknown": "yes"})
        add("train", {"kind": "train", "origin": "Paris", "destination": "Lyon", "start_zone": "Europe/Paris", "end_zone": "Europe/Paris"}, start_local="2026-11-02T06:10", end_local="2026-11-02T08:10")
        add("visit", {"kind": "visit", "destination": "GB"}, start_local="2026-11-02T00:00", end_local="2026-11-04T00:00")
        add("later", FLIGHT, start_local="2026-11-04T09:00", end_local="2026-11-04T21:00", details={"flight_number": "EX 9"})
        return {
            "10-30 20:30": lambda: trips.edit_segment(conn, LOCAL, made["out"]["id"], {"start_local": "2026-10-31T21:45", "end_local": "2026-11-01T08:55"}),
            "10-31 10:30": lambda: add("added", FLIGHT, start_local="2026-10-31T23:00", end_local="2026-11-01T10:10", details={"flight_number": "EX 11"}),
            "11-01 23:00": lambda: trips.edit_segment(conn, LOCAL, made["early"]["id"], {"start_local": "2026-11-03T08:20", "end_local": "2026-11-03T01:10"}),
            "11-02 10:00": lambda: reminders.set_prefs(conn, reminders.LOCAL_OWNER, {**BOTH, "day_of": False}),
            "11-02 18:30": lambda: trips.edit_segment(conn, LOCAL, made["back"]["id"], {"status": "cancelled"}),
            "11-03 09:30": lambda: reminders.set_prefs(conn, reminders.LOCAL_OWNER, BOTH),
            "11-03 20:00": lambda: trips.delete_segment(conn, LOCAL, made["later"]["id"]),
        }

    def ticks(self, zone):
        now, end = at("2026-10-29T06:00", zone).astimezone(UTC), at("2026-11-04T12:00", zone).astimezone(UTC)
        while now <= end:
            yield now.astimezone(zone)
            now += timedelta(minutes=30)

    def by_a_server(self, conn, zone):
        changes, sent, now = self.trips_in(conn), [], None

        def deliver(_conn, _owner, message, _send):
            sent.append((now, message["tag"], message["title"], message["body"], message["url"].removeprefix("/") or "#upcoming"))
            return True
        with mock.patch.object(reminders, "owners", return_value={reminders.LOCAL_OWNER}), mock.patch.object(reminders, "_deliver", deliver):
            for now in self.ticks(zone):
                changes.pop(f"{now:%m-%d %H:%M}", lambda: None)()
                reminders.run_due(conn, now.astimezone(UTC), now.date(), now.hour, lambda *_: None)
        self.assertEqual(changes, {})
        return sorted(sent)

    def by_the_phone(self, conn, zone, opens_every):
        changes, phone = self.trips_in(conn), Iphone(conn)
        for n, now in enumerate(self.ticks(zone)):
            change = changes.pop(f"{now:%m-%d %H:%M}", None)
            if change:
                change()
            if change or n % opens_every == 0:
                phone.opened(now)
            phone.passes(now)
        self.assertEqual((changes, phone.waiting), ({}, {}))
        return sorted(phone.came)

    def test_the_phone_tells_what_a_server_would_send_at_the_same_times(self):
        for n, (zone, opens_every) in enumerate(((NEW_YORK, 1000), (AUCKLAND, 5))):
            with self.subTest(zone=zone.key):
                conns = [db.connect(add_database(self, f"{self.path}-{n}-{side}")) for side in ("server", "phone")]
                for conn in conns:
                    self.addCleanup(conn.close)
                sent = self.by_a_server(conns[0], zone)
                self.assertEqual(self.by_the_phone(conns[1], zone, opens_every), sent)
                self.assertGreater(len(sent), 7)
                self.assertEqual({title for _, _, title, _, _ in sent}, {"Check-in opens", "Today"})


class PrivateTests(PlanCase):
    def test_a_reminder_never_carries_a_code_a_number_or_a_name(self):
        mia = people.add_guest(self.c, {"display_name": NAME, "first_name": None, "legal_name": None, "aliases": []})["id"]
        self.add(confirmation=CODE, travelers=[{"person_id": mia, "name": None}])
        self.add(HOTEL, confirmation=CODE, travelers=[{"person_id": mia, "name": None}])
        loyalty.add(self.c, {"person_id": mia, "kind": "airline", "program": loyalty.PROGRAMS["airline"][0], "number": NUMBER, "expiry": None, "notes": None})
        with no_leaks(self, CODE, NUMBER, NAME):
            plan = self.phone.opened(at("2026-11-01T12:00", LONDON))
        self.assertEqual(len(plan), 3)
        for private in (CODE, NUMBER, NAME, "Canary"):
            self.assertNotIn(private, json.dumps(plan, ensure_ascii=False))
            self.assertNotIn(private, repr(self.c.execute(select(ReminderSent.kind, ReminderSent.ref)).fetchall()))


class InTheAppTests(PhoneCase):
    CLOCK = "2027-01-01T09:00:00+01:00"
    FLIGHT = {**FLIGHT, "start_local": "2027-02-01T19:00", "end_local": "2027-02-02T07:10"}

    def coming(self, app: Phone, waiting=(), room=64, clock=CLOCK):
        return json.loads(app.ask("coming_reminders", clock, json.dumps(list(waiting)), room))

    def with_a_flight(self, app: Phone) -> int:
        return self.ok(app, "POST", "/api/segments", self.FLIGHT)["id"]

    def test_nothing_is_on_until_it_is_chosen_and_the_page_saves_only_the_two_switches(self):
        app = self.opened(scratch_dir(self))
        self.with_a_flight(app)
        found = self.ok(app, "GET", "/api/reminders")
        self.assertEqual((found["check_in"], found["day_of"], self.coming(app)), (False, False, []))
        saved = self.ok(app, "POST", "/api/reminders", {"check_in": True, "day_of": False})
        self.assertEqual((saved["check_in"], saved["day_of"], saved["review"]), (True, False, True))
        self.assertEqual([each["title"] for each in self.coming(app)], ["Check-in opens"])
        self.ok(app, "POST", "/api/reminders", {"check_in": True, "day_of": True})
        self.assertEqual([each["title"] for each in self.coming(app)], ["Check-in opens", "Today"])

    def test_what_was_handed_over_is_kept_in_the_phones_database_and_not_in_a_backup(self):
        folder = scratch_dir(self)
        app = self.opened(folder)
        flight = self.with_a_flight(app)
        self.ok(app, "POST", "/api/reminders", {"check_in": True, "day_of": True})
        plan = self.coming(app)
        app.ask("reminders_handed", self.CLOCK, json.dumps({each["ref"]: each["comes"] for each in plan}))
        self.assertEqual(rows(folder, "SELECT owner_sub, kind, ref FROM reminders_sent ORDER BY id"), [("local", "check_in", f"{flight}@2027-02-01T19:00"), ("local", "day_of", "2027-02-01")])
        self.assertEqual(self.coming(app, clock="2027-02-01T08:00:00+01:00"), [])
        self.assertEqual(self.coming(app, [each["ref"] for each in plan]), plan)
        app.ask("reminders_handed", self.CLOCK, "{}")
        self.assertEqual(rows(folder, "SELECT count(*) FROM reminders_sent"), [(0,)])
        for raw in (app.handle("GET", "/api/backup")[2], base64.b64decode(app.ask("make_backup", "a made-up password")[1])):
            saved = gzip.decompress(raw).decode()
            self.assertIn("reminder_prefs", saved)
            self.assertNotIn("reminders_sent", saved)

    def test_a_restore_changes_the_plan_and_the_choice_travels_with_the_backup(self):
        first, second = self.opened(scratch_dir(self)), self.opened(scratch_dir(self))
        self.with_a_flight(first)
        self.ok(first, "POST", "/api/reminders", {"check_in": True, "day_of": False})
        status, _, saved = first.handle("GET", "/api/backup")
        self.assertEqual((status, self.coming(second)), (200, []))
        status, _, reply = second.handle("POST", "/api/restore", {"Origin": "waypoint-local://waypoint.local", "X-Waypoint": "1"}, saved)
        self.assertEqual(status, 200, reply)
        self.assertEqual(self.coming(second), self.coming(first))
        self.assertEqual([each["title"] for each in self.coming(second)], ["Check-in opens"])

    def test_a_plan_asked_for_while_a_restore_runs_waits_for_it_and_has_the_restored_trips(self):
        first, second = self.opened(scratch_dir(self)), self.opened(scratch_dir(self))
        self.ok(first, "POST", "/api/reminders", {"check_in": True, "day_of": False})
        saved = first.handle("GET", "/api/backup")[2]
        self.with_a_flight(second)
        self.ok(second, "POST", "/api/reminders", {"check_in": True, "day_of": False})
        before = self.coming(second)
        handed = json.dumps({each["ref"]: each["comes"] for each in before})
        request = ["POST", "/api/restore", {"Origin": "waypoint-local://waypoint.local", "X-Waypoint": "1"}, base64.b64encode(saved).decode()]
        self.assertEqual(second.ask("planned_while_it_restores", request, self.CLOCK, handed), [200, [[]], 1])
        self.assertEqual((len(before), self.coming(second)), (1, []))
        second.ask("reminders_handed", self.CLOCK, "{}")
        self.with_a_flight(second)
        self.assertEqual([each["title"] for each in self.coming(second)], ["Check-in opens"])

    def test_planning_opens_no_connection_and_prints_nothing_private(self):
        app = self.opened(scratch_dir(self))
        self.ok(app, "POST", "/api/segments", {**self.FLIGHT, "confirmation": CODE})
        self.ok(app, "POST", "/api/reminders", {"check_in": True, "day_of": True})
        self.assertEqual(len(self.coming(app)), 2)
        self.assertEqual((app.ask("sockets"), app.ask("threads")), ([], ["MainThread"]))
        self.assertNotIn(CODE, self.shut(app))


class SharedEmailTests(InTheApp):
    def setUp(self):
        super().setUp()
        self.ok("POST", "/api/reminders", {"check_in": True, "day_of": True})

    def coming(self, clock):
        return json.loads(phone.coming_reminders(clock, "[]", 64))

    def test_a_booking_that_a_shared_email_adds_has_its_reminders(self):
        self.share(eml("flight_jsonld"))
        [trip] = self.trips()
        [flight] = trip["segments"]
        before = (datetime.fromisoformat(flight["start_local"]) - timedelta(days=30)).date()
        plan = self.coming(f"{before}T09:00:00+00:00")
        self.assertEqual([(each["id"], each["page"]) for each in plan], [(f"check-in-{flight['id']}", f"#trip/{trip['id']}"), (f"day-of-{flight['start_local'][:10]}", f"#trip/{trip['id']}")])
        self.assertEqual(plan[1]["local"], f"{flight['start_local'][:10]}T07:00")

    def test_what_still_waits_for_a_person_has_none_until_it_is_added(self):
        self.reads({"bookings": [STAY]})
        clock = "2027-02-01T09:00:00+00:00"
        item = self.share(email())["on_phone"]["item_id"]
        self.assertEqual(self.coming(clock), [])
        self.confirm(item, STAY)
        self.assertEqual([(each["id"], each["local"]) for each in self.coming(clock)], [("day-of-2027-03-04", "2027-03-04T07:00")])


if __name__ == "__main__":
    unittest.main()
