from __future__ import annotations

import hashlib
import html
import io
import json
import logging
import mimetypes
import secrets
import tempfile
import threading
import time
import uuid
import zipfile
from contextlib import asynccontextmanager
from datetime import date, timedelta
from pathlib import Path, PurePosixPath
from typing import Literal

from fastapi import Depends, FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, Response, StreamingResponse
from PIL import Image, ImageOps
from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator, model_validator
from sqlalchemy import delete, func, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, joinedload
from starlette.background import BackgroundTask

from .auth import (
    check_login_rate_limit,
    check_public_rate_limit,
    create_refresh_session,
    current_user,
    event_public_access_active,
    find_user_by_email,
    hash_password,
    hash_token,
    new_opaque_token,
    require_collaborator,
    require_org_admin,
    require_org_member,
    require_super_admin,
    token_pair,
    verify_password,
)
from .config import settings
from .database import Base, SessionLocal, engine, get_db
from .face_index import unique_face_stats
from .integrations import (
    cache_delete,
    content_disposition,
    dependency_health,
    dispatch_email,
    publish_job,
    queue_email,
    storage,
)
from .models import (
    AuditLog,
    Delivery,
    EmailOutbox,
    Event,
    FaceDetection,
    FaceEnrollment,
    FaceMatch,
    ModelRegistry,
    Organization,
    OrganizationType,
    Participant,
    ParticipantEnrollmentToken,
    Photo,
    ProcessingJob,
    StorageReservation,
    UniqueFace,
    User,
    UserInvitation,
    UserRole,
    utcnow,
)
from .serializers import (
    event_json,
    events_json,
    iso,
    organization_json,
    organizations_json,
    participant_json,
    participants_json,
    user_json,
)

GB = 1024**3
METRICS_LOCK = threading.Lock()
REQUEST_METRICS = {
    "requests": 0,
    "latency_seconds": 0.0,
    "responses_4xx": 0,
    "responses_5xx": 0,
    "rate_limited": 0,
    "auth_failures": 0,
}
# Reuse Uvicorn's configured service logger so JSON request records are emitted
# consistently in containers without installing a second handler.
logger = logging.getLogger("uvicorn.error")


class LoginInput(BaseModel):
    email: EmailStr
    password: str = Field(max_length=1024)


class PasswordInput(BaseModel):
    password: str = Field(min_length=10, max_length=1024)


class OrganizationInput(BaseModel):
    name: str = Field(min_length=2, max_length=180)
    type: OrganizationType
    contactName: str = ""
    contactEmail: EmailStr
    phone: str = ""
    storageLimitGB: float = Field(default=100, gt=0)
    retentionDays: int = Field(default=90, ge=1, le=3650)
    expiry: date | None = None


class OrganizationPatch(BaseModel):
    status: str | None = None
    storageLimitGB: float | None = Field(default=None, gt=0)
    retentionDays: int | None = Field(default=None, ge=1, le=3650)
    expiry: date | None = None
    contactName: str | None = None
    contactEmail: EmailStr | None = None
    phone: str | None = None


class UserInviteInput(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    email: EmailStr
    role: Literal["org_admin", "collaborator"] = "org_admin"
    organizationId: str | None = None


class StaffInviteInput(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    email: EmailStr


class EventInput(BaseModel):
    name: str = Field(min_length=2, max_length=180)
    description: str = ""
    date: date
    location: str = ""
    retentionDays: int | None = Field(default=None, ge=1, le=3650)
    expiresAt: date | None = None


class CollaboratorOrganizationInput(BaseModel):
    name: str = Field(min_length=2, max_length=180)
    type: OrganizationType
    contactName: str = ""
    contactEmail: EmailStr
    phone: str = ""


class CollaboratorEventInput(BaseModel):
    organizationId: str
    name: str = Field(min_length=2, max_length=180)
    description: str = ""
    date: date
    location: str = ""


class MatchReviewInput(BaseModel):
    decision: str


class SettingsInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    contactName: str | None = None
    contactEmail: EmailStr | None = None
    phone: str | None = None
    privacyContactEmail: EmailStr | None = None
    participantPrivacyNotice: str | None = Field(default=None, max_length=2000)

    @field_validator("contactName", "contactEmail", "phone", "participantPrivacyNotice", mode="before")
    @classmethod
    def reject_null_values(cls, value):
        if value is None:
            raise ValueError("Value cannot be null")
        return value

    @field_validator("contactName")
    @classmethod
    def validate_contact_name(cls, value: str) -> str:
        value = value.strip()
        if len(value) > 120:
            raise ValueError("Primary contact must be at most 120 characters")
        return value

    @field_validator("phone")
    @classmethod
    def validate_phone(cls, value: str) -> str:
        value = value.strip()
        if len(value) > 40:
            raise ValueError("Support phone must be at most 40 characters")
        return value

    @field_validator("participantPrivacyNotice")
    @classmethod
    def normalize_privacy_notice(cls, value: str) -> str:
        return value.strip()

    @model_validator(mode="after")
    def require_change(self):
        if not self.model_fields_set:
            raise ValueError("At least one setting is required")
        return self


def audit(
    db: Session,
    user: User | None,
    action: str,
    details: str,
    level: str = "info",
    organization_id: str | None = None,
) -> None:
    db.add(
        AuditLog(
            organization_id=organization_id if organization_id is not None else user.organization_id if user else None,
            actor_user_id=user.id if user else None,
            actor=user.email if user else "system",
            action=action,
            details=details,
            level=level,
        )
    )


def bootstrap() -> None:
    # Production schema changes run through Alembic before startup.
    if settings.environment != "production":
        Base.metadata.create_all(engine)
    with SessionLocal() as db:
        if db.bind and db.bind.dialect.name == "postgresql":
            db.execute(text("SELECT pg_advisory_xact_lock(734298517)"))
        existing = find_user_by_email(db, settings.super_admin_email)
        if not existing:
            db.add(
                User(
                    name="FDX Super Admin",
                    email=settings.super_admin_email.lower(),
                    password_hash=hash_password(settings.super_admin_password),
                    role=UserRole.SUPER_ADMIN,
                    status="active",
                )
            )
            db.add(
                AuditLog(
                    actor="system",
                    action="Platform initialized",
                    details="Initial Super Admin account created",
                    level="info",
                )
            )
            db.flush()
        active_registry = db.scalar(
            select(ModelRegistry).where(
                ModelRegistry.active.is_(True),
                ModelRegistry.detector_version == settings.detector_model_version,
                ModelRegistry.detector_sha256 == settings.detector_model_sha256,
                ModelRegistry.embedder_version == settings.embedder_model_version,
                ModelRegistry.embedder_sha256 == settings.embedder_model_sha256,
                ModelRegistry.threshold_profile_version == settings.threshold_profile_version,
            )
        )
        if not active_registry:
            for registry in db.scalars(select(ModelRegistry).where(ModelRegistry.active.is_(True))).all():
                registry.active = False
            db.add(
                ModelRegistry(
                    detector_name="retinaface-r50",
                    detector_version=settings.detector_model_version,
                    detector_sha256=settings.detector_model_sha256,
                    embedder_name="adaface-ir101-ms1mv2",
                    embedder_version=settings.embedder_model_version,
                    embedder_sha256=settings.embedder_model_sha256,
                    embedding_dimension=512,
                    metric="cosine",
                    threshold_profile_version=settings.threshold_profile_version,
                    active=True,
                )
            )
        db.commit()


@asynccontextmanager
async def lifespan(_: FastAPI):
    bootstrap()
    yield


app = FastAPI(title="FDX Platform API", version="1.0.0", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        settings.frontend_url,
        *(["http://127.0.0.1:5173", "http://localhost:5173"] if settings.environment != "production" else []),
    ],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.middleware("http")
async def request_context(request: Request, call_next):
    request.state.request_id = request.headers.get("X-Request-ID") or str(uuid.uuid4())
    request.state.correlation_id = request.headers.get("X-Correlation-ID") or request.state.request_id
    started = time.perf_counter()
    response = await call_next(request)
    elapsed = time.perf_counter() - started
    with METRICS_LOCK:
        REQUEST_METRICS["requests"] += 1
        REQUEST_METRICS["latency_seconds"] += elapsed
        if 400 <= response.status_code < 500:
            REQUEST_METRICS["responses_4xx"] += 1
        if response.status_code >= 500:
            REQUEST_METRICS["responses_5xx"] += 1
        if response.status_code == 429:
            REQUEST_METRICS["rate_limited"] += 1
        if response.status_code == 401 and request.url.path.startswith("/api"):
            REQUEST_METRICS["auth_failures"] += 1
    route = request.scope.get("route")
    logger.info(
        json.dumps(
            {
                "timestamp": utcnow().isoformat(),
                "level": "INFO",
                "service": "fdx-api",
                "request_id": request.state.request_id,
                "correlation_id": request.state.correlation_id,
                "method": request.method,
                "path": getattr(route, "path", "/redacted"),
                "status": response.status_code,
                "duration_ms": round(elapsed * 1000, 2),
            },
            separators=(",", ":"),
        )
    )
    response.headers["X-Request-ID"] = request.state.request_id
    response.headers["X-Correlation-ID"] = request.state.correlation_id
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "no-referrer"
    if request.url.path.startswith("/api") and "Cache-Control" not in response.headers:
        response.headers["Cache-Control"] = "private, no-store"
    response.headers["Permissions-Policy"] = "camera=(self)"
    response.headers["Content-Security-Policy"] = (
        "default-src 'self'; img-src 'self' data: blob: https:; connect-src 'self' https:; style-src 'self' 'unsafe-inline'; script-src 'self'; frame-ancestors 'none'"
    )
    response.headers["X-Response-Time-Ms"] = f"{elapsed * 1000:.2f}"
    if settings.environment == "production":
        response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
    return response


@app.exception_handler(HTTPException)
async def http_error(request: Request, exc: HTTPException):
    if not request.url.path.startswith("/api/v2"):
        return JSONResponse(
            status_code=exc.status_code,
            content={"detail": exc.detail},
            headers=exc.headers,
        )
    code = {
        400: "BAD_REQUEST",
        401: "AUTHENTICATION_REQUIRED",
        403: "FORBIDDEN",
        404: "RESOURCE_NOT_FOUND",
        409: "STATE_CONFLICT",
        413: "UPLOAD_TOO_LARGE",
        422: "VALIDATION_ERROR",
        429: "RATE_LIMITED",
        503: "DEPENDENCY_UNAVAILABLE",
    }.get(exc.status_code, "REQUEST_FAILED")
    return JSONResponse(
        status_code=exc.status_code,
        content={
            "error": {"code": code, "message": str(exc.detail), "details": {}},
            "meta": {"request_id": request.state.request_id},
        },
        headers=exc.headers,
    )


@app.exception_handler(RequestValidationError)
async def validation_error(request: Request, exc: RequestValidationError):
    # Pydantic includes raw input in errors, including passwords and link tokens.
    errors = [{key: value for key, value in item.items() if key in {"type", "loc", "msg"}} for item in exc.errors()]
    if not request.url.path.startswith("/api/v2"):
        return JSONResponse(status_code=422, content={"detail": errors})
    return JSONResponse(
        status_code=422,
        content={
            "error": {
                "code": "VALIDATION_ERROR",
                "message": "Request validation failed.",
                "details": {"errors": errors},
            },
            "meta": {"request_id": request.state.request_id},
        },
    )


@app.exception_handler(Exception)
async def unexpected_error(request: Request, exc: Exception):
    logger.exception("Unhandled API error", exc_info=exc)
    if not request.url.path.startswith("/api/v2"):
        return JSONResponse(status_code=500, content={"detail": "Internal server error"})
    return JSONResponse(
        status_code=500,
        content={
            "error": {
                "code": "INTERNAL_ERROR",
                "message": "The request could not be completed.",
                "details": {},
            },
            "meta": {"request_id": request.state.request_id},
        },
    )


@app.get("/health")
@app.get("/api/health")
def health(db: Session = Depends(get_db)):
    db.execute(text("SELECT 1"))
    services = [
        {
            "name": "API Gateway",
            "detail": "NGINX routing and rate limits",
            "status": "healthy",
        },
        {
            "name": "FastAPI",
            "detail": "Application service available",
            "status": "healthy",
        },
        {
            "name": "PostgreSQL",
            "detail": "Primary database connected",
            "status": "healthy",
        },
        *dependency_health(),
    ]
    return {
        "status": "healthy" if all(item["status"] == "healthy" for item in services) else "degraded",
        "services": services,
    }


@app.get("/health/live")
def health_live():
    return {"status": "alive"}


@app.get("/health/ready")
def health_ready(db: Session = Depends(get_db)):
    db.execute(text("SELECT 1"))
    return {"status": "ready"}


@app.get("/health/dependencies")
def health_dependencies(db: Session = Depends(get_db)):
    db.execute(text("SELECT 1"))
    services = [{"name": "PostgreSQL", "status": "healthy"}, *dependency_health()]
    return {
        "status": "healthy" if all(item["status"] == "healthy" for item in services) else "degraded",
        "services": services,
    }


@app.get("/metrics", include_in_schema=False)
def metrics():
    """Small dependency-free Prometheus surface for API-level service metrics."""
    with METRICS_LOCK:
        snapshot = dict(REQUEST_METRICS)
    values = {
        "fdx_api_requests_total": snapshot["requests"],
        "fdx_api_request_duration_seconds_sum": snapshot["latency_seconds"],
        "fdx_api_responses_4xx_total": snapshot["responses_4xx"],
        "fdx_api_responses_5xx_total": snapshot["responses_5xx"],
        "fdx_api_rate_limited_total": snapshot["rate_limited"],
        "fdx_api_auth_failures_total": snapshot["auth_failures"],
    }
    body = "\n".join(f"# TYPE {name} counter\n{name} {value}" for name, value in values.items()) + "\n"
    return Response(content=body, media_type="text/plain; version=0.0.4")


@app.post("/api/auth/login")
def login(payload: LoginInput, request: Request, response: Response, db: Session = Depends(get_db)):
    email = str(payload.email).lower()
    check_login_rate_limit(request, email)
    user = find_user_by_email(db, email)
    if not user or not verify_password(payload.password, user.password_hash):
        raise HTTPException(status_code=401, detail="Invalid email or password")
    if user.status != "active":
        raise HTTPException(status_code=403, detail="Account is not active")
    if user.organization and (
        user.organization.status != "active"
        or (user.organization.expires_at and user.organization.expires_at < date.today())
    ):
        raise HTTPException(status_code=403, detail="Organization access is suspended or expired")
    user.last_active_at = utcnow()
    audit(db, user, "Signed in", "JWT session issued")
    raw_refresh, session = create_refresh_session(db, user, request)
    result = token_pair(user, session.id)
    db.commit()
    from .v2 import set_refresh_cookie

    set_refresh_cookie(response, raw_refresh)
    return {**result, "user": user_json(user)}


@app.get("/api/auth/me")
def me(user: User = Depends(current_user)):
    return {"user": user_json(user)}


@app.post("/api/auth/invitations/{token}")
def accept_invitation(
    token: str, payload: PasswordInput, response: Response, request: Request, db: Session = Depends(get_db)
):
    from .v2 import accept_invitation as accept_v2_invitation

    result = accept_v2_invitation(token, payload, response, request, db)["data"]
    user = db.get(User, result["user"]["id"])
    return {**result, "token": result["access_token"], "user": user_json(user)}


@app.get("/api/admin/organizations")
def list_organizations(_: User = Depends(require_super_admin), db: Session = Depends(get_db)):
    return {
        "items": organizations_json(
            db, list(db.scalars(select(Organization).order_by(Organization.created_at.desc())).all())
        )
    }


@app.post("/api/admin/organizations", status_code=201)
def create_organization(
    payload: OrganizationInput,
    user: User = Depends(require_super_admin),
    db: Session = Depends(get_db),
):
    organization = Organization(
        name=payload.name.strip(),
        type=payload.type,
        contact_name=payload.contactName.strip(),
        contact_email=str(payload.contactEmail).lower(),
        phone=payload.phone.strip(),
        storage_limit_bytes=int(payload.storageLimitGB * GB),
        retention_days=payload.retentionDays,
        expires_at=payload.expiry,
        status="active",
    )
    db.add(organization)
    audit(
        db,
        user,
        "Organization created",
        f"{organization.name} ({organization.type.value})",
        organization_id=organization.id,
    )
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(status_code=409, detail="An organization with this name already exists") from exc
    return organization_json(db, organization)


@app.patch("/api/admin/organizations/{organization_id}")
def update_organization(
    organization_id: str,
    payload: OrganizationPatch,
    user: User = Depends(require_super_admin),
    db: Session = Depends(get_db),
):
    organization = db.get(Organization, organization_id)
    if not organization:
        raise HTTPException(status_code=404, detail="Organization not found")
    values = payload.model_dump(exclude_unset=True)
    mapping = {
        "contactName": "contact_name",
        "contactEmail": "contact_email",
        "retentionDays": "retention_days",
        "expiry": "expires_at",
        "storageLimitGB": "storage_limit_bytes",
    }
    for key, value in values.items():
        attribute = mapping.get(key, key)
        if key == "storageLimitGB":
            value = int(value * GB)
            if value < organization.storage_used_bytes:
                raise HTTPException(
                    status_code=422,
                    detail="Quota cannot be below current storage usage",
                )
        if key == "status" and value not in {"active", "suspended"}:
            raise HTTPException(status_code=422, detail="Status must be active or suspended")
        setattr(organization, attribute, value)
    audit(
        db,
        user,
        "Organization updated",
        f"{organization.name}: {', '.join(values)}",
        organization_id=organization.id,
    )
    db.commit()
    cache_delete("fdx:admin:dashboard", f"fdx:org:{organization.id}:dashboard")
    return organization_json(db, organization)


@app.get("/api/admin/users")
def list_users(_: User = Depends(require_super_admin), db: Session = Depends(get_db)):
    users = db.scalars(
        select(User)
        .where(User.role.in_([UserRole.COLLABORATOR, UserRole.ORG_ADMIN, UserRole.STAFF]))
        .order_by(User.created_at.desc())
    ).all()
    return {
        "items": [
            {
                **user_json(item),
                "organization": item.organization.name if item.organization else None,
            }
            for item in users
        ]
    }


@app.post("/api/admin/users", status_code=201)
def invite_user(
    payload: UserInviteInput,
    user: User = Depends(require_super_admin),
    db: Session = Depends(get_db),
):
    role = UserRole(payload.role)
    organization = None
    if role == UserRole.ORG_ADMIN:
        if not payload.organizationId:
            raise HTTPException(status_code=422, detail="Organization is required for an Organization Admin")
        organization = db.get(Organization, payload.organizationId)
        if not organization:
            raise HTTPException(status_code=404, detail="Organization not found")
    if find_user_by_email(db, str(payload.email)):
        raise HTTPException(status_code=409, detail="A user with this email already exists")
    raw_token, token_hash = new_opaque_token()
    invited = User(
        organization_id=organization.id if organization else None,
        name=payload.name.strip(),
        email=str(payload.email).lower(),
        role=role,
        status="invited",
        invite_token_hash=token_hash,
        invite_expires_at=utcnow() + timedelta(days=7),
    )
    db.add(invited)
    db.flush()
    db.add(
        UserInvitation(
            user_id=invited.id,
            token_hash=token_hash,
            expires_at=invited.invite_expires_at,
        )
    )
    invite_url = f"{settings.frontend_url}/accept-invite/{raw_token}"
    email = queue_email(
        db,
        organization.id if organization else None,
        invited.email,
        "You have been invited to FDX",
        (
            f"<p>Hello {html.escape(invited.name)},</p><p>You have been invited as a collaborator in FDX. "
            "You can create organizations and events without access to participant or photo data.</p>"
            f"<p><a href='{invite_url}'>Set your password</a></p><p>This link expires in 7 days.</p>"
            if role == UserRole.COLLABORATOR
            else f"<p>Hello {html.escape(invited.name)},</p><p>You have been invited to manage {html.escape(organization.name)} in FDX.</p><p><a href='{invite_url}'>Set your password</a></p><p>This link expires in 7 days.</p>"
        ),
    )
    dispatch_email(db, email)
    audit(
        db,
        user,
        "Collaborator invited" if role == UserRole.COLLABORATOR else "Organization Admin invited",
        f"{invited.email} → {organization.name}" if organization else invited.email,
        organization_id=organization.id if organization else None,
    )
    db.commit()
    response = {
        **user_json(invited),
        "organization": organization.name if organization else None,
    }
    if settings.environment == "development":
        response["developmentInviteUrl"] = invite_url
    return response


def collaborator_organization_json(organization: Organization) -> dict:
    return {
        "id": organization.id,
        "name": organization.name,
        "type": organization.type.value,
        "status": organization.status,
    }


def collaborator_event_json(event: Event) -> dict:
    return {
        "id": event.id,
        "organizationId": event.organization_id,
        "organization": event.organization.name,
        "name": event.name,
        "date": event.event_date.isoformat(),
        "location": event.location,
        "status": event.status,
        "createdAt": iso(event.created_at),
    }


@app.get("/api/collaborator/organizations")
def collaborator_organizations(
    _: User = Depends(require_collaborator),
    db: Session = Depends(get_db),
):
    organizations = db.scalars(
        select(Organization).where(Organization.status == "active").order_by(Organization.name)
    ).all()
    return {
        "items": [
            collaborator_organization_json(item)
            for item in organizations
            if not item.expires_at or item.expires_at >= date.today()
        ]
    }


@app.post("/api/collaborator/organizations", status_code=201)
def collaborator_create_organization(
    payload: CollaboratorOrganizationInput,
    user: User = Depends(require_collaborator),
    db: Session = Depends(get_db),
):
    organization = Organization(
        name=payload.name.strip(),
        type=payload.type,
        contact_name=payload.contactName.strip(),
        contact_email=str(payload.contactEmail).lower(),
        phone=payload.phone.strip(),
        storage_limit_bytes=100 * GB,
        retention_days=90,
        status="active",
    )
    db.add(organization)
    try:
        db.flush()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(status_code=409, detail="An organization with this name already exists") from exc
    audit(
        db,
        user,
        "Organization created by collaborator",
        organization.name,
        organization_id=organization.id,
    )
    db.commit()
    return collaborator_organization_json(organization)


@app.get("/api/collaborator/events")
def collaborator_events(
    user: User = Depends(require_collaborator),
    db: Session = Depends(get_db),
):
    events = db.scalars(select(Event).where(Event.created_by == user.id).order_by(Event.created_at.desc())).all()
    return {"items": [collaborator_event_json(item) for item in events]}


@app.post("/api/collaborator/events", status_code=201)
def collaborator_create_event(
    payload: CollaboratorEventInput,
    user: User = Depends(require_collaborator),
    db: Session = Depends(get_db),
):
    organization = db.get(Organization, payload.organizationId)
    if (
        not organization
        or organization.status != "active"
        or (organization.expires_at and organization.expires_at < date.today())
    ):
        raise HTTPException(status_code=404, detail="Active organization not found")
    event = Event(
        organization_id=organization.id,
        name=payload.name.strip(),
        description=payload.description.strip(),
        event_date=payload.date,
        location=payload.location.strip(),
        retention_days=organization.retention_days,
        expires_at=payload.date + timedelta(days=organization.retention_days),
        created_by=user.id,
        status="preparing",
    )
    db.add(event)
    try:
        db.flush()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(status_code=409, detail="This event already exists") from exc
    audit(
        db,
        user,
        "Event created by collaborator",
        event.name,
        organization_id=organization.id,
    )
    db.commit()
    return collaborator_event_json(event)


@app.get("/api/organization/team")
def organization_team(user: User = Depends(require_org_admin), db: Session = Depends(get_db)):
    members = db.scalars(
        select(User).where(User.organization_id == user.organization_id).order_by(User.created_at.desc())
    ).all()
    return {"items": [user_json(member) for member in members]}


@app.post("/api/organization/team", status_code=201)
def invite_staff(
    payload: StaffInviteInput,
    user: User = Depends(require_org_admin),
    db: Session = Depends(get_db),
):
    if find_user_by_email(db, str(payload.email)):
        raise HTTPException(status_code=409, detail="A user with this email already exists")
    raw_token, token_hash = new_opaque_token()
    invited = User(
        organization_id=user.organization_id,
        name=payload.name.strip(),
        email=str(payload.email).lower(),
        role=UserRole.STAFF,
        status="invited",
        invite_token_hash=token_hash,
        invite_expires_at=utcnow() + timedelta(days=7),
    )
    db.add(invited)
    db.flush()
    db.add(
        UserInvitation(
            user_id=invited.id,
            token_hash=token_hash,
            expires_at=invited.invite_expires_at,
        )
    )
    invite_url = f"{settings.frontend_url}/accept-invite/{raw_token}"
    email = queue_email(
        db,
        user.organization_id,
        invited.email,
        f"You have been invited to {user.organization.name} on FDX",
        f"<p>Hello {html.escape(invited.name)},</p><p>You have been invited as event operations staff for {html.escape(user.organization.name)}.</p><p><a href='{invite_url}'>Set your password</a></p><p>This link expires in 7 days.</p>",
    )
    dispatch_email(db, email)
    audit(db, user, "Staff invited", invited.email)
    db.commit()
    response = user_json(invited)
    if settings.environment == "development":
        response["developmentInviteUrl"] = invite_url
    return response


@app.get("/api/admin/dashboard")
def admin_dashboard(_: User = Depends(require_super_admin), db: Session = Depends(get_db)):
    organizations = db.scalars(select(Organization).order_by(Organization.storage_used_bytes.desc())).all()
    jobs = (
        db.scalar(
            select(func.count(ProcessingJob.id)).where(
                func.lower(ProcessingJob.status).in_(
                    ["queued", "processing", "retry_scheduled", "cancel_requested", "running"]
                )
            )
        )
        or 0
    )
    failed_jobs = (
        db.scalar(
            select(func.count(ProcessingJob.id)).where(
                func.lower(ProcessingJob.status).in_(["failed", "dead_lettered"])
            )
        )
        or 0
    )
    email_total = db.scalar(select(func.count(EmailOutbox.id)).where(EmailOutbox.sent_at.is_not(None))) or 0
    photo_total = db.scalar(select(func.count(Photo.id))) or 0
    services = health(db)["services"]
    return {
        "stats": {
            "organizations": len(organizations),
            "activeOrganizations": sum(
                item.status == "active" and (not item.expires_at or item.expires_at >= date.today())
                for item in organizations
            ),
            "organizationUsers": db.scalar(
                select(func.count(User.id)).where(
                    User.role.in_([UserRole.COLLABORATOR, UserRole.ORG_ADMIN, UserRole.STAFF])
                )
            )
            or 0,
            "events": db.scalar(select(func.count(Event.id))) or 0,
            "photos": photo_total,
            "storageUsedGB": round(sum(item.storage_used_bytes for item in organizations) / GB, 2),
            "storageLimitGB": round(sum(item.storage_limit_bytes for item in organizations) / GB, 2),
            "processingJobs": jobs,
            "failedJobs": failed_jobs,
            "emailsSent": email_total,
            "expiringData": db.scalar(
                select(func.count(Event.id)).where(
                    Event.expires_at <= date.today() + timedelta(days=30),
                    Event.expires_at >= date.today(),
                    func.upper(Event.status).notin_(["EXPIRED", "ARCHIVED", "DELETION_PENDING", "DELETED"]),
                )
            )
            or 0,
        },
        "organizations": organizations_json(db, organizations),
        "services": services,
        "logs": log_items(db, None),
    }


def log_items(db: Session, organization_id: str | None, limit: int = 200):
    statement = select(AuditLog).order_by(AuditLog.created_at.desc()).limit(limit)
    if organization_id:
        statement = statement.where(AuditLog.organization_id == organization_id)
    return [
        {
            "id": item.id,
            "timestamp": iso(item.created_at),
            "actor": item.actor,
            "action": item.action,
            "details": item.details,
            "level": item.level,
        }
        for item in db.scalars(statement).all()
    ]


@app.get("/api/admin/logs")
def admin_logs(_: User = Depends(require_super_admin), db: Session = Depends(get_db)):
    total = db.scalar(select(func.count(AuditLog.id))) or 0
    return {"items": log_items(db, None), "total": total, "hasMore": total > 200}


@app.get("/api/admin/system")
def admin_system(_: User = Depends(require_super_admin), db: Session = Depends(get_db)):
    service_result = health(db)
    queue_counts = {
        status: count
        for status, count in db.execute(
            select(ProcessingJob.status, func.count(ProcessingJob.id)).group_by(ProcessingJob.status)
        ).all()
    }
    recent_emails = db.scalars(select(EmailOutbox).order_by(EmailOutbox.created_at.desc()).limit(25)).all()
    return {
        "status": service_result["status"],
        "services": service_result["services"],
        "queues": queue_counts,
        "emails": {
            status: count
            for status, count in db.execute(
                select(EmailOutbox.status, func.count(EmailOutbox.id)).group_by(EmailOutbox.status)
            ).all()
        },
        "recentEmails": [email_json(item) for item in recent_emails],
    }


def email_json(item: EmailOutbox) -> dict:
    return {
        "id": item.id,
        "deliveryId": item.delivery_id,
        "recipient": item.recipient,
        "subject": item.subject,
        "status": item.status,
        "provider": item.provider,
        "providerId": item.provider_id,
        "attempts": item.attempts,
        "error": item.error,
        "createdAt": iso(item.created_at),
        "sentAt": iso(item.sent_at),
        "nextAttemptAt": iso(item.next_attempt_at),
    }


def retry_email_item(db: Session, item: EmailOutbox, user: User) -> dict:
    if item.delivery_id:
        from .workflow import queue_gallery_delivery, require_event_delivery_ready

        delivery = db.get(Delivery, item.delivery_id)
        if not delivery:
            raise HTTPException(status_code=404, detail="Gallery record not found")
        event = require_event_delivery_ready(db, delivery.event_id)
        event.delivery_approved_at = utcnow()
        queue_gallery_delivery(db, delivery, force=True)
        audit(db, user, "Gallery email retry queued", item.recipient)
        db.commit()
        return email_json(item)
    item.status = "queued"
    item.attempts = 0
    item.next_attempt_at = None
    dispatch_email(db, item)
    audit(db, user, "Email retried", f"{item.subject} → {item.recipient}")
    db.commit()
    return email_json(item)


@app.post("/api/admin/emails/{email_id}/retry")
def admin_retry_email(
    email_id: str,
    user: User = Depends(require_super_admin),
    db: Session = Depends(get_db),
):
    item = db.get(EmailOutbox, email_id)
    if not item:
        raise HTTPException(status_code=404, detail="Email record not found")
    return retry_email_item(db, item, user)


@app.get("/api/organization/emails")
def organization_emails(user: User = Depends(require_org_admin), db: Session = Depends(get_db)):
    items = db.scalars(
        select(EmailOutbox)
        .where(EmailOutbox.organization_id == user.organization_id)
        .order_by(EmailOutbox.created_at.desc())
        .limit(100)
    ).all()
    total = (
        db.scalar(select(func.count(EmailOutbox.id)).where(EmailOutbox.organization_id == user.organization_id)) or 0
    )
    return {"total": total, "hasMore": total > 100, "items": [email_json(item) for item in items]}


@app.post("/api/organization/emails/{email_id}/retry")
def organization_retry_email(
    email_id: str,
    user: User = Depends(require_org_admin),
    db: Session = Depends(get_db),
):
    item = db.scalar(
        select(EmailOutbox).where(
            EmailOutbox.id == email_id,
            EmailOutbox.organization_id == user.organization_id,
        )
    )
    if not item:
        raise HTTPException(status_code=404, detail="Email record not found")
    return retry_email_item(db, item, user)


def org_events(db: Session, organization_id: str) -> list[Event]:
    return db.scalars(
        select(Event).where(Event.organization_id == organization_id).order_by(Event.event_date.desc())
    ).all()


@app.get("/api/organization/events")
def list_events(user: User = Depends(require_org_member), db: Session = Depends(get_db)):
    return {"items": events_json(db, org_events(db, user.organization_id))}


@app.get("/api/organization/events/{event_id}")
def event_detail(
    event_id: str,
    user: User = Depends(require_org_member),
    db: Session = Depends(get_db),
):
    event = db.scalar(select(Event).where(Event.id == event_id, Event.organization_id == user.organization_id))
    if not event:
        raise HTTPException(status_code=404, detail="Event not found")
    result = event_json(db, event)
    result["participantsList"] = [
        participant_json(db, item)
        for item in db.scalars(
            select(Participant)
            .where(Participant.event_id == event.id)
            .order_by(Participant.created_at.desc())
            .limit(20)
        ).all()
    ]
    result["photosList"] = [
        {
            "id": item.id,
            "filename": item.filename,
            "status": item.processing_status,
            "thumbnailUrl": f"/api/media/{item.id}/thumbnail" if item.thumbnail_storage_key else None,
            "uploadedAt": iso(item.uploaded_at),
        }
        for item in db.scalars(
            select(Photo).where(Photo.event_id == event.id).order_by(Photo.uploaded_at.desc()).limit(20)
        ).all()
    ]
    result["matchCounts"] = {
        state: count
        for state, count in db.execute(
            select(FaceMatch.state, func.count(FaceMatch.id))
            .where(FaceMatch.event_id == event.id)
            .group_by(FaceMatch.state)
        ).all()
    }
    result["deliveryCounts"] = {
        status: count
        for status, count in db.execute(
            select(Delivery.status, func.count(Delivery.id))
            .where(Delivery.event_id == event.id)
            .group_by(Delivery.status)
        ).all()
    }
    return result


@app.post("/api/organization/events", status_code=201)
def create_event(
    payload: EventInput,
    user: User = Depends(require_org_admin),
    db: Session = Depends(get_db),
):
    retention = payload.retentionDays or user.organization.retention_days
    expires = payload.expiresAt or payload.date + timedelta(days=retention)
    if expires < payload.date:
        raise HTTPException(status_code=422, detail="Data expiry must be after the event date")
    event = Event(
        organization_id=user.organization_id,
        name=payload.name.strip(),
        description=payload.description.strip(),
        event_date=payload.date,
        location=payload.location.strip(),
        retention_days=retention,
        expires_at=expires,
        status="preparing",
    )
    db.add(event)
    audit(db, user, "Event created", event.name)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(status_code=409, detail="This event already exists") from exc
    return event_json(db, event)


@app.delete("/api/organization/events/{event_id}", status_code=204)
def delete_event(
    event_id: str,
    user: User = Depends(require_org_admin),
    db: Session = Depends(get_db),
):
    from .face_index import invalidate_event_exports
    from .models import StorageUsageLedger
    from .v2 import lock_participant_enrollment

    event = db.scalar(select(Event).where(Event.id == event_id, Event.organization_id == user.organization_id))
    if not event:
        raise HTTPException(status_code=404, detail="Event not found")
    participant_ids = db.scalars(
        select(Participant.id).where(Participant.event_id == event_id).order_by(Participant.id)
    ).all()
    for participant_id in participant_ids:
        lock_participant_enrollment(db, participant_id)
    event = db.scalar(select(Event).where(Event.id == event_id).with_for_update())
    if not event:
        raise HTTPException(status_code=404, detail="Event not found")
    organization = db.scalar(
        select(Organization)
        .where(Organization.id == user.organization_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    invalidate_event_exports(db, event.id)
    photos = db.scalars(select(Photo).where(Photo.event_id == event.id)).all()
    enrollments = db.scalars(select(FaceEnrollment).join(Participant).where(Participant.event_id == event.id)).all()
    pending_keys = db.scalars(
        select(ParticipantEnrollmentToken.pending_storage_key)
        .join(Participant)
        .where(Participant.event_id == event.id, ParticipantEnrollmentToken.pending_storage_key.is_not(None))
    ).all()
    released = sum(photo.size_bytes + photo.thumbnail_size_bytes for photo in photos) + sum(
        enrollment.size_bytes for enrollment in enrollments
    )
    for photo in photos:
        storage.delete(photo.storage_key)
        if photo.thumbnail_storage_key:
            storage.delete(photo.thumbnail_storage_key)
    for enrollment in enrollments:
        storage.delete(enrollment.storage_key)
    for key in set(pending_keys):
        storage.delete(key)
    event_name = event.name
    organization.storage_used_bytes = max(0, organization.storage_used_bytes - released)
    if released:
        db.add(
            StorageUsageLedger(organization_id=organization.id, event_id=event.id, operation="DELETE", bytes=-released)
        )
    db.flush()
    db.execute(delete(Event).where(Event.id == event.id))
    audit(
        db,
        user,
        "Event deleted",
        f"{event_name}: {len(photos)} photos and derived face data removed",
    )
    db.commit()
    return Response(status_code=204)


@app.get("/api/organization/participants")
def list_participants(
    eventId: str | None = None,
    user: User = Depends(require_org_member),
    db: Session = Depends(get_db),
):
    statement = (
        select(Participant)
        .where(Participant.organization_id == user.organization_id)
        .order_by(Participant.created_at.desc())
    )
    if eventId:
        statement = statement.where(Participant.event_id == eventId)
    return {"items": participants_json(db, list(db.scalars(statement.options(joinedload(Participant.event))).all()))}


def participant_rows(content: bytes, filename: str) -> tuple[list[dict], int]:
    from .participant_import import participant_values, read_participant_rows

    rows = read_participant_rows(content, filename)
    normalized = []
    for row in rows:
        name, email, errors = participant_values(row)
        if not errors:
            normalized.append({"name": name, "email": email})
    return normalized, len(rows)


@app.post("/api/organization/participants/import")
def import_participants(
    event_id: str = Form(...),
    file: UploadFile = File(...),
    user: User = Depends(require_org_member),
    db: Session = Depends(get_db),
):
    event = db.scalar(select(Event).where(Event.id == event_id, Event.organization_id == user.organization_id))
    if not event:
        raise HTTPException(status_code=404, detail="Event not found")
    content = file.file.read(10 * 1024**2 + 1)
    if len(content) > 10 * 1024**2:
        raise HTTPException(status_code=413, detail="Participant import exceeds the 10 MB maximum")
    rows, total_rows = participant_rows(content, file.filename or "participants.csv")
    existing = set(db.scalars(select(Participant.email).where(Participant.event_id == event.id)).all())
    imported = 0
    duplicates = 0
    development_links = []
    for row in rows:
        if row["email"] in existing:
            duplicates += 1
            continue
        raw_token, token_hash = new_opaque_token()
        participant = Participant(
            organization_id=user.organization_id,
            event_id=event.id,
            name=row["name"],
            email=row["email"],
            enrollment_token_hash=token_hash,
            enrollment_expires_at=utcnow() + timedelta(days=14),
        )
        db.add(participant)
        db.flush()
        db.add(
            ParticipantEnrollmentToken(
                participant_id=participant.id,
                token_hash=token_hash,
                expires_at=participant.enrollment_expires_at,
            )
        )
        enrollment_url = f"{settings.frontend_url}/enroll/{raw_token}"
        email_item = queue_email(
            db,
            user.organization_id,
            participant.email,
            f"Find your photos from {event.name}",
            f"<p>Photos from {html.escape(event.name)} are being processed.</p><p>Verify your face securely to find photographs containing you.</p><p><a href='{enrollment_url}'>Find My Photos</a></p>",
        )
        dispatch_email(db, email_item)
        if settings.environment == "development":
            development_links.append(enrollment_url)
        existing.add(row["email"])
        imported += 1
    audit(
        db,
        user,
        "Participants imported",
        f"{event.name}: {imported} imported, {duplicates} duplicates",
    )
    db.commit()
    return {
        "imported": imported,
        "duplicates": duplicates,
        "invalid": max(0, total_rows - len(rows)),
        "developmentEnrollmentUrls": development_links,
    }


SUPPORTED_IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp"}
MAX_ARCHIVE_FILES = 5_000
MAX_ARCHIVE_UNCOMPRESSED_BYTES = 2 * GB
MAX_IMAGE_BYTES = 100 * 1024 * 1024
Image.MAX_IMAGE_PIXELS = 100_000_000


def make_thumbnail(content: bytes) -> bytes:
    try:
        with Image.open(io.BytesIO(content)) as source:
            if source.width * source.height > settings.max_image_pixels:
                raise ValueError("image exceeds the configured pixel limit")
            source.verify()
        with Image.open(io.BytesIO(content)) as source:
            image = ImageOps.exif_transpose(source).convert("RGB")
            image.thumbnail((640, 640), Image.Resampling.LANCZOS)
            output = io.BytesIO()
            image.save(output, format="JPEG", quality=82, optimize=True)
            return output.getvalue()
    except (OSError, SyntaxError, Image.DecompressionBombError) as exc:
        raise ValueError("image data is corrupt or unsafe") from exc


def upload_candidates(files: list[UploadFile]):
    """Yield image name, bytes and media type from image files or safe ZIP batches."""
    for item in files:
        filename = item.filename or "photo.jpg"
        if filename.lower().endswith(".zip"):
            try:
                with zipfile.ZipFile(item.file) as archive:
                    members = [entry for entry in archive.infolist() if not entry.is_dir()]
                    if len(members) > MAX_ARCHIVE_FILES:
                        raise HTTPException(
                            status_code=413,
                            detail=f"ZIP archives may contain at most {MAX_ARCHIVE_FILES} files",
                        )
                    if sum(entry.file_size for entry in members) > MAX_ARCHIVE_UNCOMPRESSED_BYTES:
                        raise HTTPException(
                            status_code=413,
                            detail="ZIP archive expands beyond the 2 GB safety limit",
                        )
                    for entry in members:
                        suffix = PurePosixPath(entry.filename).suffix.lower()
                        if suffix not in SUPPORTED_IMAGE_EXTENSIONS:
                            continue
                        if entry.flag_bits & 0x1:
                            raise HTTPException(
                                status_code=422,
                                detail="Encrypted ZIP archives are not supported",
                            )
                        if entry.file_size > MAX_IMAGE_BYTES:
                            yield PurePosixPath(entry.filename).name, b"", ""
                            continue
                        with archive.open(entry) as source:
                            content = source.read(MAX_IMAGE_BYTES + 1)
                        if len(content) > MAX_IMAGE_BYTES:
                            yield PurePosixPath(entry.filename).name, b"", ""
                            continue
                        yield (
                            PurePosixPath(entry.filename).name,
                            content,
                            mimetypes.guess_type(entry.filename)[0] or "application/octet-stream",
                        )
            except zipfile.BadZipFile as exc:
                raise HTTPException(status_code=422, detail=f"{filename} is not a valid ZIP archive") from exc
            continue
        content = item.file.read(MAX_IMAGE_BYTES + 1)
        suffix = Path(filename).suffix.lower()
        if (
            len(content) <= MAX_IMAGE_BYTES
            and (item.content_type or "").startswith("image/")
            and suffix in SUPPORTED_IMAGE_EXTENSIONS
        ):
            yield (
                filename,
                content,
                item.content_type or mimetypes.guess_type(filename)[0] or "application/octet-stream",
            )
        else:
            yield filename, b"", ""


@app.post("/api/organization/photos", status_code=201)
def upload_photos(
    event_id: str = Form(...),
    files: list[UploadFile] = File(...),
    user: User = Depends(require_org_member),
    db: Session = Depends(get_db),
):
    event = db.scalar(
        select(Event).where(Event.id == event_id, Event.organization_id == user.organization_id).with_for_update()
    )
    if not event:
        raise HTTPException(status_code=404, detail="Event not found")
    if not event_public_access_active(event):
        raise HTTPException(status_code=409, detail="This event no longer accepts photo uploads")
    organization = db.scalar(
        select(Organization)
        .where(Organization.id == user.organization_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    reserved_bytes = (
        db.scalar(
            select(func.coalesce(func.sum(StorageReservation.bytes), 0)).where(
                StorageReservation.organization_id == user.organization_id,
                StorageReservation.status == "RESERVED",
                StorageReservation.expires_at > utcnow(),
            )
        )
        or 0
    )
    uploaded = []
    skipped = []
    total_added = 0
    jobs = []
    for filename, content, content_type in upload_candidates(files):
        if not content:
            skipped.append({"name": filename, "reason": "not a supported image"})
            continue
        try:
            thumbnail = make_thumbnail(content)
        except ValueError as exc:
            skipped.append({"name": filename, "reason": str(exc)})
            continue
        checksum = hashlib.sha256(content).hexdigest()
        if db.scalar(select(Photo).where(Photo.event_id == event.id, Photo.sha256 == checksum)):
            skipped.append({"name": filename, "reason": "duplicate"})
            continue
        object_bytes = len(content) + len(thumbnail)
        if (
            organization.storage_used_bytes + reserved_bytes + total_added + object_bytes
            > organization.storage_limit_bytes
        ):
            skipped.append({"name": filename, "reason": "storage quota would be exceeded"})
            continue
        photo_id = secrets.token_hex(16)
        safe_name = (
            "".join(character for character in filename if character.isalnum() or character in ".-_") or "photo.jpg"
        )
        key = f"organizations/{user.organization_id}/events/{event.id}/original/{photo_id}-{safe_name}"
        thumbnail_key = f"organizations/{user.organization_id}/events/{event.id}/thumbnails/{photo_id}.jpg"
        try:
            storage.put(key, content, content_type)
            storage.put(thumbnail_key, thumbnail, "image/jpeg")
        except Exception as exc:
            storage.delete(key)
            storage.delete(thumbnail_key)
            raise HTTPException(status_code=502, detail=f"Object storage failed for {safe_name}") from exc
        photo = Photo(
            id=photo_id,
            organization_id=user.organization_id,
            event_id=event.id,
            filename=safe_name,
            storage_key=key,
            thumbnail_storage_key=thumbnail_key,
            content_type=content_type,
            size_bytes=len(content),
            thumbnail_size_bytes=len(thumbnail),
            sha256=checksum,
            processing_status="queued",
        )
        job = ProcessingJob(
            organization_id=user.organization_id,
            event_id=event.id,
            photo_id=photo.id,
            job_type="face_pipeline",
            status="queued",
        )
        db.add_all([photo, job])
        db.flush()
        uploaded.append(
            {
                "id": photo.id,
                "filename": photo.filename,
                "sizeBytes": photo.size_bytes,
                "status": photo.processing_status,
            }
        )
        jobs.append(job.id)
        total_added += object_bytes
    organization.storage_used_bytes += total_added
    if uploaded:
        event.status = "processing"
        event.delivery_approved_at = None
    audit(
        db,
        user,
        "Photo batch uploaded",
        f"{event.name}: {len(uploaded)} accepted, {len(skipped)} skipped",
    )
    db.commit()
    published = sum(publish_job({"job_id": job_id}) for job_id in jobs)
    return {"uploaded": uploaded, "skipped": skipped, "jobsPublished": published}


@app.get("/api/organization/uploads")
def list_uploads(user: User = Depends(require_org_member), db: Session = Depends(get_db)):
    photos = db.scalars(
        select(Photo)
        .options(joinedload(Photo.event))
        .where(Photo.organization_id == user.organization_id)
        .order_by(Photo.uploaded_at.desc())
        .limit(200)
    ).all()
    total = db.scalar(select(func.count(Photo.id)).where(Photo.organization_id == user.organization_id)) or 0
    return {
        "total": total,
        "hasMore": total > 200,
        "items": [
            {
                "id": item.id,
                "eventId": item.event_id,
                "event": item.event.name,
                "filename": item.filename,
                "sizeBytes": item.size_bytes,
                "thumbnailUrl": f"/api/media/{item.id}/thumbnail" if item.thumbnail_storage_key else None,
                "status": item.processing_status,
                "uploadedAt": iso(item.uploaded_at),
            }
            for item in photos
        ],
    }


@app.get("/api/organization/processing")
def processing(user: User = Depends(require_org_member), db: Session = Depends(get_db)):
    jobs = db.scalars(
        select(ProcessingJob)
        .where(ProcessingJob.organization_id == user.organization_id)
        .order_by(ProcessingJob.created_at.desc())
        .limit(200)
    ).all()
    counts = {
        status: count
        for status, count in db.execute(
            select(func.lower(ProcessingJob.status), func.count(ProcessingJob.id))
            .where(ProcessingJob.organization_id == user.organization_id)
            .group_by(func.lower(ProcessingJob.status))
        ).all()
    }
    unique_faces = (
        db.scalar(select(func.count(UniqueFace.id)).where(UniqueFace.organization_id == user.organization_id)) or 0
    )
    detections = (
        db.scalar(select(func.count(FaceDetection.id)).where(FaceDetection.organization_id == user.organization_id))
        or 0
    )
    total = (
        db.scalar(select(func.count(ProcessingJob.id)).where(ProcessingJob.organization_id == user.organization_id))
        or 0
    )
    return {
        "total": total,
        "hasMore": total > 200,
        "stats": {
            "activeJobs": (
                counts.get("queued", 0)
                + counts.get("processing", 0)
                + counts.get("retry_scheduled", 0)
                + counts.get("cancel_requested", 0)
                + counts.get("running", 0)
            ),
            "completedJobs": counts.get("completed", 0),
            "failedJobs": counts.get("failed", 0) + counts.get("dead_lettered", 0),
            "facesDetected": unique_faces,
            "uniqueFaces": unique_faces,
            "faceDetections": detections,
        },
        "items": [
            {
                "id": item.id,
                "eventId": item.event_id,
                "photoId": item.photo_id,
                "type": item.job_type,
                "status": item.status,
                "progress": item.progress,
                "worker": item.worker or "queued",
                "error": item.error,
                "createdAt": iso(item.created_at),
            }
            for item in jobs
        ],
    }


@app.get("/api/organization/matches")
def matches(
    state: str | None = None,
    user: User = Depends(require_org_member),
    db: Session = Depends(get_db),
):
    statement = (
        select(FaceMatch)
        .options(
            joinedload(FaceMatch.detection).joinedload(FaceDetection.photo).joinedload(Photo.event),
            joinedload(FaceMatch.participant),
        )
        .where(FaceMatch.organization_id == user.organization_id)
        .order_by(FaceMatch.created_at.desc())
    )
    if state and state != "all":
        statement = statement.where(FaceMatch.state == state)
    rows = db.scalars(statement.limit(500)).all()
    identity_stats = unique_face_stats(db, organization_id=user.organization_id)
    total_detections = (
        db.scalar(select(func.count(FaceDetection.id)).where(FaceDetection.organization_id == user.organization_id))
        or 0
    )
    total = db.scalar(select(func.count()).select_from(statement.options().order_by(None).subquery())) or 0
    return {
        "total": total,
        "hasMore": total > 500,
        "stats": {
            "confidenceThreshold": settings.match_auto_threshold,
            "runnerUpMargin": settings.match_runner_up_margin,
            "facesDetected": identity_stats["unique_faces"],
            "uniqueFaces": identity_stats["unique_faces"],
            "faceDetections": total_detections,
            "high": identity_stats["high"],
            "review": identity_stats["review"],
            "low": identity_stats["low"],
        },
        "items": [
            {
                "id": row.id,
                "event": row.detection.photo.event.name,
                "participant": row.participant.name if row.participant else "Unknown",
                "participantId": row.participant_id,
                "uniqueFaceId": row.detection.unique_face_id,
                "confidence": row.confidence,
                "photo": row.detection.photo.filename,
                "photoId": row.detection.photo_id,
                "state": row.state,
                "matchedAt": iso(row.created_at),
            }
            for row in rows
        ],
    }


@app.patch("/api/organization/matches/{match_id}")
def review_match(
    match_id: str,
    payload: MatchReviewInput,
    user: User = Depends(require_org_admin),
    db: Session = Depends(get_db),
):
    raise HTTPException(
        status_code=410,
        detail="Manual match review is disabled; matches are approved automatically only above the confidence threshold",
    )


def delivery_json(db: Session, row: Delivery, *, photos: int | None = None) -> dict:
    from .workflow import matched_photo_count

    photos = matched_photo_count(db, row.participant_id) if photos is None else photos
    return {
        "id": row.id,
        "participant": row.participant.name,
        "participantId": row.participant_id,
        "event": row.event.name,
        "eventId": row.event_id,
        "photos": photos,
        "status": row.status,
        "expires": iso(row.expires_at),
        "sentAt": iso(row.sent_at),
    }


@app.get("/api/organization/deliveries")
def deliveries(user: User = Depends(require_org_member), db: Session = Depends(get_db)):
    rows = db.scalars(
        select(Delivery)
        .options(joinedload(Delivery.event), joinedload(Delivery.participant))
        .where(Delivery.organization_id == user.organization_id)
        .order_by(Delivery.created_at.desc())
    ).all()
    counts = {
        status: count
        for status, count in db.execute(
            select(Delivery.status, func.count(Delivery.id))
            .where(Delivery.organization_id == user.organization_id)
            .group_by(Delivery.status)
        ).all()
    }
    photo_counts = dict(
        db.execute(
            select(FaceMatch.participant_id, func.count(func.distinct(FaceDetection.photo_id)))
            .join(FaceDetection, FaceDetection.id == FaceMatch.detection_id)
            .where(FaceMatch.organization_id == user.organization_id, FaceMatch.state == "high")
            .group_by(FaceMatch.participant_id)
        ).all()
    )
    return {
        "stats": counts,
        "items": [delivery_json(db, item, photos=photo_counts.get(item.participant_id, 0)) for item in rows],
    }


@app.post("/api/organization/deliveries/{participant_id}/send")
def send_delivery(
    participant_id: str,
    user: User = Depends(require_org_admin),
    db: Session = Depends(get_db),
):
    participant = db.scalar(
        select(Participant).where(
            Participant.id == participant_id,
            Participant.organization_id == user.organization_id,
        )
    )
    if not participant:
        raise HTTPException(status_code=404, detail="Participant not found")
    from .workflow import (
        matched_photo_count,
        prepare_event_galleries,
        queue_gallery_delivery,
        require_event_delivery_ready,
    )

    event = require_event_delivery_ready(db, participant.event_id)
    match_count = matched_photo_count(db, participant.id)
    if not match_count or participant.enrollment_status != "verified":
        raise HTTPException(status_code=409, detail="No verified matching photos are available")
    event.delivery_approved_at = utcnow()
    rows = prepare_event_galleries(db, event)
    delivery = next((row for row in rows if row.participant_id == participant.id), None)
    if not delivery:
        raise HTTPException(status_code=409, detail="A gallery is not available for this participant")
    gallery_url = queue_gallery_delivery(db, delivery, force=True)
    audit(db, user, "Gallery delivery queued", f"{event.name}: {participant.email} ({match_count} photos)")
    db.commit()
    result = delivery_json(db, delivery)
    if settings.environment == "development" and gallery_url:
        result["developmentGalleryUrl"] = gallery_url
    return result


@app.get("/api/organization/logs")
def organization_logs(user: User = Depends(require_org_member), db: Session = Depends(get_db)):
    total = db.scalar(select(func.count(AuditLog.id)).where(AuditLog.organization_id == user.organization_id)) or 0
    return {"items": log_items(db, user.organization_id), "total": total, "hasMore": total > 200}


@app.get("/api/organization/settings")
def organization_settings(user: User = Depends(require_org_member), db: Session = Depends(get_db)):
    result = organization_json(db, user.organization)
    result.update(
        {
            "consentRequired": True,
            "consentPolicyVersion": settings.consent_policy_version,
            "securityPolicy": {
                "accessTokenMinutes": settings.access_token_minutes,
                "refreshSessionDays": settings.refresh_token_days,
                "passwordResetMinutes": settings.password_reset_minutes,
            },
        }
    )
    return result


@app.patch("/api/organization/settings")
def update_settings(
    payload: SettingsInput,
    user: User = Depends(require_org_admin),
    db: Session = Depends(get_db),
):
    values = payload.model_dump(exclude_unset=True)
    notice_changed = (
        "participantPrivacyNotice" in values
        and values["participantPrivacyNotice"] != user.organization.participant_privacy_notice
    )
    mapping = {
        "contactName": "contact_name",
        "contactEmail": "contact_email",
        "privacyContactEmail": "privacy_contact_email",
        "participantPrivacyNotice": "participant_privacy_notice",
    }
    for key, value in values.items():
        if isinstance(value, str) and key in {"contactEmail", "privacyContactEmail"}:
            value = value.lower()
        setattr(user.organization, mapping.get(key, key), value)
    if notice_changed:
        user.organization.privacy_notice_version += 1
    audit(db, user, "Organization settings updated", ", ".join(values))
    db.commit()
    return organization_settings(user, db)


@app.get("/api/organization/dashboard")
def organization_dashboard(user: User = Depends(require_org_member), db: Session = Depends(get_db)):
    events = org_events(db, user.organization_id)
    return {
        "organization": organization_json(db, user.organization),
        "events": events_json(db, events),
        "stats": {
            "events": len(events),
            "photos": db.scalar(select(func.count(Photo.id)).where(Photo.organization_id == user.organization_id)) or 0,
            "participants": db.scalar(
                select(func.count(Participant.id)).where(Participant.organization_id == user.organization_id)
            )
            or 0,
            "enrolled": db.scalar(
                select(func.count(Participant.id)).where(
                    Participant.organization_id == user.organization_id,
                    Participant.enrollment_status == "verified",
                )
            )
            or 0,
            "matched": db.scalar(
                select(func.count(func.distinct(FaceMatch.participant_id))).where(
                    FaceMatch.organization_id == user.organization_id,
                    FaceMatch.participant_id.is_not(None),
                    FaceMatch.state == "high",
                )
            )
            or 0,
            "delivered": db.scalar(
                select(func.count(Delivery.id)).where(
                    Delivery.organization_id == user.organization_id,
                    Delivery.status == "delivered",
                )
            )
            or 0,
        },
    }


@app.get("/api/media/{photo_id}")
def media(
    photo_id: str,
    user: User = Depends(require_org_member),
    db: Session = Depends(get_db),
):
    photo = db.scalar(select(Photo).where(Photo.id == photo_id, Photo.organization_id == user.organization_id))
    if not photo:
        raise HTTPException(status_code=404, detail="Photo not found")
    content, content_type = storage.read(photo.storage_key)
    return Response(
        content,
        media_type=content_type,
        headers={"Cache-Control": "private, max-age=300"},
    )


@app.get("/api/media/{photo_id}/thumbnail")
def media_thumbnail(
    photo_id: str,
    user: User = Depends(require_org_member),
    db: Session = Depends(get_db),
):
    photo = db.scalar(select(Photo).where(Photo.id == photo_id, Photo.organization_id == user.organization_id))
    if not photo or not photo.thumbnail_storage_key:
        raise HTTPException(status_code=404, detail="Thumbnail not found")
    content, content_type = storage.read(photo.thumbnail_storage_key)
    return Response(
        content,
        media_type=content_type,
        headers={"Cache-Control": "private, max-age=3600"},
    )


@app.get("/api/public/enroll/{token}")
def enrollment_info(token: str, request: Request, db: Session = Depends(get_db)):
    from .v2 import enrollment_access

    check_public_rate_limit(request, "enrollment-read", token, 30)
    _, participant, _ = enrollment_access(db, token)
    return {
        "participant": participant.name,
        "event": participant.event.name,
        "organization": participant.event.organization.name,
        "status": participant.enrollment_status,
        "expiresAt": iso(participant.enrollment_expires_at),
    }


@app.post("/api/public/enroll/{token}")
def enroll_face(
    token: str,
    request: Request,
    consent: bool = Form(...),
    selfie: UploadFile = File(...),
    db: Session = Depends(get_db),
):
    from .v2 import complete_enrollment, enrollment_consent

    enrollment_consent(token, request, consent, db)
    result = complete_enrollment(token, request, selfie, db)["data"]
    return {
        "status": "verified",
        "message": "Your face was enrolled securely. Your matching photos are available through your private link.",
        "matchingResults": result["matching_results"],
    }


@app.get("/api/public/gallery/{token}")
def public_gallery(token: str, request: Request, db: Session = Depends(get_db)):
    check_public_rate_limit(
        request, "gallery-download" if "/photos/" in request.url.path else "gallery-read", token, 60
    )
    delivery = db.scalar(select(Delivery).where(Delivery.gallery_token_hash == hash_token(token)))
    if not delivery or delivery.expires_at <= utcnow() or not event_public_access_active(delivery.event):
        raise HTTPException(status_code=404, detail="Gallery link is invalid or expired")

    matches = db.scalars(
        select(FaceMatch).where(
            FaceMatch.participant_id == delivery.participant_id,
            FaceMatch.event_id == delivery.event_id,
            FaceMatch.state == "high",
        )
    ).all()
    photos = {row.detection.photo.id: row.detection.photo for row in matches}
    return {
        "participant": delivery.participant.name,
        "event": delivery.event.name,
        "organization": delivery.event.organization.name,
        "expiresAt": iso(delivery.expires_at),
        "photos": [
            {
                "id": photo.id,
                "filename": photo.filename,
                "url": f"/api/public/gallery/{token}/photos/{photo.id}",
                "thumbnailUrl": f"/api/public/gallery/{token}/photos/{photo.id}/thumbnail"
                if photo.thumbnail_storage_key
                else f"/api/public/gallery/{token}/photos/{photo.id}",
            }
            for photo in photos.values()
        ],
    }


@app.get("/api/public/gallery/{token}/photos/{photo_id}")
def public_gallery_photo(token: str, photo_id: str, request: Request, db: Session = Depends(get_db)):
    check_public_rate_limit(
        request, "gallery-download" if "/photos/" in request.url.path else "gallery-read", token, 60
    )
    delivery = db.scalar(select(Delivery).where(Delivery.gallery_token_hash == hash_token(token)))
    if not delivery or delivery.expires_at <= utcnow() or not event_public_access_active(delivery.event):
        raise HTTPException(status_code=404, detail="Gallery link is invalid or expired")

    permitted = db.scalar(
        select(FaceMatch)
        .join(FaceDetection)
        .where(
            FaceMatch.participant_id == delivery.participant_id,
            FaceMatch.event_id == delivery.event_id,
            FaceDetection.photo_id == photo_id,
            FaceMatch.state == "high",
        )
    )
    if not permitted:
        raise HTTPException(status_code=404, detail="Photo not found")
    content, content_type = storage.read(permitted.detection.photo.storage_key)
    return Response(
        content,
        media_type=content_type,
        headers={
            "Cache-Control": "private, max-age=300",
            "Content-Disposition": content_disposition(permitted.detection.photo.filename, "inline"),
        },
    )


@app.get("/api/public/gallery/{token}/photos/{photo_id}/thumbnail")
def public_gallery_thumbnail(token: str, photo_id: str, request: Request, db: Session = Depends(get_db)):
    check_public_rate_limit(
        request, "gallery-download" if "/photos/" in request.url.path else "gallery-read", token, 60
    )
    delivery = db.scalar(select(Delivery).where(Delivery.gallery_token_hash == hash_token(token)))
    if not delivery or delivery.expires_at <= utcnow() or not event_public_access_active(delivery.event):
        raise HTTPException(status_code=404, detail="Gallery link is invalid or expired")

    permitted = db.scalar(
        select(FaceMatch)
        .join(FaceDetection)
        .where(
            FaceMatch.participant_id == delivery.participant_id,
            FaceMatch.event_id == delivery.event_id,
            FaceDetection.photo_id == photo_id,
            FaceMatch.state == "high",
        )
    )
    if not permitted or not permitted.detection.photo.thumbnail_storage_key:
        raise HTTPException(status_code=404, detail="Thumbnail not found")
    content, content_type = storage.read(permitted.detection.photo.thumbnail_storage_key)
    return Response(
        content,
        media_type=content_type,
        headers={"Cache-Control": "private, max-age=3600"},
    )


@app.get("/api/public/gallery/{token}/download")
def public_gallery_download(token: str, request: Request, photoIds: str | None = None, db: Session = Depends(get_db)):
    check_public_rate_limit(
        request, "gallery-download" if "/photos/" in request.url.path else "gallery-read", token, 60
    )
    delivery = db.scalar(select(Delivery).where(Delivery.gallery_token_hash == hash_token(token)))
    if not delivery or delivery.expires_at <= utcnow() or not event_public_access_active(delivery.event):
        raise HTTPException(status_code=404, detail="Gallery link is invalid or expired")

    matches = db.scalars(
        select(FaceMatch).where(
            FaceMatch.participant_id == delivery.participant_id,
            FaceMatch.event_id == delivery.event_id,
            FaceMatch.state == "high",
        )
    ).all()
    permitted = {row.detection.photo.id: row.detection.photo for row in matches}
    requested = {value for value in (photoIds or "").split(",") if value}
    photos = [photo for photo_id, photo in permitted.items() if not requested or photo_id in requested]
    if not photos:
        raise HTTPException(status_code=404, detail="No selected photos are available")
    check_public_rate_limit(request, "gallery-export", token, 5, 300)
    if len(photos) > 500 or sum(photo.size_bytes for photo in photos) > 512 * 1024**2:
        raise HTTPException(status_code=413, detail="Use the background gallery export for this selection")
    archive_buffer = tempfile.SpooledTemporaryFile(max_size=32 * 1024 * 1024)
    with zipfile.ZipFile(archive_buffer, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for photo in photos:
            content, _ = storage.read(photo.storage_key)
            archive.writestr(f"{photo.id[:8]}-{photo.filename}", content)
    archive_buffer.seek(0)
    base_name = (
        "".join(
            character
            for character in delivery.event.name.lower().replace(" ", "-")
            if character.isalnum() or character in "-_"
        )
        or "event"
    )

    def chunks():
        while content := archive_buffer.read(1024 * 1024):
            yield content

    return StreamingResponse(
        chunks(),
        media_type="application/zip",
        headers={
            "Cache-Control": "no-store",
            "Content-Disposition": content_disposition(f"{base_name}-photos.zip"),
        },
        background=BackgroundTask(archive_buffer.close),
    )


from .v2 import router as v2_router  # noqa: E402

app.include_router(v2_router)
