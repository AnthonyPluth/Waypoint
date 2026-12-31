from __future__ import annotations

import base64
import binascii
import ctypes
import functools
import hashlib
import hmac
import os
import time
from collections.abc import Callable, Sequence

VERSION = b"\x80"
BLOCK = 16
STAMP = 8
MAC = 32
HEAD = len(VERSION) + STAMP + BLOCK
ENCRYPT, DECRYPT = 0, 1
AES, CBC_UNPADDED, SUCCESS = 0, 0, 0


class InvalidToken(Exception):
    pass


class NoCipher(RuntimeError):
    pass


@functools.cache
def _common_crypto() -> Callable[..., int]:
    try:
        crypt = ctypes.CDLL(None).CCCrypt
    except (AttributeError, OSError) as e:
        raise NoCipher("Waypoint can’t encrypt here: neither the cryptography package nor Apple’s CommonCrypto is available.") from e
    crypt.restype = ctypes.c_int32
    crypt.argtypes = [ctypes.c_uint32, ctypes.c_uint32, ctypes.c_uint32, ctypes.c_char_p, ctypes.c_size_t, ctypes.c_char_p,
                      ctypes.c_char_p, ctypes.c_size_t, ctypes.c_void_p, ctypes.c_size_t, ctypes.POINTER(ctypes.c_size_t)]
    return crypt


def aes_cbc(operation: int, key: bytes, iv: bytes, blocks: bytes) -> bytes:
    crypt = _common_crypto()
    out, moved = ctypes.create_string_buffer(len(blocks)), ctypes.c_size_t(0)
    status = crypt(operation, AES, CBC_UNPADDED, key, len(key), iv, blocks, len(blocks), out, len(blocks), ctypes.byref(moved))
    if status != SUCCESS or moved.value != len(blocks):
        raise NoCipher(f"Apple’s CommonCrypto didn’t finish (status {status}).")
    return out.raw


class Fernet:
    def __init__(self, key: bytes | str):
        try:
            raw = base64.urlsafe_b64decode(key)
        except binascii.Error as e:
            raise ValueError("Fernet key must be 32 url-safe base64-encoded bytes.") from e
        if len(raw) != 32:
            raise ValueError("Fernet key must be 32 url-safe base64-encoded bytes.")
        self._signing, self._encryption = raw[:16], raw[16:]

    @classmethod
    def generate_key(cls) -> bytes:
        return base64.urlsafe_b64encode(os.urandom(32))

    def _mac(self, signed: bytes) -> bytes:
        return hmac.new(self._signing, signed, hashlib.sha256).digest()

    def seal(self, data: bytes, stamp: int, iv: bytes) -> bytes:
        short = BLOCK - len(data) % BLOCK
        sealed = aes_cbc(ENCRYPT, self._encryption, iv, data + bytes([short]) * short)
        signed = VERSION + stamp.to_bytes(STAMP, "big") + iv + sealed
        return base64.urlsafe_b64encode(signed + self._mac(signed))

    def unseal(self, token: bytes | str) -> tuple[bytes, int]:
        try:
            raw = base64.urlsafe_b64decode(token)
        except (TypeError, ValueError):
            raise InvalidToken from None
        signed, mac = raw[:-MAC], raw[-MAC:]
        sealed = signed[HEAD:]
        if not raw.startswith(VERSION) or not hmac.compare_digest(self._mac(signed), mac) or not sealed or len(sealed) % BLOCK:
            raise InvalidToken
        padded = aes_cbc(DECRYPT, self._encryption, signed[HEAD - BLOCK:HEAD], sealed)
        short = padded[-1]
        if not 1 <= short <= BLOCK or padded[-short:] != bytes([short]) * short:
            raise InvalidToken
        return padded[:-short], int.from_bytes(signed[len(VERSION):len(VERSION) + STAMP], "big")

    def encrypt(self, data: bytes) -> bytes:
        return self.seal(data, int(time.time()), os.urandom(BLOCK))

    def decrypt(self, token: bytes | str) -> bytes:
        return self.unseal(token)[0]


class MultiFernet:
    def __init__(self, fernets: Sequence[Fernet]):
        if not fernets:
            raise ValueError("MultiFernet requires at least one Fernet instance")
        self._fernets = tuple(fernets)

    def _unseal(self, token: bytes | str) -> tuple[bytes, int]:
        for fernet in self._fernets:
            try:
                return fernet.unseal(token)
            except InvalidToken:
                pass
        raise InvalidToken

    def encrypt(self, data: bytes) -> bytes:
        return self._fernets[0].encrypt(data)

    def decrypt(self, token: bytes | str) -> bytes:
        return self._unseal(token)[0]

    def rotate(self, token: bytes | str) -> bytes:
        data, stamp = self._unseal(token)
        return self._fernets[0].seal(data, stamp, os.urandom(BLOCK))
