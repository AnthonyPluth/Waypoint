from __future__ import annotations

import hashlib
import math
import os
import re
import threading
from collections.abc import Callable
from contextlib import AbstractContextManager, contextmanager
from typing import Any
from urllib.parse import urlsplit

from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory
from alembic.util import CommandError
from sqlalchemy import Connection as SAConnection
from sqlalchemy import create_engine, event, inspect, select, update
from sqlalchemy.dialects import postgresql as pg_dialect
from sqlalchemy.dialects import sqlite as sqlite_dialect
from sqlalchemy.engine import Engine
from sqlalchemy.exc import InvalidRequestError
from sqlalchemy.orm import Session
from sqlalchemy.pool import NullPool

from .. import monitoring
from . import reference, schema, secretbox
from .models import Setting

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

def data_dir() -> str:
    d = os.environ.get("WAYPOINT_DATA") or os.path.join(ROOT, "data")
    os.makedirs(d, mode=0o700, exist_ok=True)
    return d


DOCS = "https://anthonypluth.github.io/Waypoint/start/docker/"
POSTGRES_SCHEMES = ("postgres://", "postgresql://", "postgresql+psycopg://")


def database_url() -> str | None:
    return os.environ.get("DATABASE_URL") or None


def check_config() -> list[str]:
    url = database_url()
    if url and url.startswith(POSTGRES_SCHEMES):
        return []
    return [("DATABASE_URL isn't set." if not url else "DATABASE_URL isn't a Postgres address (it must start with postgresql://).")
            + " Waypoint requires Postgres: set DATABASE_URL, for example postgresql://waypoint:password@db:5432/waypoint.",
            f"How to set up Postgres: {DOCS}#postgres"]


def require_config() -> None:
    problems = [PHONE_ONLY] if on_phone() else check_config()
    if problems:
        raise SystemExit("\n".join(problems))


def engine_url() -> str:
    require_config()
    return re.sub(r"^postgres(ql)?(\+\w+)?://", "postgresql+psycopg://", database_url() or "")


def describe() -> str:
    u = urlsplit(database_url() or "")
    return f"Postgres {u.hostname or 'local'}{':' + str(u.port) if u.port else ''}/{u.path.lstrip('/')}"


PhoneScratch = Callable[[], AbstractContextManager[SAConnection]]

_engines: dict[tuple, Engine] = {}
_engines_lock = threading.Lock()
_phone: Engine | None = None
_phone_scratch: PhoneScratch | None = None
PHONE_ONLY = "This process keeps its data in the iPhone app's own database, so it can't run the Waypoint server."
NO_SCRATCH = "This process has no iPhone database, so it has no empty copy of one either."
SERVER_ONLY = "This process already uses the Waypoint server's Postgres database, so it can't open the iPhone app's."


def on_phone() -> bool:
    return _phone is not None


def is_phones(opened: Engine) -> bool:
    return _phone is opened


def use_phone(found: Engine, scratch: PhoneScratch | None = None) -> None:
    global _phone, _phone_scratch
    with _engines_lock:
        if _engines:
            raise RuntimeError(SERVER_ONLY)
        _phone, _phone_scratch = found, scratch


def phone_scratch() -> AbstractContextManager[SAConnection]:
    if _phone_scratch is None:
        raise RuntimeError(NO_SCRATCH)
    return _phone_scratch()


def leave_phone() -> None:
    global _phone, _phone_scratch
    with _engines_lock:
        found, _phone, _phone_scratch = _phone, None, None
    if found is not None:
        found.dispose()


def engine(path: str | None = None) -> Engine:
    if _phone is not None:
        return _phone
    key = (engine_url(), path)
    with _engines_lock:
        if key not in _engines:
            _engines[key] = _postgres_engine(key[0], path)
        return _engines[key]


TEST_SCHEMAS: dict[str, str] = {}


def schema_for(path: str) -> str:
    return TEST_SCHEMAS.get(path) or "t_" + hashlib.sha256(path.encode()).hexdigest()[:12]


def _postgres_engine(url: str, path: str | None) -> Engine:
    from psycopg.adapt import Dumper

    class Untyped(Dumper):
        oid = 0

        def dump(self, obj):
            if isinstance(obj, bool):
                return b"1" if obj else b"0"
            return str(obj).encode()

    test_schema = None if path is None else schema_for(path)
    eng = (create_engine(url, poolclass=NullPool) if test_schema
           else create_engine(url, pool_pre_ping=True, pool_size=10, max_overflow=60))

    @event.listens_for(eng, "connect")
    def _setup(dbapi_conn, _record):
        for t in (str, int, float, bool):
            dbapi_conn.adapters.register_dumper(t, Untyped)
        if test_schema:
            dbapi_conn.execute(f'CREATE SCHEMA IF NOT EXISTS "{test_schema}"')   # nosemgrep: waypoint-sql-from-string -- a test schema's name, which DDL can't bind
            dbapi_conn.execute(f'SET search_path TO "{test_schema}"')   # nosemgrep: waypoint-sql-from-string -- a test schema's name, which DDL can't bind
            dbapi_conn.commit()
    return eng


class Row(tuple):
    __slots__ = ()
    _idx: dict = {}

    def __getitem__(self, k):
        if isinstance(k, str):
            return tuple.__getitem__(self, self._idx[k])
        return tuple.__getitem__(self, k)

    def keys(self):
        return list(self._idx)


class Result:
    def __init__(self, res=None, lastrowid=None, rows=None):
        self._res, self.lastrowid = res, lastrowid
        self._make = None
        if res is not None and res.returns_rows:
            cls = type("Row", (Row,), {"__slots__": (), "_idx": {k: i for i, k in enumerate(res.keys())}})
            self._make = cls
        self._rows = rows

    @property
    def rowcount(self) -> int:
        return self._res.rowcount if self._res is not None else 0

    def fetchone(self) -> Any:
        if self._rows is not None:
            return self._rows.pop(0) if self._rows else None
        if self._make is None:
            return None
        r = self._res.fetchone()
        return self._make(r) if r is not None else None

    def fetchall(self) -> list:
        if self._rows is not None:
            out, self._rows = self._rows, []
            return out
        if self._make is None:
            return []
        return [self._make(r) for r in self._res.fetchall()]

    def __iter__(self):
        return iter(self.fetchall())

    def scalar(self) -> Any:
        row = self.fetchone()
        return row[0] if row is not None else None

    def scalars(self) -> list:
        return [r[0] for r in self.fetchall()]


class Connection:

    def __init__(self, sa_conn):
        self.sa = sa_conn
        self._orm: Session | None = None
        self._committed: list[Callable[[], None]] = []

    def after_commit(self, then: Callable[[], None]) -> None:
        self._committed.append(then)

    @property
    def orm(self) -> Session:
        if self._orm is None:
            self._orm = Session(bind=self.sa, join_transaction_mode="rollback_only", expire_on_commit=False,
                                autoflush=True)
        return self._orm

    def _before(self) -> None:
        if self._orm is not None:
            self._orm.flush()

    def _after_write(self) -> None:
        if self._orm is not None and self._orm.identity_map:
            self._orm.expire_all()

    def execute(self, stmt, params=None) -> Result:
        if isinstance(stmt, str):
            raise TypeError("SQL text isn't supported; build a statement (docs/src/content/docs/contributing/orm.md)")
        if isinstance(params, list) and not params:
            return Result(rows=[])
        self._before()
        res = self.sa.execute(stmt, params) if params is not None else self.sa.execute(stmt)
        lastrowid = None
        ctx = getattr(res, "context", None)
        if ctx is not None and ctx.isinsert and not ctx.executemany:
            try:
                pk = res.inserted_primary_key
                lastrowid = pk[0] if pk is not None and len(pk) == 1 else None
            except InvalidRequestError:
                lastrowid = None
        if getattr(stmt, "is_dml", False):
            self._after_write()
        return Result(res, lastrowid)

    def commit(self) -> None:
        if self._orm is not None:
            self._orm.commit()
        self.sa.commit()
        waiting, self._committed = self._committed, []
        for then in waiting:
            then()

    def rollback(self) -> None:
        self._committed = []
        if self._orm is not None:
            self._orm.rollback()
        self.sa.rollback()

    def close(self) -> None:
        self._committed = []
        if self._orm is not None:
            self._orm.close()
            self._orm = None
        self.sa.close()


BUSY_SQLSTATES = frozenset({"55P03", "40P01", "40001"})
PHONE_BUSY = "SQLITE_BUSY"


def is_busy(e: BaseException) -> bool:
    orig = getattr(e, "orig", None) or e
    if on_phone():
        return str(getattr(orig, "sqlite_errorname", "")).startswith(PHONE_BUSY)
    return getattr(orig, "sqlstate", None) in BUSY_SQLSTATES


def connect(path: str | None = None) -> Connection:
    return Connection(engine(path).connect())


def commit_on_phone(conn: Connection, opened: Engine) -> bool:
    with _engines_lock:
        if _phone is not opened:
            return False
        conn.commit()
        return True


@contextmanager
def session(path: str | None = None):
    conn = connect(path)
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


Opener = Callable[[], AbstractContextManager[Connection]]


def dialect_insert(conn: Connection, entity):
    return sqlite_dialect.insert(entity) if on_phone() else pg_dialect.insert(entity)


def upsert(conn: Connection, entity, values: dict | list[dict], key: list[str], update=None) -> Result:
    many = isinstance(values, list)
    if many and not values:
        return Result(rows=[])
    stmt = dialect_insert(conn, entity)
    if not many:
        stmt = stmt.values(values)
    cols = values[0] if many else values
    if callable(update):
        set_ = update(stmt.excluded)
    else:
        set_ = {c: stmt.excluded[c] for c in (update if update is not None else [c for c in cols if c not in key])}
    stmt = stmt.on_conflict_do_update(index_elements=key, set_=set_) if set_ else stmt.on_conflict_do_nothing(index_elements=key)
    return conn.execute(stmt, values if many else None)


def insert_ignore(conn: Connection, entity, values: dict | list[dict], key: list[str] | None = None) -> Result:
    many = isinstance(values, list)
    if many and not values:
        return Result(rows=[])
    stmt = dialect_insert(conn, entity)
    if not many:
        stmt = stmt.values(values)
    return conn.execute(stmt.on_conflict_do_nothing(index_elements=key), values if many else None)


def alembic_config(connection=None):
    ini = os.path.join(ROOT, "alembic.ini")
    cfg = Config(ini) if os.path.exists(ini) else Config()
    cfg.set_main_option("script_location", os.path.join(os.path.dirname(os.path.abspath(__file__)), "migrations"))
    cfg.attributes["connection"] = connection
    return cfg


MIGRATE_LOCK = 0x57415950
SCHEMA_LOCK = 0x5741


def seed_reference(sa_conn) -> None:
    sa_conn.execute(schema.airports.insert(), reference.airport_rows())
    sa_conn.execute(schema.airlines.insert(), reference.airline_rows())


def create_fresh(sa_conn, cfg: Config) -> None:
    schema.metadata.create_all(sa_conn)
    seed_reference(sa_conn)
    command.stamp(cfg, "head")


SQUASHED = ("This database was last used by a version of Waypoint from before its database migrations were squashed into one, "
            "so this version can't upgrade it. Upgrade to the last release before the squash first, start it once, and then "
            "start this version.")


def _refuse_squashed(sa_conn, cfg: Config) -> None:
    version = sa_conn.exec_driver_sql("SELECT version_num FROM alembic_version").scalar()
    scripts = ScriptDirectory.from_config(cfg)
    try:
        known = version is None or scripts.get_revision(version) is not None
    except CommandError:
        known = False
    first = [b for b in scripts.get_bases() if b.isdigit()]
    if not known and version.isdigit() and first and int(version) < int(first[0]):
        raise RuntimeError(SQUASHED)


def create_or_upgrade(sa_conn) -> None:
    tables = set(inspect(sa_conn).get_table_names())
    cfg = alembic_config(sa_conn)
    if tables and "alembic_version" not in tables:
        raise RuntimeError("The database has tables but no migration history: it isn't one Waypoint made.")
    if tables:
        _refuse_squashed(sa_conn, cfg)
        command.upgrade(cfg, "head")
    else:
        create_fresh(sa_conn, cfg)


def migrate(path: str | None = None) -> None:
    with engine(path).connect() as sa_conn, sa_conn.begin():
        if path is None:
            sa_conn.exec_driver_sql(f"SELECT pg_advisory_xact_lock({MIGRATE_LOCK})")   # nosemgrep: waypoint-sql-from-string -- an integer constant
        else:
            sa_conn.exec_driver_sql(f"SELECT pg_advisory_xact_lock({SCHEMA_LOCK}, hashtext(current_schema()))")   # nosemgrep: waypoint-sql-from-string -- integer constants
        create_or_upgrade(sa_conn)


def init(path: str | None = None) -> None:
    migrate(path)
    with session(path) as conn:
        secretbox.encrypt_stored(conn)


MAX_NUMBER = 1e12


def number(value) -> float:
    n = float(value)
    if math.isnan(n) or n in (float("inf"), float("-inf")):
        raise ValueError(f"{value!r} isn't a number")
    if abs(n) > MAX_NUMBER:
        raise ValueError(f"{value!r} is too large")
    return n


def get_setting(conn, key: str, default: str | None = None) -> str | None:
    value = get_settings(conn, [key])[key]
    return value if value is not None else default


def get_settings(conn, keys) -> dict[str, str | None]:
    keys = list(dict.fromkeys(keys))
    found = dict(conn.execute(select(Setting.key, Setting.value).where(Setting.key.in_(keys))).fetchall()) if keys else {}
    out: dict[str, str | None] = {}
    for key in keys:
        value = found.get(key)
        if value is not None and key in secretbox.SECRET_SETTINGS:
            try:
                value = secretbox.decrypt(value)
            except secretbox.SecretError as e:
                monitoring.log(f"Warning: {key}: {e}", "warning")
                value = None
        out[key] = value
    return out


def set_setting(conn, key: str, value: str | None) -> None:
    if value is not None and key in secretbox.SECRET_SETTINGS:
        value = secretbox.encrypt(value)
    upsert(conn, Setting, {"key": key, "value": value}, key=["key"])


def lock_setting(conn, key: str) -> None:
    insert_ignore(conn, Setting, {"key": key, "value": None}, key=["key"])
    conn.execute(update(Setting).where(Setting.key == key).values(value=Setting.value))


def rows(cur) -> list[dict]:
    if hasattr(cur, "mappings"):
        return [dict(m) for m in cur.mappings()]
    return [dict(r) for r in cur.fetchall()]
