from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from cryptography.fernet import Fernet, InvalidToken, MultiFernet
else:
    try:
        from cryptography.fernet import Fernet, InvalidToken, MultiFernet
    except ModuleNotFoundError as e:
        if (e.name or "").split(".")[0] != "cryptography":
            raise
        from .phone_fernet import Fernet, InvalidToken, MultiFernet

__all__ = ["Fernet", "InvalidToken", "MultiFernet"]
