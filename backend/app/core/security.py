"""
backend/app/core/security.py — Autentifikacija i sigurnosne primitive.

Password hashing (Argon2id), JWT kreiranje/verifikacija i FastAPI
dependency za zaštićene endpointe. Stari SHA-256 hashovi se i dalje
prihvataju i rehash-uju pri sljedećoj uspješnoj prijavi.
"""

import hashlib
import hmac
from datetime import datetime, timedelta, timezone

import jwt
from argon2 import PasswordHasher, Type
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError
from fastapi import Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from backend.app.core import config

_password_hasher = PasswordHasher(type=Type.ID)


def hash_password(password: str) -> str:
    return _password_hasher.hash(password)


def _is_legacy_sha256(stored: str) -> bool:
    parts = stored.split(":", 1)
    if len(parts) != 2:
        return False
    salt, digest = parts
    if len(salt) != 32 or len(digest) != 64:
        return False
    hexdigits = "0123456789abcdef"
    return all(char in hexdigits for char in salt + digest)


def _verify_legacy_sha256(password: str, stored: str) -> bool:
    salt, digest = stored.split(":", 1)
    computed = hashlib.sha256(f"{salt}{password}".encode()).hexdigest()
    return hmac.compare_digest(computed, digest)


def verify_password(password: str, stored: str) -> bool:
    if not stored:
        return False
    if stored.startswith("$argon2"):
        try:
            return _password_hasher.verify(stored, password)
        except (VerifyMismatchError, InvalidHashError, VerificationError):
            return False
    if _is_legacy_sha256(stored):
        return _verify_legacy_sha256(password, stored)
    return False


def password_needs_rehash(stored: str) -> bool:
    if not stored or not stored.startswith("$argon2"):
        return True
    try:
        return _password_hasher.check_needs_rehash(stored)
    except (InvalidHashError, VerificationError):
        return True


def create_jwt(email: str) -> str:
    payload = {
        "sub": email,
        "exp": datetime.now(timezone.utc) + timedelta(days=config.JWT_EXPIRE_DAYS)
    }
    return jwt.encode(payload, config.JWT_SECRET, algorithm=config.JWT_ALGORITHM)


def decode_jwt(token: str) -> dict:
    """Dekodira JWT — baca HTTPException 401 za istekle/neispravne tokene."""
    try:
        return jwt.decode(token, config.JWT_SECRET, algorithms=[config.JWT_ALGORITHM])
    except jwt.ExpiredSignatureError:
        raise HTTPException(status_code=401, detail="Token je istekao.")
    except jwt.InvalidTokenError:
        raise HTTPException(status_code=401, detail="Neispravan token.")


_http_bearer = HTTPBearer()
_optional_bearer = HTTPBearer(auto_error=False)

QUERY_REGISTRATION_REQUIRED = (
    "Za slanje upita potrebna je besplatna registracija e-mailom."
)


async def get_current_user(
    credentials: HTTPAuthorizationCredentials = Depends(_http_bearer),
) -> str:
    """JWT dependency — provjera Bearer tokena na zaštićenim endpointima."""
    payload = decode_jwt(credentials.credentials)
    return payload["sub"]


async def get_registered_query_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(_optional_bearer),
) -> str:
    """Require a registered JWT before search or AI answers."""
    if credentials is None or not str(credentials.credentials or "").strip():
        raise HTTPException(
            status_code=401,
            detail=QUERY_REGISTRATION_REQUIRED,
        )
    payload = decode_jwt(credentials.credentials)
    return payload["sub"]


async def get_current_admin(
    current_user: str = Depends(get_current_user),
) -> str:
    """Samo nalozi navedeni u ADMIN_EMAILS smiju administrativne akcije."""
    if not config.is_admin_email(current_user):
        raise HTTPException(
            status_code=403,
            detail="Samo administrator može izvršiti ovu akciju.",
        )
    return current_user
