import pytest

from app.core import security
from app.core.config import Settings
from app.core.security import (
    InsecureSecretKeyError,
    assert_secret_key_is_safe,
    decrypt_secret,
    encrypt_secret,
    mask_secret,
)


def test_encrypt_decrypt_roundtrip():
    plaintext = '{"type": "service_account", "project_id": "demo"}'
    ciphertext = encrypt_secret(plaintext)
    assert ciphertext != plaintext
    assert decrypt_secret(ciphertext) == plaintext


def test_mask_secret_keeps_only_a_short_suffix():
    masked = mask_secret("sk-abcdefgh1234")
    assert masked.endswith("1234")
    assert masked.count("*") == len("sk-abcdefgh1234") - 4
    assert mask_secret("abc") == "***"


@pytest.fixture
def unchecked(monkeypatch: pytest.MonkeyPatch):
    """Resets the one-time-per-process check so each test exercises it fresh,
    and restores whatever state existed before (other tests in this file rely
    on the check having already passed once)."""
    monkeypatch.setattr(security, "_checked", False)
    yield
    monkeypatch.setattr(security, "_checked", False)


def _settings_with(app_env: str, app_secret_key: str) -> Settings:
    return Settings(app_env=app_env, app_secret_key=app_secret_key)


@pytest.mark.parametrize("app_env", ["development", "test"])
def test_default_key_is_tolerated_in_dev_like_environments(
    unchecked: None, monkeypatch: pytest.MonkeyPatch, app_env: str
):
    monkeypatch.setattr(
        security, "get_settings", lambda: _settings_with(app_env, security.INSECURE_DEFAULT_SECRET_KEY)
    )
    assert_secret_key_is_safe()  # does not raise


def test_default_key_is_refused_outside_dev_like_environments(
    unchecked: None, monkeypatch: pytest.MonkeyPatch
):
    monkeypatch.setattr(
        security, "get_settings", lambda: _settings_with("production", security.INSECURE_DEFAULT_SECRET_KEY)
    )
    with pytest.raises(InsecureSecretKeyError):
        assert_secret_key_is_safe()


def test_a_real_key_is_always_fine(unchecked: None, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(security, "get_settings", lambda: _settings_with("production", "a-real-random-key"))
    assert_secret_key_is_safe()  # does not raise


def test_the_check_only_runs_once_per_process(unchecked: None, monkeypatch: pytest.MonkeyPatch):
    calls = 0

    def fake_get_settings() -> Settings:
        nonlocal calls
        calls += 1
        return _settings_with("production", security.INSECURE_DEFAULT_SECRET_KEY)

    monkeypatch.setattr(security, "get_settings", fake_get_settings)
    with pytest.raises(InsecureSecretKeyError):
        assert_secret_key_is_safe()
    assert_secret_key_is_safe()  # second call is a no-op: already "checked", even though it would fail again
    assert calls == 1
