from __future__ import annotations

import re
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from html.parser import HTMLParser
from typing import IO

from .. import tls
from .web import WebError, clean_url

TIMEOUT = 10
DEADLINE = 20
CHUNK = 16384
USER_AGENT = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36"
VOID = frozenset({"embed", "br", "hr", "img", "input", "link", "meta", "area", "base", "col", "source", "track", "wbr", "param"})
MAX_BYTES = 1_000_000
MAX_CHARS = 100_000
KINDS = ("text/html", "application/xhtml+xml", "text/plain")
SKIPPED = frozenset({"script", "style", "noscript", "template", "svg", "iframe", "object", "embed"})
BREAKS = frozenset({"p", "div", "br", "li", "ul", "ol", "tr", "table", "section", "article", "header", "footer", "nav", "main", "aside",
                    "h1", "h2", "h3", "h4", "h5", "h6", "blockquote", "pre", "hr", "dt", "dd", "dl", "figure", "figcaption"})
CONTROL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f-\x9f]")
BLANKS = re.compile(r"[ \t ]+")
NEWLINES = re.compile(r"\n\s*\n+")


@dataclass(frozen=True)
class Page:
    url: str
    content: str


class _Text(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self.skipping = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in SKIPPED:
            if tag not in VOID:
                self.skipping += 1
        elif tag in BREAKS:
            self.parts.append("\n")

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in BREAKS:
            self.parts.append("\n")

    def handle_endtag(self, tag: str) -> None:
        if tag in SKIPPED:
            self.skipping = max(0, self.skipping - 1)
        elif tag in BREAKS:
            self.parts.append("\n")

    def handle_data(self, data: str) -> None:
        if not self.skipping:
            self.parts.append(data)


def html_to_text(html: str) -> str:
    parser = _Text()
    try:
        parser.feed(html)
        parser.close()
    except (AssertionError, ValueError, RecursionError):
        pass
    return _tidy("".join(parser.parts))


def _tidy(text: str) -> str:
    text = CONTROL.sub(" ", text)
    lines = (BLANKS.sub(" ", line).strip() for line in text.split("\n"))
    return NEWLINES.sub("\n\n", "\n".join(lines)).strip()[:MAX_CHARS]


def _read(resp: IO[bytes], deadline: float) -> bytes:
    chunks: list[bytes] = []
    size = 0
    while size < MAX_BYTES:
        if time.monotonic() >= deadline:
            raise WebError("The page took too long.", "unreachable")
        chunk = resp.read(min(CHUNK, MAX_BYTES - size))
        if not chunk:
            break
        chunks.append(chunk)
        size += len(chunk)
    return b"".join(chunks)


def fetch(url: str) -> Page | None:
    safe = clean_url(url)
    if safe is None:
        return None
    deadline = time.monotonic() + DEADLINE
    req = urllib.request.Request(safe, method="GET", headers={"Accept": "text/html, text/plain;q=0.8", "User-Agent": USER_AGENT})
    try:
        with tls.urlopen(req, TIMEOUT, public_only=True, deadline=deadline) as resp:
            kind = (resp.headers.get("Content-Type") or "text/html").split(";")[0].strip().lower()
            charset = resp.headers.get_content_charset() or "utf-8"
            raw = _read(resp, deadline)
    except urllib.error.HTTPError:
        raise WebError("The page couldn’t be read.", "page_error") from None
    except tls.NETWORK_ERRORS:
        raise WebError("Waypoint couldn’t reach the page.", "unreachable") from None
    if kind not in KINDS:
        return None
    try:
        html = raw.decode(charset, "replace")
    except LookupError:
        html = raw.decode("utf-8", "replace")
    text = _tidy(html) if kind == "text/plain" else html_to_text(html)
    return Page(safe, text) if text.strip() else None
