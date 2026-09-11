from datetime import date, timedelta
from types import SimpleNamespace

import pytest
from app.auth import new_opaque_token, token_pair
from app.database import SessionLocal
from app.face_index import invalidate_event_exports
from app.integrations import storage
from app.main import app
from app.models import (
    Event,
    FaceEnrollment,
    GalleryExport,
    Organization,
    OrganizationType,
    Participant,
    ParticipantEnrollmentToken,
    Photo,
    ProcessingJob,
    StorageUsageLedger,
    User,
    UserRole,
    utcnow,
)
from fastapi.testclient import TestClient
from sqlalchemy import delete, func, select


@pytest.fixture
def deletion_data():
    suffix = new_opaque_token()[0][:12]
    keys = []

    def put(name):
        key = f"tests/deletion/{suffix}/{name}"
        content = name.encode()
        storage.put(key, content, "application/octet-stream")
        keys.append(key)
        return key, len(content)

    with SessionLocal() as db:
        organization = Organization(
            name=f"Deletion {suffix}", type=OrganizationType.COMPANY, contact_email=f"{suffix}@example.com"
        )
        db.add(organization)
        db.flush()
        user = User(
            organization_id=organization.id,
            name="Admin",
            email=f"admin-{suffix}@example.com",
            role=UserRole.ORG_ADMIN,
        )
        event = Event(
            organization_id=organization.id,
            name=f"Event {suffix}",
            event_date=date.today(),
            retention_days=30,
            expires_at=date.today() + timedelta(days=30),
        )
        db.add_all([user, event])
        db.flush()
        photo_key, photo_bytes = put("photo.jpg")
        thumbnail_key, thumbnail_bytes = put("thumbnail.webp")
        photo = Photo(
            organization_id=organization.id,
            event_id=event.id,
            filename="photo.jpg",
            storage_key=photo_key,
            size_bytes=photo_bytes,
            thumbnail_storage_key=thumbnail_key,
            thumbnail_size_bytes=thumbnail_bytes,
            content_type="image/jpeg",
            sha256=new_opaque_token()[1],
            processing_status="ready",
        )
        db.add(photo)
        people = []
        billed = photo_bytes + thumbnail_bytes
        for index in range(2):
            person = Participant(
                organization_id=organization.id,
                event_id=event.id,
                name=f"Person {index}",
                email=f"person-{index}-{suffix}@example.com",
                enrollment_token_hash=new_opaque_token()[1],
                enrollment_expires_at=utcnow() + timedelta(days=1),
            )
            db.add(person)
            db.flush()
            selfie_key, selfie_bytes = put(f"selfie-{index}.jpg")
            pending_key, pending_bytes = put(f"pending-{index}.jpg")
            archive_key, archive_bytes = put(f"archive-{index}.zip")
            db.add_all(
                [
                    FaceEnrollment(
                        participant_id=person.id,
                        organization_id=organization.id,
                        event_id=event.id,
                        storage_key=selfie_key,
                        size_bytes=selfie_bytes,
                        embedding=[1.0] + [0.0] * 511,
                        detector_confidence=0.99,
                    ),
                    ParticipantEnrollmentToken(
                        participant_id=person.id,
                        token_hash=new_opaque_token()[1],
                        expires_at=utcnow() + timedelta(days=1),
                        pending_storage_key=pending_key,
                        pending_size_bytes=pending_bytes,
                    ),
                ]
            )
            for archive_number in range(2 if index == 0 else 1):
                job = ProcessingJob(
                    organization_id=organization.id,
                    event_id=event.id,
                    job_type="GALLERY_EXPORT",
                    status="completed",
                )
                db.add(job)
                db.flush()
                db.add(
                    GalleryExport(
                        organization_id=organization.id,
                        event_id=event.id,
                        participant_id=person.id,
                        processing_job_id=job.id,
                        storage_key=archive_key if archive_number == 0 else None,
                        size_bytes=archive_bytes if archive_number == 0 else 999,
                        status="READY" if archive_number == 0 else "EXPIRED",
                        expires_at=utcnow() + timedelta(days=1),
                    )
                )
            billed += selfie_bytes + archive_bytes
            people.append(
                SimpleNamespace(
                    id=person.id, keys=[selfie_key, pending_key, archive_key], billed=selfie_bytes + archive_bytes
                )
            )
        organization.storage_used_bytes = 100 + billed
        db.commit()
        data = SimpleNamespace(
            organization_id=organization.id,
            event_id=event.id,
            people=people,
            photo_id=photo.id,
            photo_keys=[photo_key, thumbnail_key],
            billed=billed,
            keys=keys,
            headers={"Authorization": f"Bearer {token_pair(user)['access_token']}"},
        )
    yield data
    with SessionLocal() as db:
        db.execute(delete(Event).where(Event.organization_id == data.organization_id))
        db.execute(delete(User).where(User.organization_id == data.organization_id))
        db.execute(delete(Organization).where(Organization.id == data.organization_id))
        db.commit()
    for key in keys:
        storage.delete(key)


@pytest.mark.parametrize("invalidate_first", [False, True])
def test_event_deletion_cleans_archives_pending_selfies_and_quota(deletion_data, invalidate_first):
    data = deletion_data
    if invalidate_first:
        with SessionLocal() as db:
            db.scalar(select(Event).where(Event.id == data.event_id).with_for_update())
            invalidate_event_exports(db, data.event_id)
            db.commit()
    client = TestClient(app)
    response = client.delete(f"/api/organization/events/{data.event_id}", headers=data.headers)
    assert response.status_code == 204, response.text
    for key in data.keys:
        with pytest.raises(FileNotFoundError):
            storage.stat(key)
    assert client.delete(f"/api/organization/events/{data.event_id}", headers=data.headers).status_code == 404
    with SessionLocal() as db:
        assert db.get(Event, data.event_id) is None
        assert db.get(Organization, data.organization_id).storage_used_bytes == 100
        assert (
            db.scalar(
                select(func.sum(StorageUsageLedger.bytes)).where(
                    StorageUsageLedger.organization_id == data.organization_id
                )
            )
            == -data.billed
        )


def test_participant_deletion_cleans_only_their_files_and_releases_billed_bytes(deletion_data):
    data = deletion_data
    target, other = data.people
    client = TestClient(app)
    path = f"/api/v2/events/{data.event_id}/participants/{target.id}"
    response = client.delete(path, headers=data.headers)
    assert response.status_code == 204, response.text
    for key in target.keys:
        with pytest.raises(FileNotFoundError):
            storage.stat(key)
    for key in other.keys + data.photo_keys:
        assert storage.stat(key)["size"] > 0
    assert client.delete(path, headers=data.headers).status_code == 404
    with SessionLocal() as db:
        assert db.get(Participant, target.id) is None
        assert db.get(Participant, other.id) is not None
        assert db.get(Photo, data.photo_id) is not None
        assert db.scalar(select(func.count(GalleryExport.id)).where(GalleryExport.participant_id == target.id)) == 0
        assert db.get(Organization, data.organization_id).storage_used_bytes == 100 + data.billed - target.billed
        assert (
            db.scalar(
                select(func.sum(StorageUsageLedger.bytes)).where(
                    StorageUsageLedger.organization_id == data.organization_id
                )
            )
            == -target.billed
        )
