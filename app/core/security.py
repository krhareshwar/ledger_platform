"""Password hashing and tokens. All cryptography comes from argon2-cffi and PyJWT."""

import asyncio
import hashlib
import secrets
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from functools import lru_cache

import jwt
from argon2 import PasswordHasher, Type, extract_parameters
from argon2.exceptions import InvalidHashError, VerificationError

from app.core.config import get_settings

ISSUER = "ledger-payment-api"
AUDIENCE = "ledger-payment-api-clients"
ALGORITHM = "HS256"

@lru_cache
def _hasher() -> PasswordHasher:
    settings = get_settings()
    return PasswordHasher(
        time_cost=settings.argon2_time_cost,
        memory_cost=settings.argon2_memory_kib,
        parallelism=settings.argon2_parallelism,
    )


# Each hash holds its full memory cost, so the pool size bounds peak RAM.
# The separate pool also keeps the event loop free while hashing.
@lru_cache
def _hash_pool() -> ThreadPoolExecutor:
    return ThreadPoolExecutor(
        max_workers=get_settings().password_hash_concurrency,
        thread_name_prefix="argon2",
    )


async def hash_password(password: str) -> str:
    loop = asyncio.get_running_loop()
    return await loop.run_in_executor(_hash_pool(), _hasher().hash, password)


def _verify(password_hash: str, password: str) -> bool:
    try:
        return _hasher().verify(password_hash, password)
    except (VerificationError, InvalidHashError):
        return False


async def verify_password(password_hash: str, password: str) -> bool:
    loop = asyncio.get_running_loop()
    return await loop.run_in_executor(_hash_pool(), _verify, password_hash, password)


def needs_rehash(password_hash: str) -> bool:
    """True only to strengthen a hash. A lower setting never weakens stored ones."""
    stored, current = extract_parameters(password_hash), _hasher()
    return (
        stored.type is not Type.ID
        or stored.memory_cost < current.memory_cost
        or stored.time_cost < current.time_cost
    )


def create_access_token(
    user_id: uuid.UUID, session_id: uuid.UUID, lifetime: timedelta | None = None
) -> str:
    settings = get_settings()
    now = datetime.now(UTC)
    lifetime = lifetime or timedelta(minutes=settings.access_token_minutes)
    claims = {
        "sub": str(user_id),
        "sid": str(session_id),
        "iat": now,
        "exp": now + lifetime,
        "iss": ISSUER,
        "aud": AUDIENCE,
    }
    secret = settings.jwt_secret.get_secret_value()
    return jwt.encode(claims, secret, algorithm=ALGORITHM)


def decode_access_token(token: str) -> tuple[uuid.UUID, uuid.UUID] | None:
    """Return (user_id, session_id), or None if the token is invalid or expired."""
    try:
        claims = jwt.decode(
            token,
            get_settings().jwt_secret.get_secret_value(),
            algorithms=[ALGORITHM],  # never trust the algorithm in the token header
            audience=AUDIENCE,
            issuer=ISSUER,
            options={"require": ["sub", "sid", "exp", "iat", "iss", "aud"]},
        )
        return uuid.UUID(claims["sub"]), uuid.UUID(claims["sid"])
    except (jwt.InvalidTokenError, ValueError, TypeError):
        return None


def new_refresh_token() -> str:
    return secrets.token_urlsafe(48)


def hash_refresh_token(token: str) -> str:
    # A fast hash is fine here: the token is 384 random bits, not a password.
    return hashlib.sha256(token.encode()).hexdigest()
