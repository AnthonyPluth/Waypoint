from __future__ import annotations

import json
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from typing import Any

from .. import tls
from .web import IATA, WebError, clean_url

TIMEOUT = 15
DEADLINE = 45
MAX_REPLY = 2_000_000
MAX_RESULTS = 6
MAX_ADDRESS = 200
MAX_SNIPPET = 2000


@dataclass(frozen=True)
class Result:
    title: str
    url: str
    content: str


NETWORKS = {
    "Amex Centurion": "Amex Centurion lounge",
    "Admirals Club": "Admirals Club",
    "Chase Sapphire Lounge": "Chase Sapphire Lounge",
    "Priority Pass": "Priority Pass lounges",
    "Capital One Lounge": "Capital One Lounge",
    "Delta Sky Club": "Delta Sky Club",
    "United Club": "United Club",
}


def query_for(iata: str, network: str | None = None) -> str:
    if not IATA.fullmatch(iata):
        raise WebError("A lounge search takes a three-letter airport code and nothing else.", "bad_reply")
    if network is None:
        return f"lounges at {iata} airport terminals"
    if network not in NETWORKS:
        raise WebError("A lounge search names only a known lounge network.", "bad_reply")
    return f"{NETWORKS[network]} at {iata} airport"


def queries_for(iata: str) -> list[str]:
    return [query_for(iata), *(query_for(iata, network) for network in NETWORKS)]


def clean_address(address: Any) -> str | None:
    if not isinstance(address, str) or not address or len(address) > MAX_ADDRESS or any(c.isspace() or ord(c) < 32 for c in address):
        return None
    try:
        parts = urllib.parse.urlsplit(address)
        _ = parts.port
    except ValueError:
        return None
    if parts.scheme not in ("http", "https") or not parts.hostname or parts.username or parts.password or parts.query or parts.fragment:
        return None
    return address.rstrip("/")


def request_url(address: str, iata: str, network: str | None = None) -> str:
    return f"{address}/search?{urllib.parse.urlencode({'q': query_for(iata, network), 'format': 'json'})}"


def search(address: str, iata: str, network: str | None = None) -> list[Result]:
    base = clean_address(address)
    if base is None:
        raise WebError("The SearXNG address isn’t a web address Waypoint can use.", "unreachable")
    host = (urllib.parse.urlsplit(base).hostname or "").lower().rstrip(".")
    if host == "invalid" or host.endswith(".invalid"):
        raise WebError("This is the demo’s made-up SearXNG address; nothing is sent.", "demo")
    req = urllib.request.Request(request_url(base, iata, network), method="GET", headers={"Accept": "application/json"})
    try:
        with tls.urlopen(req, TIMEOUT, allow_http=True, deadline=time.monotonic() + DEADLINE) as resp:
            raw = resp.read(MAX_REPLY)
    except urllib.error.HTTPError as e:
        if e.code == 403:
            raise WebError("Your SearXNG refused the request; its json format isn’t enabled.", "searxng_json") from None
        raise WebError("Your SearXNG couldn’t answer.", "searxng_error") from None
    except tls.NETWORK_ERRORS:
        raise WebError("Waypoint couldn’t reach your SearXNG.", "unreachable") from None
    try:
        reply = json.loads(raw)
    except ValueError:
        raise WebError("Your SearXNG’s answer wasn’t usable.", "searxng_error") from None
    listed = reply.get("results") if isinstance(reply, dict) else None
    if not isinstance(listed, list):
        raise WebError("Your SearXNG’s answer wasn’t usable.", "searxng_error")
    found = []
    for each in listed[:MAX_RESULTS]:
        if not isinstance(each, dict):
            continue
        url, content, title = clean_url(each.get("url")), each.get("content"), each.get("title")
        if url:
            found.append(Result(title if isinstance(title, str) else "", url, content[:MAX_SNIPPET] if isinstance(content, str) else ""))
    return found
