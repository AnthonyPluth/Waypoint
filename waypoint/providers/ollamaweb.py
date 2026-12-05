from __future__ import annotations

import json
import re
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from typing import Any

from .. import tls

HOST = "https://ollama.com"
SEARCH_PATH = "/api/web_search"
FETCH_PATH = "/api/web_fetch"
TIMEOUT = 60
MAX_REPLY = 2_000_000
MAX_RESULTS = 6
MAX_URL = 300
DEMO_KEY = "demo-not-a-key"
IATA = re.compile(r"[A-Z]{3}")


class WebError(Exception):
    def __init__(self, message: str, kind: str = "bad_reply") -> None:
        super().__init__(message)
        self.kind = kind


@dataclass(frozen=True)
class Hosts:
    base: str = HOST
    allow_http: bool = False


HOSTS = Hosts()


@dataclass(frozen=True)
class Result:
    title: str
    url: str
    content: str


@dataclass(frozen=True)
class Page:
    url: str
    content: str


def query_for(iata: str) -> str:
    if not IATA.fullmatch(iata):
        raise WebError("A lounge search takes a three-letter airport code and nothing else.", "bad_reply")
    return f"lounges at {iata} airport terminals"


def clean_url(url: Any) -> str | None:
    if not isinstance(url, str) or not url or len(url) > MAX_URL or any(c.isspace() or ord(c) < 32 for c in url):
        return None
    try:
        parts = urllib.parse.urlsplit(url)
        _ = parts.port
    except ValueError:
        return None
    if parts.scheme != "https" or not parts.hostname or parts.username or parts.password:
        return None
    return url


def _post(key: str, path: str, body: dict[str, Any]) -> Any:
    if key == DEMO_KEY:
        raise WebError("This is the demo’s made-up key; nothing is sent.", "demo")
    req = urllib.request.Request(HOSTS.base + path, data=json.dumps(body).encode(), method="POST",
                                 headers={"Content-Type": "application/json", "Authorization": f"Bearer {key}"})
    try:
        with tls.urlopen(req, TIMEOUT, allow_http=HOSTS.allow_http) as resp:
            raw = resp.read(MAX_REPLY)
    except urllib.error.HTTPError as e:
        if e.code in (401, 403):
            raise WebError("ollama.com didn’t accept the key.", "key") from None
        if e.code == 402:
            raise WebError("ollama.com wants a paid plan or more credit for web search on this key’s account.", "payment") from None
        if e.code == 429:
            raise WebError("ollama.com says the key is over its limit.", "limit") from None
        raise WebError("ollama.com couldn’t answer.", "ollama_error") from None
    except tls.NETWORK_ERRORS:
        raise WebError("Waypoint couldn’t reach ollama.com.", "unreachable") from None
    try:
        return json.loads(raw)
    except ValueError:
        raise WebError("ollama.com’s answer wasn’t usable.", "bad_reply") from None


def search(key: str, iata: str) -> list[Result]:
    reply = _post(key, SEARCH_PATH, {"query": query_for(iata), "max_results": MAX_RESULTS})
    listed = reply.get("results") if isinstance(reply, dict) else None
    if not isinstance(listed, list):
        raise WebError("ollama.com’s answer wasn’t usable.", "bad_reply")
    found = []
    for each in listed[:MAX_RESULTS]:
        if not isinstance(each, dict):
            continue
        url, content, title = clean_url(each.get("url")), each.get("content"), each.get("title")
        if url and isinstance(content, str):
            found.append(Result(title if isinstance(title, str) else "", url, content))
    return found


def fetch(key: str, url: str) -> Page | None:
    safe = clean_url(url)
    if safe is None:
        return None
    reply = _post(key, FETCH_PATH, {"url": safe})
    content = reply.get("content") if isinstance(reply, dict) else None
    return Page(safe, content) if isinstance(content, str) else None
