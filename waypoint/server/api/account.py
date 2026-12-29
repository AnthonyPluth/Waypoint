from __future__ import annotations

from ... import monitoring, oidc
from ...domain import account
from ...domain.mail import scan
from ...providers import gmail
from ...storage import db
from ..common import ApiError, _current, body_text, own_session
from ..contract import AccountDeleted, AccountDeletion, AccountDeletionBody

NO_ACCOUNT = "There’s no account to delete: Waypoint runs without sign-in here"
CHANGED = "Something changed since you opened this, so nothing was deleted. Check what goes and try again."
CONFIRM = 'Send "confirm": true to delete your account'
SNAPSHOT_LIMIT = 64


def _own_sub() -> str:
    user = getattr(_current, "user", None) or {}
    if user.get("local") or not user.get("sub"):
        raise ApiError(NO_ACCOUNT, 409)
    return str(user["sub"])


def _afterwards(mail: gmail.Released, id_token: str | None) -> tuple[bool, str]:
    revoked = False
    try:
        revoked = gmail.revoke_released(mail)
        return revoked, oidc.after_sign_out(id_token) if oidc.enabled() else "/"
    except Exception as e:
        monitoring.report(e, values=False)
        return revoked, "/auth/signed-out"


def api_account_deletion(conn, _q, _b) -> AccountDeletion:
    return {**account.preview(conn, _own_sub())}


@own_session
def api_account_delete(_conn, _q, body: AccountDeletionBody) -> AccountDeleted:
    sub = _own_sub()
    if body.get("confirm") is not True:
        raise ApiError(CONFIRM)
    snapshot = body_text(body, "snapshot", "snapshot", SNAPSHOT_LIMIT, required=True) or ""
    try:
        with scan.paused(), db.session() as conn:
            id_token = oidc.session_id_token(conn, getattr(_current, "session", None))
            done = account.delete_account(conn, sub, snapshot)
    except account.Changed:
        raise ApiError(CHANGED, 409) from None
    _current.signed_out = True
    for mailbox_id in done.mail.mailbox_ids:
        scan.forget(mailbox_id)
    monitoring.log(f"An account was deleted: {done.trips} trip(s) deleted, {done.kept} kept for others"
                   + (", and the household’s data with the last member." if done.last_member else "."))
    revoked, redirect = _afterwards(done.mail, id_token)
    return {"ok": True, "revoked": revoked, "redirect": redirect}
