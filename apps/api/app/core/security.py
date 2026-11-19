"""Encryption at rest for secrets stored in the app DB: warehouse credentials
(``data_sources.credentials_ref``) and LLM API keys (``ai_providers.api_key_encrypted``).

Never log a decrypted value and never return one from an API response — the API
layer always returns a masked form (``mask_secret``) after save.
"""

from __future__ import annotations

import base64
import hashlib

from cryptography.fernet import Fernet

from app.core.config import get_settings


def _fernet() -> Fernet:
    # Derive a valid 32-byte urlsafe-base64 Fernet key from APP_SECRET_KEY so the
    # operator only has to manage one secret, not a separately-generated Fernet key.
    digest = hashlib.sha256(get_settings().app_secret_key.encode("utf-8")).digest()
    return Fernet(base64.urlsafe_b64encode(digest))


def encrypt_secret(plaintext: str) -> str:
    return _fernet().encrypt(plaintext.encode("utf-8")).decode("utf-8")


def decrypt_secret(ciphertext: str) -> str:
    return _fernet().decrypt(ciphertext.encode("utf-8")).decode("utf-8")


def mask_secret(plaintext: str, *, keep: int = 4) -> str:
    if len(plaintext) <= keep:
        return "*" * len(plaintext)
    return f"{'*' * (len(plaintext) - keep)}{plaintext[-keep:]}"
