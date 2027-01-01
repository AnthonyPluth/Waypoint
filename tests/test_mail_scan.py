import base64
import email
import email.message
import email.policy
import json
import os
import threading
import time
import unittest
import urllib.parse
from collections import Counter
from datetime import date, datetime, timedelta
from pathlib import Path
from unittest import mock

from sqlalchemy import delete, insert, select, update

from tests.privacy import no_leaks
from tests.shared import TODAY, DbCase, fetch
from tests.test_gmail import CLIENT_ID, CLIENT_SECRET, FakeGoogle, Google, GoogleCase
from waypoint import oidc, tls
from waypoint.domain import loyalty, people, trips, visibility
from waypoint.domain.mail import ai, extract, ingest, query, review, scan, triage
from waypoint.domain.visibility import Viewer
from waypoint.providers import gmail
from waypoint.server.api import mailboxes as mailboxes_api
from waypoint.server.common import ApiError
from waypoint.server import jobs
from waypoint.storage import db, secretbox, stored_mail
from waypoint.storage.models import (IgnoredSender, Mailbox, ReviewItem, ScannedMessage, Segment, SegmentMessage, SegmentTraveler, StoredMessage,
                                     TrustedSender)

FIXTURES = Path(__file__).parent / "fixtures" / "mail"
NOW = 1_790_000_000.0
REFRESH, ADDRESS = "refresh-jane-1", "jane@gmail.example"
CANARIES = ("CANARY-BODY-FLIGHT-JSONLD-7Q2X", "CANARY-BODY-FLIGHT-MICRODATA-3K8D", "CANARY-BODY-HOTEL-5R1M",
            "CANARY-BODY-CAR-9T4V", "CANARY-BODY-TRAIN-2W6Z", "CANARY-BODY-NOMARKUP-6H9C", "CANARY-BODY-INCOMPLETE-4N7P",
            "CANARY-SUBJECT-NOMARKUP-8B3F", "CANARY-BODY-UTCLOCAL-4G8J", "CANARY-BODY-UTCCONV-6M2W", "CANARY-BODY-UTCNONE-9P5D",
            "CANARY-BODY-OFFSET-3C7H", "CANARY-BODY-OVERNIGHT-8R4Y", "CANARY-BODY-LODGING-EN-6V3T", "CANARY-BODY-LODGING-JA-2N9X")
UTC_FIXTURES = ("utc_marked_local_in_text", "utc_marked_converted_in_text", "utc_marked_no_times_in_text", "offset_marked_times",
                "utc_marked_overnight")


def eml(name: str) -> bytes:
    return (FIXTURES / f"{name}.eml").read_bytes()


def b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).decode().rstrip("=")


ATTACHED = b"\x89PNG\r\n\x1a\n" + b"CANARY-IMAGE-BYTES-3Z6V" + bytes(24)
REMOTE = b"GIF89a" + b"CANARY-REMOTE-BYTES-5K1W" + bytes(8)
REMOTE_URL = "https://images.example/hero.gif?t=CANARY-IMAGE-URL-8D4Q"
PICTURE_CANARIES = ("CANARY-IMAGE-BYTES-3Z6V", "CANARY-REMOTE-BYTES-5K1W", "CANARY-IMAGE-URL-8D4Q")


def with_pictures(name: str) -> bytes:
    base = email.message_from_bytes(eml(name), policy=email.policy.default)
    pictures = f'<img src="cid:logo@example.example" alt="Logo"><img src="{REMOTE_URL}" alt="Hero">'
    msg = email.message.EmailMessage()
    for header in ("From", "To", "Subject", "Date", "Message-ID"):
        msg[header] = base[header]
    msg.set_content(str(base.get_body(("html",)).get_content()).replace("</body>", f"{pictures}</body>"), subtype="html")
    msg.add_related(ATTACHED, "image", "png", cid="<logo@example.example>")
    return msg.as_bytes()


def remote_pictures(found=("image/gif", REMOTE)):
    return mock.patch.object(scan.mailimages, "Fetcher", return_value=lambda url: found)


class FakeGmail(FakeGoogle):

    def do_GET(self):
        g = self.server
        url = urllib.parse.urlsplit(self.path)
        q = dict(urllib.parse.parse_qsl(url.query))
        token = self.headers.get("Authorization", "").removeprefix("Bearer ")
        if url.path == "/gmail/v1/users/me/profile" and token in g.owners:
            return self.reply({"emailAddress": g.owners[token], "historyId": g.history_id})
        if not url.path.startswith("/gmail/v1/users/me/"):
            return super().do_GET()
        if token not in g.owners:
            return self.reply({"error": "unauthorized"}, 401)
        rest = url.path.removeprefix("/gmail/v1/users/me")
        if rest == "/labels":
            return self.reply({"labels": g.mailbox_labels})
        if rest.startswith("/labels/"):
            label = urllib.parse.unquote(rest.removeprefix("/labels/"))
            if label not in {x["id"] for x in g.mailbox_labels}:
                return self.reply({"error": "not_found"}, 404)
            return self.reply({"id": label, "messagesTotal": len(g.label_mail.get(label, []))})
        if rest == "/messages" and "labelIds" in q:
            g.label_queries.append(q["labelIds"])
            ids = g.label_mail.get(q["labelIds"], [])
            return self.reply({"messages": [{"id": i, "threadId": i} for i in ids]} if ids else {"resultSizeEstimate": 0})
        if rest == "/messages":
            g.queries.append(q["q"])
            page = int(q.get("pageToken") or 0)
            ids = g.matches[page * g.page:(page + 1) * g.page]
            out = {"messages": [{"id": i, "threadId": i} for i in ids]} if ids else {"resultSizeEstimate": 0}
            if g.list_rate_limited > 0:
                g.list_rate_limited -= 1
                return self.reply({"error": "rateLimitExceeded"}, 429)
            if (page + 1) * g.page < len(g.matches):
                out["nextPageToken"] = str(page + 1)
            return self.reply(out)
        if rest.startswith("/messages/"):
            mid = urllib.parse.unquote(rest.removeprefix("/messages/"))
            if q.get("format") == "metadata":
                if g.rate_limited > 0:
                    g.rate_limited -= 1
                    return self.reply({"error": "rateLimitExceeded"}, 429)
                g.heads.append(mid)
                if mid not in g.mail:
                    return self.reply({"error": "not_found"}, 404)
                return self.reply(head_of(g, mid))
            assert q.get("format") == "raw", "a scan reads the raw message or its headers, nothing more"
            g.fetched.append(mid)
            if mid == g.fail_on:
                return self.reply({"error": "backend_error"}, 500)
            if mid not in g.mail:
                return self.reply({"error": "not_found"}, 404)
            return self.reply({"id": mid, "raw": b64(g.mail[mid]), **({"internalDate": arrived[mid]} if mid in (arrived := getattr(g, "arrived", {})) else {})})
        if rest == "/history":
            g.history_calls.append(q)
            if g.history_gone:
                return self.reply({"error": "not_found"}, 404)
            return self.reply({"history": [{"messagesAdded": [{"message": {"id": i}} for i in g.added]}]})
        return self.reply({"error": "not_found"}, 404)


def head_of(g, mid) -> dict:
    parsed = email.message_from_bytes(g.mail[mid], policy=email.policy.default)
    body = parsed.get_body(("plain", "html"))
    text = " ".join(str(body.get_content()).split()) if body is not None else ""
    return {"id": mid, "snippet": g.snippets.get(mid, text[:100]), "labelIds": g.labels.get(mid, ["INBOX"]),
            "payload": {"headers": [{"name": "From", "value": parsed.get("From", "")}, {"name": "Subject", "value": parsed.get("Subject", "")}]}}


def reset(g) -> None:
    g.grants.clear(); g.live.clear(); g.revoked.clear(); g.calls.clear(); g.owners.clear(); g.emails.clear()
    g.refresh_fails, g.revoke_status = None, 200
    g.mail, g.matches, g.added, g.queries, g.fetched, g.history_calls = {}, [], [], [], [], []
    g.rate_limited = g.list_rate_limited = 0
    g.fail_on, g.history_gone, g.history_id, g.page = None, False, "200", 100
    g.heads, g.snippets, g.labels = [], {}, {}
    g.mailbox_labels, g.label_mail, g.label_queries = [], {}, []
    g.arrived = {}


def serve_fake_gmail(case) -> Google:
    g = Google(FakeGmail)
    threading.Thread(target=g.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True).start()
    case.addClassCleanup(g.server_close)
    case.addClassCleanup(g.shutdown)
    patch = mock.patch.object(gmail, "HOSTS", g.hosts())
    patch.start()
    case.addClassCleanup(patch.stop)
    return g


def refusing_ai_hosts(case, asked):
    real = tls.urlopen

    def guarded(req, timeout, **kwargs):
        url = req.full_url if hasattr(req, "full_url") else req
        if urllib.parse.urlsplit(url).port != case.google.server_port:
            asked.append(url)
            raise AssertionError(f"a request went to {url}")
        return real(req, timeout, **kwargs)
    return mock.patch.object(tls, "urlopen", guarded)


def guest(name, *aliases):
    return {"display_name": name, "first_name": None, "legal_name": None, "aliases": list(aliases)}


class ScanCase(DbCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        env = mock.patch.dict(os.environ, {"GOOGLE_CLIENT_ID": CLIENT_ID, "GOOGLE_CLIENT_SECRET": CLIENT_SECRET})
        env.start()
        cls.addClassCleanup(env.stop)
        cls.google = serve_fake_gmail(cls)

    def setUp(self):
        super().setUp()
        reset(self.google)
        scan._notices.clear()
        for sub, name in (("u-jane", "Jane Doe"), ("u-sam", "Sam Doe")):
            oidc.remember_user(self.c, sub, f"{sub}@example.com", name, None)
        self.jane = Viewer(people.person_for_sub(self.c, "u-jane"))
        self.sam = Viewer(people.person_for_sub(self.c, "u-sam"))
        self.mia = people.add_guest(self.c, guest("Mia Rose Doe", "DOE/MIA MISS"))["id"]
        assert self.jane.person_id is not None
        loyalty.add(self.c, {"person_id": self.jane.person_id, "kind": "airline", "program": "Other", "number": "FXLOY-4400123",
                             "expiry": None, "notes": None})
        self.mailbox = self.connect("u-jane", ADDRESS, REFRESH)

    def connect(self, owner, address, refresh) -> int:
        self.google.live.add(refresh)
        self.google.emails[refresh] = address
        self.c.execute(insert(Mailbox).values(owner_sub=owner, address=address, token=secretbox.encrypt(refresh),
                                              history_id="100", status="connected", created=1.0))
        mailbox_id = self.c.execute(select(Mailbox.id).where(Mailbox.address == address)).scalar()
        self.c.commit()
        return int(mailbox_id)

    def put(self, *names, as_id=None) -> list[str]:
        ids = []
        for name in names:
            mid = as_id or f"msg-{name}"
            self.google.mail[mid] = eml(name)
            if mid not in self.google.matches:
                self.google.matches.append(mid)
                self.google.added.append(mid)
            ids.append(mid)
        return ids

    def add_mail(self, mid: str, raw: bytes) -> None:
        self.google.mail[mid] = raw
        self.google.matches.append(mid)
        self.google.added.append(mid)

    def scan(self, mailbox_id=None, now=NOW, today=TODAY, again=False, backfill=False) -> scan.Result:
        return scan.scan(mailbox_id or self.mailbox, now, today, again, backfill)

    def read(self, fn):
        with db.session() as conn:
            return fn(conn)

    def segments(self, viewer=None) -> list[trips.SegmentOut]:
        who = viewer or self.jane
        def stored(conn):
            made = [trips.segment_made(conn, who, seg.id) for seg in visibility.visible_segments(conn, who)]
            return sorted((m for m in made if m), key=lambda m: (m["start_local"], m["id"]))
        return self.read(stored)

    def row(self) -> dict:
        return self.read(lambda conn: db.rows(conn.execute(select(Mailbox).where(Mailbox.id == self.mailbox)))[0])

    def scanned(self) -> dict[str, str]:
        return self.read(lambda conn: dict(conn.execute(select(ScannedMessage.message_id, ScannedMessage.outcome)).fetchall()))

    def items(self, owner="u-jane") -> list[review.ItemOut]:
        return self.read(lambda conn: review.listing(conn, owner))


class SearchTests(ScanCase):
    def test_the_search_is_for_the_whole_mailbox_without_spam_or_trash_since_18_months_ago(self):
        self.assertEqual(self.scan().state, "done")
        [q] = self.google.queries
        self.assertEqual(q, "-in:spam -in:trash after:2025/03/23")

    def test_a_search_for_a_look_back_has_no_date_and_the_others_keep_theirs(self):
        self.assertEqual(query.build(None), "-in:spam -in:trash")
        self.assertEqual(query.build(None, ["b.example", "a.example"]), "-in:spam -in:trash -from:a.example -from:b.example")
        self.assertEqual(self.scan().state, "done")
        self.assertEqual(self.scan(now=NOW + 4 * 3600).state, "done")
        self.assertEqual(self.scan(now=NOW + 8 * 3600, backfill=True).state, "done")
        self.assertEqual(self.google.queries, ["-in:spam -in:trash after:2025/03/23", "-in:spam -in:trash after:2026/09/19", "-in:spam -in:trash"])

    def test_the_search_covers_booking_agencies_travel_portals_and_cruise_lines(self):
        senders = set(query.SENDERS)
        self.assertLessEqual({"chasetravel.com", "capitalonetravel.com", "perk.com", "amextravel.com", "expedia.com"}, senders)
        self.assertLessEqual({"carnival.com", "royalcaribbean.com", "ncl.com", "princess.com", "vikingcruises.com", "disneycruise.com"}, senders)

    def test_disneys_booking_mail_from_its_vacations_domain_is_read_on_its_sender_alone(self):
        self.assertIn("familyvacations-disneycruise.com", query.SENDERS)
        head = triage.Head("Hello", "familyvacations-disneycruise.com", "", frozenset())
        self.assertEqual(triage.decide(head), "read")

    def test_an_ignored_sender_is_left_out_of_the_search_once_each(self):
        q = query.build(date(2026, 1, 31), ["a.example", "a.example"])
        self.assertEqual(q, "-in:spam -in:trash -from:a.example after:2026/01/31")

    def test_a_banks_mail_has_to_be_about_travel_to_be_read(self):
        self.assertEqual(triage.decide(triage.Head("Your statement is ready", "chase.com", "reservation", frozenset())), "skip")
        self.assertEqual(triage.decide(triage.Head("Your trip: flight itinerary", "chase.com", "", frozenset())), "read")
        self.assertNotIn("chase.com", query.SENDERS)
        self.assertNotIn("capitalone.com", query.SENDERS)

    def test_a_senders_ignored_by_its_owner_are_left_out_of_the_search(self):
        self.read(lambda conn: __import__("waypoint.domain.mail.review", fromlist=["x"]))
        self.assertEqual(query.build(date(2026, 1, 31), ["b.example", "a.example", "a.example"]).count("-from:"), 2)
        self.assertIn(" -from:a.example -from:b.example after:2026/01/31", query.build(date(2026, 1, 31), ["b.example", "a.example"]))

    def test_the_search_is_paged_and_only_ids_are_asked_for(self):
        self.google.page = 2
        ids = self.put("flight_jsonld", "hotel_jsonld", "car_jsonld", "train_jsonld", "no_markup")
        result = self.scan()
        self.assertEqual((result.state, result.messages), ("done", 5))
        self.assertEqual(sorted(self.google.fetched), sorted(ids))
        self.assertEqual(len(self.google.queries), 3)


def plain_mail(sender: str, subject: str, text: str) -> bytes:
    msg = email.message.EmailMessage()
    msg["From"], msg["To"], msg["Subject"], msg["Date"] = sender, ADDRESS, subject, "Mon, 05 Oct 2026 10:00:00 +0000"
    msg.set_content(text)
    return msg.as_bytes()


UNLISTED = ("Harbour Stays <reservations@harbour-stays.example>", "Lodge Portal <noreply@lodge-portal.example>",
            "Card Travel <travel@card-travel.example>", "Reservations <system@booking-engine.example>")
LOOKALIKES = (("Harbour Stays <noreply@harbour-stays.example>", "Your verification code", "Your code is 482913. Use it to sign in to your reservation account."),
              ("Harbour Rewards <news@harbour-stays.example>", "Harbour newsletter: autumn deals", "Reservation offers, hotel deals and more."),
              ("Harbour Stays <support@harbour-stays.example>", "Thank you for contacting Harbour Stays", "We have received your message about a reservation."),
              ("Jane Doe <jane@friend.example>", "Re: Your reservation", "Thanks, see you at check-in."))


class TriageScanTests(ScanCase):
    def test_confirmations_from_senders_nobody_listed_are_read_and_their_bodies_fetched(self):
        for n, sender in enumerate(UNLISTED):
            self.add_mail(f"u{n}", plain_mail(sender, f"Your reservation is confirmed ({n})", "Check-in 21 Nov, check-out 27 Nov. Reservation number HX4471."))
        result = self.scan()
        self.assertEqual((result.state, result.found, result.messages, result.skipped, result.capped), ("done", 4, 4, 0, False))
        self.assertEqual(sorted(self.google.fetched), ["u0", "u1", "u2", "u3"])
        self.assertEqual(sorted(self.google.heads), ["u0", "u1", "u2", "u3"])

    def test_one_time_codes_newsletters_auto_replies_and_replies_are_skipped_without_fetching_a_body(self):
        for n, (sender, subject, text) in enumerate(LOOKALIKES):
            self.add_mail(f"l{n}", plain_mail(sender, subject, text))
        result = self.scan()
        self.assertEqual((result.messages, result.skipped, result.review), (0, 4, 0))
        self.assertEqual(self.google.fetched, [])
        self.assertEqual(self.scanned(), {"l0": "skipped", "l1": "skipped", "l2": "skipped", "l3": "skipped"})
        self.assertEqual(self.items(), [])

    def test_a_skipped_message_is_not_looked_at_again(self):
        self.add_mail("l0", plain_mail(*LOOKALIKES[0]))
        self.scan()
        self.google.heads.clear()
        self.scan(now=NOW + 5000)
        self.assertEqual(self.google.heads, [])

    def test_a_message_with_no_booking_words_in_its_subject_or_snippet_is_skipped_unless_its_sender_is_a_travel_one(self):
        self.add_mail("quiet", plain_mail("Pat <pat@friend.example>", "Notes", "Here is the document about the old reservation that I mentioned last week."))
        self.add_mail("known", plain_mail("Delta <noreply@delta.com>", "Hello", "Nothing to see here."))
        self.google.snippets["quiet"] = "Here is the document"
        result = self.scan()
        self.assertEqual((result.skipped, self.google.fetched), (1, ["known"]))

    def test_a_message_that_changes_a_booking_is_read_even_when_it_looks_like_an_auto_reply(self):
        head = triage.Head("Reservation modified", "harbour-stays.example", "We have received your request to change the dates", frozenset())
        self.assertEqual(triage.decide(head), "read")
        head = triage.Head("Your itinerary has changed", "harbour-stays.example", "", frozenset())
        self.assertEqual(triage.decide(head), "read")

    def test_a_booking_like_message_that_cannot_be_read_waits_for_review_with_a_reason_instead_of_vanishing(self):
        self.add_mail("odd", plain_mail(UNLISTED[1], "Your reservation is confirmed", "Your hotel stay is arranged: check-in is tomorrow."))
        result = self.scan()
        self.assertEqual((result.messages, result.bookings, result.review), (1, 0, 1))
        [item] = self.items()
        self.assertEqual((item["reason"], item["sender_domain"]), ("no_markup", "lodge-portal.example"))
        self.assertEqual(self.scanned(), {"odd": "unreadable"})

    def test_a_booking_in_a_message_from_an_unlisted_sender_is_filed(self):
        hotel = eml("hotel_jsonld")
        self.add_mail("stay", hotel)
        self.assertEqual(self.scan().bookings, 1)
        self.assertEqual([s["kind"] for s in self.segments()], ["hotel"])

    def test_a_scan_over_its_time_budget_stops_reports_it_and_the_next_scan_goes_on(self):
        for n in range(5):
            self.add_mail(f"c{n}", plain_mail(UNLISTED[0], f"Your reservation is confirmed ({n})", "Check-in 21 Nov, check-out 27 Nov. Reservation number HX4471."))
        with mock.patch.object(scan, "BUDGET", -1):
            first = self.scan()
        self.assertEqual((first.messages, first.capped, first.found), (1, True, 5))
        self.assertEqual(self.google.fetched, ["c0"])
        self.assertIsNone(self.row()["last_scan"])
        self.assertEqual(scan.summary(self.mailbox), scan.Summary(5, 1, 0, 1, 0, True, 0, 1, 5))
        self.google.fetched.clear()
        second = self.scan(now=NOW + 5000)
        self.assertEqual((second.messages, second.capped, second.found), (4, False, 4))
        self.assertEqual(self.google.fetched, ["c1", "c2", "c3", "c4"])
        self.assertEqual(self.row()["last_scan"], NOW + 5000)

    def test_a_capped_scan_is_followed_straight_away_until_every_message_is_looked_at(self):
        for n in range(5):
            self.add_mail(f"c{n}", plain_mail(UNLISTED[0], f"Your reservation is confirmed ({n})", "Check-in 21 Nov, check-out 27 Nov. Reservation number HX4471."))
        with mock.patch.object(scan, "BUDGET", -1):
            last = scan.run(self.mailbox, TODAY)
        self.assertEqual((last.state, last.capped), ("done", False))
        self.assertEqual(sorted(self.scanned()), [f"c{n}" for n in range(5)])
        self.assertEqual(self.google.fetched, [f"c{n}" for n in range(5)])
        self.assertEqual(self.row()["last_scan"] is not None, True)

    def test_chained_scans_stop_after_the_chain_limit_and_the_next_cycle_goes_on(self):
        for n in range(6):
            self.add_mail(f"c{n}", plain_mail(UNLISTED[0], f"Your reservation is confirmed ({n})", "Check-in 21 Nov, check-out 27 Nov. Reservation number HX4471."))
        with mock.patch.object(scan, "BUDGET", -1), mock.patch.object(scan, "MAX_CHAIN", 2):
            last = scan.run(self.mailbox, TODAY)
        self.assertEqual((last.state, last.capped), ("done", True))
        self.assertEqual(self.google.fetched, ["c0", "c1", "c2"])

    def test_the_summary_is_counts_only_and_is_what_the_mailbox_list_carries(self):
        self.add_mail("stay", eml("hotel_jsonld"))
        self.add_mail("l0", plain_mail(*LOOKALIKES[0]))
        self.add_mail("odd", plain_mail(UNLISTED[1], "Your reservation is confirmed", "Your hotel check-in is arranged."))
        self.scan()
        self.assertEqual(scan.summary(self.mailbox), scan.Summary(3, 2, 1, 1, 1, False, 0, 3, 3))
        self.assertEqual(scan.decode(self.row()["scan_summary"]), scan.summary(self.mailbox))
        self.assertEqual(sorted(json.loads(self.row()["scan_summary"])), ["ai_asked", "attached", "bookings", "capped", "dismissed_known", "dismissed_older", "followups", "found", "labels_dropped", "not_travel", "read", "review", "skipped", "total", "triaged", "with_facts"])

    def test_a_reply_or_an_offer_looking_subject_from_a_travel_sender_is_still_read(self):
        for subject in ("Re: Your reservation", "Autumn sale: your hotel booking is confirmed", "Your deal is booked: hotel reservation H77"):
            self.assertEqual(triage.decide(triage.Head(subject, "delta.com", "", frozenset())), "read", subject)
            self.assertEqual(triage.decide(triage.Head(subject, "stranger.example", "", frozenset())), "skip" if subject.startswith("Re:") else "read", subject)
        self.assertEqual(triage.decide(triage.Head("Your verification code", "delta.com", "Your code is 123456", frozenset())), "skip")

    def test_a_look_back_or_a_re_read_leaves_the_last_scans_summary_alone(self):
        self.put("hotel_jsonld")
        self.scan()
        before = self.row()["scan_summary"]
        self.assertTrue(before)
        self.add_mail("later", plain_mail(UNLISTED[0], "Your reservation is confirmed", "Your hotel check-in is arranged."))
        self.scan(backfill=True)
        self.assertEqual(self.row()["scan_summary"], before)
        self.scan(again=True)
        self.assertEqual(self.row()["scan_summary"], before)

    def test_a_stored_summary_that_is_not_counts_is_read_as_none(self):
        for text in (None, "", "x", "[]", '{"found":1}', '{"found":true,"read":1,"bookings":1,"review":1,"skipped":1,"capped":false}',
                     '{"found":1,"read":1,"bookings":1,"review":1,"skipped":1,"capped":"no"}'):
            self.assertIsNone(scan.decode(text), text)
        good = scan.Summary(4, 3, 2, 1, 0, True)
        self.assertEqual(scan.decode(scan.encode(good)), good)

    def test_nothing_in_a_subject_sender_or_body_reaches_the_summary_the_log_or_anywhere_else(self):
        canaries = ("CANARY-SUBJECT-TRIAGE-4X7K", "CANARY-SENDER-TRIAGE-9M2Q", "CANARY-BODY-TRIAGE-6T3W")
        sender = f"Pat <{canaries[1].lower()}@harbour-stays.example>"
        self.add_mail("a", plain_mail(sender, f"Your verification code {canaries[0]}", f"Your code is 1234 {canaries[2]}"))
        self.add_mail("b", plain_mail(sender, f"Your reservation is confirmed {canaries[0]}", f"Your hotel check-in is arranged {canaries[2]}"))
        said: list[str] = []
        real = scan.monitoring.log
        with mock.patch.object(scan.monitoring, "log", side_effect=lambda text, *a, **k: (said.append(text), real(text, *a, **k))[1]), \
                no_leaks(self, *canaries, database=self.path):
            self.scan()
        summary = scan.summary(self.mailbox)
        self.assertEqual(summary, scan.Summary(2, 1, 0, 1, 1, False, 0, 2, 2))
        self.assertFalse([t for t in said for k in canaries if k.lower() in t.lower()])


class QuietFailureTests(ScanCase):
    WEAK = "CANARY-BODY-QUIET-7H2L"
    CANARIES = ("CANARY-SUBJECT-QUIET-3F8N", "CANARY-SENDER-QUIET-5D1R", WEAK)

    def weak_mail(self, mid="weak", sender="Pat Roe <canary-sender-quiet-5d1r@somewhere.example>"):
        self.add_mail(mid, plain_mail(sender, "Your hotel booking CANARY-SUBJECT-QUIET-3F8N", f"Thanks for choosing us. {self.WEAK}"))

    def stored(self):
        return self.read(lambda conn: list(conn.execute(select(StoredMessage.message_id)).scalars()))

    def test_a_weakly_signalled_message_from_an_unknown_sender_that_cannot_be_parsed_is_skipped_without_a_review_item_or_a_stored_body(self):
        self.weak_mail()
        with no_leaks(self, *self.CANARIES, database=self.path):
            result = self.scan()
        self.assertEqual((result.messages, result.skipped, result.review, result.bookings), (0, 1, 0, 0))
        self.assertEqual(self.google.fetched, ["weak"])
        self.assertEqual((self.items(), self.stored(), self.scanned()), ([], [], {"weak": "skipped"}))
        self.assertEqual(scan.summary(self.mailbox), scan.Summary(1, 0, 0, 0, 1, False, 0, 1, 1, 1))

    def categorised(self, mid, category, subject="Your booking is confirmed", body="Table for four on Friday."):
        self.add_mail(mid, plain_mail("Olive Kitchen <canary-sender-quiet-5d1r@tablebook.example>", f"{subject} CANARY-SUBJECT-QUIET-3F8N", f"{body} {self.WEAK}"))
        self.google.labels[mid] = ["INBOX", category]

    def test_a_purchases_or_reservations_message_with_a_generic_word_and_no_travel_word_that_cannot_be_parsed_goes_to_review_and_is_kept_only_while_it_waits(self):
        self.categorised("cat1", "CATEGORY_RESERVATIONS")
        self.categorised("cat2", "CATEGORY_PURCHASES")
        with no_leaks(self, *self.CANARIES, database=self.path):
            result = self.scan()
        self.assertEqual((result.messages, result.review, result.skipped), (2, 2, 0))
        self.assertEqual({i["reason"] for i in self.items()}, {"no_markup"})
        self.assertEqual(sorted(self.stored()), ["cat1", "cat2"])
        for item_id in [i["id"] for i in self.items()]:
            self.assertTrue(self.read(lambda conn, item_id=item_id: review.dismiss(conn, "u-jane", item_id)))
        self.assertEqual((self.items(), self.stored()), ([], []))

    def test_a_purchases_message_with_a_retail_word_a_generic_word_without_a_category_or_a_category_alone_is_skipped(self):
        self.categorised("order", "CATEGORY_PURCHASES", "Your order is confirmed")
        self.categorised("nogeneric", "CATEGORY_RESERVATIONS", "Your table")
        self.add_mail("nocat", plain_mail("Olive Kitchen <canary-sender-quiet-5d1r@tablebook.example>", "Your booking is confirmed CANARY-SUBJECT-QUIET-3F8N", f"Table. {self.WEAK}"))
        with no_leaks(self, *self.CANARIES, database=self.path):
            result = self.scan()
        self.assertEqual((result.messages, result.skipped, result.review, self.google.fetched), (0, 3, 0, []))
        self.assertEqual((self.items(), self.stored()), ([], []))

    def test_it_is_not_looked_at_again(self):
        self.weak_mail()
        self.scan()
        self.google.heads.clear()
        self.google.fetched.clear()
        self.scan(now=NOW + 5000)
        self.assertEqual((self.google.heads, self.google.fetched), ([], []))

    def test_a_message_with_two_travel_words_still_goes_to_review(self):
        self.add_mail("strong", plain_mail("Pat Roe <pat@somewhere.example>", "Your hotel booking", "Check-in is soon. CANARY-BODY-QUIET-7H2L"))
        with no_leaks(self, *self.CANARIES, database=self.path):
            result = self.scan()
        self.assertEqual((result.messages, result.review), (1, 1))
        self.assertEqual([i["reason"] for i in self.items()], ["no_markup"])

    def test_a_known_travel_senders_message_still_goes_to_review(self):
        self.add_mail("known", plain_mail("Delta <noreply@delta.com>", "Hello", "Thanks for choosing us. CANARY-BODY-QUIET-7H2L"))
        with no_leaks(self, *self.CANARIES, database=self.path):
            result = self.scan()
        self.assertEqual((result.messages, result.review), (1, 1))

    def test_a_message_with_travel_markup_still_goes_to_review(self):
        self.put("incomplete")
        self.google.snippets["msg-incomplete"] = "Your itinerary"
        with no_leaks(self, *CANARIES, database=self.path):
            result = self.scan()
        self.assertEqual((result.messages, result.review), (1, 1))
        self.assertEqual([i["reason"] for i in self.items()], ["incomplete"])

    def test_a_message_that_cannot_be_decoded_and_is_weak_is_skipped_too(self):
        self.google.mail["bad"] = b""
        self.google.snippets["bad"] = "Your hotel booking"
        self.google.matches.append("bad")
        with mock.patch("waypoint.domain.mail.extract._decode", return_value=None):
            result = self.scan()
        self.assertEqual((result.skipped, result.review, self.items()), (1, 0, []))

    def test_shopping_mail_is_skipped_at_the_head_and_counted_as_not_travel(self):
        self.add_mail("shop", plain_mail("Megastore <orders@megastore.example>", "Your order has shipped CANARY-SUBJECT-QUIET-3F8N",
                                         f"Order number 114-1. {self.WEAK}"))
        self.add_mail("lookalike", plain_mail(*LOOKALIKES[0]))
        with no_leaks(self, *self.CANARIES, database=self.path):
            result = self.scan()
        self.assertEqual((result.messages, result.skipped, self.google.fetched), (0, 2, []))
        summary = scan.summary(self.mailbox)
        assert summary is not None
        self.assertEqual((summary.skipped, summary.not_travel), (2, 1))

    def test_the_log_counts_not_travel_and_says_nothing_else_about_them(self):
        self.weak_mail()
        said: list[str] = []
        real = scan.monitoring.log
        with mock.patch.object(scan.monitoring, "log", side_effect=lambda text, *a, **k: (said.append(text), real(text, *a, **k))[1]), \
                no_leaks(self, *self.CANARIES, database=self.path):
            self.scan()
        self.assertIn("Scanned a mailbox: 1 message(s) found, 0 read, 0 booking(s) added or changed, 0 to review, 1 skipped (1 as not travel).", said)

    def test_an_older_stored_summary_without_the_new_figure_reads_as_zero(self):
        old = '{"found":1,"read":1,"bookings":0,"review":0,"skipped":2,"capped":false}'
        self.assertEqual(scan.decode(old), scan.Summary(1, 1, 0, 0, 2, False))


LABELS = [{"id": "INBOX", "name": "INBOX", "type": "system"}, {"id": "CATEGORY_PURCHASES", "name": "CATEGORY_PURCHASES", "type": "system"},
          {"id": "Label_1", "name": "Japan 2026", "type": "user"}, {"id": "Label_2", "name": "Taxes", "type": "user"}]


class LabelScanTests(ScanCase):
    def setUp(self):
        super().setUp()
        self.google.mailbox_labels = [dict(x) for x in LABELS]

    def pick(self, *ids):
        self.c.execute(update(Mailbox).where(Mailbox.id == self.mailbox).values(scan_labels=scan.encode_labels(list(ids))))
        self.c.commit()

    def in_label(self, label, mid, raw):
        self.google.mail[mid] = raw
        self.google.label_mail.setdefault(label, []).append(mid)

    def test_nothing_is_picked_by_default_and_no_label_is_scanned(self):
        self.in_label("Label_1", "j1", plain_mail("Pat <pat@friend.example>", "Notes", "Itinerary attached."))
        result = self.scan()
        self.assertEqual((result.messages, self.google.label_queries), (0, []))

    def test_a_message_in_a_picked_label_is_read_whatever_its_sender_and_words(self):
        self.pick("Label_1")
        self.in_label("Label_1", "j1", plain_mail("Pat <pat@friend.example>", "Notes", "Dinner on Friday."))
        self.in_label("Label_1", "j2", eml("hotel_jsonld"))
        result = self.scan()
        self.assertEqual((result.messages, result.skipped, result.bookings), (2, 0, 1))
        self.assertEqual(sorted(self.google.fetched), ["j1", "j2"])
        self.assertEqual(self.google.heads, [])
        self.assertEqual(self.google.label_queries, ["Label_1"])

    def test_a_picked_labels_weak_unparseable_message_still_goes_to_review(self):
        self.pick("Label_1")
        self.in_label("Label_1", "j1", plain_mail("Pat <pat@friend.example>", "Notes", "Dinner on Friday. CANARY-BODY-LABEL-WEAK-2Q9S"))
        with no_leaks(self, "CANARY-BODY-LABEL-WEAK-2Q9S", database=self.path):
            result = self.scan()
        self.assertEqual((result.messages, result.review, result.skipped), (1, 1, 0))

    def test_an_unpicked_label_is_not_scanned(self):
        self.pick("Label_1")
        self.in_label("Label_2", "t1", plain_mail("Tax Office <office@tax.example>", "Your return", "Reservation of funds."))
        self.scan()
        self.assertEqual((self.google.fetched, self.google.label_queries), ([], ["Label_1"]))

    def test_a_message_skipped_before_its_label_was_picked_is_read_once_it_is(self):
        raw = plain_mail("Pat <pat@family.example>", "Lunch on Sunday?", "See you there.")
        self.in_label("Label_1", "old", raw)
        self.google.matches.append("old")
        self.google.added.append("old")
        self.scan()
        self.assertEqual(self.scanned()["old"], "skipped")
        self.pick("Label_1")
        self.scan(now=NOW + 60)
        self.assertEqual(self.scanned()["old"], "unreadable")
        self.assertIn("old", self.google.fetched)

    def test_a_label_deleted_in_gmail_drops_out_with_a_note_and_the_scan_goes_on(self):
        self.pick("Label_1", "Label_Gone")
        self.in_label("Label_1", "j1", eml("hotel_jsonld"))
        result = self.scan()
        self.assertEqual((result.state, result.bookings), ("done", 1))
        self.assertEqual(scan.decode_labels(self.row()["scan_labels"]), ["Label_1"])
        self.assertEqual(scan.summary(self.mailbox).labels_dropped, 1)

    def test_a_message_in_a_label_is_read_once_even_when_the_search_finds_it_too(self):
        self.pick("Label_1")
        raw = eml("hotel_jsonld")
        self.in_label("Label_1", "same", raw)
        self.google.matches.append("same")
        self.google.added.append("same")
        self.assertEqual(self.scan().messages, 1)
        self.assertEqual(self.google.fetched, ["same"])

    def test_the_labels_offered_are_the_users_own_with_their_counts_and_no_system_ones(self):
        self.in_label("Label_1", "j1", eml("hotel_jsonld"))
        self.pick("Label_1")
        with mock.patch.dict(mailboxes_api._current.__dict__, {"user": {"sub": "u-jane"}}):
            offered = mailboxes_api.api_mailbox_labels(self.c, {}, {}, str(self.mailbox))
        self.assertEqual(offered, {"labels": [{"id": "Label_1", "name": "Japan 2026", "count": 1, "picked": True},
                                              {"id": "Label_2", "name": "Taxes", "count": 0, "picked": False}]})

    def test_a_selection_is_saved_for_the_owner_alone_and_only_from_the_mailboxs_own_labels(self):
        with mock.patch.dict(mailboxes_api._current.__dict__, {"user": {"sub": "u-jane"}}):
            self.assertEqual(mailboxes_api.api_mailbox_labels_save(self.c, {}, {"labels": ["Label_2"]}, str(self.mailbox)), {"ok": True})
            self.c.commit()
            self.assertEqual(scan.decode_labels(self.row()["scan_labels"]), ["Label_2"])
            for bad in ({"labels": ["INBOX"]}, {"labels": ["Nope"]}, {"labels": "Label_1"}, {"labels": [3]}, {}):
                with self.assertRaises(ApiError, msg=str(bad)):
                    mailboxes_api.api_mailbox_labels_save(self.c, {}, bad, str(self.mailbox))
            self.assertEqual(mailboxes_api.api_mailbox_labels_save(self.c, {}, {"labels": []}, str(self.mailbox)), {"ok": True})
            self.c.commit()
            self.assertIsNone(self.row()["scan_labels"])
        with mock.patch.dict(mailboxes_api._current.__dict__, {"user": {"sub": "u-sam"}}):
            for call in (lambda: mailboxes_api.api_mailbox_labels(self.c, {}, {}, str(self.mailbox)),
                         lambda: mailboxes_api.api_mailbox_labels_save(self.c, {}, {"labels": []}, str(self.mailbox))):
                with self.assertRaises(ApiError) as caught:
                    call()
                self.assertEqual(caught.exception.status, 404)

    def test_nothing_in_a_label_name_or_message_reaches_the_log_or_anywhere_else(self):
        canaries = ("CANARY-LABEL-NAME-5H8R", "CANARY-LABEL-BODY-2D6V")
        self.google.mailbox_labels.append({"id": "Label_9", "name": canaries[0], "type": "user"})
        self.pick("Label_9")
        self.in_label("Label_9", "k1", plain_mail("Pat <pat@friend.example>", "Notes", f"Plans {canaries[1]}"))
        with no_leaks(self, *canaries, database=self.path), mock.patch.dict(mailboxes_api._current.__dict__, {"user": {"sub": "u-jane"}}):
            self.scan()
            offered = mailboxes_api.api_mailbox_labels(self.c, {}, {}, str(self.mailbox))
        self.assertIn(canaries[0], str(offered))
        self.assertNotIn(canaries[1], str(scan.summary(self.mailbox)))


def forwarded(raw: bytes, subject: str = "Fwd: Your trip is confirmed (K7QW2N)") -> bytes:
    head, body = raw.decode().split("\n\n", 1)
    fields = dict(line.split(": ", 1) for line in head.splitlines() if ": " in line)
    quoted = fields["From"].replace("<", "&lt;").replace(">", "&gt;")
    return (f"From: Pat Doe <pat@family.example>\nTo: traveller@gmail.example\nSubject: {subject}\nDate: Wed, 07 Oct 2026 08:00:00 -0500\n"
            "MIME-Version: 1.0\nContent-Type: text/html; charset=utf-8\n\n"
            f"<p>FYI</p><p>---------- Forwarded message ---------</p><p>From: {quoted}</p><p>Date: {fields['Date']}</p>"
            f"<p>Subject: {fields['Subject']}</p><p>To: {fields['To']}</p>{body}").encode()


class ForwardScanTests(ScanCase):
    def test_a_forward_is_filed_as_the_original_booking(self):
        self.add_mail("fw1", forwarded(eml("southwest/booking")))
        self.scan()
        self.assertEqual(self.scanned(), {"fw1": "booking"})
        self.assertEqual({s["provider"] for s in self.segments()}, {"Southwest Airlines"})
        self.assertEqual(self.items(), [])

    def test_a_forward_of_an_imported_reservation_updates_and_does_not_duplicate(self):
        self.put("southwest/booking")
        self.scan()
        before = [(s["id"], s["start_local"]) for s in self.segments()]
        self.add_mail("fw1", forwarded(eml("southwest/booking")))
        self.scan(now=NOW + 60)
        self.assertEqual([(s["id"], s["start_local"]) for s in self.segments()], before)

    def test_a_forward_with_no_original_goes_to_review(self):
        self.add_mail("fw2", b"From: Pat Doe <pat@family.example>\nSubject: Fwd: hotel\nContent-Type: text/plain\n\nlook at this hotel booking")
        self.scan()
        self.assertEqual([(i["reason"], i["sender_domain"]) for i in self.items()], [("no_markup", "family.example")])
        self.assertEqual(self.segments(), [])

    def test_the_kept_forward_shows_the_originals_sender_and_subject(self):
        self.add_mail("fw1", forwarded(eml("southwest/booking")))
        self.scan()
        [item] = [c for c in [self.read(lambda conn: stored_mail.get(conn, self.mailbox, "fw1"))] if c]
        self.assertEqual((item["sender_domain"], item["subject"]), ("luv.southwest.com", "Your trip is confirmed (K7QW2N)"))
        self.assertNotIn("FYI", item["text"])


class GenericReaderScanTests(ScanCase):
    def second(self) -> bytes:
        return eml("lodging_en").replace(b"SS48213", b"SS99999").replace(b"November 21, 2026", b"December 5, 2026").replace(b"November 25, 2026", b"December 9, 2026")

    def test_a_complete_lodging_booking_from_a_new_sender_is_added_automatically(self):
        self.put("lodging_en")
        result = self.scan()
        self.assertEqual((result.bookings, result.review), (1, 0))
        self.assertEqual(self.items(), [])
        [stay] = self.segments()
        self.assertEqual((stay["kind"], stay["origin"], stay["confirmation"], stay["start_local"], stay["end_local"], stay["details"]["address"]),
                         ("hotel", "Seaside Inn", "SS48213", "2026-11-21T15:00", "2026-11-25T11:00", "12 Beach Road, Brighton, UK"))
        self.assertEqual((stay["start_zone"], stay["end_zone"]), ("Europe/London", "Europe/London"))
        self.assertEqual(len(self.read(lambda conn: trips.emails_of(conn, self.jane, stay["id"]))), 1)

    def test_each_complete_email_from_a_new_sender_is_filed(self):
        self.put("lodging_en")
        self.add_mail("second", self.second())
        result = self.scan()
        self.assertEqual((result.bookings, result.review), (2, 0))
        self.assertEqual(self.items(), [])
        self.assertEqual(len(self.scanned()), 2)

    def test_later_complete_mail_is_added_without_trust(self):
        self.put("lodging_en")
        self.scan()
        self.assertFalse(self.read(lambda conn: review.trusted(conn, self.mailbox, "seaside-stays.example")))
        self.add_mail("second", self.second())
        result = self.scan(now=NOW + 60)
        self.assertEqual((result.bookings, result.review), (1, 0))
        self.assertEqual(sorted(s["confirmation"] for s in self.segments()), ["SS48213", "SS99999"])

    def test_rescanning_a_complete_booking_does_not_duplicate_it(self):
        self.put("lodging_en")
        self.scan()
        self.scan(now=NOW + 60, again=True)
        self.assertEqual(len(self.segments()), 1)
        self.assertEqual(self.items(), [])

    def test_a_legacy_sender_confirmation_item_is_filed_on_the_next_scan(self):
        [message_id] = self.put("lodging_en")
        def legacy(conn):
            review.add_generic(conn, self.mailbox, message_id, "seaside-stays.example", "2026-10-10", [], NOW)
            db.insert_ignore(conn, ScannedMessage, {"mailbox_id": self.mailbox, "message_id": message_id, "outcome": "unreadable", "scanned": NOW},
                             key=["mailbox_id", "message_id"])
        self.read(legacy)
        result = self.scan(now=NOW + 60)
        self.assertEqual((result.bookings, result.review), (1, 0))
        self.assertEqual(self.items(), [])
        self.assertEqual(self.scanned()[message_id], "booking")

    def test_japanese_mail_is_filed_too(self):
        self.put("lodging_ja")
        self.scan()
        [stay] = self.segments()
        self.assertEqual((stay["origin"], stay["start_local"], stay["start_zone"]), ("テスト温泉ホテル", "2026-11-21T15:00", "Asia/Tokyo"))
        self.assertEqual(self.items(), [])

    def test_the_lodging_mail_and_forwarded_headers_stay_on_the_server(self):
        forward = forwarded(eml("lodging_en"), "Fwd: Your booking is confirmed CANARY-FWD-SUBJECT-5T8M").replace(b"FYI", b"CANARY-FWD-NOTE-3H6B")
        self.add_mail("fw", forward)
        self.google.snippets["fw"] = "Fwd: hotel booking, check-in and check-out"
        self.put("lodging_ja")
        with no_leaks(self, *CANARIES, "CANARY-FWD-SUBJECT-5T8M", "CANARY-FWD-NOTE-3H6B", database=self.path):
            result = self.scan()
        self.assertEqual((result.bookings, result.review), (2, 0))


class GenericFlightScanTests(ScanCase):
    CANARIES = ("CANARY-BODY-FLIGHT-EN-4J7S", "CANARY-BODY-FLIGHT-DE-8W2L", "CANARY-SENDER-FLIGHT-6P1R")

    def first(self) -> bytes:
        return eml("flight_generic_en").replace(b"Skyline Air <", b"CANARY-SENDER-FLIGHT-6P1R Air <")

    def second(self) -> bytes:
        return (eml("flight_generic_en").replace(b"ZK4R9T", b"ZK0000").replace(b"BA 9871", b"BA 9875")
                .replace(b"November 21, 2026", b"December 5, 2026").replace(b"November 22, 2026", b"December 6, 2026"))

    def test_a_complete_flight_from_a_new_sender_is_added_automatically(self):
        self.add_mail("first", self.first())
        with no_leaks(self, *self.CANARIES, database=self.path):
            result = self.scan()
        self.assertEqual((result.bookings, result.review), (1, 0))
        self.assertEqual(self.items(), [])
        [flight] = self.segments()
        self.assertEqual((flight["origin"], flight["destination"], flight["confirmation"], flight["details"]["flight_number"]), ("JFK", "LHR", "ZK4R9T", "BA 9871"))
        self.assertEqual((flight["start_zone"], flight["end_zone"]), ("America/New_York", "Europe/London"))

    def test_each_complete_flight_email_from_a_sender_is_filed(self):
        self.add_mail("first", self.first())
        self.add_mail("second", self.second())
        self.scan()
        self.assertEqual(len(self.segments()), 2)
        self.assertEqual(self.items(), [])
        self.assertIn("second", self.scanned())

    def test_later_flight_mail_is_filed_without_trust_at_the_airports_zones(self):
        self.add_mail("first", self.first())
        self.scan()
        self.add_mail("second", self.second())
        with no_leaks(self, *self.CANARIES, database=self.path):
            result = self.scan(now=NOW + 60)
        self.assertEqual((result.bookings, result.review), (1, 0))
        later = next(s for s in self.segments() if s["confirmation"] == "ZK0000")
        self.assertEqual((later["start_local"], later["start_zone"], later["end_local"], later["end_zone"]),
                         ("2026-12-05T19:00", "America/New_York", "2026-12-06T07:10", "Europe/London"))

    def test_german_mail_is_read_too_and_stays_on_the_server(self):
        self.put("flight_generic_de")
        with no_leaks(self, *self.CANARIES, database=self.path):
            self.scan()
        [s] = self.segments()
        s = {**s, **s["details"]}
        self.assertEqual(self.items(), [])
        self.assertEqual((s["origin"], s["destination"], s["start_local"], s["end_local"], s["start_zone"], s["confirmation"]),
                         ("FRA", "JFK", "2026-11-21T15:05", "2026-11-21T18:20", "Europe/Berlin", "NL3X8Q"))

    def test_a_flight_that_cannot_be_read_waits_in_review_with_no_text_in_the_reason(self):
        broken = eml("flight_generic_en").replace(b"Arrives", b"Lands").replace(b"Sunday, November 22, 2026 7:10 AM", b"soon")
        self.add_mail("broken", broken)
        with no_leaks(self, *self.CANARIES, database=self.path):
            result = self.scan()
        self.assertEqual((result.bookings, result.review), (0, 1))
        [item] = self.items()
        self.assertEqual(item["reason"], "no_markup")
        self.assertNotIn("CANARY", json.dumps(item))


class RoundTripScanTests(ScanCase):
    CANARIES = ("CANARY-BODY-ROUND-TRIP-3H8N",)
    LEGS = [("BOS", "DEN", "2026-12-05T07:15", "2026-12-05T10:05", "DL 1204"), ("DEN", "BOS", "2026-12-11T16:20", "2026-12-11T21:50", "DL 1377")]

    def trust(self):
        self.read(lambda conn: db.insert_ignore(conn, TrustedSender, {"mailbox_id": self.mailbox, "domain": "rewards-travel.example"},
                                                key=["mailbox_id", "domain"]))

    def test_a_new_sender_files_both_complete_legs(self):
        self.put("flight_round_trip_card_site")
        with no_leaks(self, *self.CANARIES, database=self.path):
            result = self.scan()
        self.assertEqual((result.bookings, result.review), (2, 0))
        self.assertEqual(self.items(), [])
        self.assertEqual(sorted((s["origin"], s["destination"], s["start_local"], s["end_local"], s["details"]["flight_number"]) for s in self.segments()), sorted(self.LEGS))

    def test_a_trusted_sender_files_both_legs_into_one_trip_at_their_airports_zones(self):
        self.trust()
        self.put("flight_round_trip_card_site")
        with no_leaks(self, *self.CANARIES, database=self.path):
            result = self.scan()
        self.assertEqual((result.bookings, result.review), (2, 0))
        found = self.segments()
        self.assertEqual(len({s["trip_id"] for s in found}), 1)
        self.assertEqual(sorted((s["origin"], s["destination"], s["start_local"], s["start_zone"], s["end_local"], s["end_zone"], s["details"]["flight_number"])
                                for s in found),
                         [("BOS", "DEN", "2026-12-05T07:15", "America/New_York", "2026-12-05T10:05", "America/Denver", "DL 1204"),
                          ("DEN", "BOS", "2026-12-11T16:20", "America/Denver", "2026-12-11T21:50", "America/New_York", "DL 1377")])
        self.assertEqual({s["confirmation"] for s in found}, {"Q7M2KD"})

    def test_a_leg_with_no_time_waits_in_review_while_the_other_is_filed(self):
        self.trust()
        raw = eml("flight_round_trip_card_site").replace(b"Denver DEN 4:20 PM", b"Denver DEN").replace(b"Boston BOS 9:50 PM", b"Boston BOS")
        self.add_mail("half", raw)
        with no_leaks(self, *self.CANARIES, database=self.path):
            result = self.scan()
        self.assertEqual((result.bookings, result.review), (1, 1))
        [only] = self.segments()
        self.assertEqual((only["origin"], only["destination"]), ("BOS", "DEN"))
        [item] = self.items()
        self.assertEqual((item["reason"], item["suggestions"]), ("incomplete", []))

    def test_a_new_sender_with_an_incomplete_leg_files_only_the_complete_leg(self):
        raw = eml("flight_round_trip_card_site").replace(b"Denver DEN 4:20 PM", b"Denver DEN").replace(b"Boston BOS 9:50 PM", b"Boston BOS")
        self.add_mail("half", raw)
        with no_leaks(self, *self.CANARIES, database=self.path):
            result = self.scan()
        self.assertEqual((result.bookings, result.review), (1, 1))
        [item] = self.items()
        self.assertEqual((item["reason"], item["suggestions"]), ("incomplete", []))

    def test_automatically_filed_legs_keep_their_source_email(self):
        self.put("flight_round_trip_card_site")
        self.scan()
        self.assertEqual(self.items(), [])
        for segment in self.segments():
            emails = self.read(lambda conn, segment=segment: trips.emails_of(conn, self.jane, segment["id"]))
            self.assertEqual(len(emails), 1)


class FirstScanTests(ScanCase):
    def test_each_kind_of_booking_becomes_a_segment_at_its_places_wall_clock_time(self):
        self.put("flight_jsonld", "hotel_jsonld", "car_jsonld", "train_jsonld")
        result = self.scan()
        self.assertEqual(result, scan.Result("done", None, 4, 4, 0, 4))
        by_kind = {s["kind"]: s for s in self.segments()}
        flight = by_kind["flight"]
        self.assertEqual((flight["start_local"], flight["start_zone"], flight["end_local"], flight["end_zone"]),
                         ("2026-11-20T19:00", "America/New_York", "2026-11-21T07:10", "Europe/London"))
        self.assertEqual((flight["origin"], flight["destination"], flight["provider"], flight["confirmation"], flight["source"]),
                         ("JFK", "LHR", "Example Air", "QX7M2K", "email"))
        self.assertEqual(flight["details"], {"flight_number": "EX 101", "terminal": "7", "seat": "21C", "cabin": "Economy"})
        self.assertEqual((flight["status"], flight["locked_fields"], flight["booked_by"]), ("confirmed", [], self.jane.person_id))
        hotel = by_kind["hotel"]
        self.assertEqual((hotel["start_local"], hotel["start_zone"], hotel["end_local"], hotel["origin"], hotel["destination"]),
                         ("2026-11-21T15:00", "Europe/London", "2026-11-27T10:00", "Harbour Hotel", None))
        car = by_kind["car"]
        self.assertEqual((car["start_local"], car["start_zone"], car["provider"], car["details"]["car_class"]),
                         ("2026-12-08T12:00", "America/Los_Angeles", "Example Rentals", "Compact"))
        train = by_kind["train"]
        self.assertEqual((train["start_zone"], train["end_zone"], train["end_local"]), ("Europe/London", "Europe/Paris", "2026-11-23T12:47"))

    def test_the_scan_ends_by_noting_where_it_got_to(self):
        self.put("flight_jsonld")
        self.google.history_id = "321"
        self.scan(now=NOW)
        row = self.row()
        self.assertEqual((row["last_scan"], row["history_id"], row["scan_error"]), (NOW, "321", None))
        self.assertEqual(self.scanned(), {"msg-flight_jsonld": "booking"})

    def test_a_message_is_never_read_twice(self):
        self.put("flight_jsonld", "no_markup")
        self.scan()
        self.assertEqual(sorted(self.google.fetched), ["msg-flight_jsonld", "msg-no_markup"])
        again = self.scan()
        self.assertEqual((again.state, again.messages), ("done", 0))
        self.assertEqual(len(self.google.fetched), 2)
        self.assertEqual((len(self.segments()), len(self.items())), (1, 1))

    def test_a_message_deleted_since_it_was_found_is_skipped_and_remembered(self):
        self.google.matches.append("msg-gone")
        self.put("flight_jsonld")
        self.assertEqual(self.scan().state, "done")
        self.assertEqual(self.scanned()["msg-gone"], "ignored")
        self.assertEqual((len(self.segments()), self.items()), (1, []))


class PassengerTests(ScanCase):
    def test_a_passenger_is_matched_by_loyalty_number_even_under_another_name(self):
        raw = eml("flight_jsonld").replace(b'"name": "Jane Doe"}', b'"name": "J. Q. Public"}')
        self.add_mail("m1", raw)
        self.scan()
        [seg] = self.segments()
        self.assertEqual([(t["person_id"], t["name"]) for t in seg["travelers"]], [(self.jane.person_id, "Jane Doe")])

    def test_a_passenger_is_matched_by_name_or_alias(self):
        self.put("hotel_jsonld", "flight_microdata")
        self.scan()
        names = {s["kind"] + s["origin"]: [t["person_id"] for t in s["travelers"]] for s in self.segments()}
        self.assertEqual(names, {"flightJFK": [self.mia], "hotelHarbour Hotel": [self.jane.person_id]})

    def test_a_name_nobody_matches_stays_who_is_this_and_only_the_booker_sees_it(self):
        self.read(lambda conn: people.edit(conn, self.mia, guest("Mia Rose Doe")))
        self.put("flight_microdata")
        self.scan()
        [seg] = self.segments()
        self.assertEqual([(t["person_id"], t["name"]) for t in seg["travelers"]], [(None, "DOE/MIA MISS")])
        self.assertEqual(self.segments(self.sam), [])
        found = self.read(lambda conn: trips.unmatched(conn, self.jane))
        self.assertEqual([(t.name, s["id"]) for t, s in found], [("DOE/MIA MISS", seg["id"])])
        self.assertEqual(self.read(lambda conn: trips.unmatched(conn, self.sam)), [])

    def test_naming_one_matches_every_booking_with_that_name_and_teaches_the_alias(self):
        self.read(lambda conn: people.edit(conn, self.mia, guest("Mia Rose Doe")))
        self.put("flight_microdata")
        raw = eml("flight_microdata").replace(b"PL4N9R", b"PL4N9S").replace(b"2026-12-08", b"2026-12-20")
        self.add_mail("again", raw)
        self.scan()
        [first, _second] = [t for t, _ in self.read(lambda conn: trips.unmatched(conn, self.jane))]
        with self.assertRaises(trips.Invalid):
            self.read(lambda conn: trips.name_traveler(conn, self.jane, first.id, 9999))
        done = self.read(lambda conn: trips.name_traveler(conn, self.jane, first.id, self.mia))
        self.assertEqual(done, 2)
        self.assertEqual(self.read(lambda conn: trips.unmatched(conn, self.jane)), [])
        self.assertEqual([[t["person_id"] for t in s["travelers"]] for s in self.segments()], [[self.mia], [self.mia]])
        self.assertEqual(self.read(lambda conn: people.get(conn, self.mia))["aliases"], ["DOE/MIA MISS"])
        self.assertEqual(len(self.segments(Viewer(self.mia))), 2)
        self.assertIsNone(self.read(lambda conn: trips.name_traveler(conn, self.jane, first.id, self.mia)))


class MergeTests(ScanCase):
    def changed(self, seg: bytes, **swaps) -> bytes:
        for old, new in swaps.items():
            seg = seg.replace(old.encode(), new.encode())
        return seg

    def test_a_later_email_for_the_same_booking_updates_it_and_marks_it_changed(self):
        self.put("flight_jsonld")
        self.scan()
        later = eml("flight_jsonld").replace(b"2026-11-20T19:00:00-05:00", b"2026-11-20T21:30:00-05:00").replace(b'"21C"', b'"30D"')
        self.add_mail("later", later)
        self.scan(now=NOW + 3600)
        [seg] = self.segments()
        self.assertEqual((seg["start_local"], seg["status"], seg["details"]["seat"]), ("2026-11-20T21:30", "changed", "30D"))

    def test_each_traveller_gets_their_own_seat_and_a_later_email_moves_it(self):
        self.put("flight_jsonld_two_seats")
        self.scan()
        [seg] = self.segments()
        self.assertEqual(seg["details"], {"flight_number": "EX 202", "cabin": "Comfort+"})
        self.assertEqual({t["name"]: t["seat"] for t in seg["travelers"]}, {"Pat Roe": "14C", "Lee Roe": "14D"})
        later = (eml("flight_jsonld_two_seats").replace(b"Seat 14C", b"22A").replace(b'"14D"', b'"22B"')
                 .replace(b"Date: Mon, 12 Oct 2026", b"Date: Tue, 13 Oct 2026"))
        self.add_mail("later", later)
        self.scan(now=NOW + 3600)
        [after] = self.segments()
        self.assertEqual((after["id"], {t["name"]: t["seat"] for t in after["travelers"]}), (seg["id"], {"Pat Roe": "22A", "Lee Roe": "22B"}))

    def test_a_traveller_seat_a_person_edited_is_not_overwritten_by_a_later_email(self):
        self.put("flight_jsonld_two_seats")
        self.scan()
        [seg] = self.segments()
        mine = [{"person_id": t["person_id"], "name": t["name"], "seat": "1A" if t["name"] == "Pat Roe" else t["seat"]} for t in seg["travelers"]]
        edited = self.read(lambda conn: trips.edit_segment(conn, self.jane, seg["id"], {"travelers": mine}))
        assert edited is not None
        self.assertIn("travelers", edited["locked_fields"])
        later = (eml("flight_jsonld_two_seats").replace(b"Seat 14C", b"22A").replace(b'"14D"', b'"22B"')
                 .replace(b"Date: Mon, 12 Oct 2026", b"Date: Tue, 13 Oct 2026"))
        self.add_mail("later", later)
        self.scan(now=NOW + 3600)
        [after] = self.segments()
        self.assertEqual({t["name"]: t["seat"] for t in after["travelers"]}, {"Pat Roe": "1A", "Lee Roe": "14D"})

    def test_a_seat_change_email_with_the_same_times_updates_the_seat_and_a_hand_edit_wins(self):
        self.put("flight_jsonld")
        self.scan()
        later = eml("flight_jsonld").replace(b'"21C"', b'"30D"').replace(b"Date: Mon, 12 Oct 2026", b"Date: Tue, 13 Oct 2026")
        self.add_mail("later", later)
        self.scan(now=NOW + 3600)
        [seg] = self.segments()
        self.assertEqual((seg["details"]["seat"], seg["status"], seg["start_local"]), ("30D", "confirmed", "2026-11-20T19:00"))
        self.read(lambda conn: trips.edit_segment(conn, self.jane, seg["id"], {"details": {**seg["details"], "seat": "1A"}}))
        again = eml("flight_jsonld").replace(b'"21C"', b'"12F"').replace(b"Date: Mon, 12 Oct 2026", b"Date: Wed, 14 Oct 2026")
        self.add_mail("again", again)
        self.scan(now=NOW + 7200)
        [after] = self.segments()
        self.assertEqual(after["details"]["seat"], "1A")

    def test_a_one_passenger_seat_change_moves_that_travellers_seat_on_a_multi_passenger_booking(self):
        self.put("flight_jsonld_two_seats")
        self.scan()
        self.add_mail("later", eml("flight_jsonld_one_seat"))
        self.scan(now=NOW + 3600)
        [seg] = self.segments()
        self.assertEqual({t["name"]: t["seat"] for t in seg["travelers"]}, {"Pat Roe": "22A", "Lee Roe": "14D"})

    def test_a_hand_set_seat_is_not_contradicted_by_a_later_multi_passenger_email(self):
        self.put("flight_jsonld")
        self.scan()
        [seg] = self.segments()
        edited = self.read(lambda conn: trips.edit_segment(conn, self.jane, seg["id"], {"details": {**seg["details"], "seat": "1A"}}))
        assert edited is not None
        self.assertEqual([t["seat"] for t in edited["travelers"]], ["1A"])
        self.assertEqual(edited["locked_fields"], ["details"])
        two = (eml("flight_jsonld_two_seats").replace(b"ZX9P4T", b"QX7M2K").replace(b'"202"', b'"101"')
               .replace(b"Pat Roe", b"Jane Doe").replace(b"Date: Mon, 12 Oct 2026", b"Date: Tue, 13 Oct 2026"))
        self.add_mail("later", two)
        self.scan(now=NOW + 3600)
        [after] = self.segments()
        self.assertEqual(after["details"]["seat"], "1A")
        self.assertEqual({t["name"]: t["seat"] for t in after["travelers"]}, {"Jane Doe": "1A", "Lee Roe": "14D"})
        cleared = self.read(lambda conn: trips.edit_segment(conn, self.jane, seg["id"], {"details": {k: v for k, v in after["details"].items() if k != "seat"}}))
        assert cleared is not None
        self.assertEqual({t["name"]: t["seat"] for t in cleared["travelers"]}, {"Jane Doe": "1A", "Lee Roe": "14D"})

    def test_a_hand_edit_of_the_seat_on_a_one_traveller_booking_sets_and_clears_the_travellers_seat(self):
        self.put("flight_jsonld")
        self.scan()
        [seg] = self.segments()
        self.assertEqual([t["seat"] for t in seg["travelers"]], ["21C"])
        cleared = self.read(lambda conn: trips.edit_segment(conn, self.jane, seg["id"], {"details": {k: v for k, v in seg["details"].items() if k != "seat"}}))
        assert cleared is not None
        self.assertEqual(([t["seat"] for t in cleared["travelers"]], "seat" in cleared["details"], cleared["locked_fields"]),
                         ([None], False, ["details", "seat"]))
        later = eml("flight_jsonld").replace(b'"21C"', b'"12F"').replace(b"Date: Mon, 12 Oct 2026", b"Date: Tue, 13 Oct 2026")
        self.add_mail("later", later)
        self.scan(now=NOW + 3600)
        [after] = self.segments()
        self.assertEqual(([t["seat"] for t in after["travelers"]], "seat" in after["details"]), ([None], False))

    def test_editing_another_detail_does_not_mark_the_seat_as_set_by_hand(self):
        self.put("flight_jsonld")
        self.scan()
        [seg] = self.segments()
        self.read(lambda conn: conn.execute(Segment.__table__.update().where(Segment.id == seg["id"]).values(details='{"flight_number":"EX 101"}')))
        self.read(lambda conn: conn.execute(SegmentTraveler.__table__.update().where(SegmentTraveler.segment_id == seg["id"]).values(seat=None)))
        edited = self.read(lambda conn: trips.edit_segment(conn, self.jane, seg["id"], {"details": {"flight_number": "EX 101", "cabin": "First"}}))
        assert edited is not None
        self.assertNotIn("seat", edited["locked_fields"])

    def test_a_seat_that_is_not_a_seat_is_never_stored(self):
        self.add_mail("only", eml("flight_jsonld").replace(b'"21C"', b'"Not assigned"'))
        self.scan()
        [seg] = self.segments()
        self.assertEqual(seg["details"], {"flight_number": "EX 101", "terminal": "7", "cabin": "Economy"})

    def test_the_same_email_again_changes_nothing(self):
        self.put("flight_jsonld")
        self.scan()
        copy = eml("flight_jsonld")
        self.add_mail("copy", copy)
        self.assertEqual(self.scan(now=NOW + 3600).bookings, 0)
        [seg] = self.segments()
        self.assertEqual(seg["status"], "confirmed")

    def test_fields_a_person_edited_are_kept(self):
        self.put("flight_jsonld")
        self.scan()
        [seg] = self.segments()
        edited = self.read(lambda conn: trips.edit_segment(conn, self.jane, seg["id"], {"details": {"flight_number": "EX 101", "seat": "1A"}}))
        assert edited is not None
        self.assertEqual(edited["locked_fields"], ["details"])
        later = eml("flight_jsonld").replace(b"2026-11-20T19:00:00-05:00", b"2026-11-20T21:30:00-05:00").replace(b'"21C"', b'"30D"')
        self.add_mail("later", later)
        self.scan(now=NOW + 3600)
        [after] = self.segments()
        self.assertEqual((after["id"], after["details"]["seat"], after["start_local"]), (seg["id"], "1A", "2026-11-20T21:30"))
        self.assertEqual(after["locked_fields"], ["details"])

    def test_a_cancellation_cancels_and_a_person_may_have_locked_the_status(self):
        self.put("flight_jsonld")
        self.scan()
        cancel = eml("flight_jsonld").replace(b"ReservationConfirmed", b"ReservationCancelled")
        self.add_mail("cancel", cancel)
        self.scan(now=NOW + 3600)
        self.assertEqual(self.segments()[0]["status"], "cancelled")

    def test_a_cancellation_after_a_change_cancels_and_keeps_the_changed_time(self):
        self.put("flight_jsonld")
        self.scan()
        later = eml("flight_jsonld").replace(b"2026-11-20T19:00:00-05:00", b"2026-11-20T21:30:00-05:00")
        self.add_mail("later", later)
        self.scan(now=NOW + 3600)
        self.assertEqual(self.segments()[0]["status"], "changed")
        self.add_mail("cancel", later.replace(b"ReservationConfirmed", b"ReservationCancelled"))
        self.scan(now=NOW + 7200)
        [seg] = self.segments()
        self.assertEqual((seg["status"], seg["start_local"]), ("cancelled", "2026-11-20T21:30"))

    def test_the_same_confirmation_in_two_household_mailboxes_is_one_segment_both_owners_see(self):
        self.put("flight_microdata")
        self.scan()
        sam_box = self.connect("u-sam", "sam@gmail.example", "refresh-sam-1")
        self.scan(sam_box)
        self.assertEqual((len(self.segments(self.jane)), len(self.segments(self.sam)), len(self.segments(Viewer(self.mia)))), (1, 1, 1))
        self.assertEqual(self.segments(self.jane)[0]["id"], self.segments(self.sam)[0]["id"])

    def test_a_segment_nobody_got_the_confirmation_for_stays_unseen(self):
        self.put("flight_microdata")
        self.scan()
        self.assertEqual(len(self.segments(self.sam)), 0)

    def test_a_booking_without_a_confirmation_code_is_never_taken_for_another_segment(self):
        no_code = eml("hotel_jsonld").replace(b'  "reservationNumber": "H88231",\n', b"")
        self.assertNotEqual(no_code, eml("hotel_jsonld"))
        self.add_mail("first", no_code)
        self.scan()
        later = no_code.replace(b"2026-11-21T15:00", b"2026-11-21T16:00")
        self.add_mail("second", later)
        self.scan(now=NOW + 3600)
        self.assertEqual([s["confirmation"] for s in self.segments()], [None, None])

    def test_the_same_leg_on_another_date_is_a_new_segment_not_a_rewrite_of_the_old(self):
        self.put("flight_jsonld")
        self.scan()
        repeat = eml("flight_jsonld").replace(b"2026-11-20T19:00:00-05:00", b"2026-12-20T19:00:00-05:00").replace(
            b"2026-11-21T07:10:00+00:00", b"2026-12-21T07:10:00+00:00")
        self.add_mail("repeat", repeat)
        self.scan(now=NOW + 3600)
        segs = self.segments()
        self.assertEqual(sorted((s["start_local"], s["status"]) for s in segs), [("2026-11-20T19:00", "confirmed"), ("2026-12-20T19:00", "confirmed")])

    def moved_by(self, days: int) -> list[str]:
        self.put("flight_jsonld")
        self.scan()
        later = eml("flight_jsonld").replace(b"2026-11-20T19:00:00-05:00", f"2026-11-{20 + days}T19:00:00-05:00".encode()).replace(
            b"2026-11-21T07:10:00+00:00", f"2026-11-{21 + days}T07:10:00+00:00".encode())
        self.add_mail("later", later)
        self.scan(now=NOW + 3600)
        return sorted(s["start_local"] for s in self.segments())

    def test_a_start_three_days_off_is_the_same_booking(self):
        self.assertEqual(self.moved_by(3), ["2026-11-23T19:00"])

    def test_a_start_four_days_off_is_another_segment(self):
        self.assertEqual(self.moved_by(4), ["2026-11-20T19:00", "2026-11-24T19:00"])

    def test_another_flight_number_on_the_same_day_is_another_leg(self):
        self.put("flight_jsonld")
        self.scan()
        other = eml("flight_jsonld").replace(b'"flightNumber": "101"', b'"flightNumber": "909"')
        self.add_mail("other", other)
        self.scan(now=NOW + 3600)
        self.assertEqual(sorted(s["details"]["flight_number"] for s in self.segments()), ["EX 101", "EX 909"])

    def test_a_manual_segment_is_updated_by_the_email_about_it(self):
        seg = self.read(lambda conn: trips.add_segment(conn, self.jane, {
            "kind": "flight", "origin": "JFK", "destination": "LHR", "start_local": "2026-11-20T18:00", "end_local": "2026-11-21T06:00",
            "confirmation": "qx7m2k", "provider": None}))
        assert seg is not None
        self.put("flight_jsonld")
        self.scan()
        [after] = self.segments()
        self.assertEqual((after["id"], after["source"], after["start_local"], after["status"]), (seg["id"], "manual", "2026-11-20T19:00", "changed"))


class ReviewTests(ScanCase):
    def test_mail_that_looked_like_a_booking_and_couldnt_be_read_is_queued_for_its_owner_alone(self):
        self.put("no_markup", "incomplete", "flight_jsonld")
        result = self.scan()
        self.assertEqual((result.messages, result.bookings, result.review), (3, 1, 2))
        items = self.items()
        self.assertEqual({(i["reason"], i["sender_domain"], i["received"]) for i in items},
                         {("no_markup", "example-air.example", "2026-10-17"), ("incomplete", "example-air.example", "2026-10-18")})
        nomarkup = next(i for i in items if i["reason"] == "no_markup")
        self.assertEqual((nomarkup["address"], set(nomarkup)), (ADDRESS, {"id", "address", "owner", "mine", "sender_domain", "known_sender", "holds_bookings", "subject", "has_email", "received", "reason", "suggestions", "suggestion_error", "auto_read", "count", "others"}))
        self.assertEqual((nomarkup["subject"], nomarkup["has_email"]), ("Your itinerary: CANARY-SUBJECT-NOMARKUP-8B3F", True))
        self.assertEqual((nomarkup["owner"], nomarkup["mine"]), ("Jane Doe", True))
        self.assertNotIn("gmail_url", nomarkup)
        self.assertNotIn("mail.google", repr(self.items()))
        self.assertEqual(self.items("u-sam"), [])
        self.assertEqual(self.scanned(), {"msg-no_markup": "unreadable", "msg-incomplete": "unreadable", "msg-flight_jsonld": "booking"})

    def test_the_item_holds_neither_the_subject_nor_the_body_but_the_message_is_kept_encrypted(self):
        self.put("no_markup")
        with no_leaks(self, "CANARY-SUBJECT-NOMARKUP-8B3F", "CANARY-BODY-NOMARKUP-6H9C", database=self.path):
            self.scan()
        stored = self.read(lambda conn: dict(conn.execute(select(ReviewItem)).fetchone()))
        self.assertEqual(sorted(stored), ["auto_state", "auto_tries", "created", "gap", "id", "mailbox_id", "matches", "message_id", "parking", "reason", "received", "reference", "sender_domain", "suggestion", "suggestion_error"])
        self.assertEqual((stored["sender_domain"], stored["received"]), ("example-air.example", "2026-10-17"))
        sealed = self.read(lambda conn: conn.execute(select(StoredMessage.content)).scalar())
        self.assertTrue(secretbox.is_encrypted(sealed))
        kept = self.read(lambda conn: stored_mail.get(conn, self.mailbox, "msg-no_markup"))
        assert kept
        self.assertEqual((kept["subject"], kept["sender_domain"], kept["received"]), ("Your itinerary: CANARY-SUBJECT-NOMARKUP-8B3F", "example-air.example", "2026-10-17"))
        self.assertIn("CANARY-BODY-NOMARKUP-6H9C", kept["text"])
        assert kept["html"]
        self.assertIn("CANARY-BODY-NOMARKUP-6H9C", kept["html"])

    def test_a_message_that_cannot_be_decoded_is_queued_as_broken(self):
        self.google.mail["bad"] = b""
        self.google.snippets["bad"] = "Your reservation is confirmed: hotel check-in"
        self.google.matches.append("bad")
        with mock.patch("waypoint.domain.mail.extract._decode", return_value=None):
            self.scan()
        [item] = self.items()
        self.assertEqual((item["reason"], item["sender_domain"]), ("broken", ""))
        self.assertEqual(self.read(lambda conn: review.ignore_sender(conn, "u-jane", item["id"])), None)

    def test_a_booking_that_cannot_be_placed_is_queued_not_guessed(self):
        unknown = eml("flight_jsonld").replace(b'"iataCode": "JFK"', b'"iataCode": "QQQ"')
        self.add_mail("m1", unknown)
        self.assertEqual(self.scan().review, 1)
        self.assertEqual(self.segments(), [])
        self.assertEqual(self.items()[0]["reason"], "incomplete")

    def test_an_items_message_can_be_fetched_again_from_gmail_for_its_owner_alone(self):
        self.put("no_markup")
        self.scan()
        [item] = self.items()
        with no_leaks(self, "CANARY-BODY-NOMARKUP-6H9C", database=self.path):
            shown = scan.preview("u-jane", item["id"])
        self.assertIn("CANARY-BODY-NOMARKUP-6H9C", shown["text"])
        self.assertNotIn("<", shown["text"])
        assert shown["html"] is not None
        self.assertIn("CANARY-BODY-NOMARKUP-6H9C", shown["html"])
        self.assertTrue(shown["html"].startswith("<p>"))
        self.assertFalse(shown["truncated"])
        self.assertTrue(shown["original"])
        with self.assertRaises(KeyError):
            scan.preview("u-sam", item["id"])
        with self.assertRaises(KeyError):
            scan.preview("u-jane", 9999)

    def test_a_long_message_is_cut_and_a_deleted_one_says_so(self):
        self.put("no_markup")
        self.scan()
        [item] = self.items()
        with mock.patch.object(extract, "KEPT_LIMIT", 20):
            shown = scan.preview("u-jane", item["id"])
        self.assertEqual((len(shown["text"]), shown["truncated"]), (20, True))
        del self.google.mail["msg-no_markup"]
        with self.assertRaises(gmail.MessageGone):
            scan.preview("u-jane", item["id"])

    def test_the_log_says_what_stopped_messages_being_read_in_fixed_words_and_counts(self):
        unknown = eml("flight_jsonld").replace(b'"iataCode": "JFK"', b'"iataCode": "QQQ"')
        self.add_mail("unknown", unknown)
        other = eml("no_markup").replace(b"<html><body>", b'<html><head><script type="application/ld+json">{"@type":"EmailMessage"}</script></head><body>')
        self.add_mail("other", other)
        self.google.snippets["other"] = "Your itinerary: flight EX 202 from Boston to Denver"
        self.put("no_markup", "incomplete")
        real = scan.monitoring.log
        with mock.patch.object(scan.monitoring, "log", side_effect=real) as log, no_leaks(self, *CANARIES, database=self.path):
            self.scan()
        said = [c.args[0] for c in log.call_args_list]
        self.assertIn("What stopped messages being read: 1 × arrival time; 1 × departure time; 1 × destination airport; 2 × generic reader: fewer than two known airports found for the flight; 1 × no structured booking data; 1 × structured data, but no reservation; 1 × unknown airport.", said)

    def test_a_message_with_one_booking_read_and_one_not_does_both(self):
        both = eml("flight_jsonld").replace(b"</script></head>", b"</script><script type=\"application/ld+json\">"
                                            b"{\"@type\":\"LodgingReservation\",\"reservationNumber\":\"H1\"}</script></head>")
        self.add_mail("m1", both)
        result = self.scan()
        self.assertEqual((result.bookings, result.review), (1, 1))
        self.assertEqual((len(self.segments()), self.items()[0]["reason"], self.scanned()["m1"]), (1, "incomplete", "booking"))

    def test_ignoring_a_sender_clears_its_items_and_later_mail_from_it_is_skipped(self):
        self.put("no_markup", "incomplete")
        self.scan()
        first = self.items()[0]
        self.assertIsNone(self.read(lambda conn: review.ignore_sender(conn, "u-sam", first["id"])))
        self.assertEqual(len(self.items()), 2)
        self.assertEqual(self.read(lambda conn: review.ignore_sender(conn, "u-jane", first["id"])), 2)
        self.assertEqual(self.items(), [])
        self.assertEqual(self.read(lambda conn: review.ignored(conn, self.mailbox)), ["example-air.example"])
        self.put("no_markup", as_id="msg-new")
        self.scan(now=NOW + 3600)
        self.assertIn(" -from:example-air.example ", self.google.queries[-1])
        self.assertEqual((self.items(), self.scanned()["msg-new"]), ([], "ignored"))
        self.assertEqual(self.segments(), [])

    def test_dismissing_an_item_leaves_it_remembered_as_read(self):
        self.put("no_markup")
        self.scan()
        [item] = self.items()
        self.assertFalse(self.read(lambda conn: review.dismiss(conn, "u-sam", item["id"])))
        self.assertTrue(self.read(lambda conn: review.dismiss(conn, "u-jane", item["id"])))
        self.assertFalse(self.read(lambda conn: review.dismiss(conn, "u-jane", item["id"])))
        self.scan(now=NOW + 3600)
        self.assertEqual((self.items(), len(self.google.fetched)), ([], 1))
        self.assertEqual(self.read(lambda conn: review.count(conn, "u-jane")), 0)

    def test_disconnecting_takes_what_the_mailbox_kept(self):
        self.put("no_markup")
        self.scan()
        self.assertEqual(self.read(lambda conn: review.count(conn, "u-jane")), 1)
        with mock.patch.object(gmail, "_post", return_value={}):
            self.read(lambda conn: gmail.disconnect(conn, self.mailbox, "u-jane"))
        self.assertEqual((self.items(), self.scanned()), ([], {}))


class StopIgnoringTests(ScanCase):
    DOMAIN = "example-air.example"

    def seed(self, sam_box):
        def go(conn):
            for box in (self.mailbox, sam_box):
                db.insert_ignore(conn, IgnoredSender, {"mailbox_id": box, "domain": self.DOMAIN}, key=["mailbox_id", "domain"])
            db.insert_ignore(conn, IgnoredSender, {"mailbox_id": self.mailbox, "domain": "other.example"}, key=["mailbox_id", "domain"])
            for box, mid, outcome, domain in ((self.mailbox, "a1", "ignored", self.DOMAIN), (self.mailbox, "a2", "ignored", f"mail.{self.DOMAIN}"),
                                               (self.mailbox, "a3", "ignored", None), (self.mailbox, "b1", "ignored", "other.example"),
                                               (self.mailbox, "c1", "unreadable", self.DOMAIN), (self.mailbox, "c2", "skipped", self.DOMAIN),
                                               (sam_box, "s1", "ignored", self.DOMAIN)):
                conn.execute(insert(ScannedMessage).values(mailbox_id=box, message_id=mid, outcome=outcome, scanned=NOW, sender_domain=domain))
        self.read(go)

    def records(self):
        return self.read(lambda conn: sorted(conn.execute(select(ScannedMessage.mailbox_id, ScannedMessage.message_id)).fetchall()))

    def test_stopping_a_sender_clears_only_that_mailboxs_ignored_records_for_it(self):
        sam_box = self.connect("u-sam", "sam@gmail.example", "refresh-sam-1")
        self.seed(sam_box)
        self.assertTrue(self.read(lambda conn: review.stop_ignoring(conn, self.mailbox, self.DOMAIN)))
        self.assertEqual(self.read(lambda conn: review.ignored(conn, self.mailbox)), ["other.example"])
        self.assertEqual(self.read(lambda conn: review.ignored(conn, sam_box)), [self.DOMAIN])
        self.assertEqual([tuple(r) for r in self.records()], [(self.mailbox, "b1"), (self.mailbox, "c1"), (self.mailbox, "c2"), (sam_box, "s1")])

    def test_stopping_a_sender_that_is_not_ignored_changes_nothing(self):
        sam_box = self.connect("u-sam", "sam@gmail.example", "refresh-sam-1")
        self.seed(sam_box)
        before = self.records()
        self.assertFalse(self.read(lambda conn: review.stop_ignoring(conn, self.mailbox, "never.example")))
        self.assertFalse(self.read(lambda conn: review.stop_ignoring(conn, sam_box, "other.example")))
        self.assertEqual(self.records(), before)
        self.assertEqual(self.read(lambda conn: review.ignored(conn, sam_box)), [self.DOMAIN])

    def test_ignoring_a_sender_twice_leaves_one_row(self):
        self.put("no_markup")
        self.scan()
        item = self.items()[0]["id"]
        self.assertEqual(self.read(lambda conn: review.ignore_sender(conn, "u-jane", item)), 1)
        self.assertEqual(self.read(lambda conn: review.ignore_sender(conn, "u-jane", item)), None)
        self.assertEqual(self.read(lambda conn: review.ignored(conn, self.mailbox)), [self.DOMAIN])

    def test_the_unknown_sender_is_never_ignorable(self):
        self.read(lambda conn: review.add(conn, self.mailbox, "gone-sender", None, None, "broken", NOW))
        item = self.items()[0]["id"]
        self.assertIsNone(self.read(lambda conn: review.sender_to_ignore(conn, "u-jane", item)))
        self.assertIsNone(self.read(lambda conn: review.ignore_sender(conn, "u-jane", item)))
        self.assertEqual(self.read(lambda conn: review.ignored(conn, self.mailbox)), [])

    def test_a_known_travel_sender_is_marked_in_the_list(self):
        self.read(lambda conn: review.add(conn, self.mailbox, "m1", "mail.delta.com", None, "broken", NOW))
        self.read(lambda conn: review.add(conn, self.mailbox, "m2", "seaside-stays.example", None, "broken", NOW))
        self.assertEqual({i["sender_domain"]: i["known_sender"] for i in self.items()}, {"mail.delta.com": True, "seaside-stays.example": False})

    def test_ignoring_and_stopping_brings_the_items_and_their_messages_back_from_gmail(self):
        self.put("no_markup", "incomplete")
        with no_leaks(self, *CANARIES, database=self.path):
            self.scan()
            before = sorted((i["reason"], i["subject"]) for i in self.items())
            stored = self.read(lambda conn: conn.execute(select(StoredMessage.message_id)).scalars())
            self.assertEqual(len(stored), 2)
            item = self.items()[0]["id"]
            self.assertEqual(self.read(lambda conn: review.ignore_sender(conn, "u-jane", item)), 2)
            self.assertEqual((self.items(), self.read(lambda conn: conn.execute(select(StoredMessage.id)).scalars())), ([], []))
            self.assertEqual(set(self.scanned().values()), {"ignored"})
            self.assertTrue(self.read(lambda conn: review.stop_ignoring(conn, self.mailbox, self.DOMAIN)))
            self.assertEqual(self.scanned(), {})
            self.google.fetched.clear()
            self.google.heads.clear()
            result = self.scan(now=NOW + 60, backfill=True)
        self.assertEqual((result.state, result.review), ("done", 2))
        self.assertEqual(sorted((i["reason"], i["subject"]) for i in self.items()), before)
        self.assertEqual(sorted(self.read(lambda conn: conn.execute(select(StoredMessage.message_id)).scalars())), sorted(stored))
        self.assertEqual(self.google.heads, self.google.fetched)
        self.assertEqual(self.google.fetched, ["msg-no_markup", "msg-incomplete"])


class HeldMatchTests(ScanCase):
    STAY = {"kind": "hotel", "origin": "Harbour Hotel", "destination": None, "start_local": "2026-11-21T15:00", "end_local": "2026-11-27T10:00",
            "start_zone": "Europe/London", "end_zone": "Europe/London"}

    def by_hand(self, viewer=None, **swaps) -> int:
        who = viewer or self.jane
        seg = self.read(lambda conn: trips.add_segment(conn, who, {**self.STAY, **swaps}))
        assert seg is not None
        return int(seg["id"])

    def held(self, viewer=None) -> list[review.MatchOut]:
        who = viewer or self.jane
        return self.read(lambda conn: review.matches(conn, who and "u-jane", who))

    def test_an_email_that_fits_two_stays_added_by_hand_is_held_for_review_not_added(self):
        first, second = self.by_hand(), self.by_hand()
        self.put("hotel_jsonld")
        result = self.scan()
        self.assertEqual((result.bookings, result.review), (0, 1))
        self.assertEqual(len(self.segments()), 2)
        [match] = self.held()
        self.assertEqual({c["segment_id"] for c in match["candidates"]}, {first, second})
        self.assertEqual((match["booking"]["confirmation"], match["booking"]["origin"]), ("H88231", "Harbour Hotel"))
        self.assertEqual(self.items(), [])
        self.assertEqual(self.read(lambda conn: review.count(conn, "u-jane")), 1)
        self.assertEqual(self.scanned(), {"msg-hotel_jsonld": "booking"})

    def test_the_held_item_keeps_neither_the_subject_nor_the_body_outside_the_encrypted_message(self):
        self.by_hand()
        self.by_hand()
        self.put("hotel_jsonld")
        with no_leaks(self, "CANARY-BODY-HOTEL-5R1M", database=self.path):
            self.scan()
        self.assertEqual(len(self.held()), 1)

    def test_it_is_not_sent_to_the_ai(self):
        self.by_hand()
        self.by_hand()
        self.put("hotel_jsonld")
        with mock.patch("waypoint.domain.mail.scan.ai.suggest") as ask:
            self.scan()
        ask.assert_not_called()

    def test_choosing_one_fills_it_keeps_the_email_with_it_and_clears_the_item(self):
        first, second = self.by_hand(), self.by_hand()
        self.put("hotel_jsonld")
        self.scan()
        [match] = self.held()
        self.assertTrue(self.read(lambda conn: review.settle(conn, "u-jane", self.jane, match["item_id"], match["entry"], second)))
        by_id = {s["id"]: s for s in self.segments()}
        self.assertEqual((by_id[second]["confirmation"], by_id[first]["confirmation"]), ("H88231", None))
        self.assertEqual(self.held(), [])
        self.assertEqual(self.read(lambda conn: review.count(conn, "u-jane")), 0)
        self.assertEqual(len(self.read(lambda conn: stored_mail.for_segment(conn, second))), 1)

    def test_saying_it_is_a_new_booking_adds_it_and_leaves_the_others(self):
        self.by_hand()
        self.by_hand()
        self.put("hotel_jsonld")
        self.scan()
        [match] = self.held()
        self.assertTrue(self.read(lambda conn: review.settle(conn, "u-jane", self.jane, match["item_id"], match["entry"], None)))
        segs = self.segments()
        self.assertEqual(sorted(s["confirmation"] or "" for s in segs), ["", "", "H88231"])
        self.assertEqual(self.read(lambda conn: review.count(conn, "u-jane")), 0)

    def test_it_cannot_be_settled_into_a_segment_that_was_not_a_candidate_or_twice(self):
        self.by_hand()
        self.by_hand()
        other = self.by_hand(start_local="2026-12-21T15:00", end_local="2026-12-27T10:00")
        self.put("hotel_jsonld")
        self.scan()
        [match] = self.held()
        with self.assertRaises(trips.Invalid):
            self.read(lambda conn: review.settle(conn, "u-jane", self.jane, match["item_id"], match["entry"], other))
        self.assertTrue(self.read(lambda conn: review.settle(conn, "u-jane", self.jane, match["item_id"], match["entry"], None)))
        self.assertFalse(self.read(lambda conn: review.settle(conn, "u-jane", self.jane, match["item_id"], match["entry"], None)))

    def two_in_one_item(self) -> tuple[list[review.MatchOut], int]:
        self.by_hand()
        self.by_hand()
        self.put("hotel_jsonld")
        self.scan()
        [only] = self.held()
        other = {**self.STAY, "origin": "Quay Hotel", "confirmation": "H99999", "provider": "Example Hotels", "start_local": "2026-12-01T15:00", "end_local": "2026-12-04T10:00"}
        ids = [self.by_hand(), self.by_hand()]
        self.read(lambda conn: conn.execute(update(ReviewItem).where(ReviewItem.id == only["item_id"]).values(
            matches=json.dumps([{"id": 1, "booking": {**self.STAY, "confirmation": "H88231"}, "candidates": ids},
                                {"id": 2, "booking": other, "candidates": ids}]))))
        return self.held(), only["item_id"]

    def test_each_held_booking_is_settled_or_dismissed_by_its_own_id_leaving_the_rest(self):
        [first, second], item = self.two_in_one_item()
        self.assertEqual((first["entry"], second["entry"]), (1, 2))
        self.assertTrue(self.read(lambda conn: review.drop(conn, "u-jane", item, 1)))
        [left] = self.held()
        self.assertEqual((left["entry"], left["booking"]["confirmation"]), (2, "H99999"))
        self.assertFalse(self.read(lambda conn: review.drop(conn, "u-jane", item, 1)))
        self.assertFalse(self.read(lambda conn: review.settle(conn, "u-jane", self.jane, item, 1, None)))
        self.assertEqual([m["booking"]["confirmation"] for m in self.held()], ["H99999"])
        self.assertTrue(self.read(lambda conn: review.settle(conn, "u-jane", self.jane, item, 2, None)))
        self.assertEqual(self.held(), [])
        self.assertEqual(self.read(lambda conn: review.count(conn, "u-jane")), 0)

    def test_dismissing_the_last_held_booking_of_an_item_that_is_also_unread_mail_leaves_the_item(self):
        first, second = self.by_hand(), self.by_hand()
        self.read(lambda conn: review.add(conn, self.mailbox, "msg-both", "example-stays.example", "2026-10-18", "incomplete", NOW,
                                          [({**self.STAY, "confirmation": "H88231"}, [first, second])]))
        [match] = self.held()
        self.assertTrue(self.read(lambda conn: review.drop(conn, "u-jane", match["item_id"], match["entry"])))
        self.assertEqual(self.held(), [])
        self.assertEqual([i["reason"] for i in self.items()], ["incomplete"])

    def test_ignoring_a_sender_leaves_the_items_that_hold_bookings_to_settle(self):
        self.by_hand(), self.by_hand()
        self.put("hotel_jsonld")
        self.add_mail("same", plain_mail("Example Stays <hello@example-stays.example>", "Your hotel booking", "Check-in is soon. CANARY-BODY-HOTEL-5R1M"))
        with no_leaks(self, "CANARY-BODY-HOTEL-5R1M", database=self.path):
            self.scan()
        [unread] = [i for i in self.items() if i["sender_domain"] == "example-stays.example"]
        self.assertEqual(len(self.held()), 1)
        self.assertEqual(self.read(lambda conn: review.ignore_sender(conn, "u-jane", unread["id"])), 1)
        self.assertEqual(self.items(), [])
        self.assertEqual(len(self.held()), 1)

    def test_dismissing_it_drops_it_and_the_kept_message(self):
        self.by_hand()
        self.by_hand()
        self.put("hotel_jsonld")
        self.scan()
        [match] = self.held()
        self.assertTrue(self.read(lambda conn: review.dismiss(conn, "u-jane", match["item_id"])))
        self.assertEqual((self.held(), len(self.segments())), ([], 2))
        self.assertEqual(self.read(lambda conn: stored_mail.get(conn, self.mailbox, "msg-hotel_jsonld")), None)

    def test_a_household_member_sees_the_item_but_not_candidates_they_cannot_see_and_cannot_settle_into_them(self):
        mine = [self.by_hand(), self.by_hand()]
        self.read(lambda conn: conn.execute(update(Mailbox).where(Mailbox.id == self.mailbox).values(share_review=True)))
        self.put("hotel_jsonld")
        self.scan()
        [seen_by_sam] = self.read(lambda conn: review.matches(conn, "u-sam", self.sam))
        self.assertEqual(seen_by_sam["candidates"], [])
        self.assertFalse(seen_by_sam["mine"])
        with self.assertRaises(trips.Invalid):
            self.read(lambda conn: review.settle(conn, "u-sam", self.sam, seen_by_sam["item_id"], seen_by_sam["entry"], mine[0]))
        self.assertEqual(len(self.held()), 1)


class ConcurrentScanTests(ScanCase):
    def test_a_second_scan_of_a_mailbox_that_is_being_scanned_is_busy_and_files_nothing_twice(self):
        self.put("flight_jsonld")
        inside, leave = threading.Event(), threading.Event()
        real = gmail.search

        def slow(*args, **kwargs):
            inside.set()
            leave.wait(5)
            return real(*args, **kwargs)
        results: list[scan.Result] = []
        with mock.patch.object(gmail, "search", slow):
            first = threading.Thread(target=lambda: results.append(self.scan()))
            first.start()
            self.assertTrue(inside.wait(5))
            self.assertEqual(self.scan().state, "busy")
            self.assertTrue(scan.running(self.mailbox))
            leave.set()
            first.join(10)
        self.assertEqual([r.state for r in results], ["done"])
        self.assertEqual(len(self.segments()), 1)
        self.assertFalse(scan.running(self.mailbox))

    def test_two_mailboxes_scanned_at_once_with_the_same_confirmation_make_one_segment(self):
        self.put("flight_jsonld")
        sam_box = self.connect("u-sam", "sam@gmail.example", "refresh-sam-1")
        real, lock = ingest.file_booking, threading.Lock()
        inside, most = [0], [0]

        def watched(*args, **kwargs):
            with lock:
                inside[0] += 1
                most[0] = max(most[0], inside[0])
            time.sleep(0.3)
            try:
                return real(*args, **kwargs)
            finally:
                with lock:
                    inside[0] -= 1
        with mock.patch.object(ingest, "file_booking", watched):
            threads = [threading.Thread(target=self.scan, args=(box,)) for box in (self.mailbox, sam_box)]
            for t in threads:
                t.start()
            for t in threads:
                t.join(20)
        self.assertEqual(most[0], 1)
        segs = self.read(lambda conn: conn.orm.scalars(select(Segment)).all())
        self.assertEqual(len(segs), 1)
        self.assertEqual((len(self.segments(self.jane)), len(self.segments(self.sam))), (1, 1))


class LaterScanTests(ScanCase):
    def first(self):
        self.put("flight_jsonld")
        self.google.history_id = "300"
        self.scan(now=NOW)
        self.google.queries.clear()

    def test_a_later_scan_takes_what_history_says_came_among_what_the_search_finds(self):
        self.first()
        self.put("hotel_jsonld", "car_jsonld", "train_jsonld")
        self.google.added = ["msg-hotel_jsonld", "msg-car_jsonld", "msg-not-found-by-search"]
        self.google.history_id = "310"
        result = self.scan(now=NOW + 4 * 3600)
        self.assertEqual((result.state, result.messages), ("done", 2))
        self.assertEqual(self.google.history_calls[-1]["startHistoryId"], "300")
        self.assertEqual(self.google.history_calls[-1]["historyTypes"], "messageAdded")
        self.assertEqual(sorted(self.google.fetched[1:]), ["msg-car_jsonld", "msg-hotel_jsonld"])
        self.assertEqual((self.row()["history_id"], self.row()["last_scan"]), ("310", NOW + 4 * 3600))
        self.assertTrue(self.google.queries[-1].endswith("after:2026-09-19".replace("-", "/")), self.google.queries[-1])

    def test_a_look_back_reads_mail_the_history_didnt_report_without_moving_the_scan_state(self):
        self.first()
        before = self.row()
        self.put("hotel_jsonld")
        self.google.added = []
        self.google.history_id = "999"
        calls = len(self.google.history_calls)
        self.google.fetched.clear()
        with no_leaks(self, *CANARIES, database=self.path):
            result = self.scan(now=NOW + 4 * 3600, backfill=True)
        self.assertEqual((result.state, result.messages), ("done", 1))
        self.assertEqual(self.google.fetched, ["msg-hotel_jsonld"])
        self.assertEqual(len(self.google.history_calls), calls)
        self.assertEqual(self.google.queries[-1], "-in:spam -in:trash")
        self.assertEqual(len(self.segments()), 2)
        self.assertEqual({k: self.row()[k] for k in ("last_scan", "history_id", "scan_error")},
                         {k: before[k] for k in ("last_scan", "history_id", "scan_error")})

    def test_a_look_back_never_changes_the_times_or_status_of_a_booking_it_already_has(self):
        self.first()
        [seg] = self.segments()
        with db.session() as conn:
            conn.execute(update(Segment).values(status="cancelled", start_local=(datetime.fromisoformat(seg["start_local"]) + timedelta(days=1)).isoformat(timespec="minutes")))
            conn.execute(delete(ScannedMessage))
        self.google.fetched.clear()
        with no_leaks(self, *CANARIES, database=self.path):
            result = self.scan(now=NOW + 4 * 3600, backfill=True)
        self.assertEqual(result.state, "done")
        self.assertIn("msg-flight_jsonld", self.google.fetched)
        [after] = self.segments()
        self.assertEqual(after["status"], "cancelled")
        self.assertNotEqual(after["start_local"], seg["start_local"])
        self.assertEqual(len(self.segments()), 1)

    def test_a_look_back_fills_in_what_a_booking_lacks_and_keeps_what_it_has(self):
        self.first()
        [seg] = self.segments()
        self.assertEqual((seg["details"]["terminal"], seg["details"]["seat"], seg["provider"]), ("7", "21C", "Example Air"))
        with db.session() as conn:
            conn.execute(update(Segment).values(provider=None, manage_url=None, details=json.dumps({"flight_number": seg["details"]["flight_number"], "seat": "1A"})))
            conn.execute(delete(ScannedMessage))
        with no_leaks(self, *CANARIES, database=self.path):
            self.scan(now=NOW + 4 * 3600, backfill=True)
        [after] = self.segments()
        self.assertEqual(len(self.segments()), 1)
        self.assertEqual((after["provider"], after["manage_url"]), ("Example Air", seg["manage_url"]))
        self.assertEqual((after["details"]["terminal"], after["details"]["seat"]), ("7", "1A"))
        self.assertEqual((after["start_local"], after["status"]), (seg["start_local"], seg["status"]))

    def test_a_rate_limit_is_waited_out_and_retried_and_the_scan_carries_on(self):
        self.add_mail("stay", eml("hotel_jsonld"))
        self.google.rate_limited = 3
        with mock.patch("waypoint.providers.gmail.time.sleep") as slept:
            result = self.scan()
        self.assertEqual((result.state, result.bookings), ("done", 1))
        self.assertEqual([c.args[0] for c in slept.call_args_list], [1, 2, 4])

    def test_a_rate_limit_that_never_lifts_stops_the_scan_and_keeps_what_it_read(self):
        self.add_mail("stay", eml("hotel_jsonld"))
        self.google.rate_limited = 100
        with mock.patch("waypoint.providers.gmail.time.sleep"):
            result = self.scan()
        self.assertEqual(result.state, "failed")
        self.assertIn("slow down", result.error)

    def test_a_look_back_that_fails_keeps_the_last_good_state(self):
        self.first()
        good = self.row()
        self.put("hotel_jsonld")
        self.google.fail_on = "msg-hotel_jsonld"
        with no_leaks(self, *CANARIES, database=self.path), mock.patch("waypoint.providers.gmail.time.sleep"):
            self.assertEqual(self.scan(now=NOW + 4 * 3600, backfill=True).state, "failed")
        self.assertEqual((self.row()["last_scan"], self.row()["history_id"]), (good["last_scan"], good["history_id"]))

    def test_when_google_no_longer_has_the_history_the_search_by_date_covers_it(self):
        self.first()
        self.put("hotel_jsonld")
        self.google.history_gone = True
        result = self.scan(now=NOW + 4 * 3600)
        self.assertEqual((result.state, result.messages), ("done", 1))
        self.assertEqual(len(self.segments()), 2)

    def test_a_first_scan_that_never_finished_looks_back_the_full_18_months_again(self):
        self.put("flight_jsonld")
        self.google.fail_on = "msg-flight_jsonld"
        self.assertEqual(self.scan().state, "failed")
        self.google.fail_on = None
        self.scan()
        self.assertEqual(len(self.google.history_calls), 0)
        self.assertTrue(all(q.endswith("after:2025/03/23") for q in self.google.queries))


class WholeInboxLookBackTests(ScanCase):
    NAMES = ("flight_jsonld", "hotel_jsonld", "car_jsonld", "train_jsonld")

    def years(self, count):
        for n in range(count):
            self.add_mail(f"old{n}", plain_mail(LOOKALIKES[0][0], f"Your verification code {n}", "Your code is 482913. Use it to sign in."))

    def test_a_look_back_goes_on_over_follow_up_scans_through_every_page_of_the_inbox_and_reads_each_message_once(self):
        self.google.page = 2
        self.put(*self.NAMES)
        self.years(5)
        with no_leaks(self, *CANARIES, database=self.path), mock.patch.object(scan, "BUDGET", -1):
            last = scan.run(self.mailbox, TODAY, backfill=True)
        self.assertEqual((last.state, last.capped), ("done", False))
        self.assertEqual(set(self.google.queries), {"-in:spam -in:trash"})
        self.assertEqual(len(self.scanned()), 9)
        self.assertEqual(sorted(self.google.fetched), sorted(f"msg-{n}" for n in self.NAMES))
        self.assertEqual(len(self.segments()), 4)
        self.assertEqual(self.google.heads, [m for m in self.google.matches])
        self.assertIsNone(self.row()["last_scan"])
        self.assertEqual(self.row()["history_id"], "100")

    def test_each_page_is_listed_only_when_the_scan_reaches_it(self):
        self.google.page = 2
        self.years(6)
        with mock.patch.object(scan, "BUDGET", -1):
            first = self.scan(backfill=True)
        self.assertEqual((first.capped, len(self.google.queries), len(self.google.heads)), (True, 1, 1))
        self.assertEqual(len(self.scanned()), 1)

    def test_a_follow_up_passes_what_is_already_read_without_asking_google_about_it_again(self):
        self.google.page = 2
        self.years(6)
        with mock.patch.object(scan, "BUDGET", -1), mock.patch.object(scan, "MAX_CHAIN", 1):
            self.assertTrue(scan.run(self.mailbox, TODAY, backfill=True).capped)
        done = set(self.scanned())
        self.assertEqual(len(done), 2)
        self.google.heads.clear()
        self.assertFalse(self.scan(now=NOW + 60, backfill=True).capped)
        self.assertEqual(self.google.heads, [m for m in self.google.matches if m not in done])
        self.assertEqual(len(self.scanned()), 6)

    def test_a_look_back_is_not_cut_off_at_the_most_a_dated_search_lists(self):
        self.google.page = 2
        self.years(7)
        with mock.patch.object(gmail, "MAX_FOUND", 3):
            self.scan(backfill=True)
        self.assertEqual(len(self.scanned()), 7)

    def test_the_dated_search_still_stops_at_the_most_it_lists(self):
        self.google.page = 2
        self.years(7)
        self.google.owners["tok"] = ADDRESS
        with mock.patch.object(gmail, "MAX_FOUND", 3):
            self.assertEqual(gmail.search("tok", "q"), self.google.matches[:3])
        self.assertEqual(len(list(gmail.search_pages(lambda: "tok", "q"))), 4)

    def test_google_slowing_the_listing_down_is_waited_out_during_a_look_back(self):
        self.years(2)
        self.google.list_rate_limited = 2
        with mock.patch("waypoint.providers.gmail.time.sleep") as slept:
            result = self.scan(backfill=True)
        self.assertEqual((result.state, len(self.scanned())), ("done", 2))
        self.assertEqual([c.args[0] for c in slept.call_args_list], [1, 2])

    def test_a_look_back_that_cannot_list_stops_and_keeps_what_it_read(self):
        self.google.page = 1
        self.years(3)
        self.google.list_rate_limited = 100
        with mock.patch("waypoint.providers.gmail.time.sleep"):
            result = self.scan(backfill=True)
        self.assertEqual(result.state, "failed")
        self.assertIn("slow down", result.error)
        self.assertEqual(self.scanned(), {})

    def test_the_already_read_check_asks_the_database_in_pieces_and_keeps_the_order(self):
        ids = [f"id{n:05d}" for n in range(40000)]
        with db.session() as conn:
            for mid in ids[:700]:
                scan._record(conn, self.mailbox, mid, "skipped", NOW)
        tally: Counter[str] = Counter()
        fresh = list(scan._unread(self.mailbox, [ids[:35000], ids[35000:]], True, tally))
        self.assertEqual(fresh, ids[700:])
        self.assertEqual((tally["found"], tally["pending"]), (40000, 39300))
        self.assertEqual(list(scan._unread(self.mailbox, [ids[:10]], False, Counter())), ids[:10])

    def test_a_message_in_a_picked_label_and_the_listing_is_fetched_once_in_a_look_back_even_when_nothing_is_recorded_for_it(self):
        self.google.page = 2
        self.google.mailbox_labels = [{"id": "Label_1", "name": "Trips", "type": "user"}]
        self.c.execute(update(Mailbox).values(scan_labels='["Label_1"]'))
        self.c.commit()
        self.years(3)
        self.google.label_mail["Label_1"] = ["old1"]
        self.google.fail_on = None
        with mock.patch.object(scan, "_record"):
            self.scan(backfill=True)
        self.assertEqual(self.google.fetched, ["old1"])
        self.assertEqual(sorted(self.google.heads), ["old0", "old2"])

    def test_a_look_back_after_the_first_scan_leaves_the_scan_state_and_summary_alone(self):
        self.put("flight_jsonld")
        self.scan()
        before = self.row()
        self.years(3)
        self.scan(now=NOW + 60, backfill=True)
        after = self.row()
        self.assertEqual({k: after[k] for k in ("last_scan", "history_id", "scan_summary")}, {k: before[k] for k in ("last_scan", "history_id", "scan_summary")})


class FailureTests(ScanCase):
    def test_a_scan_that_fails_halfway_keeps_the_last_good_state_and_says_what_failed(self):
        self.put("flight_jsonld", "hotel_jsonld", "car_jsonld")
        self.google.fail_on = "msg-hotel_jsonld"
        self.google.history_id = "999"
        with mock.patch("waypoint.providers.gmail.time.sleep"):
            result = self.scan()
        self.assertEqual((result.state, result.error, result.messages), ("failed", "Google refused a request while reading the mailbox.", 1))
        row = self.row()
        self.assertEqual((row["scan_error"], row["last_scan"], row["history_id"]), ("Google refused a request while reading the mailbox.", None, "100"))
        self.assertEqual(self.scanned(), {"msg-flight_jsonld": "booking"})
        self.assertEqual(len(self.segments()), 1)
        [m] = self.read(lambda conn: gmail.listing(conn, "u-jane"))
        self.assertEqual(m["scan_error"], "Google refused a request while reading the mailbox.")
        self.google.fail_on = None
        self.google.fetched.clear()
        self.assertEqual(self.scan(now=NOW + 3600).state, "done")
        self.assertEqual(sorted(self.google.fetched), ["msg-car_jsonld", "msg-hotel_jsonld"])
        row = self.row()
        self.assertEqual((row["scan_error"], row["last_scan"], row["history_id"]), (None, NOW + 3600, "999"))
        self.assertEqual(len(self.segments()), 3)

    def test_a_failed_scan_leaves_an_earlier_good_state_as_it_was(self):
        self.put("flight_jsonld")
        self.scan(now=NOW)
        good = self.row()
        self.put("hotel_jsonld")
        self.google.fail_on = "msg-hotel_jsonld"
        self.google.added = ["msg-hotel_jsonld"]
        with mock.patch("waypoint.providers.gmail.time.sleep"):
            self.assertEqual(self.scan(now=NOW + 3600).state, "failed")
        row = self.row()
        self.assertEqual((row["last_scan"], row["history_id"]), (good["last_scan"], good["history_id"]))
        self.assertIsNotNone(row["scan_error"])

    def test_google_unreachable_midway_is_a_failure_with_its_own_words(self):
        self.put("flight_jsonld")
        with mock.patch.object(gmail, "_get", side_effect=OSError("down")):
            result = self.scan()
        self.assertEqual((result.state, result.error), ("failed", "Couldn’t reach Google while reading the mailbox."))

    def test_a_bug_while_scanning_says_so_without_the_details(self):
        self.put("flight_jsonld")
        with mock.patch.object(scan.extract, "read", side_effect=RuntimeError("CANARY-BUG-DETAILS-1X9Z")):
            result = self.scan()
        self.assertEqual((result.state, result.error), ("failed", scan.FAILED_GENERALLY))
        self.assertNotIn("CANARY", self.row()["scan_error"])

    def test_a_message_that_cannot_be_filed_is_queued_rather_than_stopping_every_scan(self):
        self.put("flight_jsonld", "hotel_jsonld")
        real = ingest.file_booking
        with mock.patch.object(ingest, "file_booking", side_effect=lambda conn, viewer, b, again=False, touched=None, fill_only=False, held=None: (
                (_ for _ in ()).throw(RuntimeError("CANARY-FILE-DETAILS-2Y8W")) if b.kind == "flight" else real(conn, viewer, b, again, touched, fill_only, held))):
            result = self.scan()
        self.assertEqual((result.state, result.messages, result.bookings, result.review), ("done", 2, 1, 1))
        self.assertEqual(self.scanned(), {"msg-flight_jsonld": "unreadable", "msg-hotel_jsonld": "booking"})
        self.assertEqual(self.items()[0]["reason"], "incomplete")

    def test_a_busy_database_stops_the_scan_to_try_again(self):
        from sqlalchemy.exc import OperationalError
        self.put("flight_jsonld")
        busy = OperationalError("insert", {}, Exception("database is locked"))
        with mock.patch.object(ingest, "file_booking", side_effect=busy), mock.patch.object(db, "is_busy", return_value=True):
            result = self.scan()
        self.assertEqual((result.state, result.error), ("failed", scan.FAILED_GENERALLY))
        self.assertEqual(self.scanned(), {})


class CouldntStartTests(ScanCase):
    def assert_nothing_recorded(self):
        row = self.row()
        self.assertEqual((row["scan_error"], row["last_scan"], row["history_id"]), (None, None, "100"))
        self.assertEqual((self.google.queries, self.scanned()), ([], {}))

    def test_a_connection_google_no_longer_honours_isnt_a_failed_scan(self):
        self.put("flight_jsonld")
        self.google.refresh_fails = "revoked"
        result = self.scan()
        self.assertEqual((result.state, result.error), ("not_started", "Google no longer lets Waypoint read this mailbox."))
        self.assertEqual(self.row()["status"], "reconnect")
        self.assert_nothing_recorded()

    def test_google_unreachable_before_the_scan_starts_isnt_a_failed_scan(self):
        self.google.refresh_fails = "unavailable"
        self.assertEqual(self.scan().state, "not_started")
        self.assert_nothing_recorded()

    def test_an_owner_who_has_no_person_yet_isnt_a_failed_scan(self):
        other = self.connect("u-nobody", "nobody@gmail.example", "refresh-nobody")
        result = self.scan(other)
        self.assertEqual((result.state, result.error), ("not_started", scan.NO_PERSON))
        self.assertEqual(self.google.queries, [])

    def test_why_a_scan_couldnt_start_is_told_until_one_does(self):
        self.google.refresh_fails = "unavailable"
        self.assertEqual(scan.notice(self.mailbox), None)
        self.scan()
        self.assertEqual(scan.notice(self.mailbox), "Google refused to refresh the connection just now.")
        [m] = self.read(lambda conn: gmail.listing(conn, "u-jane"))
        self.assertIsNone(m["scan_error"])
        self.google.refresh_fails = None
        self.scan()
        self.assertIsNone(scan.notice(self.mailbox))

    def test_a_notice_stays_through_a_busy_ask_and_goes_when_the_mailbox_does(self):
        self.google.refresh_fails = "unavailable"
        self.scan()
        with scan._lock:
            scan._running.add(self.mailbox)
        try:
            self.assertEqual(self.scan(), scan.Result("busy"))
        finally:
            with scan._lock:
                scan._running.discard(self.mailbox)
        self.assertIsNotNone(scan.notice(self.mailbox))
        scan.forget(self.mailbox)
        self.assertIsNone(scan.notice(self.mailbox))

    def test_a_mailbox_that_isnt_there_isnt_a_failed_scan(self):
        self.assertEqual(self.scan(9999), scan.Result("not_started", scan.GONE))

    def test_a_scan_already_running_makes_the_next_ask_busy(self):
        with scan._lock:
            scan._running.add(self.mailbox)
        try:
            self.assertTrue(scan.running(self.mailbox))
            self.assertEqual(self.scan(), scan.Result("busy"))
            self.assertFalse(jobs.scan_now(self.mailbox))
        finally:
            with scan._lock:
                scan._running.discard(self.mailbox)
        self.assertFalse(scan.running(self.mailbox))

    def test_a_long_scan_gets_a_new_access_token(self):
        self.put("flight_jsonld", "hotel_jsonld")
        ticks = iter([0, TOKEN_AFTER, TOKEN_AFTER, TOKEN_AFTER * 2, TOKEN_AFTER * 2, TOKEN_AFTER * 2, TOKEN_AFTER * 2])
        with mock.patch.object(scan.time, "monotonic", lambda: next(ticks, TOKEN_AFTER * 3)):
            self.assertEqual(self.scan().state, "done")
        self.assertGreaterEqual(len([c for c in self.google.calls if c[1].get("grant_type") == "refresh_token"]), 2)


TOKEN_AFTER = scan.TOKEN_LIFE + 1


class JobTests(ScanCase):
    def test_the_job_scans_every_connected_mailbox_but_not_one_that_needs_reconnecting(self):
        other = self.connect("u-sam", "sam@gmail.example", "refresh-sam-1")
        self.read(lambda conn: conn.execute(update(Mailbox).where(Mailbox.id == other).values(status="reconnect")))
        self.put("flight_jsonld")
        jobs.scan_mailboxes()
        self.assertEqual(len(self.segments()), 1)
        self.assertEqual(self.read(lambda conn: list(conn.execute(select(ScannedMessage.mailbox_id)).scalars())), [self.mailbox])

    def test_the_job_does_nothing_without_a_google_client_and_survives_a_failure(self):
        self.put("flight_jsonld")
        with mock.patch.dict(os.environ, {"GOOGLE_CLIENT_ID": ""}):
            jobs.scan_mailboxes()
        self.assertEqual(self.google.queries, [])
        with mock.patch.object(scan, "scan_all", side_effect=RuntimeError("boom")):
            jobs.scan_mailboxes()

    def test_scan_now_scans_in_the_background(self):
        self.put("flight_jsonld")
        self.assertTrue(jobs.scan_now(self.mailbox))
        for _ in range(100):
            if self.row()["last_scan"] is not None and not scan.running(self.mailbox):
                break
            time.sleep(0.1)
        self.assertEqual(len(self.segments()), 1)

    def test_scan_now_survives_a_failure(self):
        with mock.patch.object(scan, "scan", side_effect=RuntimeError("boom")):
            self.assertTrue(jobs.scan_now(self.mailbox))
            time.sleep(0.2)


class UtcMarkedTimesTests(ScanCase):

    def only(self, name) -> trips.SegmentOut:
        self.put(name)
        self.scan()
        [seg] = self.segments()
        return seg

    def test_times_marked_utc_that_the_text_shows_as_local_are_the_airports_wall_clock(self):
        seg = self.only("utc_marked_local_in_text")
        self.assertEqual((seg["start_local"], seg["start_zone"], seg["end_local"], seg["end_zone"], seg["check_times"]),
                         ("2026-12-04T09:00", "America/Chicago", "2026-12-04T11:10", "America/Denver", False))

    def test_times_marked_utc_that_the_text_shows_converted_stay_converted(self):
        seg = self.only("utc_marked_converted_in_text")
        self.assertEqual((seg["start_local"], seg["end_local"], seg["check_times"]), ("2026-12-04T09:00", "2026-12-04T11:10", False))

    def test_times_marked_utc_with_no_times_in_the_text_go_to_review_when_distance_cannot_tell_either(self):
        self.put("utc_marked_no_times_in_text")
        result = self.scan()
        self.assertEqual((result.bookings, result.review, self.segments()), (0, 1, []))

    def test_times_marked_utc_settled_only_by_distance_are_filed_and_flagged(self):
        silent = eml("utc_marked_overnight").replace(b"Departs Los Angeles 10:30 PM", b"").replace(b"Arrives New York 6:55 AM", b"")
        self.add_mail("silent", silent)
        self.scan()
        [seg] = self.segments()
        self.assertEqual((seg["start_local"], seg["end_local"], seg["check_times"]), ("2026-12-10T22:30", "2026-12-11T06:55", True))

    def test_a_real_offset_is_kept_and_not_flagged(self):
        seg = self.only("offset_marked_times")
        self.assertEqual((seg["start_local"], seg["end_local"], seg["check_times"]), ("2026-12-04T09:00", "2026-12-04T11:10", False))

    def test_an_overnight_flight_across_zones_has_a_sane_duration(self):
        seg = self.only("utc_marked_overnight")
        self.assertEqual((seg["start_local"], seg["start_zone"], seg["end_local"], seg["end_zone"]),
                         ("2026-12-10T22:30", "America/Los_Angeles", "2026-12-11T06:55", "America/New_York"))
        hours = (trips.instant(seg["end_local"], seg["end_zone"]) - trips.instant(seg["start_local"], seg["start_zone"])).total_seconds() / 3600
        self.assertTrue(4 < hours < 7, hours)

    def test_every_flight_here_ends_after_it_starts(self):
        self.put(*UTC_FIXTURES)
        self.scan()
        segs = self.segments()
        self.assertEqual(len(segs), 4)
        for s in segs:
            hours = (trips.instant(s["end_local"], s["end_zone"]) - trips.instant(s["start_local"], s["start_zone"])).total_seconds() / 3600
            self.assertTrue(0 < hours < 8, (s["confirmation"], hours))

    def flagged(self) -> trips.SegmentOut:
        silent = eml("utc_marked_overnight").replace(b"Departs Los Angeles 10:30 PM", b"").replace(b"Arrives New York 6:55 AM", b"")
        self.add_mail("silent", silent)
        self.scan()
        [seg] = self.segments()
        self.assertTrue(seg["check_times"])
        return seg

    def test_the_note_stays_until_a_person_edits_or_confirms_the_times(self):
        seg = self.flagged()
        kept = self.read(lambda conn: trips.edit_segment(conn, self.jane, seg["id"], {"details": {"seat": "4B"}}))
        assert kept is not None
        self.assertTrue(kept["check_times"])
        confirmed = self.read(lambda conn: trips.edit_segment(conn, self.jane, seg["id"], {"start_local": seg["start_local"], "end_local": seg["end_local"]}))
        assert confirmed is not None
        self.assertEqual((confirmed["check_times"], confirmed["start_local"]), (False, "2026-12-10T22:30"))
        self.assertTrue({"start_local", "end_local"} <= set(confirmed["locked_fields"]))
        self.scan(now=NOW + 60, again=True)
        [after] = self.segments()
        self.assertEqual((after["check_times"], after["start_local"]), (False, "2026-12-10T22:30"))

    def test_editing_the_times_clears_the_note(self):
        seg = self.flagged()
        edited = self.read(lambda conn: trips.edit_segment(conn, self.jane, seg["id"], {"start_local": "2026-12-10T22:00"}))
        assert edited is not None
        self.assertEqual((edited["check_times"], edited["start_local"]), (False, "2026-12-10T22:00"))


class RereadTests(ScanCase):

    def wrong(self, seg, start, end):
        def run(conn):
            conn.execute(update(Segment).where(Segment.id == seg["id"]).values(start_local=start, end_local=end))
        self.read(run)

    def test_a_segment_with_wrong_times_is_corrected_without_a_new_search_or_a_duplicate(self):
        self.put("utc_marked_local_in_text")
        self.scan()
        [seg] = self.segments()
        self.wrong(seg, "2026-12-04T03:00", "2026-12-04T04:10")
        before = self.row()
        result = self.scan(now=NOW + 3600, again=True)
        self.assertEqual((result.state, result.messages, result.bookings), ("done", 1, 1))
        [after] = self.segments()
        self.assertEqual((after["id"], after["start_local"], after["end_local"], after["status"]),
                         (seg["id"], "2026-12-04T09:00", "2026-12-04T11:10", "confirmed"))
        self.assertEqual(len(self.google.queries), 1)
        self.assertEqual({k: self.row()[k] for k in ("last_scan", "history_id", "scan_error")},
                         {k: before[k] for k in ("last_scan", "history_id", "scan_error")})
        self.assertEqual(self.scanned(), {"msg-utc_marked_local_in_text": "booking"})

    def test_a_time_a_person_edited_is_kept(self):
        self.put("utc_marked_local_in_text")
        self.scan()
        [seg] = self.segments()
        self.wrong(seg, "2026-12-04T03:00", "2026-12-04T04:10")
        self.read(lambda conn: trips.edit_segment(conn, self.jane, seg["id"], {"end_local": "2026-12-04T11:20"}))
        self.scan(now=NOW + 3600, again=True)
        [after] = self.segments()
        self.assertEqual((after["start_local"], after["end_local"]), ("2026-12-04T09:00", "2026-12-04T11:20"))

    def test_only_messages_that_made_bookings_are_read_again(self):
        self.put("utc_marked_local_in_text", "no_markup", "incomplete")
        self.scan()
        self.google.fetched.clear()
        result = self.scan(now=NOW + 3600, again=True)
        self.assertEqual(self.google.fetched, ["msg-utc_marked_local_in_text"])
        self.assertEqual((result.messages, result.review), (1, 0))
        self.assertEqual(len(self.items()), 2)

    def test_a_message_deleted_since_keeps_what_came_of_it(self):
        self.put("utc_marked_local_in_text")
        self.scan()
        del self.google.mail["msg-utc_marked_local_in_text"]
        self.assertEqual(self.scan(now=NOW + 3600, again=True).state, "done")
        self.assertEqual(self.scanned(), {"msg-utc_marked_local_in_text": "booking"})
        self.assertEqual(len(self.segments()), 1)

    def test_a_failure_says_so_and_leaves_the_last_good_state(self):
        self.put("utc_marked_local_in_text")
        self.scan()
        before = self.row()
        self.google.fail_on = "msg-utc_marked_local_in_text"
        with mock.patch("waypoint.providers.gmail.time.sleep"):
            result = self.scan(now=NOW + 3600, again=True)
        self.assertEqual(result.state, "failed")
        self.assertEqual(self.row()["last_scan"], before["last_scan"])
        self.assertEqual(self.scanned(), {"msg-utc_marked_local_in_text": "booking"})

    def test_a_reading_that_still_cannot_settle_the_times_flags_them(self):
        silent = eml("utc_marked_overnight").replace(b"Departs Los Angeles 10:30 PM", b"").replace(b"Arrives New York 6:55 AM", b"")
        self.add_mail("silent", silent)
        self.scan()
        self.read(lambda conn: conn.execute(update(Segment).values(check_times=False)))
        self.scan(now=NOW + 3600, again=True)
        [seg] = self.segments()
        self.assertTrue(seg["check_times"])

    def test_a_scan_already_running_makes_the_next_ask_busy(self):
        with scan._lock:
            scan._running.add(self.mailbox)
        try:
            self.assertTrue(scan.running(self.mailbox))
            self.assertEqual(self.scan(), scan.Result("busy"))
            self.assertFalse(jobs.scan_now(self.mailbox))
        finally:
            with scan._lock:
                scan._running.discard(self.mailbox)
        self.assertFalse(scan.running(self.mailbox))

    def test_a_long_scan_gets_a_new_access_token(self):
        self.put("flight_jsonld", "hotel_jsonld")
        ticks = iter([0, TOKEN_AFTER, TOKEN_AFTER, TOKEN_AFTER * 2, TOKEN_AFTER * 2, TOKEN_AFTER * 2, TOKEN_AFTER * 2])
        with mock.patch.object(scan.time, "monotonic", lambda: next(ticks, TOKEN_AFTER * 3)):
            self.assertEqual(self.scan().state, "done")
        self.assertGreaterEqual(len([c for c in self.google.calls if c[1].get("grant_type") == "refresh_token"]), 2)


TOKEN_AFTER = scan.TOKEN_LIFE + 1


class KeptMessageTests(ScanCase):

    def kept(self) -> set[str]:
        return self.read(lambda conn: {m for (m,) in conn.execute(select(StoredMessage.message_id))})

    def item_id(self, reason="no_markup") -> int:
        return next(i["id"] for i in self.items() if i["reason"] == reason)

    def by_hand(self, **fields) -> int:
        seg = self.read(lambda conn: trips.add_segment(conn, self.jane, {"kind": "flight", "origin": "JFK", "destination": "SFO",
                                                                         "start_local": "2026-12-08T08:00", "end_local": "2026-12-08T11:20", **fields}))
        assert seg
        return seg["id"]

    def test_a_scan_keeps_the_messages_of_items_and_bookings_and_no_others(self):
        self.put("flight_jsonld", "no_markup", "incomplete")
        sender = "example-air.example"
        self.scan()
        self.assertEqual(self.kept(), {"msg-flight_jsonld", "msg-no_markup", "msg-incomplete"})
        self.read(lambda conn: db.insert_ignore(conn, IgnoredSender, {"mailbox_id": self.mailbox, "domain": sender}, key=["mailbox_id", "domain"]))
        self.read(lambda conn: conn.execute(StoredMessage.__table__.delete()))
        self.add_mail("ignored-one", eml("no_markup"))
        self.assertEqual(self.scan(now=NOW + 60).messages, 1)
        self.assertEqual(self.kept(), set())

    def test_a_booking_keeps_each_message_that_made_or_updated_it(self):
        self.put("flight_jsonld")
        self.scan()
        [seg] = self.segments()
        self.assertTrue(seg["has_email"])
        self.add_mail("msg-again", eml("flight_jsonld"))
        self.scan(now=NOW + 60)
        emails = self.read(lambda conn: trips.emails_of(conn, self.jane, seg["id"]))
        assert emails is not None
        self.assertEqual(len(emails), 2)
        self.assertEqual({e["sender_domain"] for e in emails}, {"example-air.example"})
        self.assertIsNone(self.read(lambda conn: trips.emails_of(conn, self.sam, seg["id"])))
        self.assertIsNone(self.read(lambda conn: trips.emails_of(conn, self.jane, 99999)))

    def test_dismissing_an_item_deletes_its_message_with_it(self):
        self.put("no_markup", "incomplete")
        self.scan()
        item = self.item_id()
        self.assertTrue(self.read(lambda conn: review.dismiss(conn, "u-jane", item)))
        self.assertEqual(self.kept(), {"msg-incomplete"})

    def test_a_booking_added_from_an_item_keeps_the_message_for_as_long_as_the_booking_exists(self):
        self.put("no_markup")
        self.scan()
        item, seg = self.item_id(), self.by_hand()
        self.assertTrue(self.read(lambda conn: review.dismiss(conn, "u-jane", item, (self.jane, [seg]))))
        self.assertEqual(self.kept(), {"msg-no_markup"})
        emails = self.read(lambda conn: trips.emails_of(conn, self.jane, seg))
        assert emails
        self.assertEqual(emails[0]["subject"], "Your itinerary: CANARY-SUBJECT-NOMARKUP-8B3F")
        self.assertTrue(self.read(lambda conn: trips.delete_segment(conn, self.jane, seg)))
        self.assertEqual(self.kept(), set())

    def test_a_booking_the_asker_cannot_see_does_not_keep_the_message(self):
        self.put("no_markup")
        self.scan()
        item = self.item_id()
        theirs = self.read(lambda conn: trips.add_segment(conn, self.sam, {"kind": "flight", "origin": "JFK", "destination": "SFO",
                                                                           "start_local": "2026-12-09T08:00", "end_local": "2026-12-09T11:20"}))
        assert theirs
        self.assertTrue(self.read(lambda conn: review.dismiss(conn, "u-jane", item, (self.jane, [theirs["id"]]))))
        self.assertEqual(self.kept(), set())

    def test_deleting_a_trip_deletes_the_messages_only_its_bookings_held(self):
        self.put("flight_jsonld")
        self.scan()
        [seg] = self.segments()
        self.assertEqual(self.kept(), {"msg-flight_jsonld"})
        self.assertTrue(self.read(lambda conn: trips.delete_trip(conn, self.jane, seg["trip_id"])))
        self.assertEqual(self.kept(), set())

    def test_ignoring_a_sender_deletes_the_messages_of_the_items_that_leave(self):
        self.put("no_markup", "incomplete")
        self.scan()
        self.assertTrue(self.read(lambda conn: review.ignore_sender(conn, "u-jane", self.item_id())) is not None)
        self.assertEqual(self.kept(), set())

    def test_not_travel_ignores_the_domain_dismisses_its_other_items_and_leaves_bookings_alone(self):
        self.put("flight_jsonld", "no_markup", "incomplete")
        self.add_mail("elsewhere", plain_mail("Skyline Airways <hello@skyline-air.example>", "Your flight itinerary", "Boarding pass inside. CANARY-BODY-ELSEWHERE-8W3J"))
        with no_leaks(self, "CANARY-BODY-NOMARKUP-6H9C", "CANARY-SUBJECT-NOMARKUP-8B3F", "CANARY-BODY-INCOMPLETE-4N7P", "CANARY-BODY-ELSEWHERE-8W3J", database=self.path):
            self.scan()
            self.assertEqual(self.kept(), {"msg-flight_jsonld", "msg-no_markup", "msg-incomplete", "elsewhere"})
            self.assertEqual(len(self.items()), 3)
            self.assertIsNone(self.read(lambda conn: review.ignore_sender(conn, "u-sam", self.item_id())))
            self.assertEqual(self.read(lambda conn: review.ignore_sender(conn, "u-jane", self.item_id())), 2)
        self.assertEqual([i["sender_domain"] for i in self.items()], ["skyline-air.example"])
        self.assertEqual(self.kept(), {"msg-flight_jsonld", "elsewhere"})
        self.assertEqual(len(self.segments()), 1)
        self.assertEqual(self.read(lambda conn: review.ignored(conn, self.mailbox)), ["example-air.example"])

    def test_a_message_that_could_not_be_filed_is_kept_with_its_item(self):
        self.put("flight_jsonld")
        with mock.patch.object(ingest, "file_booking", side_effect=RuntimeError("CANARY-FILE-DETAILS-2Y8W")):
            self.scan()
        self.assertEqual(self.kept(), {"msg-flight_jsonld"})
        self.assertEqual(self.items()[0]["has_email"], True)


class KeptPictureTests(ScanCase):

    def kept_pictures(self, message_id="msg-pics"):
        return self.read(lambda conn: [stored_mail.image_of(conn, self.mailbox, message_id, i) for i in range(3)])

    def scan_pictures(self, name="no_markup"):
        self.add_mail("msg-pics", with_pictures(name))
        with remote_pictures(), no_leaks(self, *PICTURE_CANARIES, "CANARY-BODY-NOMARKUP-6H9C", "CANARY-BODY-FLIGHT-JSONLD-7Q2X", database=self.path):
            self.scan()

    def test_the_pictures_of_a_kept_message_are_kept_with_it_encrypted_and_nothing_else_sees_them(self):
        self.scan_pictures()
        kept = self.read(lambda conn: stored_mail.get(conn, self.mailbox, "msg-pics"))
        assert kept and kept["html"]
        self.assertEqual((kept["images"], kept["original"]), (2, True))
        self.assertEqual(self.kept_pictures(), [{"type": "image/png", "data": ATTACHED}, {"type": "image/gif", "data": REMOTE}, None])
        for banned in ("images.example", "CANARY-IMAGE-URL-8D4Q", "cid:", "src="):
            self.assertNotIn(banned, kept["html"])
        sealed = self.read(lambda conn: conn.execute(select(StoredMessage.content)).scalar())
        self.assertTrue(secretbox.is_encrypted(sealed))
        self.assertEqual(self.read(lambda conn: stored_mail.image_of(conn, self.mailbox, "msg-pics", -1)), None)

    def test_pictures_go_when_the_item_is_dismissed(self):
        self.scan_pictures()
        [item] = self.items()
        self.assertTrue(self.read(lambda conn: review.dismiss(conn, "u-jane", item["id"])))
        self.assertEqual(self.kept_pictures(), [None, None, None])
        self.assertEqual(self.read(lambda conn: conn.execute(select(StoredMessage.id)).fetchall()), [])

    def test_pictures_go_when_the_last_booking_made_from_the_message_is_removed(self):
        self.scan_pictures("flight_jsonld")
        [seg] = self.segments()
        self.assertEqual(self.kept_pictures()[0]["data"], ATTACHED)
        self.assertEqual(self.read(lambda conn: stored_mail.image_for_segment(conn, seg["id"], 0, 1))["data"], REMOTE)
        self.assertIsNone(self.read(lambda conn: stored_mail.image_for_segment(conn, seg["id"], 1, 0)))
        self.assertIsNone(self.read(lambda conn: stored_mail.image_for_segment(conn, seg["id"], 0, 2)))
        self.assertIsNone(self.read(lambda conn: stored_mail.image_for_segment(conn, 99999, 0, 0)))
        self.assertTrue(self.read(lambda conn: trips.delete_segment(conn, self.jane, seg["id"])))
        self.assertEqual(self.kept_pictures(), [None, None, None])

    def test_pictures_go_when_the_mailbox_is_disconnected(self):
        self.scan_pictures()
        self.assertIsNotNone(self.kept_pictures()[0])
        with mock.patch.object(gmail, "_post", return_value={}):
            self.read(lambda conn: gmail.disconnect(conn, self.mailbox, "u-jane"))
        self.assertEqual(self.kept_pictures(), [None, None, None])
        self.assertEqual(self.read(lambda conn: conn.execute(select(StoredMessage.id)).fetchall()), [])

    def test_a_picture_that_cannot_be_fetched_is_left_out_and_the_message_still_opens(self):
        self.add_mail("msg-pics", with_pictures("no_markup"))
        with mock.patch.object(scan.mailimages, "Fetcher", return_value=lambda url: None):
            self.scan()
        kept = self.read(lambda conn: stored_mail.get(conn, self.mailbox, "msg-pics"))
        assert kept and kept["html"]
        self.assertEqual((kept["images"], kept["original"]), (1, True))
        self.assertIn("CANARY-BODY-NOMARKUP-6H9C", kept["html"])
        self.assertIn("Hero", kept["html"])
        self.assertEqual(len(self.items()), 1)

    def test_a_message_that_cannot_be_kept_does_not_undo_its_booking(self):
        self.put("flight_jsonld")
        with mock.patch.object(scan, "keep_message", side_effect=RuntimeError("CANARY-KEEP-DETAILS-6W2B")), \
                no_leaks(self, "CANARY-KEEP-DETAILS-6W2B", database=self.path):
            result = self.scan()
        self.assertEqual((result.state, result.bookings), ("done", 1))
        self.assertEqual(len(self.segments()), 1)
        self.assertEqual(self.scanned(), {"msg-flight_jsonld": "booking"})

    def test_a_busy_database_while_keeping_stops_the_scan_to_be_retried(self):
        self.put("no_markup")
        with mock.patch.object(scan, "keep_message", side_effect=RuntimeError("busy")), mock.patch.object(db, "is_busy", return_value=True):
            self.assertEqual(self.scan().state, "failed")
        self.assertEqual(self.scanned(), {})
        self.assertEqual(self.kept_pictures_rows(), [])
        self.assertEqual(self.scan(now=NOW + 60).state, "done")
        self.assertEqual(self.scanned(), {"msg-no_markup": "unreadable"})
        self.assertEqual(self.kept_pictures_rows(), ["msg-no_markup"])
        self.assertEqual(len(self.items()), 1)

    def kept_pictures_rows(self):
        return self.read(lambda conn: [m for (m,) in conn.execute(select(StoredMessage.message_id))])

    def test_the_ai_fallback_still_gets_text_alone(self):
        self.add_mail("msg-pics", with_pictures("no_markup"))
        asked = []
        config = scan.ai.Config("llama3", "http://ollama.example:1234")
        with remote_pictures(), mock.patch.object(scan.ai, "mail_config", return_value=config), mock.patch.object(scan.autoask, "active", return_value=True), \
                mock.patch.object(scan.ai, "suggest", side_effect=lambda cfg, text, timeout=None, known=(): asked.append(text) or ai.Reading([])):
            self.scan()
        self.assertTrue(asked)
        for text in asked:
            for banned in ("<", "images.example", "cid:"):
                self.assertNotIn(banned, text)


class PrivacyTests(ScanCase):
    def test_email_stays_on_the_server(self):
        self.put("flight_jsonld", "flight_microdata", "hotel_jsonld", "car_jsonld", "train_jsonld", "no_markup", "incomplete", *UTC_FIXTURES)
        with no_leaks(self, *CANARIES, database=self.path):
            result = self.scan()
            again = self.scan(now=NOW + 60, again=True)
        self.assertEqual((result.state, result.messages, result.bookings, result.review), ("done", 12, 9, 3))
        self.assertEqual((again.state, again.messages, again.review), ("done", 9, 0))

    def test_what_a_failed_scan_logs_and_says_holds_none_of_it(self):
        self.put("flight_jsonld", "no_markup")
        self.google.fail_on = "msg-no_markup"
        with no_leaks(self, *CANARIES, "CANARY-BUG-DETAILS-3Z7Q", database=self.path), mock.patch("waypoint.providers.gmail.time.sleep"):
            self.assertEqual(self.scan().state, "failed")
        with no_leaks(self, *CANARIES, "CANARY-BUG-DETAILS-3Z7Q", database=self.path):
            with mock.patch.object(scan.extract, "read", side_effect=RuntimeError("CANARY-BUG-DETAILS-3Z7Q")):
                self.google.fail_on = None
                self.assertEqual(self.scan().state, "failed")
        self.assertNotIn("CANARY", json.dumps(self.row(), default=str))

    def test_the_canaries_are_really_in_the_fixtures(self):
        text = b"".join(p.read_bytes() for p in FIXTURES.glob("*.eml")).decode()
        for canary in CANARIES:
            self.assertIn(canary, text)

    def test_a_scan_sends_gmail_nothing_but_ids_and_a_search(self):
        self.put("flight_jsonld")
        sent = []
        real = scan.gmail.tls.urlopen

        def spy(req, *a, **k):
            sent.append(req.full_url if hasattr(req, "full_url") else str(req))
            return real(req, *a, **k)
        with mock.patch.object(scan.gmail.tls, "urlopen", spy):
            self.scan()
        self.assertTrue(sent)
        self.assertTrue(all(u.startswith(self.google.hosts().api) or u.startswith(self.google.hosts().token) for u in sent), sent)


class MailScanApiTestsBase(GoogleCase):
    fake = FakeGmail

    def setUp(self):
        super().setUp()
        reset(self.google)
        with db.session() as conn:
            for table in (SegmentMessage, StoredMessage, ReviewItem, ScannedMessage, SegmentTraveler, Segment):
                conn.execute(table.__table__.delete())
            conn.execute(__import__("sqlalchemy").delete(__import__("waypoint.storage.models", fromlist=["Trip"]).Trip))
        self.ana_box = self.connect_mailbox("ana", "ana@gmail.example", "refresh-ana")

    def connect_mailbox(self, who, address, refresh) -> int:
        self.connect(who, address, refresh)
        return next(m["id"] for m in self.mailboxes(who) if m["address"] == address)

    def put(self, *names):
        for name in names:
            self.google.mail[f"m-{name}"] = eml(name)
            self.google.matches.append(f"m-{name}")

    def scan_now(self, who="ana", box=None):
        status, body = self.call(who, "POST", f"/api/mailboxes/{box or self.ana_box}/scan", {})
        self.assertEqual(status, 200, body)
        for _ in range(100):
            [m] = [m for m in self.mailboxes(who) if m["id"] == (box or self.ana_box)]
            if m["last_scan"] and not m["scanning"]:
                return m
            time.sleep(0.1)
        self.fail("the scan didn't finish")

    def ignore_first(self):
        first = self.call("ana", "GET", "/api/review")[1]["items"][0]
        status, body = self.call("ana", "POST", f"/api/review/{first['id']}/ignore", {})
        self.assertEqual(status, 200)
        return body

    def wait_for_scan(self, who="ana"):
        for _ in range(100):
            [m] = [m for m in self.mailboxes(who) if m["id"] == self.ana_box]
            if not m["scanning"] and self.google.queries:
                return m
            time.sleep(0.1)
        self.fail("the scan didn't finish")

    def held_for_ana(self) -> dict:
        stay = {"kind": "hotel", "origin": "Harbour Hotel", "start_local": "2026-11-21T15:00", "end_local": "2026-11-27T10:00",
                "start_zone": "Europe/London", "end_zone": "Europe/London"}
        for _ in range(2):
            self.assertEqual(self.call("ana", "POST", "/api/segments", stay)[0], 200)
        self.put("hotel_jsonld")
        self.scan_now()
        [held] = self.call("ana", "GET", "/api/review")[1]["matches"]
        return held

    def share(self, who="ana", box=None, on=True):
        return self.call(who, "POST", f"/api/mailboxes/{box or self.ana_box}/share", {"share": on})

    def pictures_mail(self, name):
        self.google.mail[f"m-{name}"] = with_pictures(name)
        self.google.matches.append(f"m-{name}")

    def image(self, who, path):
        return fetch(self.base, "GET", path, None, self.who[who] if who else {})


class MailScanApiTests(MailScanApiTestsBase):
    def test_the_ignored_senders_are_domains_for_the_mailboxs_owner_alone(self):
        self.put("no_markup", "incomplete")
        self.scan_now()
        with no_leaks(self, *CANARIES):
            self.assertEqual(self.call("ana", "GET", f"/api/mailboxes/{self.ana_box}/ignored"), (200, {"domains": []}))
            self.assertEqual(self.ignore_first(), {"ok": True, "mailbox_id": self.ana_box, "domain": "example-air.example"})
            self.assertEqual(self.call("ana", "GET", f"/api/mailboxes/{self.ana_box}/ignored"), (200, {"domains": ["example-air.example"]}))
            self.assertEqual(self.call("ben", "GET", f"/api/mailboxes/{self.ana_box}/ignored"), (404, {"error": "Not found"}))
            self.assertEqual(self.call("ana", "GET", "/api/mailboxes/abc/ignored")[0], 404)
            self.assertEqual(self.call("ana", "GET", "/api/mailboxes/9999/ignored")[0], 404)
        with db.session() as conn:
            conn.execute(insert(IgnoredSender).values(mailbox_id=self.ana_box, domain=""))
        self.assertEqual(self.call("ana", "GET", f"/api/mailboxes/{self.ana_box}/ignored")[1], {"domains": ["example-air.example"]})

    def test_stopping_an_ignored_sender_starts_a_scan_that_reads_its_mail_again(self):
        self.put("no_markup", "incomplete")
        self.scan_now()
        self.ignore_first()
        self.assertEqual(self.call("ana", "GET", "/api/review")[1]["items"], [])
        self.google.queries.clear()
        seen = []
        real = scan._scan

        def spy(mailbox_id, *args, **kwargs):
            seen.append(scan.reading_again(mailbox_id))
            return real(mailbox_id, *args, **kwargs)
        with no_leaks(self, *CANARIES), mock.patch.object(scan, "_scan", spy):
            status, body = self.call("ana", "POST", f"/api/mailboxes/{self.ana_box}/unignore", {"domain": "example-air.example"})
            self.assertEqual((status, body), (200, {"started": True}))
            self.wait_for_scan()
        self.assertEqual(seen, ["example-air.example"])
        self.assertNotIn(" -from:example-air.example ", self.google.queries[-1])
        self.assertEqual(sorted(i["reason"] for i in self.call("ana", "GET", "/api/review")[1]["items"]), ["incomplete", "no_markup"])
        self.assertEqual(self.call("ana", "GET", f"/api/mailboxes/{self.ana_box}/ignored")[1], {"domains": []})
        self.assertIsNone(self.mailboxes()[0]["reading_again"])

    def test_stopping_needs_a_domain_and_belongs_to_the_mailboxs_owner(self):
        for body in ({}, {"domain": 5}, {"domain": ""}, {"domain": "x" * 300}):
            self.assertEqual(self.call("ana", "POST", f"/api/mailboxes/{self.ana_box}/unignore", body)[0], 400, body)
        self.put("no_markup")
        self.scan_now()
        self.ignore_first()
        self.google.queries.clear()
        with no_leaks(self, *CANARIES):
            self.assertEqual(self.call("ben", "POST", f"/api/mailboxes/{self.ana_box}/unignore", {"domain": "example-air.example"}),
                             (404, {"error": "Not found"}))
            self.assertEqual(self.call("ana", "POST", "/api/mailboxes/abc/unignore", {"domain": "example-air.example"})[0], 404)
        self.assertEqual(self.call("ana", "GET", f"/api/mailboxes/{self.ana_box}/ignored")[1], {"domains": ["example-air.example"]})
        self.assertEqual(self.google.queries, [])

    def test_connecting_again_forgets_why_a_scan_couldnt_start(self):
        scan._notices[self.ana_box] = "Something."
        self.connect("ana", "ana@gmail.example", "refresh-ana-2")
        self.assertIsNone(scan.notice(self.ana_box))

    def test_a_failed_scan_is_in_the_mailbox_list(self):
        self.put("flight_jsonld")
        self.google.fail_on = "m-flight_jsonld"
        with mock.patch("waypoint.providers.gmail.time.sleep"):
            self.call("ana", "POST", f"/api/mailboxes/{self.ana_box}/scan", {})
            for _ in range(100):
                [m] = self.mailboxes()
                if m["scan_error"]:
                    break
                time.sleep(0.1)
        self.assertEqual((m["scan_error"], m["last_scan"]), ("Google refused a request while reading the mailbox.", None))

    def test_nobody_reads_another_members_mailbox_again(self):
        status, body = self.call("ben", "POST", f"/api/mailboxes/{self.ana_box}/reread", {})
        self.assertEqual((status, body["error"]), (404, "Not found"))
        self.assertEqual(self.call("ben", "POST", "/api/mailboxes/abc/reread", {})[0], 404)
        self.assertEqual(self.google.fetched, [])

    def test_nobody_looks_back_through_another_members_mailbox(self):
        with no_leaks(self, *CANARIES):
            status, body = self.call("ben", "POST", f"/api/mailboxes/{self.ana_box}/backfill", {})
            self.assertEqual((status, body["error"]), (404, "Not found"))
            self.assertEqual(self.call("ben", "POST", "/api/mailboxes/abc/backfill", {})[0], 404)
        self.assertEqual(self.google.queries, [])

    def test_the_review_queue_is_its_owners_alone(self):
        self.put("no_markup", "incomplete")
        self.scan_now()
        status, mine = self.call("ana", "GET", "/api/review")
        self.assertEqual(status, 200)
        self.assertEqual(sorted(i["reason"] for i in mine["items"]), ["incomplete", "no_markup"])
        item = next(i for i in mine["items"] if i["reason"] == "no_markup")
        self.assertEqual((item["address"], item["sender_domain"], item["received"]), ("ana@gmail.example", "example-air.example", "2026-10-17"))
        self.assertEqual(self.call("ben", "GET", "/api/review")[1], {"items": [], "matches": [], "who": []})
        for method, path in (("DELETE", f"/api/review/{item['id']}"), ("POST", f"/api/review/{item['id']}/ignore")):
            status, body = self.call("ben", method, path, {} if method == "POST" else None)
            self.assertEqual((status, body["error"]), (404, "No such item"), path)
        self.assertEqual(len(self.call("ana", "GET", "/api/review")[1]["items"]), 2)

    def test_dismissing_one_held_booking_leaves_the_item_until_none_is_left(self):
        held = self.held_for_ana()
        self.assertEqual(self.call("ana", "DELETE", f"/api/review/{held['item_id']}?entry={held['entry']}")[0:2], (200, {"ok": True}))
        self.assertEqual(self.call("ana", "GET", "/api/review")[1]["matches"], [])

    def test_only_a_mailboxs_owner_changes_whether_it_is_shared(self):
        self.assertEqual(self.share("ben")[0], 404)
        self.assertEqual(self.share("ben", "abc")[0], 404)
        self.assertEqual(self.share("ana", 9999)[0], 404)
        self.assertFalse(self.mailboxes()[0]["share_review"])
        self.share()
        self.assertEqual(self.share("ben", on=False)[0], 404)
        self.assertTrue(self.mailboxes()[0]["share_review"])
        self.assertEqual(self.call("ben", "POST", f"/api/mailboxes/{self.ana_box}/share", {"share": "false"}), (404, {"error": "Not found"}))
        self.assertEqual(self.call("ana", "POST", f"/api/mailboxes/{self.ana_box}/share", {"share": "false"})[0], 200)
        self.assertFalse(self.mailboxes()[0]["share_review"])

    def test_the_household_sees_a_shared_items_subject_and_can_read_it_but_never_its_gmail_id(self):
        self.put("no_markup", "incomplete")
        self.scan_now()
        self.share()
        with no_leaks(self, "CANARY-SUBJECT-NOMARKUP-8B3F", "CANARY-BODY-NOMARKUP-6H9C", "CANARY-BODY-INCOMPLETE-4N7P"):
            reply = self.call("ben", "GET", "/api/review")[1]
            self.call("ben", "GET", "/api/state")
        self.assertEqual(len(reply["items"]), 2)
        self.assertIn("CANARY-SUBJECT-NOMARKUP-8B3F", json.dumps(reply))
        for canary in ("CANARY-BODY-NOMARKUP-6H9C", "CANARY-BODY-INCOMPLETE-4N7P", "msg-no_markup", "authuser"):
            self.assertNotIn(canary, json.dumps(reply))
        shown = next(i for i in reply["items"] if i["reason"] == "no_markup")
        status, body = self.call("ben", "GET", f"/api/review/{shown['id']}/preview")
        self.assertEqual(status, 200)
        self.assertIn("CANARY-BODY-NOMARKUP-6H9C", body["text"])
        self.assertEqual(body["subject"], "Your itinerary: CANARY-SUBJECT-NOMARKUP-8B3F")
        self.share(on=False)
        self.assertEqual(self.call("ben", "GET", f"/api/review/{shown['id']}/preview")[0], 404)

    def test_the_messages_a_booking_was_made_from_are_read_by_whoever_can_see_the_booking_alone(self):
        self.put("flight_jsonld")
        self.scan_now()
        [trip] = self.call("ana", "GET", "/api/trips")[1]["trips"]
        [seg] = trip["segments"]
        self.assertTrue(seg["has_email"])
        status, body = self.call("ana", "GET", f"/api/segments/{seg['id']}/emails")
        self.assertEqual(status, 200)
        [email] = body["emails"]
        self.assertEqual(set(email), {"subject", "sender_domain", "received", "text", "html", "truncated", "original", "images"})
        self.assertEqual(email["sender_domain"], "example-air.example")
        self.assertEqual(self.call("ben", "GET", f"/api/segments/{seg['id']}/emails"), (404, {"error": "No such segment"}))
        self.assertEqual(self.call("ana", "GET", "/api/segments/99999/emails"), (404, {"error": "No such segment"}))
        self.assertTrue(all("emails" not in t for t in self.call("ben", "GET", "/api/trips")[1]["trips"]))

    def test_a_complete_round_trip_is_added_automatically_and_both_legs_keep_the_message(self):
        self.put("flight_round_trip_card_site")
        with no_leaks(self, "CANARY-BODY-ROUND-TRIP-3H8N"):
            self.scan_now()
        self.assertEqual(self.call("ana", "GET", "/api/review")[1]["items"], [])
        trips = self.call("ana", "GET", "/api/trips")[1]["trips"]
        self.assertEqual(len(trips), 1)
        made = trips[0]["segments"]
        self.assertEqual(len(made), 2)
        for segment in made:
            self.assertEqual(len(self.call("ana", "GET", f"/api/segments/{segment['id']}/emails")[1]["emails"]), 1)

    def test_a_mailbox_that_goes_takes_the_messages_kept_from_it(self):
        self.put("no_markup", "flight_jsonld")
        self.scan_now()
        with db.session() as conn:
            self.assertEqual(len(conn.execute(__import__("sqlalchemy").select(StoredMessage.id)).fetchall()), 2)
        with mock.patch.object(gmail, "_post", return_value={}):
            self.assertEqual(self.call("ana", "DELETE", f"/api/mailboxes/{self.ana_box}")[0], 200)
        with db.session() as conn:
            self.assertEqual(conn.execute(__import__("sqlalchemy").select(StoredMessage.id)).fetchall(), [])
            self.assertEqual(conn.execute(__import__("sqlalchemy").select(SegmentMessage.segment_id)).fetchall(), [])

    def test_dismissing_and_ignoring(self):
        self.put("no_markup", "incomplete")
        self.scan_now()
        first, second = self.call("ana", "GET", "/api/review")[1]["items"]
        self.assertEqual(self.call("ana", "DELETE", f"/api/review/{first['id']}")[1], {"ok": True})
        self.assertEqual(self.call("ana", "DELETE", f"/api/review/{first['id']}")[0], 404)
        self.assertEqual(self.call("ana", "POST", f"/api/review/{second['id']}/ignore", {})[1],
                         {"ok": True, "mailbox_id": self.ana_box, "domain": "example-air.example"})
        self.assertEqual(self.call("ana", "GET", "/api/review")[1]["items"], [])
        self.assertEqual(self.call("ana", "DELETE", "/api/review/9999")[0], 404)
        self.assertEqual(self.call("ana", "POST", "/api/review/9999/ignore", {})[0], 404)
        self.assertEqual(self.call("ana", "DELETE", "/api/review/x")[0], 404)
        self.assertEqual(self.call("ana", "POST", "/api/review/x/ignore", {})[0], 404)

    def test_a_kept_message_is_read_without_gmail_and_only_by_those_who_see_the_item(self):
        self.put("no_markup")
        self.scan_now()
        [item] = self.call("ana", "GET", "/api/review")[1]["items"]
        fetched = len(self.google.fetched)
        status, body = self.call("ana", "GET", f"/api/review/{item['id']}/preview")
        self.assertEqual(status, 200)
        self.assertIn("CANARY-BODY-NOMARKUP-6H9C", body["text"])
        self.assertIn("CANARY-BODY-NOMARKUP-6H9C", body["html"])
        self.assertFalse(body["truncated"])
        self.assertEqual(self.call("ben", "GET", f"/api/review/{item['id']}/preview")[0], 404)
        self.assertEqual(self.call("ana", "GET", "/api/review/9999/preview")[0], 404)
        del self.google.mail["m-no_markup"]
        self.assertEqual(self.call("ana", "GET", f"/api/review/{item['id']}/preview")[0], 200)
        self.assertEqual(len(self.google.fetched), fetched)

    def test_the_pictures_of_a_booking_email_are_served_to_whoever_can_see_the_booking_alone(self):
        self.pictures_mail("flight_jsonld")
        with remote_pictures():
            self.scan_now()
        [trip] = self.call("ana", "GET", "/api/trips")[1]["trips"]
        [seg] = trip["segments"]
        status, body = self.call("ana", "GET", f"/api/segments/{seg['id']}/emails")
        [shown] = body["emails"]
        self.assertEqual((status, shown["images"], shown["original"]), (200, 2, True))
        self.assertNotIn("src=", shown["html"])
        status, headers, raw = self.image("ana", f"/api/segments/{seg['id']}/emails/0/images/1")
        self.assertEqual((status, raw, headers["Content-Type"]), (200, REMOTE, "image/gif"))
        for path in (f"/api/segments/{seg['id']}/emails/1/images/0", f"/api/segments/{seg['id']}/emails/0/images/2",
                     f"/api/segments/{seg['id']}/emails/x/images/0", "/api/segments/9999/emails/0/images/0"):
            status, _, raw = self.image("ana", path)
            self.assertEqual((status, json.loads(raw)), (404, {"error": "No such image"}), path)
        self.assertEqual(self.image("ben", f"/api/segments/{seg['id']}/emails/0/images/0")[0], 404)
        self.assertEqual(self.image(None, f"/api/segments/{seg['id']}/emails/0/images/0")[0], 401)

    def test_who_is_this_can_add_a_guest(self):
        self.put("flight_microdata")
        self.scan_now()
        [who] = self.call("ana", "GET", "/api/review")[1]["who"]
        status, body = self.call("ana", "POST", f"/api/review/who/{who['id']}", {"new_guest": "  Mia Rose Doe  "})
        self.assertEqual((status, body["matched"]), (200, 1))
        names = [p["display_name"] for p in self.call("ana", "GET", "/api/people")[1]["people"]]
        self.assertIn("Mia Rose Doe", names)


class MailScanApiTestsPart2(MailScanApiTestsBase):
    def test_review_at_a_glance_is_counts_and_domains_for_the_mailboxs_owner_alone(self):
        self.put("no_markup", "incomplete")
        self.scan_now()
        with no_leaks(self, *CANARIES):
            status, body = self.call("ana", "GET", f"/api/mailboxes/{self.ana_box}/review-glance")
            self.assertEqual(status, 200, body)
            self.assertEqual(self.call("ben", "GET", f"/api/mailboxes/{self.ana_box}/review-glance"), (404, {"error": "Not found"}))
            self.assertEqual(self.call("ana", "GET", "/api/mailboxes/abc/review-glance")[0], 404)
            self.assertEqual(self.call("ana", "GET", "/api/mailboxes/9999/review-glance")[0], 404)
        self.assertEqual((body["waiting"], body["days"]), (2, 30))
        self.assertEqual({r["reason"]: r["waiting"] for r in body["reasons"]}, {"no_markup": 1, "incomplete": 1})
        self.assertEqual(body["gaps"], [{"label": "no place", "count": 1}])
        [domain] = body["domains"]
        self.assertEqual((domain["domain"], domain["count"], domain["known_sender"]), ("example-air.example", 2, False))
        self.assertEqual([s["added"] for s in body["scans"]], [2])
        self.assertNotIn("CANARY", json.dumps(body))
        self.assertEqual(self.call("ana", "POST", f"/api/review/{domain['item_id']}/ignore", {})[0], 200)
        self.assertEqual(self.call("ana", "GET", f"/api/mailboxes/{self.ana_box}/review-glance")[1]["domains"], [])

    def test_stopping_a_sender_that_is_not_ignored_does_nothing_and_starts_no_scan(self):
        for body in ({"domain": "never.example"}, {"domain": "example-air.example"}):
            self.assertEqual(self.call("ana", "POST", f"/api/mailboxes/{self.ana_box}/unignore", body), (200, {"started": False}))
        self.assertEqual(self.google.queries, [])

    def test_scan_now_runs_a_scan_and_the_mailbox_says_how_it_went(self):
        self.put("flight_jsonld", "no_markup")
        self.assertEqual(self.mailboxes()[0]["scanning"], False)
        m = self.scan_now()
        self.assertEqual((m["scan_error"], m["scanning"]), (None, False))
        self.assertTrue(m["last_scan"].endswith("+00:00"))
        status, state = self.call("ana", "GET", "/api/state")
        self.assertEqual((status, state["review_count"]), (200, 2))
        self.assertEqual(self.call("ben", "GET", "/api/state")[1]["review_count"], 0)

    def test_disconnecting_forgets_why_a_scan_couldnt_start(self):
        scan._notices[self.ana_box] = "Something."
        with mock.patch.object(gmail, "_post", return_value={}):
            self.assertEqual(self.call("ana", "DELETE", f"/api/mailboxes/{self.ana_box}")[0], 200)
        self.assertIsNone(scan.notice(self.ana_box))

    def test_read_bookings_again_corrects_the_mailboxes_stored_times(self):
        self.put("utc_marked_local_in_text")
        self.scan_now()
        with db.session() as conn:
            conn.execute(update(Segment).values(start_local="2026-12-04T03:00", end_local="2026-12-04T04:10"))
        status, body = self.call("ana", "POST", f"/api/mailboxes/{self.ana_box}/reread", {})
        self.assertEqual((status, body), (200, {"started": True}))
        for _ in range(100):
            [m] = self.mailboxes()
            with db.session() as conn:
                start = conn.execute(select(Segment.start_local)).scalar()
            if start == "2026-12-04T09:00" and not m["scanning"]:
                break
            time.sleep(0.1)
        self.assertEqual(start, "2026-12-04T09:00")

    def test_a_member_looks_back_through_their_own_mailbox(self):
        self.put("flight_jsonld", "no_markup")
        with no_leaks(self, *CANARIES):
            status, body = self.call("ana", "POST", f"/api/mailboxes/{self.ana_box}/backfill", {})
            self.assertEqual((status, body), (200, {"started": True}))
            for _ in range(100):
                [m] = self.mailboxes()
                if not m["scanning"] and self.google.queries:
                    break
                time.sleep(0.1)
        self.assertEqual(len(self.google.queries), 1)

    def test_nobody_scans_or_sees_another_members_mailbox(self):
        status, body = self.call("ben", "POST", f"/api/mailboxes/{self.ana_box}/scan", {})
        self.assertEqual((status, body["error"]), (404, "Not found"))
        self.assertEqual(self.call("ben", "POST", "/api/mailboxes/abc/scan", {})[0], 404)
        self.assertEqual(self.google.queries, [])

    def test_the_match_route_refuses_what_it_cannot_do_and_only_its_owner_settles_it(self):
        held = self.held_for_ana()
        path = f"/api/review/{held['item_id']}/match"
        for body, status, error in (({"entry": "1", "segment_id": None}, 400, 'Send "entry" as a whole number'),
                                    ({"entry": True, "segment_id": None}, 400, 'Send "entry" as a whole number'),
                                    ({"entry": 1, "segment_id": "x"}, 400, "No such booking"),
                                    ({"entry": 9, "segment_id": None}, 404, "No such item"),
                                    ({"entry": 1, "segment_id": 99999}, 400, "That isn’t one of the bookings it could be")):
            self.assertEqual(self.call("ana", "POST", path, body)[0:2], (status, {"error": error}), body)
        self.assertEqual(self.call("ben", "POST", path, {"entry": 1, "segment_id": None})[0:2], (404, {"error": "No such item"}))
        self.assertEqual(self.call("ana", "POST", "/api/review/99999/match", {"entry": 1, "segment_id": None})[0], 404)
        self.assertEqual(self.call("ana", "DELETE", f"/api/review/{held['item_id']}?entry=9")[0:2], (404, {"error": "No such item"}))
        self.assertEqual(self.call("ana", "DELETE", f"/api/review/{held['item_id']}?entry=x")[0], 400)
        self.assertEqual(self.call("ben", "DELETE", f"/api/review/{held['item_id']}?entry=1")[0], 404)
        self.assertEqual(len(self.call("ana", "GET", "/api/review")[1]["matches"]), 1)
        self.assertEqual(self.call("ana", "POST", path, {"entry": 1, "segment_id": None})[0:2], (200, {"ok": True}))
        self.assertEqual(self.call("ana", "GET", "/api/review")[1]["matches"], [])

    def test_a_mailbox_shares_its_queue_with_the_household_only_when_its_owner_says_so(self):
        self.put("no_markup", "incomplete")
        self.scan_now()
        self.assertFalse(self.mailboxes()[0]["share_review"])
        self.assertEqual(self.call("ben", "GET", "/api/review")[1]["items"], [])
        self.assertEqual(self.call("ben", "GET", "/api/state")[1]["review_count"], 0)
        self.assertEqual(self.share(), (200, {"ok": True}))
        self.assertTrue(self.mailboxes()[0]["share_review"])
        seen = self.call("ben", "GET", "/api/review")[1]["items"]
        self.assertEqual(sorted(i["reason"] for i in seen), ["incomplete", "no_markup"])
        self.assertEqual({(i["address"], i["owner"], i["mine"]) for i in seen}, {("ana@gmail.example", "Ana", False)})
        self.assertTrue(all(i["mine"] and "gmail_url" not in i for i in self.call("ana", "GET", "/api/review")[1]["items"]))
        self.assertNotIn("mail.google", repr(self.call("ben", "GET", "/api/review")[1]))
        self.assertEqual(self.call("ben", "GET", "/api/state")[1]["review_count"], 2)
        self.assertEqual(self.share(on=False)[0], 200)
        self.assertEqual(self.call("ben", "GET", "/api/review")[1]["items"], [])
        self.assertEqual(self.call("ben", "GET", "/api/state")[1]["review_count"], 0)

    def test_the_household_can_dismiss_a_shared_item_but_not_ignore_its_sender_or_read_the_owners_gmail(self):
        self.put("no_markup", "incomplete")
        self.scan_now()
        first, second = self.call("ana", "GET", "/api/review")[1]["items"]
        self.assertEqual(self.call("ben", "DELETE", f"/api/review/{first['id']}")[0], 404)
        self.share()
        fetched = len(self.google.fetched)
        self.assertEqual(self.call("ben", "GET", f"/api/review/{first['id']}/preview")[0], 200)
        self.assertEqual(self.call("ben", "POST", f"/api/review/{first['id']}/ignore", {})[0], 404)
        self.assertEqual(len(self.google.fetched), fetched)
        self.assertEqual(self.call("ben", "DELETE", f"/api/review/{first['id']}"), (200, {"ok": True}))
        self.assertEqual([i["id"] for i in self.call("ana", "GET", "/api/review")[1]["items"]], [second["id"]])
        self.assertEqual(self.call("ben", "DELETE", f"/api/review/{first['id']}")[0], 404)

    def test_a_member_who_loses_access_takes_what_their_mailbox_shared_with_them(self):
        self.put("no_markup")
        self.scan_now()
        self.share()
        self.assertEqual(len(self.call("ben", "GET", "/api/review")[1]["items"]), 1)
        with mock.patch.dict(os.environ, {"OIDC_ALLOWED_EMAILS": "ben@example.com"}), mock.patch.object(gmail, "_post", return_value={}):
            self.assertEqual(self.call("ben", "GET", "/api/review")[1]["items"], [])
        self.assertEqual(self.mailboxes("ben"), [])

    def test_dismissing_with_the_booking_it_became_keeps_the_message_and_with_none_deletes_it(self):
        self.put("no_markup", "incomplete")
        self.scan_now()
        first, second = sorted(self.call("ana", "GET", "/api/review")[1]["items"], key=lambda i: i["reason"], reverse=True)
        booked = self.call("ana", "POST", "/api/segments", {"kind": "flight", "origin": "JFK", "destination": "SFO",
                                                            "start_local": "2026-12-08T08:00", "end_local": "2026-12-08T11:20"})[1]
        self.assertEqual(self.call("ana", "DELETE", f"/api/review/{first['id']}?segment={booked['id']}"), (200, {"ok": True}))
        [email] = self.call("ana", "GET", f"/api/segments/{booked['id']}/emails")[1]["emails"]
        self.assertEqual(email["subject"], "Your itinerary: CANARY-SUBJECT-NOMARKUP-8B3F")
        self.assertEqual(self.call("ana", "DELETE", f"/api/review/{second['id']}"), (200, {"ok": True}))
        with db.session() as conn:
            self.assertEqual(len(conn.execute(__import__("sqlalchemy").select(StoredMessage.id)).fetchall()), 1)
        self.assertEqual(self.call("ana", "DELETE", f"/api/review/{second['id']}?segment=zz")[0], 400)

    def test_a_booking_that_isnt_the_askers_is_never_given_the_message(self):
        self.put("no_markup")
        self.scan_now()
        [item] = self.call("ana", "GET", "/api/review")[1]["items"]
        bens = self.call("ben", "POST", "/api/segments", {"kind": "flight", "origin": "JFK", "destination": "SFO",
                                                          "start_local": "2026-12-09T08:00", "end_local": "2026-12-09T11:20"})[1]
        self.assertEqual(self.call("ana", "DELETE", f"/api/review/{item['id']}?segment={bens['id']}"), (200, {"ok": True}))
        self.assertEqual(self.call("ben", "GET", f"/api/segments/{bens['id']}/emails")[1], {"emails": []})
        with db.session() as conn:
            self.assertEqual(conn.execute(__import__("sqlalchemy").select(StoredMessage.id)).fetchall(), [])
        self.assertEqual(self.call("ana", "DELETE", f"/api/review/{item['id']}?segment=abc")[0], 400)

    def with_two_suggestions(self):
        self.put("no_markup")
        self.scan_now()
        [item] = self.call("ana", "GET", "/api/review")[1]["items"]
        with db.session() as conn:
            [(box, message)] = conn.execute(__import__("sqlalchemy").select(ReviewItem.mailbox_id, ReviewItem.message_id)).fetchall()
            review.set_suggestions(conn, box, message, [{"kind": "hotel", "origin": name} for name in ("Known Place", "Harbour Hotel")], None)
        return item["id"]

    def left(self):
        return [[s["origin"] for s in i["suggestions"]] for i in self.call("ana", "GET", "/api/review")[1]["items"]]

    def test_a_booking_added_while_the_rest_waits_has_the_message_and_outlasts_the_item(self):
        item = self.with_two_suggestions()
        booked, by_hand = (self.call("ana", "POST", "/api/segments", {"kind": "flight", "origin": "JFK", "destination": "SFO",
                                                                      "start_local": f"2026-12-0{day}T08:00", "end_local": f"2026-12-0{day}T11:20"})[1]["id"] for day in (8, 9))
        self.assertEqual(self.call("ana", "DELETE", f"/api/review/{item}?suggestion=1&segment={booked}"), (200, {"ok": True}))
        self.assertEqual(self.left(), [["Harbour Hotel"]])
        self.assertEqual(self.call("ana", "DELETE", f"/api/review/{item}?keep=1&segment={by_hand}"), (200, {"ok": True}))
        self.assertEqual(self.left(), [["Harbour Hotel"]])
        self.assertEqual(self.call("ana", "DELETE", f"/api/review/{item}"), (200, {"ok": True}))
        for segment in (booked, by_hand):
            [email] = self.call("ana", "GET", f"/api/segments/{segment}/emails")[1]["emails"]
            self.assertEqual(email["subject"], "Your itinerary: CANARY-SUBJECT-NOMARKUP-8B3F")

    def test_a_booking_that_isnt_the_askers_is_never_given_the_message_while_the_rest_waits(self):
        item = self.with_two_suggestions()
        bens = self.call("ben", "POST", "/api/segments", {"kind": "flight", "origin": "JFK", "destination": "SFO",
                                                          "start_local": "2026-12-09T08:00", "end_local": "2026-12-09T11:20"})[1]["id"]
        for asked in (f"suggestion=1&segment={bens}", f"keep=1&segment={bens}"):
            self.assertEqual(self.call("ben", "DELETE", f"/api/review/{item}?{asked}")[0], 404)
            self.assertEqual(self.call("ana", "DELETE", f"/api/review/{item}?{asked}"), (200, {"ok": True}))
            self.assertEqual(self.call("ben", "GET", f"/api/segments/{bens}/emails")[1], {"emails": []})
        self.assertEqual(self.left(), [["Harbour Hotel"]])
        self.assertEqual(self.call("ana", "DELETE", f"/api/review/{item}?suggestion=1&segment=abc")[0], 400)
        self.assertEqual(self.call("ana", "DELETE", f"/api/review/{item}")[0], 200)
        with db.session() as conn:
            self.assertEqual(conn.execute(__import__("sqlalchemy").select(StoredMessage.id)).fetchall(), [])

    def kept_and_waiting(self):
        with db.session() as conn:
            return tuple(len(conn.execute(__import__("sqlalchemy").select(each.id)).fetchall()) for each in (StoredMessage, ReviewItem))

    def test_finishing_an_email_with_no_open_question_deletes_it_as_a_plain_dismiss_does(self):
        item = self.with_two_suggestions()
        self.assertEqual(self.call("ben", "DELETE", f"/api/review/{item}?keep_matches=1")[0], 404)
        self.assertEqual(self.kept_and_waiting(), (1, 1))
        self.assertEqual(self.call("ana", "DELETE", f"/api/review/{item}?keep_matches=1"), (200, {"ok": True}))
        self.assertEqual(self.kept_and_waiting(), (0, 0))

    def test_finishing_an_email_leaves_its_open_question_alone_and_the_message_until_that_is_settled(self):
        item = self.with_two_suggestions()
        booked, one, other = (self.call("ana", "POST", "/api/segments", {"kind": "hotel", "origin": "Known Place", "start_local": f"2026-12-0{day}T15:00",
                                                                         "end_local": f"2026-12-1{day}T11:00", "start_zone": "Europe/Lisbon", "end_zone": "Europe/Lisbon"})[1]["id"] for day in (7, 8, 9))
        asks = [{"id": 1, "booking": {"kind": "hotel", "origin": "Known Place", "start_local": "2026-12-08T15:00", "end_local": "2026-12-18T11:00"}, "candidates": [one, other]}]
        with db.session() as conn:
            conn.execute(__import__("sqlalchemy").update(ReviewItem).values(matches=json.dumps(asks)))
        self.assertEqual(self.call("ben", "DELETE", f"/api/review/{item}?keep_matches=1")[0], 404)
        self.assertEqual(self.left(), [["Known Place", "Harbour Hotel"]])
        self.assertEqual(self.call("ana", "DELETE", f"/api/review/{item}?segment={booked}&keep_matches=1"), (200, {"ok": True}))
        waits = self.call("ana", "GET", "/api/review")[1]
        self.assertEqual((waits["items"], [(m["item_id"], [c["segment_id"] for c in m["candidates"]]) for m in waits["matches"]]), ([], [(item, [one, other])]))
        self.assertEqual(len(self.call("ana", "GET", f"/api/segments/{booked}/emails")[1]["emails"]), 1)
        self.assertEqual(self.call("ana", "DELETE", f"/api/segments/{booked}")[0], 200)
        self.assertEqual(self.kept_and_waiting(), (1, 1))
        self.assertEqual(self.call("ana", "DELETE", f"/api/review/{item}?entry=1"), (200, {"ok": True}))
        self.assertEqual(self.kept_and_waiting(), (0, 0))

    def test_only_one_of_the_emails_about_a_reservation_goes_when_asked_for_that_one(self):
        self.put("no_markup", "incomplete")
        self.scan_now()
        with db.session() as conn:
            conn.execute(__import__("sqlalchemy").update(ReviewItem).values(reason="incomplete", sender_domain="mail.example", reference="same-made-up-hash", matches=None))
        [shown] = self.call("ana", "GET", "/api/review")[1]["items"]
        self.assertEqual(self.kept_and_waiting(), (2, 2))
        self.assertEqual(self.call("ben", "DELETE", f"/api/review/{shown['id']}?only=1")[0], 404)
        self.assertEqual(self.call("ana", "DELETE", f"/api/review/{shown['id']}?only=1"), (200, {"ok": True}))
        self.assertEqual(self.kept_and_waiting(), (1, 1))
        [other] = self.call("ana", "GET", "/api/review")[1]["items"]
        self.assertNotEqual(other["id"], shown["id"])

    def test_a_mailbox_that_goes_takes_what_it_shared_with_it(self):
        self.put("no_markup")
        self.scan_now()
        self.share()
        self.assertEqual(len(self.call("ben", "GET", "/api/review")[1]["items"]), 1)
        with mock.patch.object(gmail, "_post", return_value={}):
            self.assertEqual(self.call("ana", "DELETE", f"/api/mailboxes/{self.ana_box}")[0], 200)
        self.assertEqual(self.call("ben", "GET", "/api/review")[1]["items"], [])

    def test_who_is_this_lists_the_names_on_the_members_own_trips_and_matches_them(self):
        with db.session() as conn:
            people.add_guest(conn, guest("Mia Rose Doe", "DOE/MIA MISS"))
            self.mia = people.add_guest(conn, guest("Mia Doe"))["id"]
        self.put("flight_microdata")
        self.scan_now()
        status, mine = self.call("ana", "GET", "/api/review")
        [who] = mine["who"]
        self.assertEqual((who["name"], who["kind"], who["origin"], who["destination"], who["start_local"], who["start_zone"], who["provider"]),
                         ("DOE/MIA MISS", "flight", "JFK", "SFO", "2026-12-08T08:00", "America/New_York", "Example Air"))
        self.assertEqual(self.call("ben", "GET", "/api/review")[1]["who"], [])
        self.assertEqual(self.call("ana", "GET", "/api/state")[1]["review_count"], 1)
        self.assertEqual(self.call("ben", "POST", f"/api/review/who/{who['id']}", {"person_id": self.mia})[0], 404)
        for bad, message in (({}, "Choose someone from People, or add a guest"),
                             ({"person_id": self.mia, "new_guest": "X"}, "Choose a person, or add a guest, not both"),
                             ({"new_guest": 5}, 'Send "new_guest" as text'),
                             ({"person_id": 99999}, "Choose someone from People"),
                             ({"person_id": "abc"}, "Choose someone from People")):
            status, body = self.call("ana", "POST", f"/api/review/who/{who['id']}", bad)
            self.assertEqual((status, body["error"]), (400, message), bad)
        status, body = self.call("ana", "POST", f"/api/review/who/{who['id']}", {"person_id": self.mia})
        self.assertEqual((status, body), (200, {"ok": True, "matched": 1}))
        self.assertEqual(self.call("ana", "GET", "/api/review")[1]["who"], [])
        self.assertEqual(self.call("ana", "POST", f"/api/review/who/{who['id']}", {"person_id": self.mia})[0], 404)
        self.assertEqual(self.call("ana", "POST", "/api/review/who/zz", {"person_id": self.mia})[0], 404)

    def test_the_pictures_of_an_item_are_served_to_whoever_can_see_the_item_alone(self):
        self.pictures_mail("no_markup")
        with remote_pictures():
            self.scan_now()
        [item] = self.call("ana", "GET", "/api/review")[1]["items"]
        status, body = self.call("ana", "GET", f"/api/review/{item['id']}/preview")
        self.assertEqual((status, body["images"], body["original"]), (200, 2, True))
        self.assertNotIn("src=", body["html"])
        self.assertNotIn("images.example", body["html"])
        status, headers, raw = self.image("ana", f"/api/review/{item['id']}/images/0")
        self.assertEqual((status, raw, headers["Content-Type"], headers["X-Content-Type-Options"]), (200, ATTACHED, "image/png", "nosniff"))
        self.assertIn("default-src 'none'; sandbox", headers.get_all("Content-Security-Policy"))
        self.assertEqual(headers["Cache-Control"], "no-store")
        status, headers, raw = self.image("ana", f"/api/review/{item['id']}/images/1")
        self.assertEqual((status, raw, headers["Content-Type"]), (200, REMOTE, "image/gif"))
        for path in (f"/api/review/{item['id']}/images/2", f"/api/review/{item['id']}/images/x", f"/api/review/{item['id']}/images/-1",
                     f"/api/review/{item['id']}/images/99999999999", "/api/review/9999/images/0", "/api/review/x/images/0"):
            status, _, raw = self.image("ana", path)
            self.assertEqual((status, json.loads(raw)), (404, {"error": "No such image"}), path)
        self.assertEqual(self.image("ben", f"/api/review/{item['id']}/images/0")[0], 404)
        self.assertEqual(self.image(None, f"/api/review/{item['id']}/images/0")[0], 401)
        self.share()
        self.assertEqual(self.image("ben", f"/api/review/{item['id']}/images/0")[1:], (mock.ANY, ATTACHED))
        self.share(on=False)
        self.assertEqual(self.image("ben", f"/api/review/{item['id']}/images/0")[0], 404)

    def test_an_item_from_before_messages_were_kept_is_fetched_for_its_owner_alone_and_kept_from_then_on(self):
        self.put("no_markup")
        self.scan_now()
        [item] = self.call("ana", "GET", "/api/review")[1]["items"]
        with db.session() as conn:
            conn.execute(StoredMessage.__table__.delete())
        self.assertEqual(self.call("ana", "GET", "/api/review")[1]["items"][0]["has_email"], False)
        self.share()
        status, body = self.call("ben", "GET", f"/api/review/{item['id']}/preview")
        self.assertEqual((status, body["error"]), (404, "This message wasn’t kept. Its owner can open it in Gmail."))
        status, body = self.call("ana", "GET", f"/api/review/{item['id']}/preview")
        self.assertEqual(status, 200)
        self.assertIn("CANARY-BODY-NOMARKUP-6H9C", body["text"])
        self.assertEqual(body["subject"], "Your itinerary: CANARY-SUBJECT-NOMARKUP-8B3F")
        self.assertEqual(self.call("ben", "GET", f"/api/review/{item['id']}/preview")[0], 200)
        del self.google.mail["m-no_markup"]
        with db.session() as conn:
            conn.execute(StoredMessage.__table__.delete())
        status, body = self.call("ana", "GET", f"/api/review/{item['id']}/preview")
        self.assertEqual((status, body["error"]), (404, "That message is no longer in Gmail."))


if __name__ == "__main__":
    unittest.main()
