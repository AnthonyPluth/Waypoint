from __future__ import annotations

import hashlib
import json
import math
import time
from datetime import UTC, date, datetime, timedelta
from typing import NamedTuple
from zoneinfo import ZoneInfo

from sqlalchemy import func, select, update

from ..providers import flightstatus as service
from ..storage import db, secretbox, stored_mail
from ..storage import settings_keys as sk
from ..storage.models import (AirportLounges, BrandLogo, DrivingRoute, FlightStatus, LoungeCheck, LoyaltyId, Mailbox, Person, Photo, PhotoExclusion, PhotoGrant, PhotoSource, PhotoTripSync, ReviewItem,
                              Segment, Setting, SegmentCode, SegmentMessage, SegmentPort, SegmentTraveler, StoredMessage, Trip, TripPerson, User)
from . import driving_routes, flightstatus, logos, loyalty, people, photoqueue, photos, pixels, tripmap, trips
from .mail import ai, review, scan
from .visibility import Viewer

DEMO_STATUS_HELD = timedelta(days=30)
DEMO_DELAYED_FLIGHT = "AA 102"
DEMO_DELAY_DAYS_AHEAD = 4

MEMBERS = [("demo-jane", "jane.doe@example.com", "Jane Doe", "Jane"),
           ("demo-sam", "sam.doe@example.com", "Sam Doe", "Sam")]
GUESTS: list[people.Fields] = [
    {"display_name": "Mia Doe", "first_name": "Mia", "legal_name": "Mia Rose Doe", "aliases": ["DOE/MIA MISS", "DOE/MIAROSE MISS"]},
    {"display_name": "Grandma Joan", "first_name": "Joan", "legal_name": "Joan Marie O’Hare", "aliases": ["OHARE/JOAN MRS"]},
]

MEMBERSHIPS = [
    ("Jane Doe", "airline", "American AAdvantage", "DEMO1234567", None, None),
    ("Jane Doe", "airline", "United MileagePlus", "DM987654", None, None),
    ("Jane Doe", "hotel", "Marriott Bonvoy", "DEMO55501234", None, None),
    ("Jane Doe", "cruise", "Disney Castaway Club", "DEMOCC0042", None, None),
    ("Jane Doe", "known_traveler", "TSA PreCheck", "TT0000012345", "2029-03-31", "Known Traveler Number"),
    ("Sam Doe", "airline", "Delta SkyMiles", "DEMO7654321", None, None),
    ("Sam Doe", "car", "Hertz Gold Plus Rewards", "DEMO8800123", None, None),
    ("Sam Doe", "known_traveler", "Global Entry", "TT0000067890", "2028-11-15", None),
    ("Mia Doe", "known_traveler", "TSA PreCheck", "TT0000099999", None, None),
    ("Mia Doe", "redress", "DHS TRIP", "DEMO0001234", None, None),
]


DEMO_LOGO_COLORS = {"American Airlines": (30, 110, 190), "United Airlines": (20, 60, 160), "Delta Air Lines": (190, 40, 60),
                    "Marriott": (150, 30, 70), "Disney Cruise Line": (20, 40, 110), "Hertz": (240, 190, 20),
                    "Transportation Security Administration": (40, 90, 60)}


def _square(color: tuple[int, int, int]) -> bytes:
    size = 48
    return pixels.png(size, size, b"".join(b"\x00" + bytes(color) * size for _ in range(size)))


def _pattern(modules: int = 29, scale: int = 10) -> bytes:
    def dark(row: int, col: int) -> bool:
        for top, left in ((0, 0), (0, modules - 7), (modules - 7, 0)):
            r, c = row - top, col - left
            if 0 <= r < 7 and 0 <= c < 7:
                return max(abs(r - 3), abs(c - 3)) != 2
        return (row * 7 + col * 13 + row * col) % 5 in (0, 2)

    side = modules * scale
    rows = b"".join(b"\x00" + bytes(0 if dark(y // scale, x // scale) else 255 for x in range(side)) for y in range(side))
    return pixels.png(side, side, rows, pixels.GREY)


def _at(today: date, days: int, clock: str) -> str:
    return f"{today + timedelta(days=days):%Y-%m-%d}T{clock}"


def _family_past(today: date) -> list[trips.SegmentIn]:
    return [
        {"kind": "flight", "origin": "JFK", "destination": "MCO", "start_local": _at(today, -41, "08:15"), "end_local": _at(today, -41, "11:20"),
         "confirmation": "RB3T6K", "provider": "Delta Air Lines", "details": {"flight_number": "DL 1412", "terminal": "4", "cabin": "Economy", "aircraft": "Boeing 737"}},
        {"kind": "hotel", "origin": "Lakeside Resort", "start_local": _at(today, -41, "15:00"), "end_local": _at(today, -36, "11:00"),
         "start_zone": "America/New_York", "end_zone": "America/New_York", "confirmation": "H41207", "provider": "Hilton",
         "details": {"address": "100 Lakeshore Drive, Orlando", "room": "Two queens"}},
        {"kind": "flight", "origin": "MCO", "destination": "JFK", "start_local": _at(today, -36, "17:40"), "end_local": _at(today, -36, "20:10"),
         "confirmation": "RB3T6K", "provider": "Delta Air Lines", "details": {"flight_number": "DL 2190", "cabin": "Economy", "seat": "22C", "aircraft": "Airbus A320 family"}},
    ]


def _family_road_trip(today: date) -> list[trips.SegmentIn]:
    mountain = "America/Denver"
    return [
        {"kind": "hotel", "origin": "Mile High Inn", "destination": "Denver", "start_local": _at(today, -120, "15:00"), "end_local": _at(today, -117, "11:00"),
         "start_zone": mountain, "end_zone": mountain, "confirmation": "H31550", "provider": "Example Stays", "details": {"room": "Two queens"}},
        {"kind": "hotel", "origin": "Salt Flat Inn", "destination": "Salt Lake City", "start_local": _at(today, -117, "15:00"), "end_local": _at(today, -114, "11:00"),
         "start_zone": mountain, "end_zone": mountain, "confirmation": "H31551", "provider": "Example Stays", "details": {"room": "Two queens"}},
        {"kind": "hotel", "origin": "Foothills Lodge", "destination": "Denver", "start_local": _at(today, -114, "15:00"), "end_local": _at(today, -112, "11:00"),
         "start_zone": mountain, "end_zone": mountain, "confirmation": "H31552", "provider": "Example Stays", "details": {"room": "Two queens"}},
    ]


def _family_now(today: date) -> list[trips.SegmentIn]:
    return [
        {"kind": "flight", "origin": "JFK", "destination": "LHR", "start_local": _at(today, -2, "19:00"), "end_local": _at(today, -1, "07:10"),
         "confirmation": "KQ7M2X", "provider": "American Airlines", "details": {"flight_number": "AA 101", "terminal": "8", "cabin": "Economy", "aircraft": "Boeing 777"},
         "manage_url": "https://example.com/manage/KQ7M2X", "price": {"amount_minor": 128640, "currency": "USD"}},
        {"kind": "hotel", "origin": "Harbour Hotel", "start_local": _at(today, -1, "15:00"), "end_local": _at(today, 2, "10:00"),
         "start_zone": "Europe/London", "end_zone": "Europe/London", "confirmation": "H88231", "provider": "Marriott",
         "details": {"address": "1 Quay Street\nLondon E1 0AA", "room": "Family room", "phone": "+44 20 7946 0000"},
         "manage_url": "https://example.com/manage/H88231", "price": {"amount_minor": 94800, "currency": "GBP"}},
        {"kind": "hotel", "origin": "Camden Guesthouse", "start_local": _at(today, 2, "15:00"), "end_local": _at(today, 4, "10:00"),
         "start_zone": "Europe/London", "end_zone": "Europe/London", "confirmation": "G20417", "provider": "Example Stays", "details": {"address": "9 Parkway, Camden, London NW1 7AA"},
         "price": {"amount_minor": 31000, "currency": "GBP"}},
        {"kind": "flight", "origin": "LHR", "destination": "JFK", "start_local": _at(today, 4, "11:30"), "end_local": _at(today, 4, "14:35"),
         "confirmation": "KQ7M2X", "provider": "American Airlines", "details": {"flight_number": "AA 102", "terminal": "3"},
         "manage_url": "https://example.com/manage/KQ7M2X"},
    ]


def _family_last_year(today: date) -> list[trips.SegmentIn]:
    return [
        {"kind": "flight", "origin": "JFK", "destination": "SFO", "start_local": _at(today, -400, "07:30"), "end_local": _at(today, -400, "10:55"),
         "confirmation": "TV5N2B", "provider": "United Airlines", "details": {"flight_number": "UA 1205", "cabin": "Premium Economy", "seat": "14A"}},
        {"kind": "parking", "origin": "Example Airport Economy Lot", "start_local": _at(today, -400, "04:30"), "end_local": _at(today, -396, "23:15"),
         "start_zone": "America/New_York", "end_zone": "America/New_York", "confirmation": "PK21866", "provider": "Example Parking",
         "details": {"space_type": "Economy", "address": "1 Terminal Road\nJamaica, NY 11430"}},
        {"kind": "car", "origin": "SFO airport", "destination": "SFO airport", "start_local": _at(today, -400, "12:00"), "end_local": _at(today, -396, "12:00"),
         "start_zone": "America/Los_Angeles", "end_zone": "America/Los_Angeles", "confirmation": "C5521", "provider": "Hertz",
         "details": {"car_class": "SUV"}},
        {"kind": "hotel", "origin": "Bayview Inn", "destination": "San Francisco", "start_local": _at(today, -400, "15:00"), "end_local": _at(today, -396, "11:00"),
         "start_zone": "America/Los_Angeles", "end_zone": "America/Los_Angeles", "confirmation": "H70452", "provider": "Marriott",
         "details": {"room": "King"}},
        {"kind": "flight", "origin": "SFO", "destination": "JFK", "start_local": _at(today, -396, "13:00"), "end_local": _at(today, -396, "21:30"),
         "confirmation": "TV5N2B", "provider": "United Airlines", "details": {"flight_number": "UA 1210", "cabin": "Premium Economy", "seat": "14B"}},
    ]


def _family_two_years_ago(today: date) -> list[trips.SegmentIn]:
    return [
        {"kind": "flight", "origin": "JFK", "destination": "CDG", "start_local": _at(today, -800, "18:30"), "end_local": _at(today, -799, "08:00"),
         "confirmation": "WM8D4P", "provider": "Air France", "details": {"flight_number": "AF 7", "cabin": "Business", "seat": "3D"}},
        {"kind": "hotel", "origin": "Hôtel du Parc", "destination": "Paris", "start_local": _at(today, -799, "15:00"), "end_local": _at(today, -793, "11:00"),
         "start_zone": "Europe/Paris", "end_zone": "Europe/Paris", "confirmation": "H12984", "provider": "Hilton",
         "details": {"room": "Double"}},
        {"kind": "flight", "origin": "CDG", "destination": "JFK", "start_local": _at(today, -793, "11:15"), "end_local": _at(today, -793, "13:50"),
         "confirmation": "WM8D4P", "provider": "Air France", "details": {"flight_number": "AF 8", "cabin": "Business", "seat": "3F"}},
    ]


def _port(name: str, zone: str, day: int, arrive: str | None, leave: str | None, today: date) -> trips.PortIn:
    return {"name": name, "zone": zone, "arrive_local": _at(today, day, arrive) if arrive else None,
            "depart_local": _at(today, day, leave) if leave else None}


def _cruises(today: date) -> list[trips.SegmentIn]:
    new_york, bahamas, cayman = "America/New_York", "America/Nassau", "America/Cayman"
    return [
        {"kind": "cruise", "origin": "Miami", "destination": "Miami", "start_local": _at(today, -250, "16:30"), "end_local": _at(today, -243, "07:00"),
         "start_zone": new_york, "end_zone": new_york, "confirmation": "CR48210", "provider": "Example Cruise Line",
         "details": {"ship": "Example Voyager", "room": "Balcony 9214", "deck": "9"},
         "itinerary": [_port("Nassau", bahamas, -249, "08:00", "17:00", today), _port("Grand Cayman", cayman, -246, "07:00", "16:00", today),
                       _port("Cozumel", "America/Cancun", -245, "08:00", "17:00", today)]},
        {"kind": "cruise", "origin": "Seattle", "destination": "Seattle", "start_local": _at(today, 75, "16:00"), "end_local": _at(today, 82, "06:30"),
         "start_zone": "America/Los_Angeles", "end_zone": "America/Los_Angeles", "confirmation": "CR90377", "provider": "Disney Cruise Line",
         "details": {"ship": "Example Explorer", "room": "Oceanview 6118", "deck": "6", "address": "2001 Terminal Way\nSeattle, WA 98100"},
         "itinerary": [_port("Juneau", "America/Juneau", 78, "07:00", "18:00", today), _port("Skagway", "America/Juneau", 79, "07:00", "20:00", today),
                       _port("Victoria", "America/Vancouver", 81, "18:00", "23:00", today)]},
    ]


def _joan(today: date) -> list[trips.SegmentIn]:
    return [
        {"kind": "flight", "origin": "JFK", "destination": "LHR", "start_local": _at(today, -2, "19:00"), "end_local": _at(today, -1, "07:10"),
         "confirmation": "MW5T9Z", "provider": "American Airlines", "details": {"flight_number": "AA 101", "terminal": "8", "cabin": "Economy", "aircraft": "Boeing 777"},
         "manage_url": "https://example.com/manage/MW5T9Z"},
        {"kind": "hotel", "origin": "Camden Guesthouse", "start_local": _at(today, 2, "15:00"), "end_local": _at(today, 4, "10:00"),
         "start_zone": "Europe/London", "end_zone": "Europe/London", "confirmation": "G20417", "provider": "Example Stays"},
        {"kind": "flight", "origin": "LHR", "destination": "JFK", "start_local": _at(today, 4, "11:30"), "end_local": _at(today, 4, "14:35"),
         "confirmation": "MW5T9Z", "provider": "American Airlines", "details": {"flight_number": "AA 102", "terminal": "3"},
         "manage_url": "https://example.com/manage/MW5T9Z"},
    ]


def _jane_alone(today: date) -> list[trips.SegmentIn]:
    return [
        {"kind": "flight", "origin": "JFK", "destination": "SFO", "start_local": _at(today, 20, "08:00"), "end_local": _at(today, 20, "11:20"),
         "confirmation": "PL4N9R", "provider": "United Airlines", "details": {"flight_number": "UA 311", "terminal": "7"}},
        {"kind": "parking", "origin": "Example Airport Long-Term Lot", "start_local": _at(today, 20, "05:15"), "end_local": _at(today, 23, "03:00"),
         "start_zone": "America/New_York", "end_zone": "America/New_York", "confirmation": "PK30417", "provider": "Example Parking",
         "details": {"space_type": "Covered", "vehicle": "Blue hatchback", "address": "1 Terminal Road\nJamaica, NY 11430", "notes": "Shuttle every 15 minutes"},
         "manage_url": "https://example.com/manage/PK30417", "price": {"amount_minor": 9600, "currency": "USD"}},
        {"kind": "car", "origin": "SFO airport", "destination": "SFO airport", "start_local": _at(today, 20, "12:30"), "end_local": _at(today, 22, "16:00"),
         "start_zone": "America/Los_Angeles", "end_zone": "America/Los_Angeles", "confirmation": "C7710", "provider": "Hertz",
         "details": {"car_class": "Midsize", "address": "1 Rental Way, San Francisco, CA 94103", "phone": "+1 415 555 0100"},
         "price": {"amount_minor": 31240, "currency": "USD"}},
        {"kind": "flight", "origin": "SFO", "destination": "JFK", "start_local": _at(today, 22, "17:00"), "end_local": _at(today, 23, "01:35"),
         "confirmation": "PL4N9R", "provider": "United Airlines", "details": {"flight_number": "UA 318"}},
    ]


def _sam_alone(today: date) -> list[trips.SegmentIn]:
    return [
        {"kind": "flight", "origin": "JFK", "destination": "AKL", "start_local": _at(today, 45, "21:00"), "end_local": _at(today, 47, "06:30"),
         "confirmation": "ST2V7W", "provider": "Delta Air Lines", "details": {"flight_number": "DL 5"}},
    ]


def _flight_status(today: date) -> dict[str, str]:
    return {
        "flight_number": "AA102", "date": f"{today + timedelta(days=4):%Y-%m-%d}", "state": "delayed", "origin": "LHR", "destination": "JFK",
        "dep_scheduled": _at(today, 4, "11:30"), "dep_estimated": _at(today, 4, "12:20"), "dep_zone": "Europe/London",
        "dep_terminal": "3", "dep_gate": "A12", "arr_scheduled": _at(today, 4, "14:35"), "arr_estimated": _at(today, 4, "15:25"),
        "arr_zone": "America/New_York", "arr_terminal": "8",
    }

def _read_from_email(today: date) -> trips.SegmentIn:
    return {"kind": "flight", "origin": "JFK", "destination": "ORD", "start_local": _at(today, 60, "07:00"), "end_local": _at(today, 60, "08:45"),
            "confirmation": "CH3K5P", "provider": "Example Air", "details": {"flight_number": "EX 410"}}

def _held_stay(today: date) -> trips.SegmentIn:
    return {"kind": "hotel", "origin": "Quay Street Lodge", "destination": None, "start_local": _at(today, 90, "15:00"), "end_local": _at(today, 95, "10:00"),
            "start_zone": "Europe/London", "end_zone": "Europe/London"}


def _message(domain: str, days_ago: int, today: date, subject: str, lines: tuple[str, ...]) -> stored_mail.Content:
    return {"subject": subject, "sender_domain": domain, "received": (today - timedelta(days=days_ago)).isoformat(), "text": "\n".join(lines),
            "html": "".join(f"<p>{line}</p>" for line in lines), "truncated": False, "original": True, "images": 0}


def _styled_message(domain: str, days_ago: int, today: date, subject: str, lines: tuple[str, ...]) -> tuple[stored_mail.Content, list[stored_mail.Image]]:
    paragraphs = "".join(f'<p style="margin:0 0 12px;font-size:15px;line-height:1.5">{line}</p>' for line in lines)
    html = ('<table width="600" cellpadding="0" cellspacing="0" style="background-color:#ffffff;color:#1f2937;font-family:Arial,Helvetica,sans-serif">'
            '<tr><td style="background-color:#1d4ed8;padding:16px 24px"><img data-i="0" alt="Example Air" width="64" height="64">'
            '<span style="color:#ffffff;font-size:20px;font-weight:bold;padding-left:12px">Example Air</span></td></tr>'
            f'<tr><td><img data-i="1" alt="Sunrise over the wing" width="600" height="160"></td></tr>'
            f'<tr><td style="padding:24px"><h1 style="margin:0 0 16px;font-size:22px;color:#111827">{subject}</h1>{paragraphs}'
            '<table width="100%" cellpadding="8" cellspacing="0" style="border:1px solid #d1d5db"><tr>'
            '<td style="background-color:#f3f4f6;font-weight:bold">Check in</td><td>Opens 24 hours before departure</td></tr></table></td></tr>'
            '<tr><td style="background-color:#f3f4f6;padding:12px 24px;font-size:12px;color:#4b5563">Made-up message for the demo.</td></tr></table>')
    content: stored_mail.Content = {"subject": subject, "sender_domain": domain, "received": (today - timedelta(days=days_ago)).isoformat(),
                                    "text": "\n".join(lines), "html": html, "truncated": False, "original": True, "images": 2}
    return content, [{"type": "image/png", "data": pixels.gradient(64, 64, (253, 186, 116), (234, 88, 12))},
                     {"type": "image/png", "data": pixels.gradient(600, 160, (30, 64, 175), (251, 146, 60))}]


SUBJECTS = {"example-air.example": "Your itinerary", "example-stays.example": "Your reservation", "example-cruises.example": "Your cruise booking"}

DEMO_MAILBOX = "jane.doe@gmail.example"
UNREAD: list[tuple[str, int, review.Reason]] = [("example-air.example", 21, "no_markup"), ("example-stays.example", 15, "incomplete")]
DEMO_EMPTY_MAILBOX = "travel.desk@gmail.example"
DEMO_SHARED_MAILBOX = "sam.doe@gmail.example"
SAME_RESERVATION: list[tuple[str, int, str]] = [("Online check-in is open", 18, "demo-checkin"), ("Your flight is a week away", 14, "demo-reminder")]
SHARED_UNREAD: list[tuple[str, int, review.Reason]] = [("example-cruises.example", 9, "no_markup")]


class _Shot(NamedTuple):
    who: str
    at: str
    anchor: str
    minutes: int
    spot: tuple[str, str, float, float] | None = None
    note: str | None = None


JANE, SAM = "demo-jane", "demo-sam"
MILE_HIGH, SALT_FLAT, FOOTHILLS = "Mile High Inn", "Salt Flat Inn", "Foothills Lodge"
LAKESIDE, HARBOUR = "Lakeside Resort", "Harbour Hotel"
DEMO_KEY = service.DEMO_KEY
DEMO_DECLINED = "Miami"
HOURS = 60

DEMO_PHOTOS: dict[str, list[_Shot]] = {
    MILE_HIGH: [
        _Shot(JANE, MILE_HIGH, "start", 90, (MILE_HIGH, "origin", 0.2, 0.1)),
        _Shot(JANE, MILE_HIGH, "start", 26 * HOURS, (MILE_HIGH, "origin", 0.5, -0.3)),
        _Shot(JANE, MILE_HIGH, "start", 30 * HOURS),
        _Shot(JANE, MILE_HIGH, "start", 50 * HOURS, (MILE_HIGH, "origin", 0.4, 0.2), "removed"),
        _Shot(JANE, SALT_FLAT, "start", 60, (SALT_FLAT, "origin", 7.0, 2.0)),
        _Shot(JANE, SALT_FLAT, "start", 90, (SALT_FLAT, "origin", 7.3, 2.2)),
        _Shot(JANE, SALT_FLAT, "start", 22 * HOURS, (SALT_FLAT, "origin", 35.0, 20.0)),
        _Shot(JANE, SALT_FLAT, "start", 22 * HOURS + 25, (SALT_FLAT, "origin", 35.3, 20.2)),
        _Shot(JANE, SALT_FLAT, "start", 22 * HOURS + 50, (SALT_FLAT, "origin", 35.1, 19.8)),
        _Shot(JANE, SALT_FLAT, "start", 23 * HOURS + 20, (SALT_FLAT, "origin", 35.4, 20.1)),
        _Shot(JANE, SALT_FLAT, "start", 40 * HOURS),
        _Shot(JANE, SALT_FLAT, "start", 46 * HOURS, (SALT_FLAT, "origin", 560.0, 0.0)),
        _Shot(JANE, FOOTHILLS, "start", 120, (FOOTHILLS, "origin", 0.3, 0.3)),
        _Shot(JANE, FOOTHILLS, "start", 20 * HOURS),
    ],
    LAKESIDE: [
        _Shot(JANE, "JFK", "start", -90, ("JFK", "origin", 0.4, 0.2)),
        _Shot(JANE, "JFK", "end", 40, ("JFK", "destination", 0.3, -0.2)),
        _Shot(JANE, LAKESIDE, "start", 120, (LAKESIDE, "origin", 0.1, 0.1)),
        _Shot(JANE, LAKESIDE, "start", 30 * HOURS, (LAKESIDE, "origin", 0.2, 0.3)),
        _Shot(JANE, LAKESIDE, "start", 50 * HOURS),
        _Shot(JANE, "MCO", "start", -75, ("MCO", "origin", 0.4, -0.1)),
        _Shot(SAM, LAKESIDE, "start", 180, (LAKESIDE, "origin", 0.2, 0.2)),
        _Shot(SAM, "MCO", "end", 30, ("MCO", "destination", 0.3, 0.3)),
    ],
    HARBOUR: [
        _Shot(JANE, "JFK", "start", -100, ("JFK", "origin", 0.3, 0.1)),
        _Shot(JANE, "JFK", "end", 30, None, "ambiguous"),
        _Shot(JANE, HARBOUR, "start", 60, (HARBOUR, "origin", 0.1, 0.1)),
        _Shot(JANE, HARBOUR, "start", 4 * HOURS, (HARBOUR, "origin", 0.3, -0.2)),
        _Shot(JANE, HARBOUR, "start", 8 * HOURS),
        _Shot(SAM, HARBOUR, "start", 65, (HARBOUR, "origin", 0.2, 0.1)),
        _Shot(SAM, HARBOUR, "start", 5 * HOURS),
    ],
}


FAMILY_SEATS = {"DL 1412": ("22A", "22B", "22C"), "AA 101": ("31A", "31B", "31C")}


def _round_trip(today: date) -> list[ai.Suggestion]:
    out, back = today + timedelta(days=30), today + timedelta(days=36)
    return [{"kind": "flight", "provider": "Example Air", "confirmation": "DEMO99", "origin": "BOS", "destination": "DEN", "flight_number": "EX 204",
             "cabin": "Economy", "start_local": f"{out:%Y-%m-%d}T07:15", "end_local": f"{out:%Y-%m-%d}T10:05",
             "travelers": [{"name": "Jane Doe", "seat": "14A"}, {"name": "Mia Doe", "seat": "14B"}]},
            {"kind": "flight", "provider": "Example Air", "confirmation": "DEMO99", "origin": "DEN", "destination": "BOS", "flight_number": "EX 205",
             "cabin": "Economy", "start_local": f"{back:%Y-%m-%d}T16:20", "end_local": f"{back:%Y-%m-%d}T21:50"}]


def _two_readings(today: date) -> list[ai.Suggestion]:
    arrive, leave = today + timedelta(days=20), today + timedelta(days=23)
    stay: ai.Suggestion = {"kind": "hotel", "provider": "Harbour Lodge", "origin": "Harbour Lodge", "address": "7 Quay Street, Bristol, UK",
                           "start_local": f"{arrive:%Y-%m-%d}T15:00", "end_local": f"{leave:%Y-%m-%d}T11:00"}
    read: ai.Suggestion = {**stay, "confirmation": "DEMO55", "sources": {"confirmation": "Reservation", "origin": "property"}, "parsed": True}
    said: ai.Suggestion = {**stay, "confirmation": "DEMO56", "start_zone": "Europe/London", "sources": {"confirmation": "Itinerary"}}
    return review.keeping_fixed([read], [said])[1]


def _on(*ids: int | None, seats: tuple[str, ...] = ()) -> list[trips.TravelerIn]:
    out: list[trips.TravelerIn] = [{"person_id": i, "name": None} for i in ids]
    for traveler, seat in zip(out, seats, strict=False):
        traveler["seat"] = seat
    return out


def seed(conn: db.Connection, today: date | None = None) -> int:
    today = today or date.today()
    before = _rows(conn)
    for sub, email, name, first in MEMBERS:
        db.insert_ignore(conn, User, {"sub": sub, "email": email, "name": name, "first_name": first, "last_seen": 0.0},
                         key=["sub"])
        people.ensure_member(conn, sub, name, first)
    guests = [people.add_guest(conn, guest)["id"] for guest in GUESTS]
    jane, sam = (Viewer(people.person_for_sub(conn, sub)) for sub in ("demo-jane", "demo-sam"))
    now_trip = None
    past = _family_past(today)
    past_stay = past[1]
    past_stay_id = None
    last_year = _family_last_year(today)
    done_trip = None
    for fields in (*_family_two_years_ago(today), *last_year, *past, *_family_now(today)):
        seats = FAMILY_SEATS.get((fields.get("details") or {}).get("flight_number", ""), ())
        added = trips.add_segment(conn, jane, {**fields, "travelers": _on(jane.person_id, sam.person_id, guests[0], seats=seats)})
        past_stay_id = added["id"] if added and fields is past_stay else past_stay_id
        done_trip = added["trip_id"] if added and fields is last_year[0] else done_trip
        now_trip = added["trip_id"] if added and (fields.get("details") or {}).get("flight_number") == "AA 102" else now_trip
    if done_trip is not None:
        conn.execute(update(Trip).where(Trip.id == done_trip).values(done_at=datetime.now(UTC).timestamp()))
    for fields in _cruises(today):
        trips.add_segment(conn, jane, {**fields, "travelers": _on(jane.person_id, sam.person_id)})
    for fields in _family_road_trip(today):
        trips.add_segment(conn, jane, {**fields, "travelers": _on(jane.person_id, sam.person_id)})
    for fields in _joan(today):
        trips.add_segment(conn, jane, {**fields, "travelers": _on(guests[1])}, now_trip)
    parking_id = None
    for fields in _jane_alone(today):
        added = trips.add_segment(conn, jane, {**fields, "travelers": _on(jane.person_id)})
        parking_id = added["id"] if added and fields["kind"] == "parking" else parking_id
    for fields in _sam_alone(today):
        trips.add_segment(conn, sam, {**fields, "travelers": _on(sam.person_id)})
    from_email = trips.add_segment(conn, jane, {**_read_from_email(today), "travelers": [{"person_id": None, "name": "RIVERA/ALEX MR"}]}, source="email")
    held_ids = [added["id"] for added in (trips.add_segment(conn, jane, {**_held_stay(today), "travelers": _on(jane.person_id)}) for _ in range(2)) if added]
    box = Mailbox(owner_sub="local", address=DEMO_MAILBOX, token=secretbox.encrypt("demo-not-a-token") or "", history_id="1",
                  status="connected", created=0.0, last_scan=datetime.now(UTC).timestamp() - 3600,
                  scan_summary=scan.encode(scan.Summary(found=2140, read=18, bookings=3, review=2, skipped=312, capped=True, triaged=1260, total=3400, not_travel=47, followups=6, with_facts=1, ai_asked=1)))
    conn.orm.add(box)
    conn.orm.flush()
    scanned = datetime.now(UTC).timestamp()
    for domain, ago, reason in UNREAD:
        review.add(conn, box.id, f"demo-{domain}", domain, (today - timedelta(days=ago)).isoformat(), reason, scanned - ago * 86400,
                   reference="DEMO42" if domain == "example-air.example" else None, gap="no place" if reason == "incomplete" else None)
        stored_mail.put(conn, box.id, f"demo-{domain}", _message(domain, ago, today, f"{SUBJECTS[domain]}: made-up details",
                                                                 ("Hello Jane,", "These are made-up details for the demo.", "Confirmation: DEMO42")), 0.0)
    for title, ago, key in SAME_RESERVATION:
        review.add(conn, box.id, key, "example-air.example", (today - timedelta(days=ago)).isoformat(), "no_markup", 0.0, reference="DEMO42")
        stored_mail.put(conn, box.id, key, _message("example-air.example", ago, today, f"{title}: made-up details",
                                                    ("Hello Jane,", "These are made-up details for the demo.", "Confirmation: DEMO42")), 0.0)
    review.add(conn, box.id, "demo-held-stay", "example-stays.example", (today - timedelta(days=4)).isoformat(), "match", scanned - 4 * 86400,
               [({**_held_stay(today), "confirmation": "DEMO77", "provider": "Example Stays"}, held_ids)])
    stay, stay_images = _styled_message("example-stays.example", 4, today, "Your stay: Quay Street Lodge",
                                        ("Hello Jane,", "Your stay at Quay Street Lodge is booked.", "Confirmation: DEMO77"))
    stored_mail.put(conn, box.id, "demo-held-stay", stay, 0.0, stay_images)
    review.add_generic(conn, box.id, "demo-read-lodging", "seaside-stays.example", (today - timedelta(days=2)).isoformat(), [{
        "kind": "hotel", "provider": "Seaside Inn", "confirmation": "DEMO88", "origin": "Seaside Inn", "address": "12 Beach Road, Brighton, UK",
        "start_local": f"{today + timedelta(days=40):%Y-%m-%d}T15:00", "end_local": f"{today + timedelta(days=44):%Y-%m-%d}T11:00",
        "start_zone": "Europe/London", "sources": {"origin": "property", "start_local": "check-in", "end_local": "check-out",
                                                     "confirmation": "confirmation number", "address": "address"}}], scanned - 2 * 86400)
    stored_mail.put(conn, box.id, "demo-read-lodging", _message("seaside-stays.example", 2, today, "Your booking is confirmed",
                                                               ("Confirmation number: DEMO88", "Property: Seaside Inn", "Address: 12 Beach Road, Brighton, UK",
                                                                "Check-in: made-up date after 3:00 PM", "Check-out: made-up date 11:00 AM")), 0.0)
    review.add(conn, box.id, "demo-two-readings", "example-lodge.example", (today - timedelta(days=1)).isoformat(), "incomplete", scanned - 86400, gap="no place")
    review.set_suggestions(conn, box.id, "demo-two-readings", _two_readings(today), None)
    stored_mail.put(conn, box.id, "demo-two-readings", _message("example-lodge.example", 1, today, "Your stay at Harbour Lodge: made-up details",
                                                               ("Hello Jane,", "Your stay at Harbour Lodge is booked.", "Reservation: DEMO55", "Itinerary: DEMO56")), 0.0)
    review.add(conn, box.id, "demo-round-trip", "example-card-travel.example", (today - timedelta(days=3)).isoformat(), "no_markup", 0.0)
    review.set_suggestions(conn, box.id, "demo-round-trip", _round_trip(today), None, auto=True)
    stored_mail.put(conn, box.id, "demo-round-trip", _message("example-card-travel.example", 3, today, "Your flights are booked: made-up details",
                                                             ("Hello Jane,", "Outbound to Denver: Example Air EX 204, Boston BOS to Denver DEN.",
                                                              "Return to Boston: Example Air EX 205, Denver DEN to Boston BOS.", "Confirmation: DEMO99")), 0.0)
    if from_email:
        itinerary, itinerary_images = _styled_message("example-air.example", 60, today, "Your itinerary: flight EX 410",
                                                      ("Hello,", "Your flight EX 410 leaves New York (JFK) at 7:00 am.", "Confirmation: CH3K5P"))
        stored_mail.put(conn, box.id, "demo-read-from-email", itinerary, 0.0, itinerary_images)
        stored_mail.link(conn, from_email["id"], box.id, "demo-read-from-email")
    if parking_id is not None:
        reminder = _message("example-parking.example", 1, today, "Your parking reservation: QR code reminder",
                            ("Hello Jane,", "Show this code at the gate of Example Airport Long-Term Lot.", "Confirmation: PK30417"))
        stored_mail.put(conn, box.id, "demo-parking-code", {**reminder, "images": 2}, 0.0,
                        [{"type": "image/png", "data": _pattern()}, {"type": "image/png", "data": pixels.gradient(64, 64, (253, 186, 116), (234, 88, 12))}])
        stored_mail.link(conn, parking_id, box.id, "demo-parking-code")
    if past_stay_id is not None:
        stored_mail.put(conn, box.id, "demo-past-stay", _message("example-stays.example", 41, today, "Your reservation: Lakeside Resort",
                                                                 ("Hello Jane,", "Your stay at Lakeside Resort is booked.", "Confirmation: H41207")), 0.0)
        stored_mail.link(conn, past_stay_id, box.id, "demo-past-stay")
    conn.orm.add(Mailbox(owner_sub="local", address=DEMO_EMPTY_MAILBOX, token=secretbox.encrypt("demo-not-a-token") or "", history_id="1",
                         status="connected", created=0.0, last_scan=None))
    shared = Mailbox(owner_sub="demo-sam", address=DEMO_SHARED_MAILBOX, token=secretbox.encrypt("demo-not-a-token") or "", history_id="1",
                     status="connected", created=0.0, last_scan=None, share_review=True)
    conn.orm.add(shared)
    conn.orm.flush()
    for domain, ago, reason in SHARED_UNREAD:
        review.add(conn, shared.id, f"demo-{domain}", domain, (today - timedelta(days=ago)).isoformat(), reason, 0.0)
        stored_mail.put(conn, shared.id, f"demo-{domain}", _message(domain, ago, today, f"{SUBJECTS[domain]}: made-up details",
                                                                    ("Hello,", "These are made-up details for the demo.")), 0.0)
    by_name = {p["display_name"]: p["id"] for p in people.everyone(conn)}
    for who, kind, program, number, expiry, notes in MEMBERSHIPS:
        loyalty.add(conn, {"person_id": by_name[who], "kind": kind, "program": program, "number": number,
                           "expiry": expiry, "notes": notes})
    for brand, color in DEMO_LOGO_COLORS.items():
        db.upsert(conn, BrandLogo, {"key": logos.key(brand), "name": brand, "logo": _square(color), "logo_type": "image/png",
                                    "checked": datetime.now(UTC).isoformat(timespec="seconds"), "source": "demo"}, key=["key"])
    assert jane.person_id is not None and sam.person_id is not None
    _photo_library(conn, {JANE: jane.person_id, SAM: sam.person_id})
    _keep_a_road(conn, jane)
    _lounges(conn)
    if flightstatus.aerodatabox_key(conn) is None:
        db.set_setting(conn, sk.AERODATABOX_KEY, DEMO_KEY)
    hold_status(today)
    return _rows(conn) - before


def _lounge(name: str, terminal: str, side: str, location: str, gates: list[str], networks: list[str], hours: str) -> dict[str, object]:
    return {"name": name, "terminal": terminal, "side": side, "location": location, "gates": gates, "networks": networks, "hours": hours}


DEMO_LOUNGES: dict[str, list[dict[str, object]]] = {
    "LHR": [
        _lounge("Admirals Club", "3", "airside", "Past security, up the escalator by the main shops", ["A10", "A18"], ["Admirals Club"], "5:00 am to 9:30 pm"),
        _lounge("Plaza Lounge", "3", "airside", "Opposite the B gates, near the food hall", ["B32", "B40"], ["Priority Pass", "other: Plaza Premium"], "5:30 am to 10:00 pm"),
        _lounge("Skyline Lounge", "3", "airside", "Level 2, by the A gates", ["A12", "A20"], ["Amex Centurion"], "6:00 am to 9:00 pm"),
        _lounge("Garden Club", "3", "landside", "Before security, arrivals level", [], ["Priority Pass"], "6:00 am to 8:00 pm"),
        _lounge("Terminal Five Club", "5", "airside", "Mezzanine above the B gates", ["B35"], ["Priority Pass", "United Club"], "4:30 am to 10:30 pm"),
    ],
    "JFK": [
        _lounge("Admirals Club", "8", "airside", "Beside gate 6, past the central atrium", ["6", "8"], ["Admirals Club"], "4:30 am to 11:00 pm"),
        _lounge("Terrace Lounge", "8", "airside", "Upper level, by the food court", ["2", "4"], ["Priority Pass"], "5:00 am to 10:00 pm"),
        _lounge("Summit Lounge", "4", "airside", "Concourse B, beside gate B20", ["B20", "B22"], ["Amex Centurion", "Delta Sky Club"], "5:00 am to 11:00 pm"),
        _lounge("United Club", "7", "airside", "Next to gate 7", ["7", "9"], ["United Club"], "5:00 am to 9:00 pm"),
    ],
    "SFO": [
        _lounge("Harbor Lounge", "International", "airside", "Boarding area A, by the bay windows", ["A8", "A10"], ["Priority Pass"], "5:00 am to 10:00 pm"),
        _lounge("Centurion Lounge", "3", "airside", "Near gate F10, upper level", ["F10", "F12"], ["Amex Centurion"], "5:00 am to 10:00 pm"),
        _lounge("United Club", "3", "airside", "Concourse F, by gate F6", ["F6"], ["United Club", "Chase Sapphire Lounge"], "4:30 am to 10:30 pm"),
    ],
    "MCO": [_lounge("Sunrise Lounge", "B", "airside", "Airside 1, level 3", [], ["Priority Pass"], "5:30 am to 9:00 pm")],
    "AKL": [_lounge("Southern Cross Lounge", "International", "airside", "Past duty free, up one level", [], ["Priority Pass", "other: Qantas Club"], "Open for departures")],
    "CDG": [_lounge("Orangerie Salon", "2E", "airside", "Hall L, near gate L36", ["L36"], ["Priority Pass"], "6:00 am to 10:00 pm")],
}
DEMO_AIRSIDE_GROUPS: dict[str, list[list[str]]] = {"LHR": [["2", "3"], ["5"]], "JFK": [["7", "8"], ["4"]]}
DEMO_NETWORKS = ["Priority Pass", "Admirals Club"]


def _lounges(conn: db.Connection) -> None:
    for key, value in ((sk.AI_OLLAMA_URL, "http://ollama.home.invalid"), (sk.AI_OLLAMA_MODEL, "demo-model"), (sk.LOUNGES_SEARXNG_URL, "http://searxng.home.invalid"),
                       (sk.LOUNGES_NETWORKS, json.dumps(DEMO_NETWORKS))):
        if db.get_setting(conn, key) is None:
            db.set_setting(conn, key, value)
    read = (datetime.now(UTC) - timedelta(days=2)).timestamp()
    for iata, listed in DEMO_LOUNGES.items():
        db.upsert(conn, AirportLounges, {"iata": iata, "fetched_at": read, "attempted_at": read, "failed": False,
                                        "sources": json.dumps([f"https://example.com/lounges/{iata.lower()}", "https://example.org/airport-guides/lounges"]),
                                        "lounges": json.dumps(listed),
                                        "airside_groups": json.dumps(DEMO_AIRSIDE_GROUPS[iata]) if iata in DEMO_AIRSIDE_GROUPS else None}, key=["iata"])
    for seg_id in conn.orm.scalars(select(Segment.id).where(Segment.kind == "flight")).all():
        db.upsert(conn, LoungeCheck, {"segment_id": seg_id, "checked_at": read}, key=["segment_id"])


def _keep_a_road(conn: db.Connection, viewer: Viewer) -> None:
    trip_id = _trip_of(conn, MILE_HIGH)
    found = tripmap.places(conn, viewer, trip_id)
    assert found is not None
    start, end = sorted(found["stays"], key=lambda stay: stay["segment_id"])[:2]
    path = _made_up_road((start["latitude"], start["longitude"]), (end["latitude"], end["longitude"]))
    driving_routes.store(conn, viewer, trip_id, {"latitude": start["latitude"], "longitude": start["longitude"]},
                         {"latitude": end["latitude"], "longitude": end["longitude"]}, path, time.time())


def _made_up_road(start: tuple[float, float], end: tuple[float, float]) -> list[list[float]]:
    (lat1, lon1), (lat2, lon2) = start, end
    bend = {0.25: 0.02, 0.5: -0.015, 0.75: 0.01}
    middle = [[round(lat1 + (lat2 - lat1) * t - (lon2 - lon1) * k, 5), round(lon1 + (lon2 - lon1) * t + (lat2 - lat1) * k, 5)] for t, k in bend.items()]
    return [[lat1, lon1], *middle, [lat2, lon2]]


def _trip_of(conn: db.Connection, origin: str) -> int:
    found = conn.orm.scalars(select(Segment.trip_id).where(Segment.origin == origin).order_by(Segment.id)).first()
    assert found is not None
    return found


def _segment(conn: db.Connection, trip_id: int, origin: str) -> Segment:
    found = conn.orm.scalars(select(Segment).where(Segment.trip_id == trip_id, Segment.origin == origin).order_by(Segment.id)).first()
    assert found is not None
    return found


def _spot(conn: db.Connection, trip_id: int, spot: tuple[str, str, float, float]) -> tuple[float, float]:
    origin, side, north, east = spot
    segment = _segment(conn, trip_id, origin)
    point = photos.segment_points(conn, [segment])[segment.id][0]
    base = point.origin if side == "origin" else point.destination
    assert base is not None
    latitude = base[0] + north / photos.KM_PER_DEGREE
    return round(latitude, 5), round(base[1] + east / (photos.KM_PER_DEGREE * math.cos(math.radians(latitude))), 5)


def _photo(conn: db.Connection, trip_id: int, shot: _Shot, source_id: int, number: int, now: float) -> Photo:
    segment = _segment(conn, trip_id, shot.at)
    local, zone = (segment.start_local, segment.start_zone) if shot.anchor == "start" else (segment.end_local, segment.end_zone)
    taken = trips.instant(local, zone) + timedelta(minutes=shot.minutes)
    where = _spot(conn, trip_id, shot.spot) if shot.spot else None
    placed = taken.astimezone(ZoneInfo(zone))
    offset = placed.utcoffset()
    return Photo(source_id=source_id, asset_id=f"demo-{number:04d}", asset_updated=taken.astimezone(UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z"),   # nosemgrep: waypoint-photo-access -- the demo library's seed rows, which no request reads and which photos.visible still gates
                 kind="image", taken_utc=taken.astimezone(UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z"),
                 taken_local=f"{placed:%Y-%m-%dT%H:%M}", taken_offset=int(offset.total_seconds() // 60) if offset else None,
                 latitude=where[0] if where else None, longitude=where[1] if where else None, location_source="exif" if where else None, state=None, country=None,
                 trip_id=None, segment_id=None, match=photos.AMBIGUOUS if shot.note == "ambiguous" else "none", distance_km=None,
                 decided_by=photos.AUTO if shot.note == "ambiguous" else None, seen=now)


def unshared_inventory(person_id: int, trip_id: int) -> int:
    return 10 + int(hashlib.sha256(f"demo-unshared:{person_id}:{trip_id}".encode()).hexdigest(), 16) % 90


def _photo_library(conn: db.Connection, members: dict[str, int]) -> None:
    now = time.time()
    sources = {}
    for sub, person_id in members.items():
        source = PhotoSource(person_id=person_id, owner_sub=sub, url=photoqueue.DEMO, immich_user_id=sub, api_key=secretbox.encrypt(DEMO_KEY) or "",
                             label="Demo library", status="ok", last_sync=now - 3600, last_error=None, created=now - 86400)
        conn.orm.add(source)
        sources[sub] = source
    conn.orm.flush()
    declined = _trip_of(conn, DEMO_DECLINED)
    conn.orm.add(PhotoGrant(person_id=members[SAM], trip_id=declined, scope=photos.ONLY_ME, revoked=now - 7200, changed=now - 7200, granted_by=SAM, ask_again=False))
    placed: list[tuple[Photo, int, str | None]] = []
    number = 0
    for origin, shots in DEMO_PHOTOS.items():
        trip_id = _trip_of(conn, origin)
        for sub in dict.fromkeys(shot.who for shot in shots):
            conn.orm.add(PhotoGrant(person_id=members[sub], trip_id=trip_id, scope=photos.TRIP, revoked=None, changed=now - 3600, granted_by=sub, ask_again=False))
        for shot in shots:
            number += 1
            row = _photo(conn, trip_id, shot, sources[shot.who].id, number, now)
            conn.orm.add(row)
            placed.append((row, trip_id, shot.note))
    conn.orm.flush()
    for row, trip_id, note in placed:
        person_id = members[next(s.owner_sub for s in sources.values() if s.id == row.source_id)]
        if note == "removed":
            conn.orm.add(PhotoExclusion(person_id=person_id, asset_id=row.asset_id, trip_id=trip_id, created=now - 1800, was_trip_id=None))
            conn.orm.flush()
    windows = {person_id: photos.candidate_windows(conn, person_id) for person_id in members.values()}
    for row, _, note in placed:
        if note != "ambiguous":
            person_id = next(s.person_id for s in sources.values() if s.id == row.source_id)
            photos.re_place(conn, row, person_id, windows[person_id])
    for source in sources.values():
        for trip_id in {t for r, t, _ in placed if r.source_id == source.id}:
            found = photos.trip_window(conn, trip_id)
            assert found is not None
            conn.orm.add(PhotoTripSync(source_id=source.id, trip_id=trip_id, window_start=found.start.isoformat(), window_end=found.end.isoformat(),
                                       cursor=f"{datetime.fromtimestamp(now - 3600, UTC):%Y-%m-%dT%H:%M:%S}.000Z", resume_after=None,
                                       inputs=hashlib.sha256(f"{source.id}:{trip_id}".encode()).hexdigest(), fetch_started=None, synced=now - 3600))
    conn.orm.flush()


def hold_status(today: date) -> None:
    shown = _flight_status(today)
    fetched = datetime.now(UTC)
    flightstatus.hold(shown.pop("flight_number"), shown.pop("date"), service.Status(**shown), fetched, fetched + DEMO_STATUS_HELD)


def restore_status(conn: db.Connection) -> None:
    first = conn.orm.scalars(select(Segment.start_local).where(Segment.kind == "flight", Segment.details.like(f'%"{DEMO_DELAYED_FLIGHT}"%'))
                             .order_by(Segment.start_local)).first()
    if first:
        hold_status(date.fromisoformat(first[:10]) - timedelta(days=DEMO_DELAY_DAYS_AHEAD))


def _rows(conn: db.Connection) -> int:
    return sum(conn.orm.scalar(select(func.count()).select_from(m)) or 0
               for m in (User, Person, LoyaltyId, BrandLogo, Trip, TripPerson, Segment, SegmentPort, SegmentTraveler, FlightStatus, Mailbox, ReviewItem, StoredMessage, SegmentMessage, SegmentCode,
                PhotoSource, Photo, PhotoGrant, PhotoExclusion, PhotoTripSync, DrivingRoute, AirportLounges, LoungeCheck, Setting))
