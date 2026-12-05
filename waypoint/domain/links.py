from __future__ import annotations

import re
from collections.abc import Sequence
from typing import Literal, TypedDict
from urllib.parse import quote, urlsplit

from ..storage import reference
from . import app_links

UNITED = ("www.united.com", "/en/us/manageres/mytrips")
DELTA = ("www.delta.com", "/managetrip?confirmationNumber={code}&firstName={first}&lastName={name}")
ALASKA = ("www.alaskaair.com", "/booking/reservation-lookup")
AMERICAN = ("www.aa.com", "/reservation/view/find-your-trip?recordLocator={code}&firstName={first}&lastName={name}")
SOUTHWEST = ("www.southwest.com", "/air/check-in/")

MANAGE: dict[str, tuple[str, str]] = {
    "united airlines": UNITED, "united": UNITED,
    "delta air lines": DELTA, "delta": DELTA,
    "alaska airlines": ALASKA,
    "american airlines": AMERICAN,
    "southwest airlines": SOUTHWEST,
}

DIGITS = re.compile(r"\d")
HONORIFICS = frozenset({"mr", "mrs", "ms", "miss", "mstr", "mx", "dr"})


class Links(TypedDict):
    app: str | None
    open: str | None
    open_kind: Literal["app", "website"] | None
    boarding: str | None
    boarding_by: str | None
    directions: str | None
    call: str | None


def key(provider: str | None) -> str:
    return " ".join((provider or "").casefold().split())


def chosen_name(travelers: Sequence[tuple[int | None, str]], person_id: int | None) -> list[str] | None:
    named = [(who, name.split()) for who, name in travelers if name.split()]
    own = [words for who, words in named if person_id is not None and who == person_id]
    return own[0] if own else named[0][1] if named else None


def last_name(travelers: Sequence[tuple[int | None, str]], person_id: int | None) -> str | None:
    chosen = chosen_name(travelers, person_id)
    return chosen[-1] if chosen else None


def first_name(travelers: Sequence[tuple[int | None, str]], person_id: int | None) -> str | None:
    chosen = chosen_name(travelers, person_id)
    if not chosen:
        return None
    words = chosen[1:] if len(chosen) > 1 and chosen[0].rstrip(".").casefold() in HONORIFICS else chosen
    return words[0] if len(words) > 1 else None


def manage_link(provider: str | None, confirmation: str | None, last_name: str | None, first_name: str | None = None) -> str | None:
    entry = MANAGE.get(key(provider))
    if not entry:
        return None
    host, path = entry
    if ("{code}" in path and not confirmation) or ("{name}" in path and not last_name) or ("{first}" in path and not first_name):
        return None
    filled = path.format(code=quote(confirmation or "", safe=""), name=quote(last_name or "", safe=""), first=quote(first_name or "", safe=""))
    return f"https://{host}{filled}"


def https_only(url: str | None) -> str | None:
    if not url:
        return None
    parts = urlsplit(url.strip())
    return url.strip() if parts.scheme == "https" and parts.hostname else None


def on_domains(url: str | None, domains: Sequence[str]) -> bool:
    host = (urlsplit(url).hostname or "").casefold() if url else ""
    return any(host == d or host.endswith("." + d) for d in domains)


def booking_site(url: str | None) -> str:
    host = (urlsplit(url).hostname or "").casefold() if url else ""
    for domain, vendor in app_links.BY_DOMAIN.items():
        if host == domain or host.endswith("." + domain):
            name = vendor["names"][0]
            return name[:1].upper() + name[1:] if "." in name else name.title()
    return "your booking"


def boarding_link(provider: str | None, airline_page: str | None, manage_url: str | None) -> tuple[str | None, str | None]:
    vendor = app_links.vendor_for("flight", provider)
    own = https_only(manage_url) if vendor and on_domains(manage_url, vendor["domains"]) else None
    airline = own or airline_page or (https_only(vendor["url"]) if vendor else None)
    if airline:
        return airline, None
    booked = https_only(manage_url)
    return (booked, booking_site(booked)) if booked else (None, None)


def directions_link(place: str | None) -> str | None:
    place = " ".join((place or "").split())
    return f"https://www.google.com/maps/search/?api=1&query={quote(place, safe='')}" if place else None


def airport_query(code: str | None) -> str | None:
    wanted = (code or "").strip().upper()
    name = reference.airport_names().get(wanted)
    return f"{name} ({wanted})" if name else None


def call_link(phone: str | None) -> str | None:
    phone = (phone or "").strip()
    digits = "".join(DIGITS.findall(phone))
    if len(digits) < 3:
        return None
    return "tel:" + ("+" if phone.startswith("+") else "") + digits


def segment_links(kind: str, provider: str | None, confirmation: str | None, last_name: str | None, manage_url: str | None,
                  details: dict[str, str], origin: str | None, first_name: str | None = None) -> Links:
    stay = kind in ("hotel", "car", "cruise", "parking")
    airline_page = manage_link(provider, confirmation, last_name, first_name) if kind == "flight" else None
    boarding = boarding_link(provider, airline_page, manage_url) if kind == "flight" else (None, None)
    mine = https_only(manage_url) or airline_page
    vendor = None if mine else app_links.vendor_for(kind, provider, origin if kind == "hotel" else None)
    opening = https_only(vendor["url"]) if vendor else None
    where = airport_query(origin) if kind == "flight" else details.get("address") or origin if stay else None
    return {"app": mine, "open": opening, "open_kind": vendor["kind"] if opening and vendor else None,
            "boarding": boarding[0], "boarding_by": boarding[1],
            "directions": directions_link(where),
            "call": call_link(details.get("phone"))}
