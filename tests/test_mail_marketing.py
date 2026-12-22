import email.message
import unittest
from unittest import mock

from sqlalchemy import func, select, update

from tests.privacy import no_leaks
from tests.test_mail_ai import ScanAiCase
from tests.test_mail_scan import ADDRESS, eml
from waypoint.domain import trips
from waypoint.domain.mail import scan
from waypoint.storage import db
from waypoint.storage.models import Mailbox, StoredMessage

SENDER = "Harbour Rewards <news@offers.marriott.com>"
SUBJECT = "Earn 2,000 bonus points CANARY-SUBJECT-PROMO-5K2D"
BODY = "Hotels and cruises for members who like to roam. CANARY-BODY-PROMO-8H4W"
CODE = "QZ7TK4P"


def mail(subject: str, text: str, sender: str = SENDER, html: str | None = None) -> bytes:
    msg = email.message.EmailMessage()
    msg["From"], msg["To"], msg["Subject"], msg["Date"] = sender, ADDRESS, subject, "Mon, 05 Oct 2026 10:00:00 +0000"
    msg.set_content(text)
    if html is not None:
        msg.add_alternative(html, subtype="html")
    return msg.as_bytes()


class MarketingCase(ScanAiCase):
    def setUp(self):
        super().setUp()
        self.turn_on()

    def stored(self) -> int:
        return int(self.read(lambda conn: conn.execute(select(func.count()).select_from(StoredMessage)).scalar()))

    def assert_dropped(self, result, mid="promo"):
        self.assertEqual((result.state, result.review, result.skipped, result.messages), ("done", 0, 1, 0))
        self.assertEqual(self.scanned()[mid], "skipped")
        self.assertEqual((self.items(), self.stored(), self.fake.requests), ([], 0, []))


class DroppedTests(MarketingCase):
    def test_marketing_from_a_known_sender_leaves_only_its_id(self):
        self.add_mail("promo", mail(SUBJECT, BODY))
        with no_leaks(self, "CANARY-SUBJECT-PROMO-5K2D", "CANARY-BODY-PROMO-8H4W", database=self.path):
            result = self.scan()
        self.assert_dropped(result)
        self.assertEqual(self.google.fetched, ["promo"])
        self.assertEqual(scan.summary(self.mailbox).not_travel, 1)

    def test_mail_under_promotions_with_nothing_about_a_booking_is_dropped(self):
        self.add_mail("promo", mail("Sunshine is calling", "Somewhere warm is waiting."))
        self.google.labels["promo"] = ["INBOX", "CATEGORY_PROMOTIONS"]
        self.assert_dropped(self.scan())


class KeptTests(MarketingCase):
    def assert_reviewed_and_asked(self, result):
        self.assertEqual((result.review, result.skipped), (1, 0))
        self.assertEqual((len(self.items()), self.stored()), (1, 1))
        self.assertTrue(self.fake.requests)

    def test_a_labelled_confirmation_code_in_the_body_keeps_it_in_review(self):
        self.add_mail("promo", mail("Earn bonus points", f"Confirmation number: {CODE}"))
        self.assert_reviewed_and_asked(self.scan())

    def test_several_labelled_codes_keep_it_in_review(self):
        self.add_mail("promo", mail("Earn bonus points", f"Confirmation number: {CODE}\nBooking reference: MW3RN8X"))
        self.assert_reviewed_and_asked(self.scan())

    def test_a_cancellation_in_the_body_keeps_it_in_review(self):
        self.add_mail("promo", mail("Earn bonus points", "Your booking has been cancelled."))
        self.assert_reviewed_and_asked(self.scan())

    def test_a_cancellation_or_change_the_snippet_does_not_show_keeps_it_in_review(self):
        texts = ("Flight cancelled. Please contact us for alternatives.", "We had to cancel your room.", "Ihre Buchung wurde storniert.",
                 "Votre séjour a été annulé.", "Su vuelo ha sido cancelado.", "ご予約はキャンセルされました。")
        for n, text in enumerate(texts):
            self.add_mail(f"m{n}", mail(f"Earn bonus points {n}", f"{BODY}\n\n{text}"))
            self.google.snippets[f"m{n}"] = "Hotels and cruises for members who like to roam."
        result = self.scan()
        self.assertEqual((result.review, result.skipped), (len(texts), 0))

    def test_the_small_print_of_an_offer_is_not_a_cancellation(self):
        self.add_mail("promo", mail(SUBJECT, f"{BODY}\n\nOffers may be cancelled or changed at any time without notice. Free cancellation. "
                                             "Reservations must be cancelled 48 hours before arrival. Subject to change."))
        self.google.snippets["promo"] = "Hotels and cruises for members who like to roam."
        self.assert_dropped(self.scan())

    def test_booking_markup_is_still_filed(self):
        raw = eml("hotel_jsonld").replace(b"From:", b"X-Was:", 1).replace(b"Subject:", b"X-Old:", 1)
        self.add_mail("promo", b"From: " + SENDER.encode() + b"\nSubject: Earn bonus points\n" + raw)
        result = self.scan()
        self.assertEqual((result.bookings, result.skipped), (1, 0))
        self.assertEqual([s["kind"] for s in self.segments()], ["hotel"])

    def test_a_follow_up_with_a_promotional_subject_still_attaches(self):
        with db.session() as conn:
            trips.add_segment(conn, self.jane, {
                "kind": "hotel", "origin": "Marriott Harbour", "destination": None, "provider": "Marriott", "confirmation": CODE,
                "start_local": "2026-11-21T15:00", "end_local": "2026-11-27T10:00", "start_zone": "Europe/London", "end_zone": "Europe/London"})
        self.add_mail("promo", mail("Earn bonus points", f"Your confirmation number {CODE}."))
        result = self.scan()
        self.assertEqual((result.review, result.skipped, self.scanned()["promo"]), (0, 0, "follow-up"))

    def test_a_picked_labels_marketing_still_goes_to_review(self):
        self.google.mailbox_labels = [{"id": "Label_1", "name": "Trips", "type": "user"}]
        self.c.execute(update(Mailbox).where(Mailbox.id == self.mailbox).values(scan_labels=scan.encode_labels(["Label_1"])))
        self.c.commit()
        self.google.mail["promo"] = mail(SUBJECT, BODY)
        self.google.label_mail["Label_1"] = ["promo"]
        self.assert_reviewed_and_asked(self.scan())


class WaitingItemTests(MarketingCase):
    def test_an_item_already_in_review_stays_and_is_not_sent_to_the_ai(self):
        self.turn_off()
        self.add_mail("promo", mail(SUBJECT, BODY))
        self.google.labels["promo"] = ["INBOX"]
        with mock.patch.object(scan.triage, "dismissible", return_value=False):
            self.assertEqual(self.scan().review, 1)
        self.turn_on()
        self.scan()
        self.scan()
        self.assertEqual((len(self.items()), self.stored(), self.fake.requests), (1, 1, []))


if __name__ == "__main__":
    unittest.main()
