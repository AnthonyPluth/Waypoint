from __future__ import annotations

import re
from typing import TYPE_CHECKING
from urllib.parse import urlsplit, urlunsplit

if TYPE_CHECKING:
    import psycopg

PREFIX = "waypoint_verify_"


def _plain(url: str) -> str:
    return re.sub(r"^postgres(ql)?(\+\w+)?://", "postgresql://", url)


def url_for(admin_url: str, name: str) -> str:
    parts = urlsplit(_plain(admin_url))
    return urlunsplit(parts._replace(path=f"/{name}"))


def _admin(admin_url: str) -> psycopg.Connection:
    import psycopg

    return psycopg.connect(_plain(admin_url), autocommit=True, connect_timeout=5)


def unreachable(admin_url: str) -> str | None:
    import psycopg
    from psycopg import sql

    try:
        with _admin(admin_url) as conn:
            conn.execute(sql.SQL("SELECT 1"))
    except psycopg.Error as e:
        return str(e).strip().splitlines()[0] if str(e).strip() else type(e).__name__
    return None


def create(admin_url: str, name: str, template: str | None = None) -> None:
    from psycopg import sql

    if not name.startswith(PREFIX):
        raise ValueError(f"a demo database's name starts with {PREFIX}")
    with _admin(admin_url) as conn:
        statement = sql.SQL("CREATE DATABASE {}").format(sql.Identifier(name))
        if template:
            statement += sql.SQL(" TEMPLATE {}").format(sql.Identifier(template))
        conn.execute(statement)


def drop(admin_url: str, name: str) -> None:
    from psycopg import sql

    if not name.startswith(PREFIX):
        raise ValueError(f"a demo database's name starts with {PREFIX}")
    with _admin(admin_url) as conn:
        conn.execute(sql.SQL("DROP DATABASE IF EXISTS {} WITH (FORCE)").format(sql.Identifier(name)))
