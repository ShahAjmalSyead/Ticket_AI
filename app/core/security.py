"""Password hashing and sign-in tokens, using only the Python standard library."""

import base64
import hashlib
import hmac
import json
import secrets
import time

# Passwords are hashed with PBKDF2-SHA256. The work factor is high enough to slow down guessing.
_ITERATIONS = 310_000


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, _ITERATIONS)
    return f"pbkdf2_sha256${_ITERATIONS}${salt.hex()}${digest.hex()}"


def verify_password(password: str, stored: str) -> bool:
    try:
        scheme, iterations, salt_hex, digest_hex = stored.split("$")
    except ValueError:
        return False
    if scheme != "pbkdf2_sha256":
        return False
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt_hex), int(iterations))
    return hmac.compare_digest(digest.hex(), digest_hex)


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).decode().rstrip("=")


def _unb64(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def password_stamp(password_hash: str) -> str:
    """Changes whenever the password changes. Kept in the token, so a new password ends older sign-ins."""
    return hashlib.sha256(password_hash.encode()).hexdigest()[:16]


def create_token(user_id: int, secret: str, hours: int, stamp: str = "") -> str:
    """A signed token holding the user ID and when it expires. It cannot be changed without the secret."""
    data = {"uid": user_id, "exp": int(time.time()) + hours * 3600, "pw": stamp}
    payload = _b64(json.dumps(data).encode())
    signature = _b64(hmac.new(secret.encode(), payload.encode(), hashlib.sha256).digest())
    return f"{payload}.{signature}"


def read_token(token: str, secret: str) -> int | None:
    """The user ID in a valid, unexpired token. Returns None for anything else."""
    data = read_token_data(token, secret)
    return data["uid"] if data else None


def read_token_data(token: str, secret: str) -> dict | None:
    """Everything in a valid, unexpired token. Returns None for anything else."""
    try:
        payload, signature = token.split(".")
    except ValueError:
        return None
    expected = _b64(hmac.new(secret.encode(), payload.encode(), hashlib.sha256).digest())
    if not hmac.compare_digest(expected, signature):
        return None
    try:
        data = json.loads(_unb64(payload))
    except (ValueError, json.JSONDecodeError):
        return None
    if not isinstance(data.get("uid"), int) or data.get("exp", 0) < time.time():
        return None
    return data
