from __future__ import annotations

import os
from collections.abc import Iterator
from contextlib import contextmanager

from sqlalchemy import URL, Boolean, Connection, Float, create_engine, event
from sqlalchemy.engine import Engine
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.pool import NullPool

from . import db, schema, secretbox

FILE = "waypoint.sqlite3"
IN_MEMORY = ":memory:"
WAIT_SECONDS = 30
NUL = "A text with a NUL character can't be saved: a server's Postgres refuses one, so a backup with it could never be restored there."


@compiles(Float, "sqlite")
def _real(_type, _compiler, **_kw):
    return "REAL"


@compiles(Boolean, "sqlite")
def _whole_number(_type, _compiler, **_kw):
    return "INTEGER"


def _like_postgres() -> None:
    for table in schema.metadata.tables.values():
        options = table.dialect_options["sqlite"]
        options["strict"] = True
        options["autoincrement"] = table.name in schema.AUTO_ID


def _lower(text: str | None) -> str | None:
    return None if text is None else text.lower()


def _engine(file: str, **pool) -> Engine:
    made = create_engine(URL.create("sqlite+pysqlite", database=file), connect_args={"timeout": WAIT_SECONDS}, **pool)

    @event.listens_for(made, "connect")
    def _setup(dbapi_conn, _record):
        dbapi_conn.isolation_level = None
        dbapi_conn.create_function("lower", 1, _lower, deterministic=True)
        dbapi_conn.execute("PRAGMA trusted_schema = ON")
        dbapi_conn.execute("PRAGMA foreign_keys = ON")
        dbapi_conn.execute("PRAGMA journal_mode = WAL")

    @event.listens_for(made, "begin")
    def _begin(conn):
        conn.exec_driver_sql("BEGIN IMMEDIATE")

    @event.listens_for(made, "before_cursor_execute")
    def _refuse_what_postgres_refuses(_conn, _cursor, _statement, parameters, _context, _executemany):
        rows = parameters if isinstance(parameters, list) else [parameters]
        if any(isinstance(value, str) and "\0" in value for row in rows for value in row):
            raise RuntimeError(NUL)
    return made


@contextmanager
def _while_tables_are_rebuilt(found: Engine) -> Iterator[Connection]:
    with found.connect() as conn:
        dbapi_conn = conn.connection.dbapi_connection
        assert dbapi_conn is not None
        dbapi_conn.execute("PRAGMA foreign_keys = OFF")
        try:
            with conn.begin():
                yield conn
        finally:
            dbapi_conn.execute("PRAGMA foreign_keys = ON")


def _migrate(found: Engine) -> None:
    with _while_tables_are_rebuilt(found) as conn:
        db.create_or_upgrade(conn)
        broken = conn.exec_driver_sql("PRAGMA foreign_key_check").fetchone()
        if broken is not None:
            raise RuntimeError(f"Upgrading the database left a row in {broken[0]} that refers to a missing row in {broken[2]}.")


@contextmanager
def _scratch() -> Iterator[Connection]:
    made = _engine(IN_MEMORY, poolclass=NullPool)
    try:
        with _while_tables_are_rebuilt(made) as conn:
            yield conn
    finally:
        made.dispose()


def open_in(folder: str) -> None:
    _like_postgres()
    os.makedirs(folder, mode=0o700, exist_ok=True)
    found = _engine(os.path.join(folder, FILE), pool_size=5, max_overflow=60)
    try:
        _migrate(found)
        db.use_phone(found, _scratch)
    except BaseException:
        found.dispose()
        raise
    try:
        with db.session() as conn:
            secretbox.encrypt_stored(conn)
    except BaseException:
        db.leave_phone()
        raise
