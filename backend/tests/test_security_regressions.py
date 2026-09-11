import asyncio
import math
from collections import OrderedDict
from datetime import date, timedelta
from types import SimpleNamespace

import jwt
import pytest
from app import auth
from app.auth import current_user, new_opaque_token
from app.config import settings
from app.database import SessionLocal
from app.face_index import cosine, refresh_enrollment_matches
from app.integrations import content_disposition, read_request_body, storage
from app.main import app
from app.models import (
    Delivery,
    Event,
    FaceDetection,
    FaceEnrollment,
    FaceMatch,
    GalleryExport,
    Organization,
    OrganizationType,
    Participant,
    ParticipantEnrollmentToken,
    Photo,
    ProcessingJob,
    UniqueFace,
    User,
    UserInvitation,
    UserRole,
    utcnow,
)
from fastapi import HTTPException, Request
from fastapi.security import HTTPAuthorizationCredentials
from fastapi.testclient import TestClient
from redis.exceptions import RedisError
from sqlalchemy import delete


def request():
    return Request({"type": "http", "method": "POST", "path": "/", "headers": [], "client": ("test-host", 1)})


@pytest.fixture
def tenant():
    suffix = new_opaque_token()[0][:12]
    with SessionLocal() as db:
        organization = Organization(
            name=f"Security {suffix}", type=OrganizationType.COMPANY, contact_email=f"security-{suffix}@example.com"
        )
        db.add(organization)
        db.flush()
        event = Event(
            organization_id=organization.id,
            name=f"Security event {suffix}",
            event_date=date.today(),
            expires_at=date.today() + timedelta(days=30),
            retention_days=30,
        )
        db.add(event)
        db.commit()
        ids = organization.id, event.id
    yield ids
    with SessionLocal() as db:
        db.execute(delete(Event).where(Event.organization_id == ids[0]))
        db.execute(delete(User).where(User.organization_id == ids[0]))
        db.execute(delete(Organization).where(Organization.id == ids[0]))
        db.commit()


def participant(db, tenant, name="participant"):
    token, digest = new_opaque_token()
    row = Participant(
        organization_id=tenant[0],
        event_id=tenant[1],
        name=name,
        email=f"{name}-{token[:8]}@example.com",
        enrollment_token_hash=digest,
        enrollment_expires_at=utcnow() + timedelta(days=1),
        enrollment_status="verified",
    )
    db.add(row)
    db.flush()
    return row, token


def vector(score):
    return [score, math.sqrt(1 - score * score)] + [0.0] * 510


def add_enrollment(db, who, embedding):
    row = FaceEnrollment(
        participant_id=who.id,
        organization_id=who.organization_id,
        event_id=who.event_id,
        storage_key=f"tests/{who.id}/selfie.jpg",
        embedding=embedding,
        embedding_vector=embedding,
        detector_confidence=0.99,
    )
    db.add(row)
    db.flush()
    return row


def add_detection(db, tenant, embedding, cluster=None):
    key, checksum = new_opaque_token()
    photo = Photo(
        organization_id=tenant[0],
        event_id=tenant[1],
        filename="private.jpg",
        storage_key=f"tests/{key}.jpg",
        content_type="image/jpeg",
        size_bytes=1,
        sha256=checksum,
        processing_status="completed",
    )
    db.add(photo)
    db.flush()
    detection = FaceDetection(
        organization_id=tenant[0],
        event_id=tenant[1],
        photo_id=photo.id,
        unique_face_id=cluster.id if cluster else None,
        box={"probability": 0.99},
        embedding=embedding,
        embedding_vector=embedding,
        detector_confidence=0.99,
    )
    db.add(detection)
    db.flush()
    match = FaceMatch(
        organization_id=tenant[0], event_id=tenant[1], detection_id=detection.id, state="low", confidence=0.0
    )
    db.add(match)
    db.flush()
    return detection, match


def test_jwt_requires_expiration_before_loading_account():
    token = jwt.encode(
        {"sub": "user", "iat": utcnow(), "iss": settings.jwt_issuer, "aud": settings.jwt_audience},
        settings.jwt_secret,
        algorithm="HS256",
    )
    with pytest.raises(HTTPException) as error:
        current_user(HTTPAuthorizationCredentials(scheme="Bearer", credentials=token), SimpleNamespace())
    assert error.value.status_code == 401


def test_access_token_cannot_use_another_accounts_refresh_session():
    user = SimpleNamespace(
        id="user-a", role=UserRole.ORG_ADMIN, organization_id=None, organization=None, status="active"
    )
    session = SimpleNamespace(user_id="user-b", revoked_at=None, expires_at=utcnow() + timedelta(days=1))
    db = SimpleNamespace(get=lambda model, key: user if model is User else session)
    token = auth.access_token(user, "session-b")["access_token"]
    with pytest.raises(HTTPException) as error:
        current_user(HTTPAuthorizationCredentials(scheme="Bearer", credentials=token), db)
    assert error.value.status_code == 401


def test_login_throttling_continues_during_redis_outage(monkeypatch):
    def unavailable(*args, **kwargs):
        raise RedisError("offline")

    monkeypatch.setattr(auth.Redis, "from_url", unavailable)
    monkeypatch.setattr(auth, "_rate_limit_fallback", OrderedDict())
    for _ in range(10):
        auth.check_login_rate_limit(request(), "victim@example.com")
    with pytest.raises(HTTPException) as error:
        auth.check_login_rate_limit(request(), "victim@example.com")
    assert error.value.status_code == 429
    assert error.value.headers["Retry-After"] == "60"


@pytest.mark.parametrize("path", ["/api/auth/login", "/api/v2/auth/login"])
def test_validation_response_does_not_echo_password(path):
    secret = "password-that-must-not-appear-" * 100
    with TestClient(app) as client:
        response = client.post(path, json={"email": "invalid", "password": secret})
    assert response.status_code == 422
    assert secret not in response.text
    assert '"input"' not in response.text
    assert response.headers["Cache-Control"] == "private, no-store"


def test_streamed_upload_limit_stops_before_reading_remaining_body():
    class UploadRequest:
        async def stream(self):
            yield b"1234"
            yield b"5678"
            raise AssertionError("oversized request should already be rejected")

    with pytest.raises(HTTPException) as error:
        asyncio.run(read_request_body(UploadRequest(), 5))
    assert error.value.status_code == 413


def test_content_disposition_handles_unicode_and_header_injection():
    value = content_disposition('../event-தமிழ்"\r\nInjected: yes.jpg')
    assert "\r" not in value and "\n" not in value
    assert "filename*=UTF-8" in value
    assert value.isascii()
    assert "../" not in value


def test_invalid_embedding_cannot_be_a_perfect_match():
    assert cosine([1.0], [1.0, 0.0]) == 0.0
    assert cosine([float("nan"), 0.0], [1.0, 0.0]) == 0.0


@pytest.mark.parametrize(
    "first_path,second_path",
    [
        ("/api/v2/auth/invitations/{}/accept", "/api/auth/invitations/{}"),
        ("/api/auth/invitations/{}", "/api/v2/auth/invitations/{}/accept"),
    ],
)
def test_invitation_is_single_use_across_api_versions(tenant, first_path, second_path):
    raw, digest = new_opaque_token()
    with SessionLocal() as db:
        user = User(
            organization_id=tenant[0],
            name="Invited",
            email=f"{raw[:12]}@example.com",
            role=UserRole.ORG_ADMIN,
            status="invited",
            invite_token_hash=digest,
            invite_expires_at=utcnow() + timedelta(days=1),
        )
        db.add(user)
        db.flush()
        db.add(UserInvitation(user_id=user.id, token_hash=digest, expires_at=user.invite_expires_at))
        db.commit()
        user_id = user.id
    with TestClient(app) as client:
        first = client.post(first_path.format(raw), json={"password": "Valid-passphrase-123"})
        assert first.status_code == 200, first.text
        assert client.post(second_path.format(raw), json={"password": "attacker-passphrase-123"}).status_code == 404
        access = first.json().get("data", first.json())["access_token"]
        assert client.post("/api/v2/auth/logout").status_code == 204
        assert client.get("/api/auth/me", headers={"Authorization": f"Bearer {access}"}).status_code == 401
    with SessionLocal() as db:
        assert db.get(User, user_id).invite_token_hash is None


@pytest.mark.parametrize("revocation", ["suspended", "event_expired", "organization_expired"])
def test_public_links_obey_tenant_and_retention_revocation(tenant, revocation):
    with SessionLocal() as db:
        who, enrollment_token = participant(db, tenant)
        gallery_token, digest = new_opaque_token()
        db.add(
            Delivery(
                organization_id=tenant[0],
                event_id=tenant[1],
                participant_id=who.id,
                gallery_token_hash=digest,
                expires_at=utcnow() + timedelta(days=7),
            )
        )
        if revocation == "suspended":
            db.get(Organization, tenant[0]).status = "suspended"
        elif revocation == "event_expired":
            db.get(Event, tenant[1]).expires_at = date.today() - timedelta(days=1)
        else:
            db.get(Organization, tenant[0]).expires_at = date.today() - timedelta(days=1)
        db.commit()
    with TestClient(app) as client:
        for path in [
            f"/api/public/enroll/{enrollment_token}",
            f"/api/v2/public/enrollment/{enrollment_token}",
            f"/api/public/gallery/{gallery_token}",
            f"/api/v2/public/gallery/{gallery_token}",
            f"/api/public/gallery/{gallery_token}/photos/not-a-photo",
        ]:
            assert client.get(path).status_code == 404, path


def test_revoked_enrollment_token_cannot_use_legacy_route(tenant):
    with SessionLocal() as db:
        who, token = participant(db, tenant)
        db.add(
            ParticipantEnrollmentToken(
                participant_id=who.id,
                token_hash=who.enrollment_token_hash,
                expires_at=who.enrollment_expires_at,
                revoked_at=utcnow(),
            )
        )
        db.commit()
    with TestClient(app) as client:
        assert client.get(f"/api/public/enroll/{token}").status_code == 404


def test_cluster_centroid_cannot_authorize_other_face_photos(tenant):
    with SessionLocal() as db:
        who, _ = participant(db, tenant)
        add_enrollment(db, who, vector(1.0))
        cluster = UniqueFace(
            organization_id=tenant[0], event_id=tenant[1], centroid_embedding=vector(1.0), centroid_vector=vector(1.0)
        )
        db.add(cluster)
        db.flush()
        _, correct = add_detection(db, tenant, vector(1.0), cluster)
        _, unrelated = add_detection(db, tenant, vector(0.8), cluster)
        result = refresh_enrollment_matches(db, who, vector(1.0))
        assert result["photos"] == 1
        assert correct.participant_id == who.id
        assert unrelated.participant_id is None
        assert unrelated.state == "low"
        db.rollback()


def test_late_similar_enrollment_withdraws_ambiguous_match(tenant):
    with SessionLocal() as db:
        first, _ = participant(db, tenant, "first")
        newcomer, _ = participant(db, tenant, "newcomer")
        add_enrollment(db, first, vector(0.9))
        _, match = add_detection(db, tenant, vector(1.0))
        match.participant_id = first.id
        match.state = "high"
        match.confidence = 0.9
        add_enrollment(db, newcomer, vector(0.81))
        refresh_enrollment_matches(db, newcomer, vector(0.81))
        assert match.participant_id is None
        assert match.state == "low"
        assert 0.089 < match.margin < 0.091
        db.rollback()


def test_rematching_revokes_previously_generated_zip(tenant):
    key = f"tests/security-exports/{new_opaque_token()[0]}.zip"
    storage.put(key, b"old-private-photos", "application/zip")
    with SessionLocal() as db:
        who, _ = participant(db, tenant)
        add_enrollment(db, who, vector(1.0))
        add_detection(db, tenant, vector(1.0))
        job = ProcessingJob(
            organization_id=tenant[0], event_id=tenant[1], job_type="GALLERY_EXPORT", status="completed"
        )
        db.add(job)
        db.flush()
        export = GalleryExport(
            organization_id=tenant[0],
            event_id=tenant[1],
            participant_id=who.id,
            processing_job_id=job.id,
            status="READY",
            storage_key=key,
            expires_at=utcnow() + timedelta(days=1),
        )
        db.add(export)
        db.flush()
        refresh_enrollment_matches(db, who, vector(1.0))
        assert export.status == "EXPIRED"
        assert export.storage_key is None
        with pytest.raises(FileNotFoundError):
            storage.read(key)
        db.rollback()


@pytest.mark.parametrize("filename, content", [("people.csv", b"\xff\xfe"), ("people.xlsx", b"not-an-excel-file")])
def test_invalid_imports_return_validation_errors_in_both_api_versions(filename, content):
    from app.main import participant_rows
    from app.v2 import parse_participants

    for parse in [participant_rows, parse_participants]:
        with pytest.raises(HTTPException) as error:
            parse(content, filename)
        assert error.value.status_code == 422


def test_participant_import_rejects_invalid_names_and_email_addresses():
    from app.v2 import parse_participants

    content = (
        "name,email\nPerson,person@example.com\nBad,no spaces @example.com\n" + "N" * 121 + ",long@example.com\n"
    ).encode()
    valid, errors, total = parse_participants(content, "people.csv")
    assert total == 3
    assert len(valid) == 1
    assert len(errors) == 2


def test_compressed_workbook_is_bounded_before_xml_parsing(monkeypatch):
    from app import participant_import

    class Archive:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        def infolist(self):
            return [SimpleNamespace(file_size=101 * 1024**2)]

    monkeypatch.setattr(participant_import.zipfile, "ZipFile", lambda *args: Archive())
    with pytest.raises(HTTPException) as error:
        participant_import.read_participant_rows(b"compressed", "participants.xlsx")
    assert error.value.status_code == 413


def test_resend_retries_reuse_provider_idempotency_key(monkeypatch):
    from dataclasses import replace

    from app import integrations
    from app.models import EmailOutbox

    calls = []

    def provider(*args, **kwargs):
        calls.append(kwargs)
        return SimpleNamespace(raise_for_status=lambda: None, json=lambda: {"id": "provider-id"})

    monkeypatch.setattr(
        integrations, "settings", replace(settings, email_provider="resend", resend_api_key="test-only")
    )
    monkeypatch.setattr(integrations.httpx, "post", provider)
    item = EmailOutbox(id="durable-id", recipient="test@example.com", subject="Test", html="<p>Test</p>", attempts=0)
    db = SimpleNamespace(flush=lambda: None)
    integrations.dispatch_email(db, item)
    integrations.dispatch_email(db, item)
    assert len(calls) == 2
    assert calls[0]["headers"]["Idempotency-Key"] == calls[1]["headers"]["Idempotency-Key"] == "fdx-email/durable-id"


def test_event_list_uses_bounded_queries_and_preserves_readiness(tenant):
    from app.database import engine
    from app.serializers import events_json
    from sqlalchemy import event as sqlalchemy_event

    with SessionLocal() as db:
        first = db.get(Event, tenant[1])
        add_detection(db, tenant, vector(1.0))
        rows = [first] + [
            Event(
                organization_id=tenant[0],
                name=f"Batched {index}",
                event_date=date.today(),
                expires_at=date.today() + timedelta(days=30),
                retention_days=30,
            )
            for index in range(25)
        ]
        db.add_all(rows)
        db.flush()
        queries = []

        def record(connection, cursor, statement, parameters, context, executemany):
            queries.append(statement)

        sqlalchemy_event.listen(engine, "before_cursor_execute", record)
        try:
            result = events_json(db, rows)
        finally:
            sqlalchemy_event.remove(engine, "before_cursor_execute", record)
        assert len(result) == 26
        assert len(queries) <= 8
        assert result[0]["photos"] == 1
        assert result[0]["deliveryReadiness"]["ready"] is True
        assert result[0]["deliveryReadiness"]["state"] == "no_matches"
        assert all(item["deliveryReadiness"]["state"] == "no_photos" for item in result[1:])
        db.rollback()


def test_organization_next_expiry_excludes_closed_and_past_events(tenant):
    from app.serializers import organization_json

    with SessionLocal() as db:
        for offset, state in [
            (-1, "READY_TO_DELIVER"),
            (1, "EXPIRED"),
            (2, "ARCHIVED"),
            (3, "DELETION_PENDING"),
            (4, "DRAFT"),
        ]:
            db.add(
                Event(
                    organization_id=tenant[0],
                    name=f"Expiry {offset}",
                    event_date=date.today(),
                    expires_at=date.today() + timedelta(days=offset),
                    retention_days=30,
                    status=state,
                )
            )
        db.flush()
        result = organization_json(db, db.get(Organization, tenant[0]))
        assert result["nextDataExpiry"] == (date.today() + timedelta(days=4)).isoformat()
        assert result["events"] == 6
        db.rollback()


def test_capped_upload_feed_reports_actual_total(tenant):
    from app.main import list_uploads

    with SessionLocal() as db:
        for index in range(201):
            db.add(
                Photo(
                    organization_id=tenant[0],
                    event_id=tenant[1],
                    filename=f"photo-{index}.jpg",
                    storage_key=f"tests/{tenant[1]}/{index}.jpg",
                    content_type="image/jpeg",
                    size_bytes=1,
                    sha256=f"{index:064x}",
                )
            )
        db.flush()
        result = list_uploads(SimpleNamespace(organization_id=tenant[0]), db)
        assert len(result["items"]) == 200
        assert result["total"] == 201
        assert result["hasMore"] is True
        db.rollback()


def test_processing_totals_include_all_active_and_failure_status_variants(tenant):
    from app.main import processing

    with SessionLocal() as db:
        for state in [
            "QUEUED",
            "processing",
            "RETRY_SCHEDULED",
            "cancel_requested",
            "FAILED",
            "DEAD_LETTERED",
            "COMPLETED",
        ]:
            db.add(ProcessingJob(organization_id=tenant[0], event_id=tenant[1], job_type="face_pipeline", status=state))
        db.flush()
        result = processing(SimpleNamespace(organization_id=tenant[0]), db)
        assert result["stats"]["activeJobs"] == 4
        assert result["stats"]["failedJobs"] == 2
        assert result["stats"]["completedJobs"] == 1
        assert result["total"] == 7
        db.rollback()


@pytest.mark.parametrize("legacy_token_only", [False, True])
def test_imported_participant_can_complete_direct_enrollment(tenant, monkeypatch, legacy_token_only):
    import hashlib
    import io

    from app import main, v2
    from PIL import Image
    from sqlalchemy import select

    raw_token, token_hash = new_opaque_token()
    monkeypatch.setattr(main, "new_opaque_token", lambda: (raw_token, token_hash))
    monkeypatch.setattr(main, "dispatch_email", lambda *args: None)
    monkeypatch.setattr(
        v2,
        "ml_embedding",
        lambda *args: {
            "embedding": vector(1.0),
            "box": {"x_min": 0, "y_min": 0, "x_max": 128, "y_max": 128, "probability": 0.99},
        },
    )
    with SessionLocal() as db:
        admin = User(
            organization_id=tenant[0],
            name="Import admin",
            email=f"{raw_token[:10].lower()}@example.com",
            role=UserRole.ORG_ADMIN,
            status="active",
        )
        db.add(admin)
        db.commit()
        access = auth.access_token(admin)["access_token"]
    image = io.BytesIO()
    Image.new("RGB", (128, 128), "white").save(image, format="JPEG")
    content = image.getvalue()
    with TestClient(app) as client:
        imported = client.post(
            "/api/organization/participants/import",
            headers={"Authorization": f"Bearer {access}"},
            data={"event_id": tenant[1]},
            files={"file": ("participants.csv", b"name,email\nPerson,person@example.com\n", "text/csv")},
        )
        assert imported.status_code == 200, imported.text
        assert imported.json()["imported"] == 1
        with SessionLocal() as db:
            token_row = db.scalar(
                select(ParticipantEnrollmentToken).where(ParticipantEnrollmentToken.token_hash == token_hash)
            )
            assert token_row is not None
            participant_id = token_row.participant_id
            original_expiry = token_row.expires_at
            if legacy_token_only:
                db.delete(token_row)
                db.commit()
        consent = client.post(f"/api/v2/public/enrollment/{raw_token}/consent", data={"accepted": "true"})
        assert consent.status_code == 201, consent.text
        manifest = client.post(
            f"/api/v2/public/enrollment/{raw_token}/upload-url",
            json={
                "filename": "selfie.jpg",
                "content_type": "image/jpeg",
                "size_bytes": len(content),
                "sha256": hashlib.sha256(content).hexdigest(),
            },
        )
        assert manifest.status_code == 200, manifest.text
        upload = client.put(
            manifest.json()["data"]["upload_url"], content=content, headers={"Content-Type": "image/jpeg"}
        )
        assert upload.status_code == 204, upload.text
        completed = client.post(f"/api/v2/public/enrollment/{raw_token}/complete")
        assert completed.status_code == 200, completed.text
        assert completed.json()["data"]["status"] == "ENROLLED"
    with SessionLocal() as db:
        token_row = db.scalar(
            select(ParticipantEnrollmentToken).where(ParticipantEnrollmentToken.token_hash == token_hash)
        )
        assert token_row.expires_at == original_expiry
        assert token_row.consumed_at is not None
        who = db.get(Participant, participant_id)
        assert who.enrollment_status == "verified"
        storage.delete(who.enrollment.storage_key)


def test_concurrent_legacy_token_promotion_creates_one_record(tenant):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    from app.v2 import enrollment_access
    from sqlalchemy import func, select

    with SessionLocal() as db:
        who, token = participant(db, tenant)
        participant_id = who.id
        expires_at = who.enrollment_expires_at
        db.commit()
    barrier = Barrier(2)

    def promote():
        with SessionLocal() as db:
            barrier.wait(timeout=10)
            row, _, expiry = enrollment_access(db, token, lock=True)
            db.commit()
            return row.id, expiry

    with ThreadPoolExecutor(max_workers=2) as executor:
        futures = [executor.submit(promote) for _ in range(2)]
        results = [future.result(timeout=15) for future in futures]
    assert results[0] == results[1]
    assert results[0][1] == expires_at
    with SessionLocal() as db:
        assert (
            db.scalar(
                select(func.count(ParticipantEnrollmentToken.id)).where(
                    ParticipantEnrollmentToken.participant_id == participant_id
                )
            )
            == 1
        )
