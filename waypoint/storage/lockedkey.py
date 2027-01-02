from __future__ import annotations

import base64
import hashlib
import os
import threading
import unicodedata
from dataclasses import dataclass
from typing import Any, TypeGuard

from . import secretbox
from .fernet import Fernet, InvalidToken

ENTRY = "locked_key"
VERSION = 1
KDF = "scrypt"
SALT, N, R, P = 16, 2 ** 16, 8, 2
SALTS = range(16, 65)
VERSIONS = range(1, VERSION + 1)
BLOCKS = range(R, R + 1)
COSTS = frozenset(2 ** power for power in range(14, 18))
PASSES = range(1, 5)
MOST_MEMORY = 136 * 1024 * 1024
MOST_WRAPPED = 1000
SHORTEST, LONGEST = 8, 200
CHECK = "waypoint-locked-key"

SHORT = f"Use at least {SHORTEST} characters for the password."
LONG = f"Use at most {LONGEST} characters for the password."
UNUSABLE = "That password can’t be used. Choose another one."
WRONG = "That password doesn’t open this backup. Nothing was changed."
DAMAGED = "What the password opens in this backup is damaged, so no password works. Nothing was changed. You can restore it without the password."
NEWER = "This backup’s password needs a newer version of Waypoint. Nothing was changed. Update Waypoint, or restore it without the password."

_one_at_a_time = threading.Lock()


class LockedError(ValueError):
    pass


@dataclass(frozen=True, repr=False)
class BackupKey:
    box: Fernet

    def reseal(self, value: Any) -> Any:
        if not secretbox.is_encrypted(value):
            return value
        try:
            opened = self.box.decrypt(value[len(secretbox.PREFIX):].encode())
        except (InvalidToken, UnicodeEncodeError):
            return value
        return secretbox.seal(opened)


def _said(password: str) -> bytes:
    try:
        return unicodedata.normalize("NFC", password).encode()
    except UnicodeEncodeError:
        raise ValueError(UNUSABLE) from None


def _box(password: bytes, salt: bytes, n: int, p: int) -> Fernet:
    with _one_at_a_time:
        return Fernet(base64.urlsafe_b64encode(hashlib.scrypt(password, salt=salt, n=n, r=R, p=p, maxmem=MOST_MEMORY, dklen=32)))


def lock(password: str) -> dict[str, Any]:
    said = _said(password)
    if len(said.decode()) < SHORTEST:
        raise ValueError(SHORT)
    if len(said.decode()) > LONGEST:
        raise ValueError(LONG)
    salt = os.urandom(SALT)
    return {"version": VERSION, "kdf": KDF, "n": N, "r": R, "p": P, "salt": base64.b64encode(salt).decode(),
            "wrapped": _box(said, salt, N, P).encrypt(secretbox.primary_key()).decode(), "check": secretbox.encrypt(CHECK)}


def _opens_here(entry: Any) -> bool:
    check = entry.get("check") if isinstance(entry, dict) else None
    try:
        return secretbox.is_encrypted(check) and secretbox.decrypt(check) == CHECK
    except (secretbox.SecretError, UnicodeError):
        return False


def needs_password(data: dict[str, Any]) -> bool:
    entry = data.get(ENTRY)
    return entry is not None and not _opens_here(entry)


def _within(value: Any, allowed: range | frozenset[int]) -> TypeGuard[int]:
    return type(value) is int and value in allowed


def _checked(entry: Any) -> tuple[bytes, int, int, bytes]:
    if not isinstance(entry, dict):
        raise LockedError(DAMAGED)
    if type(entry.get("version")) is int and entry["version"] > VERSION:
        raise LockedError(NEWER)
    n, p, salt, wrapped = (entry.get(name) for name in ("n", "p", "salt", "wrapped"))
    if entry.get("kdf") != KDF or not _within(entry.get("version"), VERSIONS) or not _within(entry.get("r"), BLOCKS):
        raise LockedError(DAMAGED)
    if not _within(n, COSTS) or not _within(p, PASSES):
        raise LockedError(DAMAGED)
    if not isinstance(salt, str) or len(salt) > 2 * SALTS.stop or not isinstance(wrapped, str) or not wrapped.isascii() or len(wrapped) > MOST_WRAPPED:
        raise LockedError(DAMAGED)
    try:
        salted = base64.b64decode(salt, validate=True)
    except ValueError:
        raise LockedError(DAMAGED) from None
    if len(salted) not in SALTS:
        raise LockedError(DAMAGED)
    return salted, n, p, wrapped.encode()


def unlock(data: dict[str, Any], password: str) -> BackupKey | None:
    if not needs_password(data):
        return None
    salt, n, p, wrapped = _checked(data[ENTRY])
    try:
        said = _said(password)
    except ValueError:
        raise LockedError(WRONG) from None
    if len(said) > 4 * LONGEST:
        raise LockedError(WRONG)
    try:
        opened = _box(said, salt, n, p).decrypt(wrapped)
    except InvalidToken:
        raise LockedError(WRONG) from None
    check = data[ENTRY].get("check")
    try:
        key = BackupKey(Fernet(opened))
        if not secretbox.is_encrypted(check) or key.box.decrypt(check[len(secretbox.PREFIX):].encode()) != CHECK.encode():
            raise LockedError(DAMAGED)
    except (InvalidToken, UnicodeEncodeError, ValueError):
        raise LockedError(DAMAGED) from None
    return key
