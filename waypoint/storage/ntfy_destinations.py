from __future__ import annotations

from dataclasses import dataclass, field

from sqlalchemy import delete, select, update

from . import db, secretbox
from .models import NtfyDestination


@dataclass(frozen=True)
class Saved:
    server: str = field(repr=False)
    topic: str | None = field(repr=False)
    token: str | None = field(repr=False)
    has_token: bool
    details: bool
    problem: str | None
    sealed: str = field(repr=False)


def owners(conn: db.Connection) -> set[str]:
    return set(conn.execute(select(NtfyDestination.owner_sub)).scalars())


def _opened(value: str | None) -> str | None:
    try:
        return secretbox.decrypt(value)
    except secretbox.SecretError:
        return None


def get(conn: db.Connection, owner: str) -> Saved | None:
    row = conn.execute(select(NtfyDestination.server, NtfyDestination.topic, NtfyDestination.token, NtfyDestination.details,
                              NtfyDestination.problem).where(NtfyDestination.owner_sub == owner)).fetchone()
    if row is None:
        return None
    has_token = bool(row["token"])
    topic, token = _opened(row["topic"]), _opened(row["token"]) if has_token else None
    readable = topic is not None and (token is not None or not has_token)
    return Saved(server=str(row["server"]), topic=topic if readable else None, token=token if readable else None, has_token=has_token,
                 details=bool(row["details"]), problem=row["problem"], sealed=str(row["topic"]))


def save(conn: db.Connection, owner: str, server: str, topic: str, token: str | None, details: bool, now: float) -> None:
    db.upsert(conn, NtfyDestination, {"owner_sub": owner, "server": server, "topic": secretbox.encrypt(topic), "token": secretbox.encrypt(token),
                                      "details": details, "problem": None, "created": now}, key=["owner_sub"])


def mark(conn: db.Connection, owner: str, sealed: str, problem: str | None) -> None:
    conn.execute(update(NtfyDestination).where(NtfyDestination.owner_sub == owner, NtfyDestination.topic == sealed).values(problem=problem))


def remove(conn: db.Connection, owner: str) -> bool:
    return int(conn.execute(delete(NtfyDestination).where(NtfyDestination.owner_sub == owner)).rowcount) > 0
