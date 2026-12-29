from __future__ import annotations

import re
import urllib.parse
from typing import Any

IATA = re.compile(r"[A-Z]{3}")
MAX_URL = 300
MAX_ADDRESS = 200


class WebError(Exception):
    def __init__(self, message: str, kind: str = "bad_reply") -> None:
        super().__init__(message)
        self.kind = kind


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
