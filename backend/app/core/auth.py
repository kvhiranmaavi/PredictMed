"""Small standard-library password and signed-token helpers."""
import base64
import hashlib
import hmac
import json
import os
import secrets
import time

from app.core.environment import BACKEND_ROOT  # load backend/.env first

JWT_SECRET = os.getenv("JWT_SECRET", "")
JWT_ACCESS_MINUTES = int(os.getenv("JWT_ACCESS_MINUTES", "30"))


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    derived = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, 310_000)
    return f"pbkdf2_sha256${base64.urlsafe_b64encode(salt).decode()}${base64.urlsafe_b64encode(derived).decode()}"


def verify_password(password: str, encoded: str) -> bool:
    try:
        scheme, salt, expected = encoded.split("$")
        if scheme != "pbkdf2_sha256":
            return False
        actual = hashlib.pbkdf2_hmac("sha256", password.encode(), base64.urlsafe_b64decode(salt), 310_000)
        return hmac.compare_digest(base64.urlsafe_b64decode(expected), actual)
    except (ValueError, TypeError):
        return False


def create_access_token(subject: str, role: str) -> str:
    if not JWT_SECRET:
        raise RuntimeError("JWT_SECRET is not configured")
    enc = lambda value: base64.urlsafe_b64encode(value).rstrip(b"=").decode()
    header = enc(b'{"alg":"HS256","typ":"JWT"}')
    payload = enc(json.dumps({"sub": subject, "role": role, "exp": int(time.time()) + JWT_ACCESS_MINUTES * 60}, separators=(",", ":")).encode())
    signing = f"{header}.{payload}"
    signature = enc(hmac.new(JWT_SECRET.encode(), signing.encode(), hashlib.sha256).digest())
    return f"{signing}.{signature}"


def decode_access_token(token: str) -> dict:
    if not JWT_SECRET:
        raise RuntimeError("JWT_SECRET is not configured")
    try:
        header, payload, signature = token.split(".")
        expected = base64.urlsafe_b64encode(hmac.new(JWT_SECRET.encode(), f"{header}.{payload}".encode(), hashlib.sha256).digest()).rstrip(b"=").decode()
        if not hmac.compare_digest(signature, expected):
            raise ValueError
        claims = json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))
        if claims["exp"] <= time.time() or claims["role"] not in {"admin", "doctor", "nurse", "analyst"}:
            raise ValueError
        return claims
    except (ValueError, KeyError, TypeError, json.JSONDecodeError) as exc:
        raise ValueError("Invalid or expired access token") from exc
