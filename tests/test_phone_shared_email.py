import base64
import gzip
import json
import os
import re
import shutil
import threading
import unittest
from email.message import EmailMessage
from pathlib import Path
from unittest import mock

from sqlalchemy import MetaData, insert, select

from tests.phone_app import KEY
from tests.privacy import found_in_database, no_leaks
from tests.shared import scratch_dir
from tests.test_gate_codes import CANARY_PIXELS, OTHER_QR, QR, jpeg
from tests.test_mail_scan import NOW, ScanCase, eml
from waypoint import tls
from waypoint.domain.mail import ai, applemodel, review, scan, shared
from waypoint.server import phone
from waypoint.server.api import review as review_api
from waypoint.storage import db, secretbox, stored_mail
from waypoint.storage import settings_keys as sk
from waypoint.storage.models import ReviewItem, ScannedMessage, SegmentCode, StoredMessage

SHARE = "/api/review/share"
SENDER = "mail.harbourhotel.example"
CODE = "HB4471XK"
SUBJECT = "CANARY-SUBJECT-5T7N your stay"
BODY = "CANARY-BODY-2K9V"
MARKUP = "CANARY-MARKUP-8P3L"
PIXELS = b"CANARY-PICTURE-6W1Z"
PICTURE = b"\x89PNG\r\n\x1a\n" + PIXELS + bytes(24)
CANARIES = (SUBJECT[:19], BODY, MARKUP, PIXELS.decode(), base64.b64encode(PIXELS).decode()[:20], CANARY_PIXELS.decode())
READ_FROM_IT = (SENDER, CODE, "Harbour Hotel", "2027-03-04", "NOTTHERE9", "Another Hotel")
WORDS = f"{BODY}\nHarbour Hotel, reservation {CODE}\nCheck in 4 March 2027 after 15:00, check out 7 March 2027\nLIS OPO Lisbon Porto TP 1234 TP 1235 QZ8K1M"
STAY = {"kind": "hotel", "provider": "Harbour Hotel", "origin": "Harbour Hotel", "confirmation": CODE, "start_local": "2027-03-04T15:00", "end_local": "2027-03-07T11:00"}
FLIGHT = {"kind": "flight", "provider": "TAP", "origin": "LIS", "destination": "OPO", "confirmation": "QZ8K1M", "flight_number": "TP 1234",
          "start_local": "2027-03-04T08:00", "end_local": "2027-03-04T09:00"}
PARKING = {"kind": "parking", "provider": "Example Parking", "origin": "Harbour Hotel", "confirmation": CODE, "start_local": "2027-03-04T08:00", "end_local": "2027-03-07T20:00"}


def email(words=WORDS, subject=SUBJECT, domain=SENDER, day="Mon, 02 Feb 2026 10:00:00 +0000", pictures=(), extra=""):
    msg = EmailMessage()
    msg["From"] = f"bookings@{domain}"
    msg["Subject"] = subject
    msg["Date"] = day
    msg.set_content(words)
    shown = "".join(f'<img src="cid:picture{n}">' for n in range(len(pictures)))
    msg.add_alternative(f"<p>{MARKUP}</p><script>alert(1)</script>{extra}{shown}", subtype="html")
    html = msg.get_payload()[1]
    for n, data in enumerate(pictures):
        html.add_related(data, maintype="image", subtype="png", cid=f"<picture{n}>")
    return msg.as_bytes()


class InTheApp(unittest.TestCase):
    def setUp(self):
        self.folder = os.path.join(scratch_dir(self), "Waypoint")
        for each in (mock.patch.dict(os.environ), mock.patch.object(db, "_engines", {}), mock.patch.object(phone, "_open", None),
                     mock.patch.object(applemodel, "_reader", None)):
            each.start()
            self.addCleanup(each.stop)
        self.addCleanup(db.leave_phone)
        phone.start(self.folder, KEY)
        self.given = []
        self.ok("POST", "/api/people", {"display_name": "Jane Doe"})

    def reads(self, answer):
        def reader(text):
            self.given.append(text)
            return answer(text) if callable(answer) else json.dumps(answer)
        phone.use_reader(reader)

    def req(self, method, path, body=None):
        sent = {"Origin": "waypoint-local://waypoint.local", **({} if method == "GET" else {"X-Waypoint": "1"})}
        status, _, raw = phone.handle(method, path, sent, b"" if body is None else json.dumps(body).encode())
        return status, json.loads(raw or b"{}")

    def ok(self, method, path, body=None):
        status, reply = self.req(method, path, body)
        self.assertEqual(status, 200, (method, path, reply))
        return reply

    def share(self, raw=None, item=None):
        data = email() if raw is None else raw
        with no_leaks(self, *CANARIES, *READ_FROM_IT):
            reply = self.ok("POST", SHARE, {"kind": "file", "name": "Booking.eml", "file": base64.b64encode(data).decode(), **({"id": item} if item else {})})
        self.assertEqual(found_in_database(self.folder, CANARIES), [])
        return reply

    def items(self):
        return self.ok("GET", "/api/review")["items"]

    def trips(self):
        return self.ok("GET", "/api/trips")["trips"]

    def count(self, model):
        with db.session() as conn:
            return len(conn.execute(select(model.__table__)).fetchall())

    def opened(self):
        found = []
        meta = MetaData()
        with db.engine().connect() as conn:
            meta.reflect(conn)
            for table in meta.sorted_tables:
                for row in conn.execute(select(table)).mappings():
                    for value in row.values():
                        found.append(str(secretbox.decrypt(value) if secretbox.is_encrypted(value) else value))
        return "\n".join(found)

    def backed_up(self):
        saved = phone.handle("GET", "/api/backup", {}, b"")[2]
        text = gzip.decompress(saved).decode() if saved[:2] == b"\x1f\x8b" else saved.decode()
        values = []

        def walk(node):
            if isinstance(node, dict | list):
                for each in node.values() if isinstance(node, dict) else node:
                    walk(each)
            elif secretbox.is_encrypted(node):
                values.append(str(secretbox.decrypt(node)))
        walk(json.loads(text))
        return "\n".join([text, *values])

    def confirm(self, item, found):
        body = {**{k: v for k, v in found.items() if k in ("kind", "provider", "origin", "destination", "confirmation", "start_local", "end_local")},
                "start_zone": "Europe/Lisbon", "end_zone": "Europe/Lisbon"}
        segment = self.ok("POST", "/api/segments", body)["id"]
        self.ok("DELETE", f"/api/review/{item}?segment={segment}")
        return segment

    def holds_none_of(self, *canaries):
        places = {"the database, unlocked": self.opened(), "a backup, unlocked": self.backed_up(),
                  "the folder": b"".join(p.read_bytes() for p in Path(self.folder).rglob("*") if p.is_file()).decode("latin-1")}
        self.assertEqual([f"{canary} in {where}" for where, text in places.items() for canary in canaries if canary in text], [])


class NothingOfTheEmailIsKeptTests(InTheApp):
    def test_what_the_model_found_waits_without_the_email(self):
        self.reads({"bookings": [STAY]})
        with no_leaks(self, *CANARIES, database=self.folder):
            done = self.share(email(pictures=[PICTURE]))
            self.assertEqual((done["bookings"], done["review"], done["attached"]), (0, 1, False))
            [item] = self.items()
            self.assertEqual((item["suggestions"], item["suggestion_error"], item["subject"], item["has_email"]), ([STAY], None, None, False))
            self.assertEqual((item["sender_domain"], item["received"]), (SENDER, "2026-02-02"))
            self.ok("GET", "/api/offline")
        self.assertEqual(self.trips(), [])
        self.holds_none_of(*CANARIES)

    def test_a_booking_the_ordinary_readers_find_is_added_and_the_model_is_not_asked(self):
        self.reads({"bookings": [STAY]})
        with no_leaks(self, "CANARY-BODY-FLIGHT-JSONLD-7Q2X", database=self.folder):
            done = self.share(eml("flight_jsonld"))
        self.assertEqual((done["bookings"], done["review"], done["on_phone"]["item_id"], self.given), (1, 0, None, []))
        [trip] = self.trips()
        [flight] = trip["segments"]
        self.assertEqual((flight["has_email"], trip["emails"], trip["can_clear_emails"]), (False, 0, False))
        self.holds_none_of("CANARY-BODY-FLIGHT-JSONLD-7Q2X")

    def test_an_email_with_no_booking_is_answered_at_once_and_leaves_nothing(self):
        self.reads({"bookings": []})
        done = self.share()
        self.assertEqual((done["bookings"], done["review"], done["on_phone"]["item_id"], done["on_phone"]["suggestions"]), (0, 0, None, []))
        self.assertIn(BODY, done["on_phone"]["email"]["text"])
        self.assertEqual([self.count(m) for m in (ReviewItem, StoredMessage, ScannedMessage)], [0, 0, 0])
        self.holds_none_of(*CANARIES, SENDER)

    def test_only_the_senders_domain_and_the_day_are_noted(self):
        self.reads({"bookings": [STAY]})
        self.share(email(pictures=[PICTURE, QR]))
        with db.session() as conn:
            [row] = conn.execute(select(StoredMessage.content, StoredMessage.subject, StoredMessage.message_id)).fetchall()
        self.assertEqual(json.loads(secretbox.decrypt(row["content"])), {"sender_domain": SENDER, "received": "2026-02-02", "images": []})
        self.assertEqual((row["subject"], row["message_id"].startswith(stored_mail.UNKEPT)), (None, True))

    def test_the_reply_carries_the_cleaned_email_and_its_own_pictures(self):
        self.reads({"bookings": [STAY], "in_parts": True})
        remote = '<img src="https://pictures.example/CANARY-TRACKER-3H8D.png">'
        with mock.patch.object(tls, "urlopen", side_effect=AssertionError("a picture was asked for")):
            shown = self.share(email(pictures=[PICTURE], extra=remote))["on_phone"]
        self.assertEqual((shown["in_parts"], shown["suggestions"], shown["item_id"]), (True, [STAY], self.items()[0]["id"]))
        self.assertEqual((shown["email"]["subject"], shown["email"]["sender_domain"], shown["email"]["received"], shown["email"]["truncated"]),
                         (SUBJECT, SENDER, "2026-02-02", False))
        self.assertEqual([(p["type"], base64.b64decode(p["data"])) for p in shown["email"]["images"]], [("image/png", PICTURE)])
        self.assertIn(MARKUP, shown["email"]["html"])
        for unsafe in ("script", "alert(1)", "https://pictures.example", "CANARY-TRACKER-3H8D"):
            self.assertNotIn(unsafe, shown["email"]["html"])

    def test_an_email_that_was_not_kept_opens_without_an_error(self):
        self.reads({"bookings": [STAY]})
        item = self.share()["on_phone"]["item_id"]
        self.assertEqual(self.ok("GET", f"/api/review/{item}/preview"),
                         {"subject": None, "text": review_api.NOT_KEPT_ON_PHONE, "html": None, "truncated": False, "original": True, "images": 0})
        self.assertEqual(self.req("GET", f"/api/review/{item}/images/0")[0], 404)
        self.assertEqual(self.req("GET", "/api/review/9999/preview")[0], 404)

    def test_an_email_cannot_be_stored_under_the_name_of_one_that_is_not_kept(self):
        with db.session() as conn:
            box = shared.mailbox_for(conn, scan.LOCAL)
            with self.assertRaises(ValueError):
                stored_mail.put(conn, box, stored_mail.UNKEPT + "1", {"subject": SUBJECT, "text": BODY}, NOW)
            with self.assertRaises(ValueError):
                stored_mail.note(conn, box, "shared-1", SENDER, None, NOW)


class WhatTheModelSaidTests(InTheApp):
    def suggested(self, *bookings, raw=None, **more):
        self.reads({"bookings": list(bookings), **more})
        done = self.share(raw)
        [item] = self.items() or [None]
        self.assertEqual(self.trips(), [])
        self.assertEqual((done["on_phone"]["suggestions"], done["on_phone"]["suggestion_error"], done["on_phone"]["item_id"]),
                         (item["suggestions"], item["suggestion_error"], item["id"]) if item else ([], None, None))
        return item

    def test_even_a_complete_reading_waits_for_a_person(self):
        item = self.suggested({**FLIGHT}, {**STAY})
        self.assertEqual(item["suggestions"], [FLIGHT, STAY])
        self.assertTrue(item["auto_read"])

    def test_a_missing_field_is_left_blank_and_the_rest_is_kept(self):
        for missing, expected in (("end_local", {"end_local": ""}), ("start_local", {"start_local": ""}), ("origin", {"origin": ""}),
                                  ("confirmation", {}), ("provider", {})):
            with self.subTest(missing):
                item = self.suggested({k: v for k, v in STAY.items() if k != missing})
                self.assertEqual(item["suggestions"], [{**{k: v for k, v in STAY.items() if k != missing}, **expected}])
                self.assertIsNone(item["suggestion_error"])
                self.ok("DELETE", f"/api/review/{item['id']}")

    def test_a_flight_with_one_airport_or_a_citys_name_is_kept(self):
        item = self.suggested({k: v for k, v in FLIGHT.items() if k not in ("destination", "end_local")}, {**FLIGHT, "origin": "Lisbon", "flight_number": "TP 1235"})
        self.assertEqual([(s["origin"], s.get("destination")) for s in item["suggestions"]], [("LIS", None), ("Lisbon", "OPO")])

    def test_a_day_with_no_time_is_kept_as_the_day_and_no_time_is_made_up(self):
        [found] = self.suggested({**STAY, "start_local": "2027-03-04", "end_local": "2027-03-07"})["suggestions"]
        self.assertEqual((found["start_local"], found["start_date"], found["end_local"], found["end_date"]), ("", "2027-03-04", "", "2027-03-07"))

    def test_what_fails_a_check_leaves_a_count_and_a_fixed_reason(self):
        cases = {"code": {**STAY, "confirmation": "NOTTHERE9"}, "airport": {**FLIGHT, "origin": "JFK"}, "place": {**FLIGHT, "origin": "Madrid"},
                 "same airport": {**FLIGHT, "destination": "LIS"}, "backwards": {**FLIGHT, "end_local": "2027-03-04T07:00"}, "kind": {**STAY, "kind": "spa"},
                 "time": {**STAY, "start_local": "3 pm"}, "day": {**STAY, "start_local": "2027-02-31"}, "not text": {**STAY, "origin": 7}, "empty": {}}
        for name, wrong in cases.items():
            with self.subTest(name):
                item = self.suggested(STAY, wrong)
                self.assertEqual(item["suggestions"], [STAY])
                self.assertRegex(item["suggestion_error"], r"^Only 1 of the AI’s 2 bookings could be used\. The AI")
                self.ok("DELETE", f"/api/review/{item['id']}")

    def test_when_nothing_can_be_used_the_item_says_so(self):
        wrong = {**STAY, "confirmation": "NOTTHERE9"}
        for found, lost, says in (([wrong], 0, ai.BAD_REPLY), ([wrong, wrong], 1, f"{ai.NONE_USED.format(3)} {ai.BAD_REPLY}"), ([], 1, ai.BAD_REPLY)):
            with self.subTest(says):
                item = self.suggested(*found, left_out=lost)
                self.assertEqual((item["suggestions"], item["suggestion_error"], item["auto_read"]), ([], says, False))
                self.ok("DELETE", f"/api/review/{item['id']}")

    def test_what_the_reader_left_out_is_counted(self):
        self.assertEqual(self.suggested(STAY, left_out=2)["suggestion_error"], f"Only 1 of the AI’s 3 bookings could be used. {ai.BAD_REPLY}")

    def test_more_bookings_than_a_reading_may_hold_are_counted_not_lost(self):
        many = [{**STAY, "start_local": f"2027-03-{n:02}T15:00"} for n in range(1, ai.MAX_BOOKINGS + 3)]
        item = self.suggested(*many)
        self.assertEqual(len(item["suggestions"]), ai.MAX_BOOKINGS)
        self.assertTrue(item["suggestion_error"].startswith(f"Only {ai.MAX_BOOKINGS} of the AI’s {ai.MAX_BOOKINGS + 2} bookings"))

    def test_the_same_booking_twice_is_one(self):
        self.assertEqual(self.suggested(STAY, STAY)["suggestions"], [STAY])


HALF_CANCELLED = f"""{BODY}
Example Air, booking code QZ8K1M. Part of your trip is cancelled.
Cancelled: TP 1234 on 4 March 2027, Lisbon LIS 08:00 to Porto OPO 09:00
Still booked: TP 1235 on 7 March 2027, Porto OPO 18:00 to Lisbon LIS 19:00"""
BACK = {**FLIGHT, "origin": "OPO", "destination": "LIS", "flight_number": "TP 1235", "start_local": "2027-03-07T18:00", "end_local": "2027-03-07T19:00"}


class TakenForNoBookingTests(InTheApp):
    def test_a_trip_of_which_half_is_cancelled_waits_with_a_caution(self):
        self.reads({"bookings": [FLIGHT, BACK], "taken_for": ["cancellation"]})
        with no_leaks(self, *CANARIES, database=self.folder):
            done = self.share(email(HALF_CANCELLED))
        [item] = self.items()
        self.assertEqual((done["bookings"], done["review"], item["suggestions"]), (0, 1, [FLIGHT, BACK]))
        self.assertEqual((item["suggestion_error"], done["on_phone"]["suggestion_error"]), (applemodel.TAKEN_FOR["cancellation"],) * 2)
        self.assertEqual(self.trips(), [])
        self.confirm(item["id"], BACK)
        self.assertEqual([[s["origin"] for s in t["segments"]] for t in self.trips()], [["OPO"]])
        self.holds_none_of(*CANARIES)

    def test_each_kind_has_one_sentence_and_several_parts_have_theirs(self):
        self.assertEqual(sorted(applemodel.TAKEN_FOR), ["advertisement", "cancellation", "statement"])
        cancelled, advert, statement = (applemodel.TAKEN_FOR[w] for w in ("cancellation", "advertisement", "statement"))
        for words, says in ((["cancellation"], cancelled), (["advertisement"], advert), (["statement"], statement), ([], None),
                            (["statement", "cancellation", "statement"], f"{cancelled} {statement}")):
            with self.subTest(words):
                self.reads({"bookings": [STAY], "in_parts": len(words) > 1, "taken_for": words})
                shown = self.share()["on_phone"]
                [item] = self.items()
                self.assertEqual((shown["suggestions"], shown["suggestion_error"], item["suggestion_error"]), ([STAY], says, says))
                self.ok("DELETE", f"/api/review/{item['id']}")

    def test_what_fails_a_check_is_still_counted_beside_it(self):
        wrong = {**STAY, "confirmation": "NOTTHERE9"}
        caution = applemodel.TAKEN_FOR["cancellation"]
        for found, lost, kept, says in (([STAY, wrong], 1, [STAY], f"{caution} Only 1 of the AI’s 3 bookings could be used. {ai.BAD_REPLY}"),
                                        ([wrong], 0, [], f"{caution} {ai.BAD_REPLY}"), ([], 2, [], f"{caution} {ai.NONE_USED.format(2)} {ai.BAD_REPLY}")):
            with self.subTest(says):
                self.reads({"bookings": found, "left_out": lost, "taken_for": ["cancellation"]})
                self.share()
                [item] = self.items()
                self.assertEqual((item["suggestions"], item["suggestion_error"]), (kept, says))
                self.ok("DELETE", f"/api/review/{item['id']}")

    def test_with_nothing_listed_or_lost_it_is_no_booking_as_before(self):
        self.reads({"bookings": [], "left_out": 0, "taken_for": ["advertisement"]})
        done = self.share()
        self.assertEqual((done["review"], done["on_phone"]["item_id"], done["on_phone"]["suggestion_error"], self.items()), (0, None, None, []))
        self.assertEqual([self.count(m) for m in (ReviewItem, StoredMessage, ScannedMessage)], [0, 0, 0])

    def test_a_word_that_is_not_one_of_them_is_an_answer_that_cannot_be_used(self):
        for taken in ("cancellation", ["cancelled"], [BODY], ["cancellation", 1], [["cancellation"]], {"cancellation": 1}, None, 1):
            with self.subTest(str(taken)[:14]):
                self.reads({"bookings": [STAY], "taken_for": taken})
                with no_leaks(self, *CANARIES, database=self.folder):
                    shown = self.share()["on_phone"]
                self.assertEqual((shown["suggestions"], shown["suggestion_error"]), ([], applemodel.UNREAD))
                self.ok("DELETE", f"/api/review/{shown['item_id']}")

    def test_the_words_are_the_ones_the_app_sends(self):
        reader = (Path(__file__).parents[1] / "ios/Waypoint/PhoneBackend/PhoneBackendEmailReader.swift").read_text(encoding="utf-8")
        [cases] = re.findall(r"enum TakenFor: String[^{]*\{\n\s+case ([a-z, ]+)\n", reader)
        self.assertEqual(cases.split(", "), list(applemodel.TAKEN_FOR))


class WhenTheModelCannotReadTests(InTheApp):
    def waits_with(self, says):
        with no_leaks(self, *CANARIES, database=self.folder):
            done = self.share()
            [item] = self.items()
        self.assertEqual((done["review"], done["on_phone"]["suggestion_error"], item["suggestion_error"], item["suggestions"]), (1, says, says, []))
        self.ok("DELETE", f"/api/review/{item['id']}")
        self.assertEqual((self.items(), self.count(StoredMessage)), ([], 0))

    def test_with_no_reader_the_item_says_so(self):
        self.waits_with(applemodel.NOT_HERE)

    def test_each_reason_has_its_own_fixed_words(self):
        for reason, says in {"unavailable": applemodel.NOT_HERE, "limited": applemodel.BUSY, "slow": applemodel.TOO_SLOW,
                             "unreadable": applemodel.UNREAD, f"something else {BODY}": applemodel.UNREAD}.items():
            with self.subTest(reason[:14]):
                self.reads({"reason": reason})
                self.waits_with(says)

    def test_another_try_takes_the_place_of_the_first_alone(self):
        labelled = email(f"Confirmation code: {CODE}")
        self.reads({"reason": "slow"})
        first, other = (self.share(labelled, f"11111111-2222-3333-4444-55555555555{n}")["on_phone"]["item_id"] for n in range(2))
        self.reads({"bookings": [STAY]})
        second = self.share(labelled)["on_phone"]["item_id"]
        self.assertEqual([i["id"] for i in self.items()], [second], "Emails about one reservation show as one row.")
        self.ok("DELETE", f"/api/review/{first}?only=1")
        self.assertEqual([(i["id"], len(i["suggestions"])) for i in self.items()], [(second, 1)])
        self.ok("DELETE", f"/api/review/{second}?only=1")
        self.assertEqual([i["id"] for i in self.items()], [other])

    def test_finishing_one_email_leaves_another_about_the_same_reservation_waiting(self):
        labelled = email(f"Confirmation code: {CODE}")
        self.reads({"bookings": [STAY]})
        waiting = self.share(labelled, "11111111-2222-3333-4444-555555555550")["on_phone"]["item_id"]
        shown = self.share(labelled, "11111111-2222-3333-4444-555555555551")["on_phone"]["item_id"]
        self.assertEqual((len(self.items()), self.count(ReviewItem)), (1, 2))
        self.ok("DELETE", f"/api/review/{shown}?only=1&keep_matches=1")
        self.assertEqual([(i["id"], i["suggestions"]) for i in self.items()], [(waiting, [STAY])])

    def test_an_answer_that_is_not_one_is_never_repeated(self):
        def fails(text):
            raise RuntimeError(text)
        for answer in (fails, lambda text: text, lambda _: "[]", lambda _: '{"bookings": 1}', lambda _: '{"bookings": ["x"]}',
                       lambda _: '{"bookings": [], "left_out": "1"}', lambda _: '{"bookings": [], "left_out": -1}', lambda _: None):
            with self.subTest():
                self.reads(answer)
                self.waits_with(applemodel.UNREAD)

    def test_an_email_with_no_text_is_not_called_empty_of_bookings(self):
        self.reads({"bookings": []})
        msg = EmailMessage()
        msg["From"], msg["Subject"] = f"a@{SENDER}", "Your booking"
        msg.add_attachment(PICTURE, maintype="image", subtype="png")
        done = self.share(msg.as_bytes())
        self.assertEqual((done["on_phone"]["suggestion_error"], self.given), (applemodel.UNREAD, []))


class OrdinaryReadersFirstTests(InTheApp):
    def partly(self, **reservation):
        node = {"@context": "https://schema.org", "@type": "LodgingReservation", "reservationNumber": CODE,
                "checkinTime": "2027-03-04T15:00:00", "checkoutTime": "2027-03-07T11:00:00",
                "reservationFor": {"@type": "LodgingBusiness", "name": "Harbour Hotel", "address": "1 Nowhere Lane"}, **reservation}
        return email(extra=f'<script type="application/ld+json">{json.dumps(node)}</script>')

    def test_the_readers_own_values_are_never_overwritten(self):
        self.reads({"bookings": [{**STAY, "origin": "Another Hotel", "start_local": "2027-03-05T16:00", "start_zone": "Europe/Lisbon"}]})
        done = self.share(self.partly())
        [found] = done["on_phone"]["suggestions"]
        self.assertEqual((found["origin"], found["start_local"], found["end_local"], found["confirmation"], found["start_zone"]),
                         ("Harbour Hotel", "2027-03-04T15:00:00", "2027-03-07T11:00:00", CODE, "Europe/Lisbon"))
        self.assertEqual((len(self.given), self.trips()), (1, []))

    def test_what_the_readers_found_waits_when_the_model_finds_nothing_or_fails(self):
        for answer, says in (({"bookings": []}, ai.NO_BOOKING), ({"reason": "slow"}, applemodel.TOO_SLOW)):
            with self.subTest(says):
                self.reads(answer)
                self.share(self.partly())
                [item] = self.items()
                self.assertEqual([(s["origin"], s["parsed"]) for s in item["suggestions"]], [("Harbour Hotel", True)])
                self.assertEqual((item["reason"], item["suggestion_error"], item["auto_read"]), ("incomplete", says, False))
                self.ok("DELETE", f"/api/review/{item['id']}")

    def test_an_incomplete_booking_beside_a_complete_one_waits_with_what_was_found(self):
        self.reads({"bookings": [STAY]})
        whole = json.dumps({"@context": "https://schema.org", "@type": "LodgingReservation", "reservationNumber": "ZZ90817",
                            "checkinTime": "2027-05-04T15:00:00", "checkoutTime": "2027-05-07T11:00:00",
                            "reservationFor": {"@type": "LodgingBusiness", "name": "Known Place", "address": {"@type": "PostalAddress", "addressLocality": "Lisbon", "addressCountry": "PT"}}})
        raw = self.partly().replace(b"</script>", f'</script><script type="application/ld+json">{whole}</script>'.encode(), 1)
        done = self.share(raw)
        self.assertEqual((done["bookings"], done["review"], self.given), (1, 1, []))
        [item] = self.items()
        self.assertEqual([(s["origin"], s["confirmation"]) for s in item["suggestions"]], [("Harbour Hotel", CODE)])

    def test_a_question_about_which_booking_it_is_outlasts_what_was_added_from_the_same_email(self):
        self.reads({"bookings": [STAY]})
        known = {"kind": "hotel", "origin": "Known Place", "start_local": "2027-05-04T15:00", "end_local": "2027-05-07T11:00", "start_zone": "Europe/Lisbon", "end_zone": "Europe/Lisbon"}
        there = {self.ok("POST", "/api/segments", known)["id"] for _ in range(2)}
        whole = json.dumps({"@context": "https://schema.org", "@type": "LodgingReservation", "reservationNumber": "ZZ90817",
                            "checkinTime": "2027-05-04T15:00:00", "checkoutTime": "2027-05-07T11:00:00",
                            "reservationFor": {"@type": "LodgingBusiness", "name": "Known Place", "address": {"@type": "PostalAddress", "addressLocality": "Lisbon", "addressCountry": "PT"}}})
        shown = self.share(self.partly().replace(b"</script>", f'</script><script type="application/ld+json">{whole}</script>'.encode(), 1))["on_phone"]
        self.assertEqual((len(shown["suggestions"]), shown["matches"], shown["segments"]), (1, 1, []))
        added = self.ok("POST", "/api/segments", {**known, "origin": "Harbour Hotel", "start_local": "2027-03-04T15:00", "end_local": "2027-03-07T11:00"})["id"]
        self.ok("DELETE", f"/api/review/{shown['item_id']}?segment={added}&only=1&keep_matches=1")
        waits = self.ok("GET", "/api/review")
        self.assertEqual((waits["items"], [{c["segment_id"] for c in m["candidates"]} for m in waits["matches"]]), ([], [there]))
        self.ok("POST", f"/api/review/{shown['item_id']}/match", {"entry": waits["matches"][0]["entry"], "segment_id": min(there)})
        waits = self.ok("GET", "/api/review")
        self.assertEqual((waits["items"], waits["matches"], self.count(ReviewItem)), ([], [], 0))

    def test_a_readers_day_wins_over_the_models_time_on_another_day(self):
        fixed = [{**STAY, "start_local": "", "start_date": "2027-03-04", "parsed": True}]
        for said, kept in (("2027-03-04T16:00", ("2027-03-04T16:00", None)), ("2027-03-05T16:00", ("", "2027-03-04"))):
            merged, _ = review.keeping_fixed(fixed, [{**STAY, "start_local": said}])
            [one] = applemodel.with_one_day_each(merged, fixed)
            self.assertEqual((one["start_local"], one.get("start_date")), kept)
        merged, _ = review.keeping_fixed([{**STAY, "parsed": True}], [{**STAY, "start_local": "", "start_date": "2027-03-09"}])
        [one] = applemodel.with_one_day_each(merged, [{**STAY, "parsed": True}])
        self.assertEqual((one["start_local"], "start_date" in one), (STAY["start_local"], False))

    def test_a_later_email_about_a_booking_is_followed_without_asking_the_model(self):
        self.reads({"bookings": [STAY]})
        item = self.share()["on_phone"]["item_id"]
        self.confirm(item, STAY)
        self.given.clear()
        done = self.share(email(f"Your stay {CODE} is coming up. Reservation {CODE}", day="Tue, 03 Feb 2026 10:00:00 +0000"))
        self.assertEqual((done["attached"], done["review"], self.given), (True, 0, []))


class ConfirmingTests(InTheApp):
    def test_a_confirmed_booking_has_the_day_and_the_sender_and_no_email(self):
        self.reads({"bookings": [STAY]})
        segment = self.confirm(self.share()["on_phone"]["item_id"], STAY)
        self.assertEqual((self.items(), self.ok("GET", f"/api/segments/{segment}/emails")), ([], {"emails": []}))
        with db.session() as conn:
            [noted] = stored_mail.attached(conn, segment)
        self.assertEqual((noted["sender_domain"], noted["received"]), (SENDER, "2026-02-02"))
        [trip] = self.trips()
        self.assertEqual((trip["emails"], trip["segments"][0]["has_email"]), (0, False))
        self.ok("DELETE", f"/api/segments/{segment}")
        self.assertEqual(self.count(StoredMessage), 0)

    def test_the_same_delivery_twice_is_one_item_and_one_question(self):
        self.reads({"bookings": [STAY]})
        first, again = (self.share(item="11111111-2222-3333-4444-555555555555") for _ in range(2))
        self.assertEqual((first["review"], again["review"], len(self.given)), (1, 0, 1))
        self.assertEqual((again["on_phone"]["item_id"], again["on_phone"]["suggestions"]), (first["on_phone"]["item_id"], [STAY]))
        self.assertIn(BODY, again["on_phone"]["email"]["text"])

    def test_nothing_is_written_until_the_model_has_answered(self):
        seen = []

        def looks(_):
            seen.append([self.count(m) for m in (ReviewItem, StoredMessage, ScannedMessage)])
            return json.dumps({"bookings": [STAY]})
        self.reads(looks)
        self.share()
        self.assertEqual((seen, self.count(ReviewItem)), ([[0, 0, 0]], 1))


class BusyModelTests(InTheApp):
    def test_waypoint_answers_and_saves_while_the_model_reads(self):
        reading, finish = threading.Event(), threading.Event()

        def slowly(_):
            reading.set()
            finish.wait(30)
            return json.dumps({"bookings": [STAY]})
        self.reads(slowly)
        done = []
        sharing = threading.Thread(target=lambda: done.append(self.share()))
        sharing.start()
        self.addCleanup(finish.set)
        self.assertTrue(reading.wait(30))
        self.ok("POST", "/api/trips", {"name": "Made meanwhile"})
        self.assertEqual([t["name"] for t in self.trips()], ["Made meanwhile"])
        second = self.share(eml("flight_jsonld"))
        self.assertEqual((second["bookings"], done), (1, []))
        finish.set()
        sharing.join(30)
        self.assertEqual(done[0]["review"], 1)


class ClosedMeanwhileTests(InTheApp):
    ANOTHER_KEY = "another-made-up-key-for-the-phone-tests"

    def answered(self, meanwhile, answer=None):
        def reader(text):
            self.given.append(text)
            meanwhile()
            return json.dumps(answer or {"bookings": [STAY]})
        phone.use_reader(reader)
        body = {"kind": "file", "name": "Booking.eml", "file": base64.b64encode(email()).decode()}
        with no_leaks(self, *CANARIES, *READ_FROM_IT):
            status, reply = self.req("POST", SHARE, body)
        self.assertEqual((len(self.given), db._engines), (1, {}))
        return status, reply

    def test_a_share_that_a_stop_overtakes_says_so_and_writes_nothing(self):
        self.assertEqual(self.answered(phone.stop), (503, {"error": review_api.CLOSED_ON_PHONE}))
        self.assertFalse(db.on_phone())
        phone.start(self.folder, KEY)
        self.assertEqual([self.count(m) for m in (ReviewItem, StoredMessage, ScannedMessage)], [0, 0, 0])
        self.holds_none_of(*CANARIES, SENDER)

    def test_it_is_never_filed_in_a_database_that_was_opened_since(self):
        def deleted():
            phone.stop()
            shutil.rmtree(self.folder)
            phone.start(self.folder, self.ANOTHER_KEY)

        def reopened():
            phone.stop()
            phone.start(self.folder, KEY)
        for meanwhile in (reopened, deleted):
            with self.subTest(meanwhile.__name__):
                self.given.clear()
                self.assertEqual(self.answered(meanwhile), (503, {"error": review_api.CLOSED_ON_PHONE}))
                self.assertEqual([self.count(m) for m in (ReviewItem, StoredMessage, ScannedMessage)], [0, 0, 0])
                self.holds_none_of(*CANARIES, SENDER)

    def test_a_stop_in_the_middle_of_writing_leaves_nothing(self):
        for name in ("_suggest_on_phone", "_note_unkept"):
            with self.subTest(name):
                self.given.clear()
                real = getattr(scan, name)

                def stops(*args, real=real):
                    phone.stop()
                    return real(*args)
                with mock.patch.object(scan, name, stops):
                    status, reply = self.answered(lambda: None)
                self.assertEqual((status, reply), (503, {"error": review_api.CLOSED_ON_PHONE}))
                phone.start(self.folder, KEY)
                self.assertEqual([self.count(m) for m in (ReviewItem, StoredMessage, ScannedMessage)], [0, 0, 0])

    def test_a_stop_waits_for_the_last_step_of_a_share_and_what_it_wrote_is_there(self):
        committing, stopping = threading.Event(), []
        commit = db.Connection.commit

        def slowly(conn):
            if self.given and not committing.is_set():
                committing.set()
                stopping.append(threading.Thread(target=phone.stop))
                stopping[0].start()
                stopping[0].join(0.3)
                self.assertTrue(stopping[0].is_alive() and db.on_phone())
            commit(conn)
        with mock.patch.object(db.Connection, "commit", slowly):
            status, reply = self.answered(lambda: None)
        stopping[0].join(30)
        self.assertEqual((status, reply["review"], db.on_phone()), (200, 1, False))
        phone.start(self.folder, KEY)
        self.assertEqual([item["id"] for item in self.items()], [reply["on_phone"]["item_id"]])

    def test_an_email_with_no_booking_needs_no_open_database(self):
        status, reply = self.answered(phone.stop, {"bookings": [], "left_out": 0})
        self.assertEqual((status, reply["review"], reply["on_phone"]["item_id"]), (200, 0, None))

    def test_the_reader_is_still_there_after_any_number_of_stops(self):
        self.reads({"bookings": [STAY]})
        for _ in range(4):
            phone.stop()
            phone.start(self.folder, KEY)
        self.assertEqual(self.share()["on_phone"]["suggestions"], [STAY])

    def test_a_share_after_the_stop_is_refused_before_anything_is_read(self):
        self.reads({"bookings": [STAY]})
        phone.stop()
        with self.assertRaisesRegex(RuntimeError, phone.NOT_STARTED):
            self.share()
        self.assertEqual((self.given, db._engines), ([], {}))


class RestoredMeanwhileTests(InTheApp):
    def test_an_email_that_a_restore_overtakes_waits_in_the_phones_own_mailbox(self):
        def gone(rows, _):
            rows.clear()

        def renumbered(rows, at):
            rows[0][at("id")] = 7

        def a_servers(rows, at):
            for name, value in {"id": 1, "owner_sub": "a-made-up-member", "address": "jane@example.com", "status": "connected"}.items():
                rows[0][at(name)] = value
        for change, kept_in in ((lambda rows, at: None, 1), (gone, 1), (renumbered, 7), (a_servers, 2)):
            with self.subTest(kept_in=kept_in):
                data = json.loads(gzip.decompress(phone.handle("GET", "/api/backup", {}, b"")[2]))
                self.assertEqual(data["tables"]["review_items"]["rows"], [])
                change(data["tables"]["mailboxes"]["rows"], data["tables"]["mailboxes"]["columns"].index)
                raw = gzip.compress(json.dumps(data).encode())

                def restores(_, raw=raw):
                    sent = {"Origin": "waypoint-local://waypoint.local", "X-Waypoint": "1"}
                    self.assertEqual(phone.handle("POST", "/api/restore", sent, raw)[0], 200)
                    return json.dumps({"bookings": [STAY]})
                self.reads(restores)
                found = self.share()["on_phone"]
                self.assertEqual([item["id"] for item in self.items()], [found["item_id"]])
                with db.session() as conn:
                    self.assertEqual(conn.execute(select(ReviewItem.mailbox_id)).scalars(), [kept_in])
                self.ok("DELETE", f"/api/review/{found['item_id']}")


class GateCodeTests(InTheApp):
    def parked(self, *pictures):
        self.reads({"bookings": [PARKING]})
        return self.share(email(pictures=pictures))["on_phone"]["item_id"]

    def codes(self):
        with db.session() as conn:
            return [dict(r) for r in conn.execute(select(SegmentCode.segment_id, SegmentCode.content)).fetchall()]

    def test_the_one_picture_of_the_gates_code_goes_with_the_booking(self):
        with no_leaks(self, *CANARIES, database=self.folder):
            segment = self.confirm(self.parked(PICTURE, QR), PARKING)
        [trip] = self.trips()
        self.assertEqual(trip["segments"][0]["gate_code"], {"state": "ready", "day": "2026-02-02"})
        self.assertEqual(phone.handle("GET", f"/api/segments/{segment}/code", {}, b"")[2], QR)
        with db.session() as conn:
            [content] = conn.execute(select(StoredMessage.content)).scalars()
        self.assertEqual(json.loads(secretbox.decrypt(content))["images"], [])
        self.assertNotIn(base64.b64encode(PIXELS).decode()[:20], self.opened())
        self.ok("DELETE", f"/api/segments/{segment}")
        self.assertEqual((self.codes(), self.count(StoredMessage)), ([], 0))

    def test_a_dismissed_item_takes_the_picture_with_it(self):
        self.ok("DELETE", f"/api/review/{self.parked(QR)}")
        self.assertEqual((self.count(StoredMessage), self.codes()), (0, []))

    def test_finishing_as_the_page_does_leaves_no_item_note_or_picture(self):
        for query in ("only=1&keep_matches=1", "suggestion=1"):
            item = self.parked(QR)
            self.assertEqual((self.count(ReviewItem), self.count(StoredMessage)), (1, 1))
            self.ok("DELETE", f"/api/review/{item}?{query}")
            if query == "suggestion=1":
                self.ok("DELETE", f"/api/review/{item}?only=1&keep_matches=1")
            self.assertEqual((self.count(ReviewItem), self.count(StoredMessage), self.codes()), (0, 0, []))
            self.holds_none_of(*CANARIES)

    def test_finishing_with_the_booking_added_keeps_its_note_and_picture_until_it_is_removed(self):
        item = self.parked(QR)
        segment = self.ok("POST", "/api/segments", {**{k: PARKING[k] for k in ("kind", "origin", "start_local", "end_local")}, "start_zone": "Europe/Lisbon", "end_zone": "Europe/Lisbon"})["id"]
        self.ok("DELETE", f"/api/review/{item}?segment={segment}&only=1&keep_matches=1")
        self.assertEqual((self.count(ReviewItem), self.count(StoredMessage), [c["segment_id"] for c in self.codes()]), (0, 1, [segment]))
        self.ok("DELETE", f"/api/segments/{segment}")
        self.assertEqual((self.count(StoredMessage), self.codes()), (0, []))

    def test_several_pictures_keep_none_and_open_no_choice(self):
        segment = self.confirm(self.parked(QR, OTHER_QR), PARKING)
        [trip] = self.trips()
        self.assertEqual((trip["segments"][0]["id"], trip["segments"][0]["gate_code"], self.codes()), (segment, None, []))
        self.assertNotIn(base64.b64encode(QR).decode()[:40], self.opened())

    def test_a_picture_that_is_no_code_is_not_kept(self):
        self.parked(jpeg(900, 300))
        self.assertNotIn(base64.b64encode(jpeg(900, 300)).decode()[:40], self.opened())

    def add(self, found):
        return self.ok("POST", "/api/segments", {**{k: v for k, v in found.items() if k in ("kind", "provider", "origin", "confirmation", "start_local", "end_local")},
                                                 "start_zone": "Europe/Lisbon", "end_zone": "Europe/Lisbon"})["id"]

    def test_the_code_goes_with_the_parking_added_while_the_rest_of_the_email_waits(self):
        self.reads({"bookings": [PARKING, STAY]})
        item = self.share(email(pictures=[QR]))["on_phone"]["item_id"]
        parking = self.add(PARKING)
        self.ok("DELETE", f"/api/review/{item}?suggestion=1&segment={parking}")
        self.assertEqual([[s["kind"] for s in i["suggestions"]] for i in self.items()], [["hotel"]])
        self.ok("DELETE", f"/api/review/{item}")
        self.assertEqual((self.items(), [c["segment_id"] for c in self.codes()]), ([], [parking]))
        self.assertEqual(phone.handle("GET", f"/api/segments/{parking}/code", {}, b"")[2], QR)

    def test_a_reminder_brings_the_code_to_a_booking_already_there(self):
        self.confirm(self.parked(), PARKING)
        done = self.share(email(f"Your stay {CODE} is coming up. Reservation {CODE}", day="Tue, 03 Feb 2026 10:00:00 +0000", pictures=[QR]))
        self.assertTrue(done["attached"])
        self.assertEqual(len(self.codes()), 1)
        self.assertEqual(self.trips()[0]["segments"][0]["gate_code"], {"state": "ready", "day": "2026-02-03"})


class WhatTheConfirmPageIsToldTests(InTheApp):
    def test_the_app_says_it_has_no_server(self):
        self.assertIs(self.ok("GET", "/api/state")["on_phone"], True)

    def test_the_reply_names_the_bookings_the_email_added(self):
        done = self.share(eml("flight_jsonld"))
        [trip] = self.trips()
        self.assertEqual((done["bookings"], done["on_phone"]["segments"]), (1, [s["id"] for s in trip["segments"]]))
        again = self.share(eml("flight_jsonld"), item="11111111-2222-3333-4444-555555555555")
        self.assertEqual((again["bookings"], again["on_phone"]["segments"]), (0, done["on_phone"]["segments"]))

    def test_the_reply_names_the_booking_a_later_email_is_about(self):
        self.reads({"bookings": [STAY]})
        first = self.share()["on_phone"]
        segment = self.confirm(first["item_id"], STAY)
        later = self.share(email(f"Your stay {CODE} is coming up. Reservation {CODE}", day="Tue, 03 Feb 2026 10:00:00 +0000"))
        self.assertEqual((first["segments"], later["attached"], later["on_phone"]["segments"]), ([], True, [segment]))

    def test_it_counts_what_could_not_be_read_and_never_says_the_ai(self):
        wrong, flying = {**STAY, "confirmation": "NOTTHERE9"}, {**FLIGHT, "end_local": "2027-03-06T10:05"}
        caution = applemodel.TAKEN_FOR["cancellation"]
        for answer, says, left_out in (({"bookings": [STAY]}, None, 0), ({"bookings": [STAY, wrong]}, None, 1), ({"bookings": [STAY, STAY, wrong]}, None, 1),
                                       ({"bookings": [STAY, wrong], "left_out": 2}, None, 3), ({"bookings": [flying]}, None, 1), ({"bookings": [STAY, flying]}, None, 1),
                                       ({"bookings": [wrong]}, None, 1), ({"bookings": [wrong], "left_out": 1}, None, 2), ({"bookings": [], "left_out": 1}, None, 1),
                                       ({"bookings": [STAY, wrong], "taken_for": ["cancellation"]}, caution, 1), ({"bookings": [], "left_out": 2, "taken_for": ["cancellation"]}, caution, 2),
                                       ({"bookings": [STAY], "taken_for": ["cancellation"]}, caution, 0)):
            with self.subTest(str(answer)[-60:]):
                self.reads(answer)
                done = self.share(item="11111111-2222-3333-4444-555555555555")["on_phone"]
                again = self.share(item="11111111-2222-3333-4444-555555555555")["on_phone"]
                for shown in (done, again):
                    self.assertEqual((shown["says"], shown["left_out"], shown["try_again"]), (says, left_out, True))
                self.ok("DELETE", f"/api/review/{done['item_id']}")

    def test_only_a_missing_model_is_not_worth_another_try(self):
        for reason, says in applemodel.REASONS.items():
            with self.subTest(reason):
                self.reads({"reason": reason})
                shown = self.share()["on_phone"]
                self.assertEqual((shown["says"], shown["left_out"], shown["try_again"]), (says, 0, reason != "unavailable"))
                self.ok("DELETE", f"/api/review/{shown['item_id']}")
        self.assertEqual(applemodel.told(ai.NO_BOOKING), (None, 0, True))

    def test_it_names_none_while_everything_waits_or_nothing_was_found(self):
        for answer in ({"bookings": [STAY]}, {"bookings": []}, {"reason": "slow"}):
            with self.subTest(str(answer)[:20]):
                self.reads(answer)
                self.assertEqual(self.share()["on_phone"]["segments"], [])


class OnlyOneWayInTests(InTheApp):
    def test_no_ollama_address_is_used_on_the_phone(self):
        with db.session() as conn:
            db.set_setting(conn, sk.AI_OLLAMA_URL, "http://ollama.local:11434")
            db.set_setting(conn, sk.AI_OLLAMA_MODEL, "llama3.1")
            self.assertIsNone(ai.mail_config(conn))
        with mock.patch.object(tls, "urlopen", side_effect=AssertionError("something was sent")):
            self.share(email(pictures=[QR, OTHER_QR]))
        self.assertFalse(self.ok("GET", "/api/state")["ai"])

    def test_only_a_shared_email_reaches_apples_model(self):
        root = Path(applemodel.__file__).resolve().parents[2]
        calls = {name: sorted(str(p.relative_to(root)) for p in root.rglob("*.py") if f"applemodel.{name}(" in p.read_text()) for name in ("read", "use")}
        self.assertEqual(calls, {"read": ["domain/mail/scan.py"], "use": ["server/phone.py"]})
        self.assertEqual((root / "domain/mail/scan.py").read_text().count("_ask_apples_model("), 2)
        self.assertEqual((root / "domain/mail/scan.py").read_text().count("applemodel.read("), 1)


class OnAServerNothingChangesTests(ScanCase):
    def share(self, raw):
        with no_leaks(self, *CANARIES, *READ_FROM_IT):
            result = shared.file_into(self.mailbox, raw, NOW)
        self.assertEqual(found_in_database(self.path, CANARIES), [])
        return result

    def test_a_shared_email_is_kept_as_before_and_apples_model_is_never_asked(self):
        with mock.patch.object(applemodel, "_reader", mock.Mock(side_effect=AssertionError("asked"))):
            done = self.share(email(pictures=[PICTURE]))
        self.assertEqual(done, scan.SharedResult(0, 1, False, None))
        [message_id] = self.read(lambda conn: list(conn.execute(select(ReviewItem.message_id)).scalars()))
        kept = self.read(lambda conn: stored_mail.get(conn, self.mailbox, message_id))
        self.assertEqual((message_id.startswith("shared-"), kept["subject"], BODY in kept["text"], kept["images"]), (True, SUBJECT, True, 1))
        [item] = self.items()
        self.assertEqual((item["has_email"], item["subject"], item["suggestions"], item["suggestion_error"]), (True, SUBJECT, [], None))

    def test_a_restored_note_from_a_phone_is_no_email_there_either(self):
        with db.session() as conn:
            conn.execute(insert(ReviewItem).values(mailbox_id=self.mailbox, message_id=stored_mail.UNKEPT + "1", sender_domain=SENDER, reason="no_markup", created=NOW))
            stored_mail.note(conn, self.mailbox, stored_mail.UNKEPT + "1", SENDER, "2026-02-02", NOW)
            self.assertIsNone(stored_mail.get(conn, self.mailbox, stored_mail.UNKEPT + "1"))
            self.assertEqual((stored_mail.subjects(conn, [self.mailbox]), stored_mail.held(conn, [self.mailbox])), ({}, set()))
            [item] = review.listing(conn, "u-jane")
        self.assertEqual((item["has_email"], item["subject"]), (False, None))

    def test_a_booking_with_a_missing_field_is_still_refused_from_ollama(self):
        for missing in ("origin", "start_local", "end_local"):
            with self.subTest(missing), self.assertRaisesRegex(ai.AiError, ai.BAD_REPLY):
                ai.booking({k: v for k, v in STAY.items() if k != missing}, WORDS)
        with self.assertRaises(ai.AiError):
            ai.booking({**STAY, "start_local": "2027-03-04"}, WORDS)
        with self.assertRaises(ai.AiError):
            ai.booking({**FLIGHT, "origin": "Lisbon"}, WORDS)


if __name__ == "__main__":
    unittest.main()
