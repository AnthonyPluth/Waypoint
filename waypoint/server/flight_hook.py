from __future__ import annotations

import re
from datetime import UTC, datetime
from typing import Any

from .. import validate
from ..domain import flightalerts
from ..storage import db
from . import jobs

PREFIX = flightalerts.HOOK_PREFIX
ADDRESS = re.compile(re.escape(PREFIX) + r"([A-Za-z0-9_-]{16,128})")
MAX_BODY = 256 * 1024


class BadHook(ValueError):
    pass


_v = validate.Validator(BadHook)


def token_of(path: str) -> str | None:
    found = ADDRESS.fullmatch(path)
    return _v.text(found.group(1), "address", 128) if found else None


def known(token: str) -> bool:
    with db.session() as conn:
        return flightalerts.token_ok(conn, token)


def receive(body: Any) -> int:
    with db.session() as conn:
        return flightalerts.ingest(conn, body, datetime.now(UTC), lambda: jobs.push_sender(conn))
