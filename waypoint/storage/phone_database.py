from __future__ import annotations

import os

from sqlalchemy import URL, Boolean, Float, create_engine, event
from sqlalchemy.engine import Engine
from sqlalchemy.ext.compiler import compiles

from . import db, schema, secretbox

FILE = "waypoint.sqlite3"
WAIT_SECONDS = 30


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


def _engine(file: str) -> Engine:
    made = create_engine(URL.create("sqlite+pysqlite", database=file), pool_size=5, max_overflow=60, connect_args={"timeout": WAIT_SECONDS})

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
    return made


def _migrate(found: Engine) -> None:
    with found.connect() as conn:
        dbapi_conn = conn.connection.dbapi_connection
        assert dbapi_conn is not None
        dbapi_conn.execute("PRAGMA foreign_keys = OFF")
        try:
            with conn.begin():
                db.create_or_upgrade(conn)
                broken = conn.exec_driver_sql("PRAGMA foreign_key_check").fetchone()
                if broken is not None:
                    raise RuntimeError(f"Upgrading the database left a row in {broken[0]} that refers to a missing row in {broken[2]}.")
        finally:
            dbapi_conn.execute("PRAGMA foreign_keys = ON")


def open_in(folder: str) -> None:
    _like_postgres()
    os.makedirs(folder, mode=0o700, exist_ok=True)
    found = _engine(os.path.join(folder, FILE))
    try:
        _migrate(found)
        db.use_phone(found)
    except BaseException:
        found.dispose()
        raise
    try:
        with db.session() as conn:
            secretbox.encrypt_stored(conn)
    except BaseException:
        db.leave_phone()
        raise
