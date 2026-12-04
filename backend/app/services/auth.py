"""Password hashing, bootstrap provisioning, and revocable access sessions."""

import hashlib
import logging
import re
import secrets
from datetime import datetime, timedelta, timezone
from uuid import UUID

from argon2 import PasswordHasher
from argon2.exceptions import VerificationError, VerifyMismatchError
from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from app.models.entities import AuthSession, User
from app.models.enums import UserRole

logger = logging.getLogger(__name__)
_password_hasher = PasswordHasher()
_dummy_password_hash = _password_hasher.hash(secrets.token_urlsafe(32))


def hash_password(password: str) -> str:
    return _password_hasher.hash(password)


def verify_password(password: str, password_hash: str) -> bool:
    try:
        return _password_hasher.verify(password_hash, password)
    except (VerificationError, VerifyMismatchError):
        return False


def authenticate_user(session: Session, email: str, password: str) -> User | None:
    user = session.scalar(select(User).where(User.email == email.casefold().strip()))
    password_hash = user.password_hash if user is not None else _dummy_password_hash
    password_matches = verify_password(password, password_hash)
    if user is None or not user.is_active or not password_matches:
        return None
    if _password_hasher.check_needs_rehash(user.password_hash):
        user.password_hash = hash_password(password)
        session.commit()
    return user


def create_access_session(
    session: Session,
    user_id: UUID,
    ttl_hours: int,
) -> tuple[str, datetime]:
    token = secrets.token_urlsafe(32)
    expires_at = datetime.now(timezone.utc) + timedelta(hours=ttl_hours)
    session.add(
        AuthSession(
            user_id=user_id,
            token_hash=hashlib.sha256(token.encode("utf-8")).hexdigest(),
            expires_at=expires_at,
        )
    )
    session.commit()
    return token, expires_at


def token_digest(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def bootstrap_admin(
    session_factory: sessionmaker[Session],
    email: str | None,
    password: str | None,
) -> None:
    if (email is None) != (password is None):
        raise RuntimeError(
            "Set both BOOTSTRAP_ADMIN_EMAIL and BOOTSTRAP_ADMIN_PASSWORD, or neither."
        )
    if email is None or password is None:
        logger.warning(
            "No bootstrap admin configured; protected API routes require an admin "
            "account provisioned through a secure deployment process."
        )
        return
    normalized_email = email.casefold().strip()
    if len(password) < 12:
        raise RuntimeError("The bootstrap admin password must be at least 12 characters.")
    if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", normalized_email):
        raise RuntimeError("BOOTSTRAP_ADMIN_EMAIL must be a valid email address.")
    with session_factory() as session:
        user_count = session.scalar(select(func.count()).select_from(User)) or 0
        if user_count:
            return
        session.add(
            User(
                email=normalized_email,
                password_hash=hash_password(password),
                role=UserRole.ADMIN,
                is_active=True,
            )
        )
        session.commit()
        logger.info("Bootstrapped the initial LexForge administrator account.")


def revoke_user_sessions(session: Session, user_id: UUID) -> None:
    now = datetime.now(timezone.utc)
    active_sessions = session.scalars(
        select(AuthSession).where(
            AuthSession.user_id == user_id,
            AuthSession.revoked_at.is_(None),
        )
    ).all()
    for auth_session in active_sessions:
        auth_session.revoked_at = now
