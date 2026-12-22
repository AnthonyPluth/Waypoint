from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Literal

from . import query, words

Decision = Literal["read", "skip"]
PARKING = re.compile(r"parking (?:confirmation|reservation|booking|pass)", re.IGNORECASE)
CATEGORY_SIGNALS = frozenset({"CATEGORY_RESERVATIONS", "CATEGORY_PURCHASES"})
TRAVEL = (
    re.compile(r"\bflights?\b", re.IGNORECASE),
    re.compile(r"itinerar", re.IGNORECASE),
    re.compile(r"e-?tickets?", re.IGNORECASE),
    re.compile(r"boarding pass", re.IGNORECASE),
    re.compile(r"check-?in\b|チェックイン", re.IGNORECASE),
    re.compile(r"check-out|check-?out (?:time|date)|checkout (?:time|date)|チェックアウト", re.IGNORECASE),
    re.compile(r"your stay|宿泊", re.IGNORECASE),
    re.compile(r"\bhotels?\b", re.IGNORECASE),
    re.compile(r"your room|room (?:type|reservation)|\b\d+ rooms?\b", re.IGNORECASE),
    re.compile(r"cruise|sailing", re.IGNORECASE),
    re.compile(r"rental car|car rental|car hire|pick-?up (?:location|date|time)", re.IGNORECASE),
    re.compile(r"\btrain\b", re.IGNORECASE),
    PARKING,
    re.compile(r"trip is|your trip", re.IGNORECASE),
)
PLACE = re.compile(r"\b(?:inn|resort|lodge|lodging|suites?|villa|apartment|cabin|guest ?house|motel|b&b|bnb)\b", re.IGNORECASE)
RESERVATION_NUMBER = re.compile(r"reservation (?:number|no\b|#)", re.IGNORECASE)
GENERIC = re.compile(r"confirm|book(?:ed|ing)|reserv|予約|確認", re.IGNORECASE)
RETAIL = re.compile(r"\border(?:s|ed)?\b|shipped|shipment|out for delivery|\bdelivered\b|tracking (?:number|id)|your package|\breturns?\b|refund|receipt|invoice|(?:thanks|thank you) for your purchase", re.IGNORECASE)
SENDER_NAME = re.compile(r"hotels?|resorts?|\binn\b|lodge|lodging|suites|motel|airlines?|airways|\bair\b|cruises?|\brail|travel|stays?|vacations?|hostel", re.IGNORECASE)
CHANGES = re.compile(r"modif|amend|cancel|rebook|\bchang(?:e|ed|es)\b.{0,40}(?:reservation|booking|stay|trip|itinerary|flight)|(?:reservation|booking|stay|trip|itinerary|flight)\b.{0,30}\bchang(?:e|ed|es)\b", re.IGNORECASE)
CODE = re.compile(r"(?:one[- ]time|verification|security|login|log-in|sign[- ]?in|authentication|access)\s+(?:code|passcode|pin)|\botp\b|your (?:code|passcode) is|passcode", re.IGNORECASE)
MAILING = re.compile(r"newsletter|weekly digest|monthly digest|\bdeals?\b|\bsale\b|\d+% off|membership (?:offer|renewal|reminder|statement)|points statement|rewards? (?:offer|statement)|special offer|exclusive offer", re.IGNORECASE)
AUTO_REPLY = re.compile(r"(?:we(?:'ve| have)?|i(?:'ve| have)?) received your (?:message|request|inquiry|enquiry|email)|auto[- ]?reply|automatic reply|out of office|thank you for contacting|thanks for contacting", re.IGNORECASE)
REPLY = re.compile(r"^\s*re\s*:", re.IGNORECASE)

PROMOTIONAL = re.compile(
    r"bonus (?:points|miles|nights?)|\bearn (?:up to )?(?:bonus|double|triple|\d)|(?:double|triple|\b\d+x) (?:points|miles)|register (?:now )?(?:to|and) earn"
    r"|\b\d+ nights? (?:for )?(?:only )?[$€£¥] ?\d|\b(?:for only|for just|from just|from only|only|from) [$€£¥] ?\d|save up to|\bsavings\b|save [$€£¥]? ?\d"
    r"|\bgift an? |limited[- ]time|last chance|don[’']?t (?:miss|wait)|what[’']s new|\boffers?\b", re.IGNORECASE)
ABOUT_A_BOOKING = (
    GENERIC, CHANGES, PARKING, RESERVATION_NUMBER, words.CANCEL,
    re.compile(r"itinerar|e-?tickets?|boarding pass|check[- ]?(?:in|out)\b|チェックイン|チェックアウト|trip is|your trip", re.IGNORECASE),
    re.compile(r"receipt|invoice|refund|\bdelay|cancel|\bgate\b|reschedul", re.IGNORECASE),
    re.compile(r"réserv|reserva|buchung|reservierung|bestätig|geändert|verschoben|verspätet|rechnung|facture|factura|recibo|retard|retraso|cambio"
               r"|変更|遅延|欠航|領収", re.IGNORECASE),
    re.compile(r"(?i:\bflight ?(?:number|no\.?|#)? ?\d{1,4}\b)|\b(?:[A-Z]{2}|B6|F9|U2)\d{2,4}\b"
               r"|\b(?:AA|DL|UA|WN|B6|AS|NK|F9|HA|AC|WS|BA|VS|LH|LX|AF|KL|IB|AY|FR|U2|TK|EK|QR|EY|SQ|CX|NH|JL|QF|NZ) \d{1,4}\b"),
)
OFFER_PHRASES = re.compile(
    r"\breserve (?:now|today|by|early|your|a|an)\b|\b(?:non-?|fully )?refundable\b|\b(?:free|flexible) cancell?ations?\b"
    r"|\bchang(?:es|ing) (?:to|in) (?:the|our|your) (?:\S+ )?(?:program(?:me)?|benefits|status|membership|rewards)\b", re.IGNORECASE)
ABOUT_A_VISIT = re.compile(
    r"\b(?:your|upcoming)\b.{0,20}\b(?:stay|room|visit|flight|cruise|sailing|voyage|rental|car|vehicle|train|arrival|departure|ticket|order)"
    r"|see you|before you (?:arrive|go|fly|sail)|you arrive|departs|departing|pick-?up|宿泊|séjour|aufenthalt|estancia", re.IGNORECASE)


@dataclass(frozen=True)
class Head:
    subject: str
    sender_domain: str | None
    snippet: str
    labels: frozenset[str]
    sender_name: str = ""


def sender_in(domain: str | None, domains: tuple[str, ...]) -> bool:
    return bool(domain) and any(domain == d or (domain or "").endswith("." + d) for d in domains)


def travel_words(text: str) -> int:
    found = sum(1 for word in TRAVEL if word.search(text))
    return found + (1 if RESERVATION_NUMBER.search(text) and PLACE.search(text) else 0)


def _named(head: Head) -> bool:
    return bool(SENDER_NAME.search(head.sender_name))


def _categorised(head: Head) -> bool:
    text = f"{head.subject} {head.snippet}"
    return bool(head.labels & CATEGORY_SIGNALS) and bool(GENERIC.search(text)) and not RETAIL.search(text)


def marketing(head: Head) -> bool:
    text = f"{head.subject} {head.snippet}"
    if head.labels & CATEGORY_SIGNALS or any(signal.search(OFFER_PHRASES.sub(" ", text)) for signal in ABOUT_A_BOOKING):
        return False
    if MAILING.search(head.subject) or PROMOTIONAL.search(head.subject):
        return True
    return "CATEGORY_PROMOTIONS" in head.labels and not ABOUT_A_VISIT.search(text)


def dismissible(head: Head) -> bool:
    return sender_in(head.sender_domain, query.SENDERS) and marketing(head)


def strong(head: Head) -> bool:
    if dismissible(head):
        return False
    return bool(PARKING.search(f"{head.subject} {head.snippet}")) or sender_in(head.sender_domain, query.SENDERS) or travel_words(f"{head.subject} {head.snippet}") >= 2 or _categorised(head)


def shopping(head: Head) -> bool:
    if sender_in(head.sender_domain, query.SENDERS) or sender_in(head.sender_domain, query.BANK_SENDERS):
        return False
    if sender_in(head.sender_domain, query.RETAIL_SENDERS):
        return True
    text = f"{head.subject} {head.snippet}"
    return bool(RETAIL.search(text)) and not travel_words(text) and not _named(head)


def decide(head: Head) -> Decision:
    text = f"{head.subject} {head.snippet}"
    changes = bool(CHANGES.search(head.subject))
    known = sender_in(head.sender_domain, query.SENDERS)
    words = travel_words(text)
    if not changes and (CODE.search(text) or AUTO_REPLY.search(text) or (not known and (REPLY.match(head.subject) or (MAILING.search(head.subject) and not (travel_words(head.subject) or GENERIC.search(head.subject)))))):
        return "skip"
    if sender_in(head.sender_domain, query.BANK_SENDERS):
        return "read" if any(w in head.subject.lower() for w in query.BANK_SUBJECT_WORDS) else "skip"
    if known:
        return "read"
    if sender_in(head.sender_domain, query.RETAIL_SENDERS):
        return "skip"
    if words or _categorised(head) or (_named(head) and (GENERIC.search(text) or RETAIL.search(text))) or (changes and GENERIC.search(text) and not RETAIL.search(text)):
        return "read"
    return "skip"
