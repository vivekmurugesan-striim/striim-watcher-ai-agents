"""Encryption at rest for secrets stored in the app DB: warehouse credentials
(``data_sources.credentials_encrypted``) and, from Phase 2, LLM API keys.

Never log a decrypted value. The API layer never returns one either — reads
omit the credential field entirely rather than returning a masked form (see
``mask_secret`` below for where a masked form is still useful, e.g. a future
"last saved: ...1234" hint in the UI).
"""

from __future__ import annotations

import base64
import hashlib
import logging

from cryptography.fernet import Fernet

from app.core.config import get_settings

logger = logging.getLogger(__name__)

#: The value `APP_SECRET_KEY` defaults to, and the one published in .env.example.
#: Fine for local development; encrypting real secrets with it anywhere else is
#: equivalent to not encrypting them at all, since this string is public.
INSECURE_DEFAULT_SECRET_KEY = "dev-only-insecure-key-change-me"

#: Environments where running on the published default key is tolerated (with a
#: warning) instead of refused outright.
_ENVIRONMENTS_ALLOWING_DEFAULT_KEY = {"development", "test"}


class InsecureSecretKeyError(RuntimeError):
    """Raised when APP_SECRET_KEY is still the public default outside a dev/test
    environment. Encrypting secrets with a key anyone can read from this
    repository's .env.example would not actually protect them."""


_checked = False


def assert_secret_key_is_safe() -> None:
    """Fails fast (or warns, in development) if APP_SECRET_KEY was never
    changed from its published default. Idempotent and cheap to call from
    every process that might touch secrets (the API's startup, and — from
    Phase 2, when agents start decrypting warehouse credentials — Celery
    worker/beat startup too), not just once from a single entry point.
    """
    global _checked
    if _checked:
        return
    _checked = True

    settings = get_settings()
    if settings.app_secret_key != INSECURE_DEFAULT_SECRET_KEY:
        return

    if settings.app_env in _ENVIRONMENTS_ALLOWING_DEFAULT_KEY:
        logger.warning(
            "APP_SECRET_KEY is the published default from .env.example — every "
            "encrypted secret is only as safe as that public string. Fine for "
            "%s, but set a real value (e.g. `openssl rand -hex 32`) before "
            "APP_ENV is anything else.",
            settings.app_env,
        )
        return

    raise InsecureSecretKeyError(
        f"APP_SECRET_KEY is still the published default while APP_ENV={settings.app_env!r}. "
        "Set a real secret (e.g. `openssl rand -hex 32`) before storing any real credentials."
    )


def _fernet() -> Fernet:
    assert_secret_key_is_safe()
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
