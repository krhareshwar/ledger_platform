"""Registration, login, refresh-token rotation and logout."""

import logging
import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy.ext.asyncio import AsyncSession

from app.core import security
from app.core.config import get_settings
from app.core.exceptions import (
    DuplicateEmailError,
    InvalidCredentialsError,
    InvalidRefreshTokenError,
)
from app.db.session import read_only
from app.domain.principal import Principal
from app.models.refresh_token import RefreshToken
from app.models.user import User
from app.repositories.audit_repository import AuditRepository
from app.repositories.token_repository import TokenRepository
from app.repositories.user_repository import UserRepository
from app.schemas.auth import Credentials, TokenResponse

logger = logging.getLogger(__name__)

# Verified when the email is unknown, so both failures take similar time.
_dummy_hash: str | None = None


async def _get_dummy_hash() -> str:
    global _dummy_hash
    if _dummy_hash is None:
        _dummy_hash = await security.hash_password(uuid.uuid4().hex)
    return _dummy_hash


class AuthService:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session
        self._users = UserRepository(session)
        self._tokens = TokenRepository(session)
        self._audit = AuditRepository(session)

    async def register(self, data: Credentials) -> User:
        # Hash before the transaction so no connection is held while hashing.
        password_hash = await security.hash_password(data.password.get_secret_value())
        async with self._session.begin():
            user = await self._users.insert_if_new(data.email, password_hash)
            if user is None:
                raise DuplicateEmailError
            self._audit.record("user.registered", user.id)
        return user

    async def login(self, data: Credentials) -> TokenResponse:
        async with read_only(self._session):
            user = await self._users.get_by_email(data.email)
        password = data.password.get_secret_value()
        stored = user.password_hash if user else await _get_dummy_hash()
        valid = await security.verify_password(stored, password)

        if user is None or not valid or not user.is_active:
            async with self._session.begin():
                self._audit.record("auth.login_failed", user.id if user else None)
            raise InvalidCredentialsError

        new_hash = None
        if security.needs_rehash(user.password_hash):
            new_hash = await security.hash_password(password)

        lifetime = timedelta(days=get_settings().refresh_token_days)
        async with self._session.begin():
            if new_hash:
                user.password_hash = new_hash
            pair = self._issue(user.id, uuid.uuid4(), datetime.now(UTC) + lifetime)
            self._audit.record("auth.login_succeeded", user.id)
        return pair

    async def refresh(self, raw_token: str) -> TokenResponse:
        """Each refresh token works once. Reusing one revokes the whole session."""
        token_hash = security.hash_refresh_token(raw_token)
        pair = None
        async with self._session.begin():
            token = await self._tokens.get_by_hash(token_hash)
            if token:
                user = await self._users.lock(token.user_id)
                # Read again: another request may have used it while we waited.
                token = await self._tokens.get_by_hash(token_hash)
                now = datetime.now(UTC)
                if token.revoked_at:
                    await self._tokens.revoke_family(token.family_id, now)
                    self._audit.record("auth.refresh_reused", token.user_id)
                elif token.expires_at > now and user.is_active:
                    token.revoked_at = now
                    # The session keeps its original absolute expiry.
                    pair = self._issue(user.id, token.family_id, token.expires_at)
        # Raise only after commit, so the family revocation is not rolled back.
        if pair is None:
            raise InvalidRefreshTokenError
        return pair

    async def logout(self, raw_token: str) -> None:
        async with self._session.begin():
            token = await self._tokens.get_by_hash(
                security.hash_refresh_token(raw_token)
            )
            if token:
                await self._users.lock(token.user_id)
                await self._tokens.revoke_family(token.family_id, datetime.now(UTC))
                self._audit.record("auth.logout", token.user_id)

    async def authenticate(self, access_token: str) -> Principal | None:
        claims = security.decode_access_token(access_token)
        if claims is None:
            logger.info(
                "authentication_rejected",
                extra={"reason": "invalid_or_expired_token"},
            )
            return None
        user_id, session_id = claims
        async with read_only(self._session):
            role = await self._tokens.active_role(
                user_id, session_id, datetime.now(UTC)
            )
        if role is None:
            logger.info(
                "authentication_rejected",
                extra={"reason": "session_revoked_or_user_inactive"},
            )
            return None
        return Principal(user_id, role, session_id)

    async def get_user(self, user_id: uuid.UUID) -> User | None:
        async with read_only(self._session):
            return await self._users.get_by_id(user_id)

    def _issue(
        self, user_id: uuid.UUID, family_id: uuid.UUID, expires_at: datetime
    ) -> TokenResponse:
        raw = security.new_refresh_token()
        self._tokens.add(
            RefreshToken(
                user_id=user_id,
                family_id=family_id,
                token_hash=security.hash_refresh_token(raw),
                expires_at=expires_at,
            )
        )
        return TokenResponse(
            access_token=security.create_access_token(user_id, family_id),
            refresh_token=raw,
            expires_in=get_settings().access_token_minutes * 60,
        )
