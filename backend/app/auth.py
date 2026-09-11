from __future__ import annotations

import hashlib
import hmac
import secrets
import threading
import time
from collections import OrderedDict
from datetime import date, datetime, timedelta, timezone

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError
from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from redis import Redis
from redis.exceptions import RedisError
from sqlalchemy import select
from sqlalchemy.orm import Session

from .config import settings
from .database import get_db
from .models import Event, RefreshSession, User, UserRole, utcnow

bearer = HTTPBearer(auto_error=False)
password_hasher = PasswordHasher(time_cost=3, memory_cost=65536, parallelism=4)
MAX_PASSWORD_LENGTH = 1024
_rate_limit_lock = threading.Lock()
_rate_limit_fallback: OrderedDict[str, tuple[int, float]] = OrderedDict()
_MAX_FALLBACK_KEYS = 10_000


def hash_password(password: str) -> str:
    if not 10 <= len(password) <= MAX_PASSWORD_LENGTH:
        raise ValueError("Password must contain between 10 and 1024 characters")
    return password_hasher.hash(password)


def verify_password(password: str, encoded: str | None) -> bool:
    if not encoded or len(password) > MAX_PASSWORD_LENGTH:
        return False
    if encoded.startswith("$argon2id$"):
        try:
            return password_hasher.verify(encoded, password)
        except (VerificationError, InvalidHashError):
            return False
    # Existing scrypt hashes remain valid and are upgraded after a successful login.
    try:
        import base64

        _, n, r, p, salt, digest = encoded.split("$", 5)
        candidate = hashlib.scrypt(
            password.encode(),
            salt=base64.b64decode(salt),
            n=int(n),
            r=int(r),
            p=int(p),
            dklen=64,
        )
        return hmac.compare_digest(candidate, base64.b64decode(digest))
    except (ValueError, TypeError):
        return False


def access_token(user: User, session_id: str | None = None) -> dict:
    now = datetime.now(timezone.utc)
    expires = now + timedelta(minutes=settings.access_token_minutes)
    token = jwt.encode(
        {
            "sub": user.id,
            "role": user.role.value,
            "organization_id": user.organization_id,
            "session_id": session_id,
            "iat": now,
            "exp": expires,
            "iss": settings.jwt_issuer,
            "aud": settings.jwt_audience,
            "jti": secrets.token_hex(12),
        },
        settings.jwt_secret,
        algorithm="HS256",
    )
    return {
        "token": token,
        "access_token": token,
        "expiresAt": expires.isoformat(),
        "expires_in": settings.access_token_minutes * 60,
    }


def create_refresh_session(db: Session, user: User, request: Request) -> tuple[str, RefreshSession]:
    raw_token, token_hash = new_opaque_token()
    session = RefreshSession(
        user_id=user.id,
        refresh_token_hash=token_hash,
        user_agent=request.headers.get("user-agent"),
        ip_address=request.client.host if request.client else None,
        expires_at=utcnow() + timedelta(days=settings.refresh_token_days),
    )
    db.add(session)
    db.flush()
    return raw_token, session


def rotate_refresh_session(db: Session, raw_token: str, request: Request) -> tuple[User, str, RefreshSession]:
    session = db.scalar(
        select(RefreshSession).where(RefreshSession.refresh_token_hash == hash_token(raw_token)).with_for_update()
    )
    now = utcnow()
    if not session or session.revoked_at or session.expires_at <= now:
        raise HTTPException(status_code=401, detail="Refresh session is invalid or expired")
    user = db.get(User, session.user_id)
    if not user or user.status != "active":
        raise HTTPException(status_code=401, detail="Account is not active")
    if not organization_access_active(user.organization):
        raise HTTPException(status_code=401, detail="Organization access is suspended or expired")
    session.revoked_at = now
    session.last_used_at = now
    next_token, next_session = create_refresh_session(db, user, request)
    return user, next_token, next_session


def token_pair(user: User, session_id: str | None = None) -> dict:
    """Compatibility alias used by the original API."""
    return access_token(user, session_id)


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def new_opaque_token() -> tuple[str, str]:
    token = secrets.token_urlsafe(32)
    return token, hash_token(token)


def current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer),
    db: Session = Depends(get_db),
) -> User:
    if not credentials:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Authentication required")
    try:
        payload = jwt.decode(
            credentials.credentials,
            settings.jwt_secret,
            algorithms=["HS256"],
            issuer=settings.jwt_issuer,
            audience=settings.jwt_audience,
            options={"require": ["sub", "iat", "exp", "iss", "aud"]},
        )
    except jwt.PyJWTError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired session",
        ) from exc
    user = db.get(User, payload.get("sub"))
    if not user or user.status != "active":
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Account is not active")
    if not organization_access_active(user.organization):
        raise HTTPException(status_code=403, detail="Organization access is suspended or expired")
    session_id = payload.get("session_id")
    if session_id:
        session = db.get(RefreshSession, session_id)
        if not session or session.user_id != user.id or session.revoked_at or session.expires_at <= utcnow():
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Session has been revoked",
            )
    return user


def organization_access_active(organization) -> bool:
    return organization is None or (
        organization.status == "active" and (not organization.expires_at or organization.expires_at >= date.today())
    )


def event_public_access_active(event: Event) -> bool:
    """Revoke public links immediately when their tenant or retained event closes."""
    return (
        event.status.upper() not in {"DELETION_PENDING", "DELETED", "EXPIRED", "ARCHIVED"}
        and event.expires_at >= date.today()
        and organization_access_active(event.organization)
    )


def require_super_admin(user: User = Depends(current_user)) -> User:
    if user.role != UserRole.SUPER_ADMIN:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Super Admin permission required",
        )
    return user


def require_collaborator(user: User = Depends(current_user)) -> User:
    if user.role != UserRole.COLLABORATOR:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Collaborator permission required",
        )
    return user


def require_org_admin(user: User = Depends(current_user)) -> User:
    if user.role != UserRole.ORG_ADMIN or not user.organization_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Organization Admin permission required",
        )
    if (
        not user.organization
        or user.organization.status != "active"
        or (user.organization.expires_at and user.organization.expires_at < date.today())
    ):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Organization is suspended or expired",
        )
    return user


def require_org_member(user: User = Depends(current_user)) -> User:
    if user.role not in {UserRole.ORG_ADMIN, UserRole.STAFF} or not user.organization_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Organization membership required",
        )
    if (
        not user.organization
        or user.organization.status != "active"
        or (user.organization.expires_at and user.organization.expires_at < date.today())
    ):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Organization is suspended or expired",
        )
    return user


def _check_rate_limit(key: str, limit: int, window_seconds: int) -> None:
    allowed = True
    try:
        with Redis.from_url(
            settings.redis_url, decode_responses=True, socket_connect_timeout=1, socket_timeout=1
        ) as redis:
            # Increment and expiry must be atomic, including if a worker exits.
            attempts = redis.eval(
                "local n = redis.call('INCR', KEYS[1]); "
                "if n == 1 then redis.call('EXPIRE', KEYS[1], ARGV[1]); end; return n",
                1,
                key,
                window_seconds,
            )
            allowed = attempts <= limit
    except RedisError:
        # Keep a bounded per-process fallback during cache outages. The shared
        # Redis counter remains authoritative when multiple workers are healthy.
        now = time.monotonic()
        with _rate_limit_lock:
            for expired_key in [k for k, (_, expires) in _rate_limit_fallback.items() if expires <= now]:
                del _rate_limit_fallback[expired_key]
            previous = _rate_limit_fallback.get(key)
            if previous is None and len(_rate_limit_fallback) >= _MAX_FALLBACK_KEYS:
                allowed = False
            else:
                attempts, expires = previous or (0, now + window_seconds)
                _rate_limit_fallback[key] = (attempts + 1, expires)
                allowed = attempts < limit
    if not allowed:
        raise HTTPException(
            status_code=429,
            detail="Too many requests. Try again later.",
            headers={"Retry-After": str(window_seconds)},
        )


def check_login_rate_limit(request: Request, email: str) -> None:
    client = request.client.host if request.client else "unknown"
    identity_hash = hashlib.sha256(email.strip().lower().encode()).hexdigest()[:20]
    _check_rate_limit(f"fdx:login:client:{client}", 50, 60)
    _check_rate_limit(f"fdx:login:account:{identity_hash}", 10, 60)


def check_public_rate_limit(request: Request, scope: str, identity: str, limit: int, window_seconds: int = 60) -> None:
    """Bound anonymous token workflows without putting their durable state in Redis."""
    client = request.client.host if request.client else "unknown"
    identity_hash = hashlib.sha256(identity.encode()).hexdigest()[:20]
    key = f"fdx:rate:{scope}:{client}:{identity_hash}"
    _check_rate_limit(f"fdx:rate:{scope}:client:{client}", max(60, limit * 10), window_seconds)
    _check_rate_limit(key, limit, window_seconds)


def find_user_by_email(db: Session, email: str) -> User | None:
    return db.scalar(select(User).where(User.email == email.strip().lower()))
