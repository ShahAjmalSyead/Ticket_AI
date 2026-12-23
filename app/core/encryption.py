from cryptography.fernet import Fernet, InvalidToken


class EncryptionError(Exception):
    """Raised when the encryption key is missing, invalid, or cannot decrypt a value."""


def _fernet(key: str) -> Fernet:
    if not key:
        raise EncryptionError("ENCRYPTION_KEY is not set on the server")
    try:
        return Fernet(key.encode())
    except (ValueError, TypeError) as exc:
        raise EncryptionError("ENCRYPTION_KEY is not a valid Fernet key") from exc


def encrypt_secret(plain: str, key: str) -> str:
    return _fernet(key).encrypt(plain.encode()).decode()


def decrypt_secret(token: str, key: str) -> str:
    try:
        return _fernet(key).decrypt(token.encode()).decode()
    except InvalidToken as exc:
        # Do not include the token or the key in the message.
        raise EncryptionError("Saved API key could not be decrypted with the current key") from exc


def mask_secret(plain: str) -> str:
    """Show only the last 4 characters, for display."""
    if len(plain) <= 4:
        return "****"
    return "****" + plain[-4:]
