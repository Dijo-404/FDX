import hashlib
import io
import math
import runpy
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from pathlib import Path
from threading import Barrier
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from app.auth import new_opaque_token
from app.config import settings
from app.database import SessionLocal
from app.face_index import (
    finish_photo_reindex,
    index_detection,
    invalidate_event_exports,
    normalized_centroid,
    prepare_photo_reindex,
    refresh_enrollment_matches,
    validate_embedding,
)
from app.integrations import storage
from app.main import app
from app.models import (
    Consent,
    Event,
    FaceDetection,
    FaceEnrollment,
    FaceMatch,
    GalleryExport,
    Organization,
    OrganizationType,
    Participant,
    Photo,
    ProcessingJob,
    StorageUsageLedger,
    UniqueFace,
    UniqueFacePhoto,
    utcnow,
)
from app.v2 import delete_media
from app.worker import process_job, run_retention
from fastapi.testclient import TestClient
from PIL import Image
from sqlalchemy import delete, func, select


def vector(score=1.0):
    return [score, math.sqrt(1 - score * score)] + [0.0] * 510


@pytest.fixture
def event_index():
    raw_token, token_hash = new_opaque_token()
    with SessionLocal() as db:
        organization = Organization(
            name="Face persistence", type=OrganizationType.COMPANY, contact_email=f"{raw_token[:12]}@example.com"
        )
        db.add(organization)
        db.flush()
        event = Event(
            organization_id=organization.id,
            name="Indexed event",
            event_date=date.today(),
            expires_at=date.today() + timedelta(days=30),
            retention_days=30,
        )
        db.add(event)
        db.flush()
        who = Participant(
            organization_id=organization.id,
            event_id=event.id,
            name="Enrolled person",
            email=f"participant-{raw_token[:12]}@example.com",
            enrollment_token_hash=token_hash,
            enrollment_expires_at=utcnow() + timedelta(days=1),
            enrollment_status="verified",
        )
        db.add(who)
        db.commit()
        index = SimpleNamespace(
            organization_id=organization.id, event_id=event.id, participant_id=who.id, token=raw_token
        )
    yield index
    with SessionLocal() as db:
        keys = list(db.scalars(select(Photo.storage_key).where(Photo.event_id == index.event_id)).all())
        keys += list(db.scalars(select(Photo.thumbnail_storage_key).where(Photo.event_id == index.event_id)).all())
        keys += list(
            db.scalars(select(FaceEnrollment.storage_key).where(FaceEnrollment.event_id == index.event_id)).all()
        )
        db.execute(delete(Event).where(Event.id == index.event_id))
        db.execute(delete(Organization).where(Organization.id == index.organization_id))
        db.commit()
    for key in keys:
        if key:
            storage.delete(key)


def photo(db, index, status="ready"):
    token, checksum = new_opaque_token()
    row = Photo(
        organization_id=index.organization_id,
        event_id=index.event_id,
        filename="event.jpg",
        storage_key=f"tests/face-index/{token}.jpg",
        content_type="image/jpeg",
        size_bytes=1,
        sha256=checksum,
        processing_status=status,
    )
    db.add(row)
    db.flush()
    return row


def detection(db, row, embedding, version=None):
    item = FaceDetection(
        organization_id=row.organization_id,
        event_id=row.event_id,
        photo_id=row.id,
        box={"x_min": 0, "y_min": 0, "x_max": 120, "y_max": 120, "probability": 0.99},
        embedding=embedding,
        embedding_vector=embedding,
        embedding_model_version=version or settings.embedder_model_version,
        detector_confidence=0.99,
        quality_class="GOOD",
    )
    db.add(item)
    db.flush()
    return item


def enrollment(db, who, embedding, **attributes):
    item = FaceEnrollment(
        participant_id=who.id,
        organization_id=who.organization_id,
        event_id=who.event_id,
        storage_key=f"tests/face-index/{who.id}-selfie.jpg",
        embedding=embedding,
        embedding_vector=embedding,
        detector_confidence=0.99,
        **attributes,
    )
    db.add(item)
    db.flush()
    return item


@pytest.mark.parametrize("embedding", [[], [1.0], [0.0] * 512, [math.nan] * 512, [math.inf] * 512, ["bad"] * 512])
def test_malformed_embeddings_are_rejected(embedding):
    with pytest.raises(ValueError):
        validate_embedding(embedding)


def test_unique_id_and_exact_centroid_are_persisted_across_photos(event_index):
    embeddings = [vector(1.0), vector(0.9), vector(0.85)]
    with SessionLocal() as db:
        ids = []
        for embedding in embeddings:
            row = photo(db, event_index)
            clusters = prepare_photo_reindex(db, event_index.event_id, row.id)
            item = detection(db, row, embedding)
            identity = index_detection(db, item, embedding, clusters, {})
            finish_photo_reindex(db, clusters)
            ids.append(identity.id)
        db.commit()
    with SessionLocal() as db:
        assert len(set(ids)) == 1
        identity = db.get(UniqueFace, ids[0])
        assert identity.occurrence_count == 3
        assert identity.centroid_embedding == pytest.approx(normalized_centroid(embeddings))
        assert len(identity.photo_links) == 3
        assert {row.unique_face_id for row in identity.detections} == {identity.id}
        assert all(row.embedding_model_version == settings.embedder_model_version for row in identity.detections)


def test_single_photo_reindex_keeps_identity_and_replaces_derived_rows(event_index):
    with SessionLocal() as db:
        row = photo(db, event_index)
        for _ in range(2):
            clusters = prepare_photo_reindex(db, event_index.event_id, row.id)
            item = detection(db, row, vector())
            identity = index_detection(db, item, vector(), clusters, {})
            finish_photo_reindex(db, clusters)
            db.commit()
            if not hasattr(event_index, "identity_id"):
                event_index.identity_id = identity.id
            assert identity.id == event_index.identity_id
            assert identity.occurrence_count == 1
        assert db.scalar(select(func.count(FaceDetection.id)).where(FaceDetection.photo_id == row.id)) == 1
        assert db.scalar(select(func.count(UniqueFacePhoto.id)).where(UniqueFacePhoto.photo_id == row.id)) == 1
        clusters = prepare_photo_reindex(db, event_index.event_id, row.id)
        finish_photo_reindex(db, clusters)
        db.commit()
        assert db.get(UniqueFace, event_index.identity_id) is None


@pytest.mark.parametrize(
    "attributes",
    [{"model_version": "other-model"}, {"expires_at": utcnow() - timedelta(days=1)}, {"deleted_at": utcnow()}],
)
def test_incompatible_or_inactive_enrollments_cannot_authorize_photos(event_index, attributes):
    with SessionLocal() as db:
        who = db.get(Participant, event_index.participant_id)
        enrollment(db, who, vector(), **attributes)
        item = detection(db, photo(db, event_index), vector())
        assert refresh_enrollment_matches(db, who, vector())["photos"] == 0
        db.flush()
        match = db.scalar(select(FaceMatch).where(FaceMatch.detection_id == item.id))
        assert match.state == "low"
        assert match.participant_id is None


def test_model_switch_withdraws_old_assignment_without_event_inference(event_index):
    with SessionLocal() as db:
        who = db.get(Participant, event_index.participant_id)
        enrollment(db, who, vector())
        item = detection(db, photo(db, event_index), vector(), version="other-model")
        match = FaceMatch(
            organization_id=who.organization_id,
            event_id=who.event_id,
            detection_id=item.id,
            participant_id=who.id,
            state="high",
            confidence=1.0,
        )
        db.add(match)
        with patch("app.worker.ml_faces") as inference, patch.object(storage, "read") as read:
            assert refresh_enrollment_matches(db, who, vector())["photos"] == 0
        inference.assert_not_called()
        read.assert_not_called()
        assert match.participant_id is None


def test_reenrollment_releases_previous_runner_up_ambiguity(event_index):
    with SessionLocal() as db:
        who = db.get(Participant, event_index.participant_id)
        enrollment(db, who, vector(-1.0))
        token, digest = new_opaque_token()
        other = Participant(
            organization_id=who.organization_id,
            event_id=who.event_id,
            name="Other participant",
            email=f"{token[:12]}@example.com",
            enrollment_token_hash=digest,
            enrollment_expires_at=utcnow() + timedelta(days=1),
        )
        db.add(other)
        db.flush()
        enrollment(db, other, vector(0.9))
        item = detection(db, photo(db, event_index), vector())
        refresh_enrollment_matches(db, who, vector(-1.0), previous_embedding=vector(0.81))
        match = db.scalar(select(FaceMatch).where(FaceMatch.detection_id == item.id))
        assert match.participant_id == other.id
        assert match.state == "high"


def test_duplicate_queued_job_reuses_processed_photo(event_index):
    with SessionLocal() as db:
        row = photo(db, event_index)
        job = ProcessingJob(
            organization_id=row.organization_id, event_id=row.event_id, photo_id=row.id, job_type="ML_PROCESS"
        )
        db.add(job)
        db.commit()
        job_id = job.id
    with patch("app.worker.ml_faces") as inference, patch.object(storage, "read") as read:
        process_job(job_id)
    inference.assert_not_called()
    read.assert_not_called()
    with SessionLocal() as db:
        assert db.get(ProcessingJob, job_id).status == "completed"
        assert db.get(ProcessingJob, job_id).attempt == 0


def test_completed_selfie_calls_model_once_and_matches_persisted_event_faces(event_index):
    with SessionLocal() as db:
        row = photo(db, event_index)
        item = detection(db, row, vector())
        identity = index_detection(db, item, vector(), [], {})
        db.add(
            Consent(
                participant_id=event_index.participant_id,
                organization_id=event_index.organization_id,
                event_id=event_index.event_id,
                accepted=True,
                policy_version=f"{settings.consent_policy_version}:org-1",
                accepted_at=utcnow(),
            )
        )
        db.commit()
        identity_id = identity.id
    image = io.BytesIO()
    Image.new("RGB", (160, 160), "white").save(image, format="JPEG")
    result = {"box": {"x_min": 0, "y_min": 0, "x_max": 120, "y_max": 120, "probability": 0.99}, "embedding": vector()}
    with (
        patch("app.v2.ml_embedding", return_value=result) as selfie_inference,
        patch("app.worker.ml_faces") as event_inference,
        patch.object(storage, "read") as read,
    ):
        with TestClient(app) as client:
            response = client.post(
                f"/api/v2/public/enrollment/{event_index.token}/complete",
                files={"selfie": ("selfie.jpg", image.getvalue(), "image/jpeg")},
            )
    assert response.status_code == 200, response.text
    assert response.json()["data"]["matching_results"] == {"unique_faces": 1, "photos": 1, "needs_review": 0}
    selfie_inference.assert_called_once()
    event_inference.assert_not_called()
    read.assert_not_called()
    with SessionLocal() as db:
        assert db.get(UniqueFace, identity_id).occurrence_count == 1
        assert (
            db.scalar(select(func.count(ProcessingJob.id)).where(ProcessingJob.event_id == event_index.event_id)) == 0
        )


def test_recovered_attempt_cannot_overwrite_newer_worker_results(event_index):
    image = io.BytesIO()
    Image.new("RGB", (160, 160), "white").save(image, format="JPEG")
    content = image.getvalue()
    with SessionLocal() as db:
        row = photo(db, event_index, "queued")
        row.sha256 = hashlib.sha256(content).hexdigest()
        row.size_bytes = len(content)
        job = ProcessingJob(
            organization_id=row.organization_id, event_id=row.event_id, photo_id=row.id, job_type="ML_PROCESS"
        )
        db.add(job)
        db.commit()
        job_id = job.id
        storage.put(row.storage_key, content, "image/jpeg")

    def recovered_inference(*args):
        with SessionLocal() as db:
            current = db.get(ProcessingJob, job_id)
            current.attempt += 1
            current.status = "completed"
            db.get(Photo, current.photo_id).processing_status = "ready"
            db.commit()
        return []

    with patch("app.worker.ml_faces", side_effect=recovered_inference):
        process_job(job_id)
    with SessionLocal() as db:
        current = db.get(ProcessingJob, job_id)
        assert current.status == "completed"
        assert current.attempt == 2
        assert db.get(Photo, current.photo_id).thumbnail_storage_key is None


def test_legacy_json_vectors_are_backfilled_without_inference(event_index):
    migration = runpy.run_path(str(Path(__file__).parents[1] / "alembic/versions/20260911_12_embedding_provenance.py"))
    with SessionLocal() as db:
        who = db.get(Participant, event_index.participant_id)
        enrollment(db, who, vector())
        item = detection(db, photo(db, event_index), vector())
        item.embedding_vector = None
        db.flush()
        migration["backfill_detection_vectors"](db.connection())
        db.refresh(item)
        assert list(item.embedding_vector) == pytest.approx(vector())
        assert refresh_enrollment_matches(db, who, vector())["photos"] == 1


def test_export_invalidation_releases_quota_once_and_cancels_rebuild(event_index):
    with SessionLocal() as db:
        organization = db.get(Organization, event_index.organization_id)
        organization.storage_used_bytes = 150
        job = ProcessingJob(organization_id=organization.id, event_id=event_index.event_id, job_type="GALLERY_EXPORT")
        db.add(job)
        db.flush()
        key = f"tests/face-index/{job.id}.zip"
        export = GalleryExport(
            organization_id=organization.id,
            event_id=event_index.event_id,
            participant_id=event_index.participant_id,
            processing_job_id=job.id,
            status="READY",
            storage_key=key,
            size_bytes=100,
            expires_at=utcnow() + timedelta(days=1),
        )
        db.add(export)
        row = photo(db, event_index)
        detection(db, row, vector())
        storage.put(key, b"private export", "application/zip")
        db.scalar(select(Event.id).where(Event.id == event_index.event_id).with_for_update())
        prepare_photo_reindex(db, event_index.event_id, row.id)
        invalidate_event_exports(db, event_index.event_id)
        db.flush()
        assert organization.storage_used_bytes == 50
        assert export.size_bytes == 0
        assert export.storage_key is None
        assert job.status == "CANCELLED"
        assert (
            db.scalar(
                select(func.sum(StorageUsageLedger.bytes)).where(StorageUsageLedger.event_id == event_index.event_id)
            )
            == -100
        )
        with pytest.raises(FileNotFoundError):
            storage.read(key)


@pytest.mark.parametrize("status", ["ACTIVE", "expired", "DELETION_PENDING"])
def test_retention_removes_persisted_identity_embeddings(event_index, status):
    with SessionLocal() as db:
        row = photo(db, event_index)
        item = detection(db, row, vector())
        index_detection(db, item, vector(), [], {})
        event = db.get(Event, event_index.event_id)
        event.status = status
        event.expires_at = date.today() - timedelta(days=1)
        db.commit()
    run_retention()
    with SessionLocal() as db:
        for model in (UniqueFace, UniqueFacePhoto, FaceDetection, FaceEnrollment, Photo):
            assert db.scalar(select(func.count()).select_from(model).where(model.event_id == event_index.event_id)) == 0


def test_concurrent_photo_workers_share_one_identity(event_index):
    job_ids = []
    with SessionLocal() as db:
        for color in ("white", "red"):
            image = io.BytesIO()
            Image.new("RGB", (160, 160), color).save(image, format="JPEG")
            content = image.getvalue()
            row = photo(db, event_index, "queued")
            row.sha256 = hashlib.sha256(content).hexdigest()
            row.size_bytes = len(content)
            storage.put(row.storage_key, content, "image/jpeg")
            job = ProcessingJob(
                organization_id=row.organization_id, event_id=row.event_id, photo_id=row.id, job_type="ML_PROCESS"
            )
            db.add(job)
            db.flush()
            job_ids.append(job.id)
        db.commit()
    barrier = Barrier(2)

    def simultaneous_inference(*args):
        barrier.wait(timeout=10)
        return [
            {"box": {"x_min": 0, "y_min": 0, "x_max": 120, "y_max": 120, "probability": 0.99}, "embedding": vector()}
        ]

    with patch("app.worker.ml_faces", side_effect=simultaneous_inference), ThreadPoolExecutor(max_workers=2) as pool:
        jobs = [pool.submit(process_job, job_id) for job_id in job_ids]
        for job in jobs:
            job.result(timeout=15)
    with SessionLocal() as db:
        for job_id in job_ids:
            job = db.get(ProcessingJob, job_id)
            assert job.status == "completed", job.error
        identities = db.scalars(select(UniqueFace).where(UniqueFace.event_id == event_index.event_id)).all()
        assert len(identities) == 1
        assert identities[0].occurrence_count == 2
        assert len(identities[0].photo_links) == 2


def test_photo_deletion_repairs_and_removes_identity_clusters(event_index):
    with SessionLocal() as db:
        photos = [photo(db, event_index), photo(db, event_index)]
        identities = []
        for row in photos:
            item = detection(db, row, vector())
            identity = index_detection(db, item, vector(), identities, {})
        identity_id = identity.id
        organization = db.get(Organization, event_index.organization_id)
        organization.storage_used_bytes = 2
        db.commit()
        user = SimpleNamespace(id=None, email="administrator@example.com", organization_id=organization.id)
        delete_media(event_index.event_id, photos[0].id, user, db)
        assert db.get(UniqueFace, identity_id).occurrence_count == 1
        delete_media(event_index.event_id, photos[1].id, user, db)
        assert db.get(UniqueFace, identity_id) is None
        assert organization.storage_used_bytes == 0
