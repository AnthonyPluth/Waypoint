from __future__ import annotations

from datetime import date, datetime

from ...storage import backup, db
from ...storage import settings_keys as sk
from ..common import ApiError, Response, download, own_session, upload
from ..contract import BackupContents, Restored

MAX_RESTORE_BODY = 200 * 1024 * 1024
NO_FILE = "Choose a backup file (up to 200 MB)."
NOT_ON_THE_PHONE = "Restoring a backup isn’t available in the iPhone app yet."


def _refuse_on_the_phone() -> None:
    if db.on_phone():
        raise ApiError(NOT_ON_THE_PHONE, 501)


def api_backup(conn, _q, _b) -> Response:
    def downloaded():
        with db.session() as c:
            db.set_setting(c, sk.LAST_BACKUP, datetime.now().isoformat(timespec="seconds"))
    return download(backup.dump(conn), "application/gzip", f"waypoint-backup-{date.today().isoformat()}.json.gz", downloaded)


@own_session
@upload(MAX_RESTORE_BODY)
def api_backup_inspect(session: db.Opener, _q, raw: bytes) -> BackupContents:
    _refuse_on_the_phone()
    if not raw:
        raise ApiError(NO_FILE)
    try:
        held_in = backup.preview(backup.load(raw))
    except ValueError as e:
        raise ApiError(str(e)) from e
    with session() as conn:
        here = backup.counts(conn)
    return {"created": held_in["created"], "source": held_in["source"], "counts": held_in["counts"], "current": here,
            "database": "postgres"}


@own_session
@upload(MAX_RESTORE_BODY)
def api_restore(session: db.Opener, _q, raw: bytes) -> Restored:
    _refuse_on_the_phone()
    if not raw:
        raise ApiError(NO_FILE)
    try:
        restored = backup.load(raw)
    except ValueError as e:
        raise ApiError(str(e)) from e
    try:
        done = backup.restore_all(restored, opened=session)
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
