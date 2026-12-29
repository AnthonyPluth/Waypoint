from __future__ import annotations

import base64
import functools
import hashlib
import hmac
import os
import threading
from typing import Literal, TypeGuard, overload

from cryptography.fernet import Fernet, InvalidToken, MultiFernet
from sqlalchemy import select, update

from .. import monitoring
from . import settings_keys
from .models import LoyaltyId, Mailbox, NtfyDestination, PhotoSource, SegmentCode, Setting, StoredMessage

PREFIX = "enc:v1:"
KEY_LOST = "Waypoint can’t unlock this library’s key any more; enter it again."
KEY_FILE = "secret.key"
MIN_KEY_LENGTH = 32

SECRET_SETTINGS = settings_keys.SECRETS
SECRET_COLUMNS = {"mailboxes": ("token",), "loyalty_ids": ("number",), "stored_messages": ("content", "subject"), "segment_codes": ("content",),
                  "photo_sources": ("api_key",), "ntfy_destinations": ("topic", "token")}

_lock = threading.Lock()
_cache: dict[tuple, MultiFernet] = {}


class SecretError(Exception):
    pass


@functools.lru_cache(maxsize=8)
def _from_passphrase(text: str) -> bytes:
    return base64.urlsafe_b64encode(hashlib.scrypt(text.encode(), salt=b"waypoint-secretbox", n=2 ** 15, r=8, p=1,
                                                   maxmem=64 * 1024 * 1024, dklen=32))


def _from_passphrase_v1(text: str) -> bytes:
    return base64.urlsafe_b64encode(hashlib.sha256(text.encode()).digest())


def _data_dir() -> str:
    from . import db
    return db.data_dir()


def key_file_path() -> str:
    return os.path.join(_data_dir(), KEY_FILE)


@overload
def _read_or_make_key_file(create: Literal[True]) -> bytes: ...
@overload
def _read_or_make_key_file(create: bool) -> bytes | None: ...
def _read_or_make_key_file(create: bool) -> bytes | None:
    path = key_file_path()
    try:
        with open(path, "rb") as f:
            return f.read().strip()
    except FileNotFoundError:
        if not create:
            return None
    key = Fernet.generate_key()
    try:
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        with open(path, "rb") as f:
            return f.read().strip()
    with os.fdopen(fd, "wb") as f:
        f.write(key + b"\n")
    return key


def check_config() -> list[str]:
    k = os.environ.get("WAYPOINT_SECRET_KEY") or ""
    if k and len(k) < MIN_KEY_LENGTH:
        return [f"WAYPOINT_SECRET_KEY must be at least {MIN_KEY_LENGTH} characters (try: openssl rand -base64 32)"]
    return []


def _box() -> MultiFernet:
    env, old = os.environ.get("WAYPOINT_SECRET_KEY") or "", os.environ.get("WAYPOINT_SECRET_KEY_OLD") or ""
    ident = (env, old, _data_dir())
    with _lock:
        if ident not in _cache:
            keys = []
            if env:
                keys += [Fernet(_from_passphrase(env)), Fernet(_from_passphrase_v1(env))]
                if old:
                    keys += [Fernet(_from_passphrase(old)), Fernet(_from_passphrase_v1(old))]
                file_key = _read_or_make_key_file(create=False)
            else:
                file_key = _read_or_make_key_file(create=True)
            if file_key:
                keys.append(Fernet(file_key))
            _cache[ident] = MultiFernet(keys)
        return _cache[ident]


def _primary() -> Fernet:
    env = os.environ.get("WAYPOINT_SECRET_KEY") or ""
    return Fernet(_from_passphrase(env) if env else _read_or_make_key_file(create=True))


def _derive(base: bytes, purpose: str) -> bytes:
    return hmac.new(base, b"waypoint:" + purpose.encode(), hashlib.sha256).digest()


def derived_key(purpose: str) -> bytes:
    env = os.environ.get("WAYPOINT_SECRET_KEY") or ""
    base = _from_passphrase(env) if env else _read_or_make_key_file(create=True)
    return _derive(base, purpose)


def _older_bases() -> list[bytes]:
    if not os.environ.get("WAYPOINT_SECRET_KEY"):
        return []
    old, file_key = os.environ.get("WAYPOINT_SECRET_KEY_OLD") or "", _read_or_make_key_file(create=False)
    return [*([_from_passphrase(old)] if old else []), *([file_key] if file_key else [])]


def _fingerprint(key: bytes, value: str) -> str:
    return hmac.new(key, os.fsencode(value), hashlib.sha256).hexdigest()


def fingerprint(purpose: str, value: str) -> str:
    return _fingerprint(derived_key(purpose), value)


def same_fingerprint(purpose: str, value: str, seen: str) -> bool:
    keys = [derived_key(purpose), *(_derive(base, purpose) for base in _older_bases())]
    return any(hmac.compare_digest(_fingerprint(key, value), seen) for key in keys)


def is_encrypted(value: object) -> TypeGuard[str]:
    return isinstance(value, str) and value.startswith(PREFIX)


def encrypt(value: str | None) -> str | None:
    if value is None or value == "" or is_encrypted(value):
        return value
    return PREFIX + _box().encrypt(str(value).encode()).decode()


def decrypt(value: str | None) -> str | None:
    if not is_encrypted(value):
        return value
    try:
        return _box().decrypt(value[len(PREFIX):].encode()).decode()
    except InvalidToken as e:
        raise SecretError("Waypoint can't unlock a saved secret with its current key (was WAYPOINT_SECRET_KEY changed, or "
                          f"{KEY_FILE} lost?). Put the old key back, or enter that key or connection again.") from e


def reencrypt(value: str | None) -> str | None:
    if not is_encrypted(value):
        return encrypt(value)
    token = value[len(PREFIX):].encode()
    try:
        _primary().decrypt(token)
        return value
    except InvalidToken:
        return PREFIX + _box().rotate(token).decode()


def encrypt_stored(conn) -> int:
    changed = 0
    keys = sorted(SECRET_SETTINGS)
    for r in conn.execute(select(Setting.key, Setting.value).where(Setting.key.in_(keys))).fetchall():
        try:
            new = reencrypt(r["value"])
        except InvalidToken:
            if r["key"] != settings_keys.RETIRED_MARKET_KEY:
                variable = settings_keys.SUPPLIED_BY.get(r["key"])
                monitoring.log(f"Warning: the saved {r['key']} can't be decrypted with the current key; "
                               f"{f'set {variable} on the server' if variable else 'enter it again in Settings'}.", "warning")
            continue
        if new != r["value"]:
            conn.execute(update(Setting).where(Setting.key == r["key"]).values(value=new))
            changed += 1
    for m in conn.execute(select(Mailbox.id, Mailbox.token)).fetchall():
        try:
            new = reencrypt(m["token"])
        except InvalidToken:
            monitoring.log("Warning: a saved Gmail connection can't be decrypted with the current key; connect it again in Settings.", "warning")
            continue
        if new != m["token"]:
            conn.execute(update(Mailbox).where(Mailbox.id == m["id"]).values(token=new))
            changed += 1
    for n in conn.execute(select(LoyaltyId.id, LoyaltyId.number)).fetchall():
        try:
            new = reencrypt(n["number"])
        except InvalidToken:
            monitoring.log("Warning: a saved loyalty number can't be decrypted with the current key; enter it again on People.", "warning")
            continue
        if new != n["number"]:
            conn.execute(update(LoyaltyId).where(LoyaltyId.id == n["id"]).values(number=new))
            changed += 1
    for s in conn.execute(select(StoredMessage.id, StoredMessage.content, StoredMessage.subject)).fetchall():
        try:
            new, new_subject = reencrypt(s["content"]), reencrypt(s["subject"])
        except InvalidToken:
            monitoring.log("Warning: a kept message can't be decrypted with the current key; it can't be read until that key is back.", "warning")
            continue
        if (new, new_subject) != (s["content"], s["subject"]):
            conn.execute(update(StoredMessage).where(StoredMessage.id == s["id"]).values(content=new, subject=new_subject))
            changed += 1
    for c in conn.execute(select(SegmentCode.segment_id, SegmentCode.content)).fetchall():
        try:
            new = reencrypt(c["content"])
        except InvalidToken:
            monitoring.log("Warning: a kept gate code can't be decrypted with the current key; it can't be shown until that key is back.", "warning")
            continue
        if new != c["content"]:
            conn.execute(update(SegmentCode).where(SegmentCode.segment_id == c["segment_id"]).values(content=new))
            changed += 1
    for p in conn.execute(select(PhotoSource.id, PhotoSource.api_key)).fetchall():
        try:
            new = reencrypt(p["api_key"])
        except InvalidToken:
            monitoring.log("Warning: a saved Immich library's key can't be decrypted with the current key; enter it again in Settings.", "warning")
            conn.execute(update(PhotoSource).where(PhotoSource.id == p["id"], PhotoSource.status != "off").values(status="refused"))
            conn.execute(update(PhotoSource).where(PhotoSource.id == p["id"]).values(last_error=KEY_LOST))
            continue
        if new != p["api_key"]:
            conn.execute(update(PhotoSource).where(PhotoSource.id == p["id"]).values(api_key=new))
            changed += 1
    for d in conn.execute(select(NtfyDestination.owner_sub, NtfyDestination.topic, NtfyDestination.token)).fetchall():
        try:
            new_topic, new_token = reencrypt(d["topic"]), reencrypt(d["token"])
        except InvalidToken:
            monitoring.log("Warning: a member's ntfy topic or access token can't be decrypted with the current key; set ntfy up again in Settings.", "warning")
            continue
        if (new_topic, new_token) != (d["topic"], d["token"]):
            conn.execute(update(NtfyDestination).where(NtfyDestination.owner_sub == d["owner_sub"]).values(topic=new_topic, token=new_token))
            changed += 1
    return changed
