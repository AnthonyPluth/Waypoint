from __future__ import annotations

from ...domain import ownservers
from ...domain.mail import ai
from ..contract import AiSettings


def api_ai(conn, _q, _b) -> AiSettings:
    cfg = ai.mail_config(conn)
    return {**ownservers.gaps(conn, ownservers.AI), "model": cfg.model if cfg else None}
