import pytest
from cryptography.fernet import Fernet

from app.core.encryption import EncryptionError, decrypt_secret, encrypt_secret, mask_secret

KEY = Fernet.generate_key().decode()


def test_encrypted_value_is_not_the_plain_text():
    token = encrypt_secret("sk-secret-1234", KEY)

    assert "sk-secret-1234" not in token
    assert decrypt_secret(token, KEY) == "sk-secret-1234"


def test_decrypting_with_a_different_key_fails_without_leaking_the_token():
    token = encrypt_secret("sk-secret-1234", KEY)
    other = Fernet.generate_key().decode()

    with pytest.raises(EncryptionError) as info:
        decrypt_secret(token, other)

    assert token not in str(info.value)


def test_missing_key_is_reported():
    with pytest.raises(EncryptionError, match="not set"):
        encrypt_secret("value", "")


def test_invalid_key_is_reported():
    with pytest.raises(EncryptionError, match="not a valid Fernet key"):
        encrypt_secret("value", "not-a-real-key")


def test_mask_shows_only_last_four_characters():
    assert mask_secret("sk-abcdef1234") == "****1234"


def test_mask_hides_short_values_completely():
    assert mask_secret("abc") == "****"
