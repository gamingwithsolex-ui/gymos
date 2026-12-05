"""Encryption of stored third-party secrets (WhatsApp tokens etc.) using Fernet.

GYMOS_ENCRYPTION_KEY may hold several comma-separated keys: the first encrypts,
all decrypt - this allows key rotation without downtime."""
from __future__ import annotations

from cryptography.fernet import Fernet, InvalidToken, MultiFernet


class SecretBox:
    def __init__(self, key_spec: str):
        keys = [k.strip() for k in key_spec.split(",") if k.strip()]
        if not keys:
            raise RuntimeError("No encryption key configured")
        try:
            self._f = MultiFernet([Fernet(k.encode()) for k in keys])
        except Exception as e:
            raise RuntimeError("GYMOS_ENCRYPTION_KEY is not a valid Fernet key "
                               "(generate one with: python -m gymos.cli gen-key)") from e

    def encrypt(self, plaintext: str) -> str:
        return self._f.encrypt(plaintext.encode("utf-8")).decode("ascii")

    def decrypt(self, token: str) -> str | None:
        try:
            return self._f.decrypt(token.encode("ascii")).decode("utf-8")
        except (InvalidToken, ValueError):
            return None

    def rotate(self, token: str) -> str:
        return self._f.rotate(token.encode("ascii")).decode("ascii")


def hint(secret: str) -> str:
    """Non-sensitive display hint: last 4 characters only."""
    return "••••" + secret[-4:] if len(secret) >= 8 else "••••"
