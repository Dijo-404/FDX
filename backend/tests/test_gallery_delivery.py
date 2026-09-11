import hashlib
import io
import os
import secrets
import zipfile
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from dataclasses import replace
from datetime import date, timedelta
from unittest.mock import Mock, patch

from app.auth import hash_password, new_opaque_token, token_pair
from app.config import settings
from app.database import SessionLocal
from app.face_index import refresh_enrollment_matches
from app.integrations import Storage, storage
from app.main import app
from app.models import (
    Delivery,
    EmailOutbox,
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
    StorageReservation,
    UploadBatch,
    User,
    UserRole,
    utcnow,
)
from app.worker import finalize_ready_events, process_gallery_export, process_job, retry_failed_emails
from app.workflow import (
    event_delivery_readiness,
    finalize_event_processing,
    queue_gallery_delivery,
    require_event_delivery_ready,
)
from fastapi.testclient import TestClient
from PIL import Image
from sqlalchemy import delete, func, select

TEST_PASSWORD = f"Test-{secrets.token_urlsafe(24)}"


def seed_gallery(photo_statuses: list[str], *, match_all: bool = False):
    suffix = new_opaque_token()[0][:12]
    raw_gallery_token, gallery_token_hash = new_opaque_token()
    raw_enrollment_token, enrollment_token_hash = new_opaque_token()
    with SessionLocal() as db:
        organization = Organization(
            name=f"Gallery workflow tenant {suffix}",
            type=OrganizationType.COMPANY,
            contact_email=f"gallery-{suffix}@example.com",
        )
        db.add(organization)
        db.flush()
        user = User(
            organization_id=organization.id,
            name="Gallery Admin",
            email=f"gallery-admin-{suffix}@example.com",
            password_hash=hash_password(TEST_PASSWORD),
            role=UserRole.ORG_ADMIN,
            status="active",
        )
        event = Event(
            organization_id=organization.id,
            name=f"Gallery event {suffix}",
            event_date=date.today(),
            retention_days=30,
            expires_at=date.today() + timedelta(days=30),
            status="PROCESSING",
        )
        db.add_all([user, event])
        db.flush()
        participant = Participant(
            organization_id=organization.id,
            event_id=event.id,
            name="Gallery Participant",
            email=f"participant-{suffix}@example.com",
            enrollment_status="verified",
            enrollment_token_hash=enrollment_token_hash,
            enrollment_expires_at=utcnow() + timedelta(days=1),
        )
        db.add(participant)
        db.flush()
        delivery = Delivery(
            organization_id=organization.id,
            event_id=event.id,
            participant_id=participant.id,
            gallery_token_hash=gallery_token_hash,
            status="ready",
            expires_at=utcnow() + timedelta(days=7),
        )
        db.add(delivery)
        photo_ids = []
        storage_keys = []
        for index, status in enumerate(photo_statuses):
            storage_key = f"tests/{suffix}/photo-{index}.jpg"
            photo = Photo(
                organization_id=organization.id,
                event_id=event.id,
                filename=f"photo-{index}.jpg",
                storage_key=storage_key,
                content_type="image/jpeg",
                size_bytes=7,
                sha256=(f"{index}{suffix}" * 6)[:64],
                processing_status=status,
            )
            db.add(photo)
            db.flush()
            photo_ids.append(photo.id)
            storage_keys.append(storage_key)
            if index == 0 or match_all:
                detection = FaceDetection(
                    organization_id=organization.id,
                    event_id=event.id,
                    photo_id=photo.id,
                    box={"probability": 0.99},
                    embedding=[1.0] + [0.0] * 511,
                    embedding_vector=[1.0] + [0.0] * 511,
                    detector_confidence=0.99,
                )
                db.add(detection)
                db.flush()
                db.add(
                    FaceMatch(
                        organization_id=organization.id,
                        event_id=event.id,
                        detection_id=detection.id,
                        participant_id=participant.id,
                        confidence=0.99,
                        state="high",
                    )
                )
        db.commit()
        return {
            "organization_id": organization.id,
            "event_id": event.id,
            "participant_id": participant.id,
            "delivery_id": delivery.id,
            "photo_ids": photo_ids,
            "storage_keys": storage_keys,
            "raw_gallery_token": raw_gallery_token,
            "raw_enrollment_token": raw_enrollment_token,
            "access_token": token_pair(user)["access_token"],
        }


def cleanup_gallery(seed: dict) -> None:
    with SessionLocal() as db:
        export_keys = db.scalars(
            select(GalleryExport.storage_key).where(
                GalleryExport.event_id == seed["event_id"],
                GalleryExport.storage_key.is_not(None),
            )
        ).all()
        db.execute(delete(Event).where(Event.id == seed["event_id"]))
        db.execute(delete(User).where(User.organization_id == seed["organization_id"]))
        db.execute(delete(Organization).where(Organization.id == seed["organization_id"]))
        db.commit()
    for storage_key in [*seed["storage_keys"], *export_keys]:
        storage.delete(storage_key)


def test_gallery_email_waits_for_every_event_photo_to_be_ready():
    seed = seed_gallery(["ready", "queued"])
    headers = {"Authorization": f"Bearer {seed['access_token']}"}
    try:
        with TestClient(app) as client:
            legacy = client.post(
                f"/api/organization/deliveries/{seed['participant_id']}/send",
                headers=headers,
            )
            assert legacy.status_code == 409
            legacy_body = legacy.json()
            legacy_message = legacy_body.get("detail") or legacy_body["error"]["message"]
            assert "1/2 ready" in legacy_message

            versioned = client.post(
                f"/api/v2/events/{seed['event_id']}/deliveries/send",
                headers=headers,
            )
            assert versioned.status_code == 409
            assert "1/2 ready" in versioned.json()["error"]["message"]

        with SessionLocal() as db:
            email_count = db.scalar(
                select(func.count(EmailOutbox.id)).where(EmailOutbox.delivery_id == seed["delivery_id"])
            )
            assert email_count == 0
            assert db.get(Delivery, seed["delivery_id"]).status == "ready"
    finally:
        cleanup_gallery(seed)


def test_gallery_email_can_send_after_every_event_photo_is_ready():
    seed = seed_gallery(["ready", "ready"])
    headers = {"Authorization": f"Bearer {seed['access_token']}"}
    try:
        with patch("app.main.dispatch_email") as dispatch:
            with TestClient(app) as client:
                response = client.post(
                    f"/api/organization/deliveries/{seed['participant_id']}/send",
                    headers=headers,
                )
                assert response.status_code == 200
            dispatch.assert_not_called()

        with SessionLocal() as db:
            emails = db.scalars(select(EmailOutbox).where(EmailOutbox.delivery_id == seed["delivery_id"])).all()
            assert len(emails) == 1
            assert emails[0].status == "queued"
            assert db.get(Delivery, seed["delivery_id"]).status == "queued"
    finally:
        cleanup_gallery(seed)


def test_selected_gallery_export_contains_only_authorized_requested_photos():
    seed = seed_gallery(["ready", "ready"], match_all=True)
    for index, storage_key in enumerate(seed["storage_keys"]):
        storage.put(storage_key, f"photo-{index}".encode(), "image/jpeg")
    token = seed["raw_gallery_token"]
    try:
        with TestClient(app) as client:
            enrollment_download = client.post(
                f"/api/v2/public/enrollment/{seed['raw_enrollment_token']}/download",
                json={"media_ids": seed["photo_ids"]},
            )
            assert enrollment_download.status_code == 200
            with zipfile.ZipFile(io.BytesIO(enrollment_download.content)) as archive:
                assert len(archive.namelist()) == 2

            first = client.post(
                f"/api/v2/public/gallery/{token}/exports",
                json={"media_ids": [seed["photo_ids"][0]]},
            )
            assert first.status_code == 202
            first_export_id = first.json()["data"]["export_id"]

            repeated = client.post(
                f"/api/v2/public/gallery/{token}/exports",
                json={"media_ids": [seed["photo_ids"][0], seed["photo_ids"][0]]},
            )
            assert repeated.status_code == 202
            assert repeated.json()["data"]["export_id"] == first_export_id

            second = client.post(
                f"/api/v2/public/gallery/{token}/exports",
                json={"media_ids": [seed["photo_ids"][1]]},
            )
            assert second.status_code == 202
            assert second.json()["data"]["export_id"] != first_export_id

            missing = client.post(
                f"/api/v2/public/gallery/{token}/exports",
                json={"media_ids": ["not-an-authorized-photo"]},
            )
            assert missing.status_code == 404

        with SessionLocal() as db:
            first_export = db.get(GalleryExport, first_export_id)
            assert first_export.photo_ids == [seed["photo_ids"][0]]
            first_job_id = first_export.processing_job_id

        process_gallery_export(first_job_id)

        with SessionLocal() as db:
            first_export = db.get(GalleryExport, first_export_id)
            assert first_export.status == "READY"
            content, _ = storage.read(first_export.storage_key)
        with zipfile.ZipFile(io.BytesIO(content)) as archive:
            names = archive.namelist()
            assert len(names) == 1
            assert names[0].endswith("photo-0.jpg")
    finally:
        cleanup_gallery(seed)


def add_open_batch(seed, *, expected_files=1):
    with SessionLocal() as db:
        batch = UploadBatch(
            organization_id=seed["organization_id"],
            event_id=seed["event_id"],
            created_by=db.scalar(select(User.id).where(User.organization_id == seed["organization_id"])),
            expected_files=expected_files,
            reserved_bytes=100,
            status="UPLOADING",
            manifest=[],
        )
        db.add(batch)
        db.flush()
        db.add(
            StorageReservation(
                organization_id=seed["organization_id"],
                event_id=seed["event_id"],
                upload_batch_id=batch.id,
                bytes=100,
                status="RESERVED",
                expires_at=utcnow() + timedelta(hours=1),
            )
        )
        db.commit()
        return batch.id


def test_results_wait_for_open_upload_even_when_existing_photos_are_ready():
    seed = seed_gallery(["ready"])
    add_open_batch(seed)
    headers = {"Authorization": f"Bearer {seed['access_token']}"}
    try:
        with TestClient(app) as client:
            response = client.post(f"/api/v2/events/{seed['event_id']}/deliveries/send", headers=headers)
            assert response.status_code == 409
            assert "active uploads" in response.json()["error"]["message"]
            legacy = client.post(f"/api/organization/deliveries/{seed['participant_id']}/send", headers=headers)
            assert legacy.status_code == 409
        with SessionLocal() as db:
            event = db.get(Event, seed["event_id"])
            event.auto_send_gallery = True
            db.flush()
            assert finalize_event_processing(db, event) == 0
            assert not event_delivery_readiness(db, event)["ready"]
            assert (
                db.scalar(select(func.count(EmailOutbox.id)).where(EmailOutbox.delivery_id == seed["delivery_id"])) == 0
            )
    finally:
        cleanup_gallery(seed)


def test_upload_complete_rejects_a_partial_manifest():
    seed = seed_gallery(["ready"])
    batch_id = add_open_batch(seed, expected_files=2)
    try:
        with TestClient(app) as client:
            response = client.post(
                f"/api/v2/events/{seed['event_id']}/upload-batches/{batch_id}/complete",
                headers={"Authorization": f"Bearer {seed['access_token']}"},
            )
            assert response.status_code == 409
            assert "Every expected file" in response.json()["error"]["message"]
        with SessionLocal() as db:
            assert db.get(UploadBatch, batch_id).status == "UPLOADING"
    finally:
        cleanup_gallery(seed)


def test_manual_approval_is_default_and_repeated_approval_does_not_resend():
    seed = seed_gallery(["ready"])
    headers = {"Authorization": f"Bearer {seed['access_token']}"}
    try:
        with SessionLocal() as db:
            event = db.get(Event, seed["event_id"])
            assert event.auto_send_gallery is False
            assert finalize_event_processing(db, event) == 0
            db.commit()
            assert event.status == "READY_TO_DELIVER"
            assert event_delivery_readiness(db, event)["state"] == "awaiting_approval"
        with TestClient(app) as client:
            first = client.post(f"/api/v2/events/{seed['event_id']}/deliveries/send", headers=headers)
            assert first.status_code == 202
            assert first.json()["data"]["deliveries_queued"] == 1
            second = client.post(f"/api/v2/events/{seed['event_id']}/deliveries/send", headers=headers)
            assert second.status_code == 202
            assert second.json()["data"]["deliveries_queued"] == 0
        with SessionLocal() as db:
            assert db.get(Event, seed["event_id"]).delivery_approved_at is not None
            assert (
                db.scalar(select(func.count(EmailOutbox.id)).where(EmailOutbox.delivery_id == seed["delivery_id"])) == 1
            )
    finally:
        cleanup_gallery(seed)


def test_auto_send_queues_only_after_completion_and_only_once():
    seed = seed_gallery(["ready", "queued"])
    headers = {"Authorization": f"Bearer {seed['access_token']}"}
    try:
        with TestClient(app) as client:
            response = client.patch(
                f"/api/v2/events/{seed['event_id']}/delivery-settings",
                json={"auto_send_gallery": True},
                headers=headers,
            )
            assert response.status_code == 200
            assert response.json()["data"]["autoSendGallery"] is True
            assert response.json()["data"]["deliveryReadiness"]["ready"] is False
        with SessionLocal() as db:
            assert (
                db.scalar(select(func.count(EmailOutbox.id)).where(EmailOutbox.delivery_id == seed["delivery_id"])) == 0
            )
            db.get(Photo, seed["photo_ids"][1]).processing_status = "ready"
            db.commit()
        finalize_ready_events()
        finalize_ready_events()
        with SessionLocal() as db:
            emails = db.scalars(select(EmailOutbox).where(EmailOutbox.delivery_id == seed["delivery_id"])).all()
            assert len(emails) == 1
            assert emails[0].status == "queued"
            assert db.get(Event, seed["event_id"]).status == "DELIVERING"
        with patch("app.integrations.settings", replace(settings, email_provider="outbox")):
            retry_failed_emails()
        with SessionLocal() as db:
            assert db.get(Delivery, seed["delivery_id"]).status == "delivered"
    finally:
        cleanup_gallery(seed)


def test_late_enrollment_prepares_manual_gallery_without_resending_delivered_galleries():
    seed = seed_gallery(["ready"])
    headers = {"Authorization": f"Bearer {seed['access_token']}"}
    try:
        with TestClient(app) as client:
            assert client.post(f"/api/v2/events/{seed['event_id']}/deliveries/send", headers=headers).status_code == 202
        with patch("app.integrations.settings", replace(settings, email_provider="outbox")):
            retry_failed_emails()
        finalize_ready_events()
        with SessionLocal() as db:
            event = db.get(Event, seed["event_id"])
            assert event.status == "DELIVERED"
            original_token_hash = db.get(Delivery, seed["delivery_id"]).gallery_token_hash
            token, token_hash = new_opaque_token()
            participant = Participant(
                organization_id=event.organization_id,
                event_id=event.id,
                name="Late participant",
                email=f"late-{token[:12]}@example.com",
                enrollment_status="verified",
                enrollment_token_hash=token_hash,
                enrollment_expires_at=utcnow() + timedelta(days=1),
            )
            db.add(participant)
            db.flush()
            embedding = [-1.0] + [0.0] * 511
            db.add_all(
                [
                    FaceEnrollment(
                        participant_id=participant.id,
                        organization_id=event.organization_id,
                        event_id=event.id,
                        storage_key=f"tests/{event.id}/late-selfie.jpg",
                        embedding=embedding,
                        embedding_vector=embedding,
                        detector_confidence=0.99,
                    ),
                    FaceDetection(
                        organization_id=event.organization_id,
                        event_id=event.id,
                        photo_id=seed["photo_ids"][0],
                        box={"probability": 0.99},
                        embedding=embedding,
                        embedding_vector=embedding,
                        detector_confidence=0.99,
                    ),
                ]
            )
            assert refresh_enrollment_matches(db, participant, embedding)["photos"] == 1
            db.commit()
            participant_id = participant.id
        finalize_ready_events()
        with SessionLocal() as db:
            gallery = db.scalar(select(Delivery).where(Delivery.participant_id == participant_id))
            assert gallery is not None
            assert gallery.status == "ready"
            event = db.get(Event, seed["event_id"])
            assert event_delivery_readiness(db, event)["state"] == "awaiting_approval"
            assert db.scalar(select(func.count(EmailOutbox.id)).where(EmailOutbox.delivery_id == gallery.id)) == 0
        with TestClient(app) as client:
            first = client.post(f"/api/v2/events/{seed['event_id']}/deliveries/send", headers=headers)
            assert first.status_code == 202
            assert first.json()["data"]["deliveries_queued"] == 1
            second = client.post(f"/api/v2/events/{seed['event_id']}/deliveries/send", headers=headers)
            assert second.json()["data"]["deliveries_queued"] == 0
        with SessionLocal() as db:
            original = db.get(Delivery, seed["delivery_id"])
            assert original.status == "delivered"
            assert original.gallery_token_hash == original_token_hash
            assert db.scalar(select(func.count(EmailOutbox.id)).where(EmailOutbox.delivery_id == original.id)) == 1
    finally:
        cleanup_gallery(seed)


def test_delivery_settings_require_tenant_admin():
    seed = seed_gallery(["ready"])
    other = seed_gallery(["ready"])
    try:
        with TestClient(app) as client:
            wrong_tenant = client.patch(
                f"/api/v2/events/{seed['event_id']}/delivery-settings",
                json={"auto_send_gallery": True},
                headers={"Authorization": f"Bearer {other['access_token']}"},
            )
            assert wrong_tenant.status_code == 404
        with SessionLocal() as db:
            user = db.scalar(select(User).where(User.organization_id == seed["organization_id"]))
            user.role = UserRole.STAFF
            db.commit()
            staff_token = token_pair(user)["access_token"]
        with TestClient(app) as client:
            response = client.patch(
                f"/api/v2/events/{seed['event_id']}/delivery-settings",
                json={"auto_send_gallery": True},
                headers={"Authorization": f"Bearer {staff_token}"},
            )
            assert response.status_code == 403
    finally:
        cleanup_gallery(seed)
        cleanup_gallery(other)


def test_processing_counts_ignore_old_failed_attempts_and_pending_jobs_block_send():
    seed = seed_gallery(["ready"])
    try:
        with SessionLocal() as db:
            old_job = ProcessingJob(
                organization_id=seed["organization_id"],
                event_id=seed["event_id"],
                photo_id=seed["photo_ids"][0],
                job_type="ML_PROCESS",
                status="DEAD_LETTERED",
            )
            db.add(old_job)
            db.commit()
        with TestClient(app) as client:
            headers = {"Authorization": f"Bearer {seed['access_token']}"}
            response = client.get(f"/api/v2/events/{seed['event_id']}/processing", headers=headers)
            assert response.status_code == 200
            assert response.json()["data"]["photos_failed"] == 0
        with SessionLocal() as db:
            db.add(
                ProcessingJob(
                    organization_id=seed["organization_id"],
                    event_id=seed["event_id"],
                    photo_id=seed["photo_ids"][0],
                    job_type="ML_PROCESS",
                    status="queued",
                )
            )
            db.commit()
        with TestClient(app) as client:
            response = client.post(f"/api/v2/events/{seed['event_id']}/deliveries/send", headers=headers)
            assert response.status_code == 409
    finally:
        cleanup_gallery(seed)


def test_queued_gallery_pauses_if_new_upload_starts():
    seed = seed_gallery(["ready"])
    try:
        with TestClient(app) as client:
            headers = {"Authorization": f"Bearer {seed['access_token']}"}
            assert client.post(f"/api/v2/events/{seed['event_id']}/deliveries/send", headers=headers).status_code == 202
            response = client.post(
                f"/api/v2/events/{seed['event_id']}/upload-batches",
                json={"expected_files": 1, "reserved_bytes": 100},
                headers=headers,
            )
            assert response.status_code == 201
        with patch("app.integrations.settings", replace(settings, email_provider="outbox")):
            retry_failed_emails()
        with SessionLocal() as db:
            assert db.get(Event, seed["event_id"]).delivery_approved_at is None
            mail = db.scalar(select(EmailOutbox).where(EmailOutbox.delivery_id == seed["delivery_id"]))
            assert mail.status == "queued"
            assert mail.sent_at is None
    finally:
        cleanup_gallery(seed)


def test_worker_finishes_face_processing_before_queuing_automatic_results():
    seed = seed_gallery(["queued"])
    content = io.BytesIO()
    Image.new("RGB", (160, 160), color="white").save(content, format="JPEG")
    photo_bytes = content.getvalue()
    storage.put(seed["storage_keys"][0], photo_bytes, "image/jpeg")
    try:
        with SessionLocal() as db:
            photo = db.get(Photo, seed["photo_ids"][0])
            photo.sha256 = hashlib.sha256(photo_bytes).hexdigest()
            photo.size_bytes = len(photo_bytes)
            event = db.get(Event, seed["event_id"])
            event.auto_send_gallery = True
            enrollment = FaceEnrollment(
                participant_id=seed["participant_id"],
                organization_id=seed["organization_id"],
                event_id=seed["event_id"],
                storage_key=f"tests/{seed['event_id']}/enrollment.jpg",
                embedding=[1.0] + [0.0] * 511,
                embedding_vector=[1.0] + [0.0] * 511,
                detector_confidence=0.99,
            )
            job = ProcessingJob(
                organization_id=seed["organization_id"],
                event_id=seed["event_id"],
                photo_id=photo.id,
                job_type="ML_PROCESS",
                status="queued",
            )
            db.add_all([enrollment, job])
            db.commit()
            job_id = job.id
        result = {
            "box": {"x_min": 0, "y_min": 0, "x_max": 150, "y_max": 150, "probability": 0.99},
            "embedding": [1.0] + [0.0] * 511,
        }
        with patch("app.worker.ml_faces", return_value=[result]), patch("app.worker.dispatch_email") as dispatch:
            process_job(job_id)
            process_job(job_id)
            dispatch.assert_not_called()
        with SessionLocal() as db:
            job = db.get(ProcessingJob, job_id)
            assert job.status == "completed", job.error
            assert job.attempt == 1
            photo = db.get(Photo, seed["photo_ids"][0])
            assert photo.processing_status == "ready"
            seed["storage_keys"].append(photo.thumbnail_storage_key)
            assert photo.thumbnail_size_bytes > 0
            assert db.get(Event, seed["event_id"]).status == "DELIVERING"
            assert (
                db.scalar(select(func.count(EmailOutbox.id)).where(EmailOutbox.delivery_id == seed["delivery_id"])) == 1
            )
    finally:
        cleanup_gallery(seed)


def test_failed_photos_hold_automatic_delivery_and_manual_retry_updates_counts():
    seed = seed_gallery(["failed"])
    try:
        with SessionLocal() as db:
            db.get(Event, seed["event_id"]).auto_send_gallery = True
            job = ProcessingJob(
                organization_id=seed["organization_id"],
                event_id=seed["event_id"],
                photo_id=seed["photo_ids"][0],
                job_type="ML_PROCESS",
                status="DEAD_LETTERED",
                attempt=5,
                completed_at=utcnow(),
            )
            db.add(job)
            db.commit()
            job_id = job.id
        finalize_ready_events()
        with SessionLocal() as db:
            assert (
                db.scalar(select(func.count(EmailOutbox.id)).where(EmailOutbox.delivery_id == seed["delivery_id"])) == 0
            )
        with TestClient(app) as client:
            response = client.post(
                f"/api/v2/events/{seed['event_id']}/processing/jobs/{job_id}/retry",
                headers={"Authorization": f"Bearer {seed['access_token']}"},
            )
            assert response.status_code == 202
        with SessionLocal() as db:
            job = db.get(ProcessingJob, job_id)
            assert job.attempt == 0
            assert job.completed_at is None
            assert db.get(Photo, seed["photo_ids"][0]).processing_status == "queued"
            readiness = event_delivery_readiness(db, db.get(Event, seed["event_id"]))
            assert readiness["photosFailed"] == 0
            assert readiness["activeJobs"] == 1
            assert readiness["ready"] is False
    finally:
        cleanup_gallery(seed)


def test_concurrent_approvals_queue_one_email_and_preserve_one_gallery_token():
    seed = seed_gallery(["ready"])

    def approve(_):
        with SessionLocal() as db:
            event = require_event_delivery_ready(db, seed["event_id"])
            event.delivery_approved_at = utcnow()
            result = queue_gallery_delivery(db, db.get(Delivery, seed["delivery_id"]), ready_event=event)
            db.commit()
            return result

    try:
        with ThreadPoolExecutor(max_workers=2) as executor:
            results = list(executor.map(approve, range(2)))
        assert sum(bool(result) for result in results) == 1
        with SessionLocal() as db:
            mails = db.scalars(select(EmailOutbox).where(EmailOutbox.delivery_id == seed["delivery_id"])).all()
            assert len(mails) == 1
            assert next(result for result in results if result) in mails[0].html
    finally:
        cleanup_gallery(seed)


def test_large_gallery_export_streams_selected_photos_and_download_in_bounded_chunks():
    seed = seed_gallery(["ready", "ready"], match_all=True)
    selected_content = os.urandom(1024 * 1024) * 9
    storage.put(seed["storage_keys"][0], b"unselected-photo", "image/jpeg")
    storage.put(seed["storage_keys"][1], selected_content, "image/jpeg")
    original_open = storage.open_read
    original_put_file = storage.put_file
    reads, uploaded_sizes = [], []

    class BoundedReader:
        def __init__(self, source, key):
            self.source, self.key = source, key

        def read(self, size=-1):
            assert 0 < size <= 1024 * 1024, "Export storage reads must use bounded chunks"
            reads.append((self.key, size))
            return self.source.read(size)

    @contextmanager
    def bounded_open(key):
        with original_open(key) as source:
            yield BoundedReader(source, key)

    def upload_file(key, source, content_type):
        assert source.fileno() >= 0, "ZIP must be stored on disk"
        assert source.tell() == 0
        source.seek(0, 2)
        uploaded_sizes.append(source.tell())
        assert source.tell() > 8 * 1024 * 1024
        source.seek(0)
        original_put_file(key, BoundedReader(source, key), content_type)

    token = seed["raw_gallery_token"]
    try:
        with TestClient(app) as client:
            response = client.post(
                f"/api/v2/public/gallery/{token}/exports", json={"media_ids": [seed["photo_ids"][1]]}
            )
            assert response.status_code == 202
            export_id = response.json()["data"]["export_id"]
        with SessionLocal() as db:
            job_id = db.get(GalleryExport, export_id).processing_job_id
        with (
            patch.object(storage, "read", side_effect=AssertionError("Unbounded storage.read is forbidden")),
            patch.object(storage, "put", side_effect=AssertionError("Byte-buffer upload is forbidden")),
            patch.object(storage, "open_read", side_effect=bounded_open),
            patch.object(storage, "put_file", side_effect=upload_file),
        ):
            process_gallery_export(job_id)
            with SessionLocal() as db:
                export = db.get(GalleryExport, export_id)
                assert export.status == "READY", export.error
                assert export.size_bytes == uploaded_sizes[0]
                archive_key = export.storage_key
            with TestClient(app) as client:
                response = client.get(f"/api/v2/public/gallery/{token}/exports/{export_id}/download")
                assert response.status_code == 200
                assert int(response.headers["content-length"]) == uploaded_sizes[0]
                with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
                    assert len(archive.namelist()) == 1
                    assert archive.namelist()[0].endswith("photo-1.jpg")
                    assert archive.read(archive.namelist()[0]) == selected_content
        assert seed["storage_keys"][0] not in {key for key, _ in reads}
        assert sum(key == seed["storage_keys"][1] for key, _ in reads) >= 9
        assert sum(key == archive_key for key, _ in reads) >= 9
    finally:
        cleanup_gallery(seed)


def test_s3_file_transfer_uses_bounded_multipart_and_closes_download_body():
    adapter = Storage.__new__(Storage)
    adapter.s3 = Mock()
    content = b"streamed-photo" * 1000
    source = io.BytesIO(content)
    adapter.put_file("exports/selected.zip", source, "application/zip")
    args, kwargs = adapter.s3.upload_fileobj.call_args
    assert args[0] is source
    assert args[2] == "exports/selected.zip"
    assert kwargs["Config"].use_threads is False
    assert kwargs["Config"].max_concurrency == 1
    assert kwargs["Config"].multipart_chunksize == 8 * 1024 * 1024
    assert kwargs["ExtraArgs"] == {"ContentType": "application/zip"}
    adapter.s3.put_object.assert_not_called()
    body = io.BytesIO(content)
    adapter.s3.get_object.return_value = {"Body": body}
    assert b"".join(adapter.iter_bytes("photos/source.jpg", chunk_size=1024)) == content
    assert body.closed
