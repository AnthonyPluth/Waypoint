from __future__ import annotations

import os

MAX_BYTES = 8192


def given(variable: str) -> bytes | None:
    text = os.environ.get(variable, "").strip()
    return os.fsencode(text.replace("\\n", "\n"))[:MAX_BYTES] if text else None


def usable(pem: bytes) -> bool:
    from cryptography.exceptions import UnsupportedAlgorithm
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import ec

    try:
        key = serialization.load_pem_private_key(pem, password=None)
    except (ValueError, TypeError, UnsupportedAlgorithm):
        return False
    return isinstance(key, ec.EllipticCurvePrivateKey) and isinstance(key.curve, ec.SECP256R1)
