import base64
import unittest

from sqlalchemy import delete, insert, select

from tests.privacy import no_leaks
from tests.shared import ServerCase
from tests.test_mail_ai import ScanAiCase
from tests.test_mail_followup import follow
from tests.test_mail_scan import CANARIES, NOW, ScanCase, eml
from waypoint.domain import trips
from waypoint.domain.mail import review, shared
from waypoint.storage import db, stored_mail
from waypoint.storage.models import Mailbox, ReviewItem, Segment, SegmentRecipient, StoredMessage

CANARY_TEXT = "CANARY-SHARED-TEXT-6Y2K"
CANARY_URL = "CANARY-SHARED-URL-4P8V"
SHARE = "/api/review/share"


def encoded(data: bytes) -> str:
    return base64.b64encode(data).decode()


class BuildTests(unittest.TestCase):
    def test_shared_text_and_a_link_become_one_plain_message(self):
        raw = shared.build("text", "My flight is Friday", "https://example.com/trip", None, None, NOW).decode()
        self.assertIn("My flight is Friday", raw)
        self.assertIn("https://example.com/trip", raw)
        self.assertIn("Date:", raw)

    def test_nothing_to_read_is_refused(self):
        with self.assertRaises(shared.Unreadable):
            shared.build("text", "   ", None, None, None, NOW)
        with self.assertRaises(shared.Unreadable):
            shared.build("file", None, None, "trip.eml", b"", NOW)

    def test_a_file_is_read_by_its_kind(self):
        self.assertEqual([shared.file_type(n) for n in ("a.EML", "b.ics", "c.txt", "d.html", "e.pdf", None)],
                         ["eml", "ics", "txt", "html", None, None])
        with self.assertRaises(shared.Unreadable):
            shared.build("file", None, None, "ticket.pdf", b"%PDF-1.4", NOW)

    def test_an_email_file_keeps_its_own_headers_and_gets_a_date_when_it_has_none(self):
        dated = shared.build("file", None, None, "a.eml", eml("flight_jsonld"), NOW)
        self.assertEqual(dated, eml("flight_jsonld"))
        with self.assertRaises(shared.Unreadable):
            shared.build("file", None, None, "a.eml", b"just some words", NOW)
        undated = shared.build("file", None, None, "a.eml", b"Subject: Hi\r\n\r\nbody", NOW)
        self.assertNotIn(b"Date:", undated)

    def test_a_calendar_file_is_wrapped_as_a_calendar_part(self):
        raw = shared.build("file", None, None, "invite.ics", b"BEGIN:VCALENDAR\r\nEND:VCALENDAR\r\n", NOW)
        self.assertIn(b"text/calendar", raw)


class ShareRouteTests(ServerCase):

    def setUp(self):
        with db.session() as conn:
            for table in (ReviewItem, StoredMessage, Segment, Mailbox):
                conn.execute(delete(table))

    def connect(self, owner="local", status="connected") -> int:
        with db.session() as conn:
            conn.execute(insert(Mailbox).values(owner_sub=owner, address=f"{owner}@gmail.example", token="t", status=status, created=1.0))
            return int(conn.execute(select(Mailbox.id).where(Mailbox.owner_sub == owner)).scalar())

    def items(self) -> list[dict]:
        with db.session() as conn:
            return list(review.listing(conn, "local"))

    def test_shared_text_waits_in_review_with_the_message_kept_for_it(self):
        box = self.connect()
        status, body = self.req("POST", SHARE, {"kind": "text", "text": "Hotel in Lisbon, no times yet"})
        self.assertEqual((status, body), (200, {"ok": True, "bookings": 0, "review": 1, "attached": False}))
        [item] = self.items()
        self.assertEqual(item["reason"], "no_markup")
        with db.session() as conn:
            [message_id] = list(conn.execute(select(ReviewItem.message_id).where(ReviewItem.mailbox_id == box)).scalars())
            kept = stored_mail.get(conn, box, message_id)
        self.assertTrue(message_id.startswith("shared-"))
        self.assertIn("Lisbon", kept["text"])

    def test_a_shared_email_file_is_filed_like_a_scanned_one(self):
        self.connect()
        status, body = self.req("POST", SHARE, {"kind": "file", "name": "Booking.eml", "file": encoded(eml("flight_jsonld"))})
        self.assertEqual((status, sorted(body)), (200, ["attached", "bookings", "ok", "review"]))
        self.assertGreaterEqual(body["bookings"], 1)
        with db.session() as conn:
            self.assertGreaterEqual(conn.execute(select(Segment.id)).fetchall().__len__(), 1)

    def test_a_link_is_stored_as_text_and_never_fetched(self):
        self.connect()
        with no_leaks(self, CANARY_URL):
            status, body = self.req("POST", SHARE, {"kind": "url", "url": f"https://example.com/{CANARY_URL}"})
        self.assertEqual((status, body["review"]), (200, 1))

    def test_without_a_mailbox_it_says_so_and_stores_nothing(self):
        status, body = self.req("POST", SHARE, {"kind": "text", "text": "hello"})
        self.assertEqual(status, 409)
        self.assertIn("Connect a Gmail mailbox", body["error"])
        with db.session() as conn:
            self.assertEqual(conn.execute(select(ReviewItem.id)).fetchall(), [])

    def test_someone_elses_mailbox_is_never_used(self):
        self.connect(owner="u-other")
        status, _ = self.req("POST", SHARE, {"kind": "text", "text": "hello"})
        self.assertEqual(status, 409)
        with db.session() as conn:
            self.assertEqual(conn.execute(select(ReviewItem.id)).fetchall(), [])

    def test_a_mailbox_that_needs_reconnecting_is_not_used(self):
        self.connect(status="reconnect")
        self.assertEqual(self.req("POST", SHARE, {"kind": "text", "text": "hello"})[0], 409)

    def test_bad_requests_are_refused_with_a_reason(self):
        self.connect()
        for body, status in (({}, 400), ({"kind": "audio"}, 400), ({"kind": "text"}, 400), ({"kind": "text", "text": 5}, 400),
                             ({"kind": "file", "name": "a.pdf", "file": encoded(b"%PDF")}, 400),
                             ({"kind": "file", "name": "a.eml", "file": "not base64!!"}, 400),
                             ({"kind": "file", "name": "a.eml", "file": 7}, 400),
                             ({"kind": "file", "name": "a.eml", "file": encoded(b"x" * (shared.MAX_FILE + 1))}, 413)):
            with self.subTest(body=str(body)[:60]):
                got, reply = self.req("POST", SHARE, body)
                self.assertEqual(got, status)
                self.assertTrue(reply["error"])
        self.assertEqual(self.items(), [])

    def test_the_route_needs_the_app_header(self):
        self.connect()
        self.app_header = False
        try:
            self.assertEqual(self.req("POST", SHARE, {"kind": "text", "text": "hello"})[0], 403)
        finally:
            self.app_header = True

    def test_what_is_shared_is_never_logged_or_sent_anywhere(self):
        self.connect()
        with no_leaks(self, CANARY_TEXT, CANARY_URL, *CANARIES[:2]):
            self.req("POST", SHARE, {"kind": "text", "text": f"{CANARY_TEXT} flight", "url": f"https://example.com/{CANARY_URL}"})
            self.req("POST", SHARE, {"kind": "file", "name": "a.eml", "file": encoded(eml("flight_jsonld"))})


class SharedItemsStayOffGmail(ScanAiCase):
    def share(self, text, item=None):
        return shared.file_into(self.mailbox, shared.build("text", text, None, None, None, NOW), NOW, item)

    def test_a_shared_item_is_never_queued_for_the_ai_and_no_scan_asks_gmail_for_it(self):
        self.turn_on()
        done = self.share("Reservation at a hotel, details to follow")
        self.assertEqual((done.bookings, done.review), (0, 1))
        waiting = self.read(lambda conn: list(conn.execute(select(ReviewItem.auto_state)).scalars()))
        self.assertEqual(waiting, [None])
        self.put("flight_jsonld")
        for later in (60, 120):
            self.assertEqual(self.scan(now=NOW + later).state, "done")
        self.scan(now=NOW + 180, again=True)
        asked = [*self.google.fetched, *self.google.heads]
        self.assertTrue(asked)
        self.assertEqual([m for m in asked if m.startswith("shared-")], [])
        [kept] = [i for i in self.items() if i["reason"] == "no_markup"]
        self.assertEqual(kept["suggestion_error"], None)

    def test_the_same_item_sent_twice_is_one_review_item(self):
        first = self.share("A booking to look at", "11111111-2222-3333-4444-555555555555")
        again = self.share("A booking to look at", "11111111-2222-3333-4444-555555555555")
        self.assertEqual((first.review, again.review), (1, 0))
        self.assertEqual(len(self.items()), 1)
        self.share("A booking to look at", "99999999-2222-3333-4444-555555555555")
        self.assertEqual(len(self.items()), 2)


class SharedWithoutADate(ScanCase):
    def test_an_undated_shared_email_only_fills_gaps_and_never_overwrites_a_booking(self):
        self.put("flight_jsonld")
        self.scan()
        [before] = self.segments()
        newer = eml("flight_jsonld").replace(b"2026-11-20T19:00:00-05:00", b"2026-11-20T21:30:00-05:00")
        self.assertNotEqual(newer, eml("flight_jsonld"))
        undated = b"\n".join(line for line in newer.split(b"\n") if not line.startswith(b"Date:"))
        self.assertNotIn(b"Date:", undated)
        shared.file_into(self.mailbox, shared.build("file", None, None, "a.eml", undated, NOW), NOW + 60)
        [after] = self.segments()
        self.assertEqual((after["start_local"], after["email_update"]), (before["start_local"], None))


class SharedByTheTakenOff(ScanCase):
    def test_a_shared_confirmation_from_someone_taken_off_the_trip_waits_in_their_review_and_reveals_nothing(self):
        jid, sid = self.jane.person_id, self.sam.person_id
        self.put("flight_jsonld")
        self.scan()
        [original] = self.segments()
        trip_id = original["trip_id"]
        self.read(lambda conn: trips.edit_trip(conn, self.jane, trip_id, {"people": [jid, sid]}, True))
        self.read(lambda conn: trips.edit_trip(conn, self.jane, trip_id, {"people": [jid]}))
        sam_box = self.connect("u-sam", "sam@gmail.example", "refresh-sam-1")
        copy = eml("flight_jsonld").replace(b"fx-flight-jsonld", b"fx-sam")
        raw = shared.build("file", None, None, "copy.eml", copy, NOW)
        done = shared.file_into(sam_box, raw, NOW)
        self.assertEqual((done.bookings, done.attached), (0, False))
        self.assertEqual(self.segments(self.sam), [])
        self.assertEqual(self.read(lambda conn: conn.execute(select(Segment.id)).fetchall().__len__()), 1)
        self.assertEqual(self.read(lambda conn: conn.execute(select(SegmentRecipient.segment_id)).fetchall()), [])
        self.assertIsNone(self.read(lambda conn: trips.get(conn, self.sam, trip_id)))
        [match] = self.read(lambda conn: review.matches(conn, "u-sam", self.sam))
        self.assertEqual(match["candidates"], [])

    def test_a_code_that_fits_only_a_booking_they_cannot_see_is_not_attached_or_revealed(self):
        jid, sid = self.jane.person_id, self.sam.person_id
        self.put("flight_jsonld")
        self.scan()
        [original] = self.segments()
        trip_id = original["trip_id"]
        self.read(lambda conn: trips.edit_trip(conn, self.jane, trip_id, {"people": [jid, sid]}, True))
        self.read(lambda conn: trips.edit_trip(conn, self.jane, trip_id, {"people": [jid]}))
        sam_box = self.connect("u-sam", "sam@gmail.example", "refresh-sam-2")
        note = follow("Your receipt", "Thanks. Your reservation QX7M2K is paid. CANARY-SHARED-RECEIPT-3M8Z", "example-air.example")
        with no_leaks(self, "CANARY-SHARED-RECEIPT-3M8Z"):
            done = shared.file_into(sam_box, shared.build("file", None, None, "receipt.eml", note, NOW), NOW)
        self.assertEqual((done.bookings, done.attached), (0, False))
        self.assertEqual(self.read(lambda conn: conn.execute(select(SegmentRecipient.segment_id)).fetchall()), [])
        self.assertEqual(self.read(lambda conn: trips.emails_of(conn, self.sam, original["id"])), None)
        self.assertEqual(len(self.read(lambda conn: review.listing(conn, "u-sam"))), 1)


if __name__ == "__main__":
    unittest.main()
