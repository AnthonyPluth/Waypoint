from __future__ import annotations

import time
import urllib.parse
from datetime import date, datetime

from ...domain.mail import shared
from ...storage import backup, db, lockedkey
from ...storage import settings_keys as sk
from ..common import ApiError, Response, download, own_session, upload
from ..contract import BackupContents, Restored

MAX_RESTORE_BODY = 200 * 1024 * 1024
NO_FILE = "Choose a backup file (up to 200 MB)."
PASSWORD_LINE = b"waypoint-password "
LONGEST_LINE = 8 * 1024


def file_name() -> str:
    return f"waypoint-backup-{date.today().isoformat()}.json.gz"


def record_backup() -> None:
    with db.session() as conn:
        db.set_setting(conn, sk.LAST_BACKUP, datetime.now().isoformat(timespec="seconds"))


def api_backup(conn, _q, _b) -> Response:
    return download(backup.dump(conn), "application/gzip", file_name(), record_backup)


def _password_before(raw: bytes) -> tuple[str | None, bytes]:
    if not raw.startswith(PASSWORD_LINE):
        return None, raw
    end = raw.find(b"\n", 0, LONGEST_LINE)
    if end < 0:
        raise ApiError(NO_FILE)
    try:
        return urllib.parse.unquote_to_bytes(raw[len(PASSWORD_LINE):end]).decode(), raw[end + 1:]
    except UnicodeDecodeError:
        raise ApiError(lockedkey.WRONG, data={"about_password": True}) from None


@own_session
@upload(MAX_RESTORE_BODY)
def api_backup_inspect(session: db.Opener, _q, raw: bytes) -> BackupContents:
    if not raw:
        raise ApiError(NO_FILE)
    try:
        data = backup.load(raw)
        held_in = backup.preview(data)
    except ValueError as e:
        raise ApiError(str(e)) from e
    with session() as conn:
        here = backup.counts(conn)
    contents: BackupContents = {"created": held_in["created"], "source": held_in["source"], "counts": held_in["counts"], "current": here,
                                "database": "postgres"}
    return {**contents, "needs_password": True} if lockedkey.needs_password(data) else contents


@own_session
@upload(MAX_RESTORE_BODY)
def api_restore(session: db.Opener, _q, raw: bytes) -> Restored:
    password, raw = _password_before(raw)
    if not raw:
        raise ApiError(NO_FILE)
    try:
        restored = backup.load(raw)
    except ValueError as e:
        raise ApiError(str(e)) from e
    try:
        done = (backup.restore_on_phone(restored, session, lambda conn: shared.keep_on_phone(conn, time.time()), password) if db.on_phone()
                else backup.restore_all(restored, opened=session, password=password))
    except lockedkey.LockedError as e:
        raise ApiError(str(e), data={"about_password": True}) from None
    except backup.Busy as e:
        raise ApiError(str(e), 409) from e
    except ValueError as e:
        raise ApiError(str(e)) from e
    except OSError as e:
        raise ApiError(f"Couldn’t save a copy of what’s here first ({e.strerror or e}), so nothing was restored.", 500) from e
    except Exception as e:
        if db.is_busy(e):
            raise ApiError("Waypoint is busy saving something else. Try the restore again in a few seconds.", 503) from e
        raise
    return {"ok": True, "created": restored.get("created"), "source": restored.get("source"), "counts": done["counts"],
            "safety_copy": done["safety_copy"], "unreadable_secrets": done["unreadable_secrets"]}
