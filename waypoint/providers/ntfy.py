from __future__ import annotations

import json
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from typing import Any, Literal

from .. import tls
from . import web

TIMEOUT = 10
MAX_REPLY = 65_536
TITLE_BYTES = 1024
TEXT_BYTES = 4096
DEFAULT_PORTS = {"http": 80, "https": 443}

TOPIC = re.compile(r"[-_A-Za-z0-9]{1,64}")
TOKEN = re.compile(r"[\x21-\x7e]{1,200}")

Kind = Literal["unreachable", "refused", "limited", "failed"]
KINDS: tuple[Kind, ...] = ("unreachable", "refused", "limited", "failed")


class NtfyError(Exception):
    def __init__(self, kind: Kind) -> None:
        super().__init__(f"the ntfy alert didn't get through ({kind})")
        self.kind = kind


@dataclass(frozen=True)
class Destination:
    server: str = field(repr=False)
    topic: str = field(repr=False)
    token: str | None = field(default=None, repr=False)


def clean_server(address: Any) -> str | None:
    found = web.clean_address(address)
    if found is None or not found.isascii() or any(c in "\\?#@" for c in found):
        return None
    parts = urllib.parse.urlsplit(found)
    host, port = parts.hostname or "", parts.port
    if port == 0:
        return None
    shown = f"[{host}]" if ":" in host else host
    return f"{parts.scheme}://{shown}" + (f":{port}" if port not in (None, DEFAULT_PORTS[parts.scheme]) else "") + parts.path.rstrip("/")


def _made_up(server: str) -> bool:
    host = (urllib.parse.urlsplit(server).hostname or "").rstrip(".")
    return host == "invalid" or host.endswith(".invalid")


def _fit(text: str, limit: int) -> str:
    return text.encode()[:limit].decode(errors="ignore")


def _kind(code: int) -> Kind:
    if code in (401, 403):
        return "refused"
    return "limited" if code == 429 else "failed"


def _accepted(raw: bytes) -> bool:
    try:
        reply = json.loads(raw)
    except ValueError:
        return False
    return isinstance(reply, dict) and reply.get("event") == "message" and isinstance(reply.get("id"), str)


def send(to: Destination, title: str, text: str, click: str | None = None, *, within: float) -> None:
    server = clean_server(to.server)
    if server is None or not TOPIC.fullmatch(to.topic) or (to.token is not None and not TOKEN.fullmatch(to.token)):
        raise NtfyError("failed")
    if _made_up(server):
        raise NtfyError("unreachable")
    content = {"topic": to.topic, "title": _fit(title, TITLE_BYTES), "message": _fit(text, TEXT_BYTES), **({"click": click} if click else {})}
    headers = {"Content-Type": "application/json", "Accept": "application/json", "User-Agent": "Waypoint",
               **({"Authorization": f"Bearer {to.token}"} if to.token else {})}
    req = urllib.request.Request(f"{server}/", data=json.dumps(content, ensure_ascii=False).encode(), headers=headers, method="POST")
    try:
        with tls.urlopen(req, TIMEOUT, allow_http=True, handlers=(tls.NoRedirects(),), deadline=time.monotonic() + within) as resp:
            raw = resp.read(MAX_REPLY)
    except urllib.error.HTTPError as e:
        e.close()
        raise NtfyError(_kind(e.code)) from None
    except tls.NETWORK_ERRORS:
        raise NtfyError("unreachable") from None
    if not _accepted(raw):
        raise NtfyError("failed")
