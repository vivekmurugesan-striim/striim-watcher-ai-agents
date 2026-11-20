from app.core.security import decrypt_secret, encrypt_secret, mask_secret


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
