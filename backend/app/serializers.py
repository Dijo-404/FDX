from __future__ import annotations

from datetime import date

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .models import (
    Delivery,
    Event,
    FaceDetection,
    FaceMatch,
    Organization,
    Participant,
    Photo,
    ProcessingJob,
    UniqueFace,
    UploadBatch,
    User,
)
from .workflow import (
    ACTIVE_JOB_STATUSES,
    CLOSED_EVENT_STATUSES,
    READY_PHOTO_STATUSES,
    event_delivery_readiness,
    matched_photo_count,
)

GB = 1024**3


def iso(value):
    return value.isoformat() if value else None


def user_json(user: User) -> dict:
    return {
        "id": user.id,
        "name": user.name,
        "email": user.email,
        "role": user.role.value,
        "status": user.status,
        "organizationId": user.organization_id,
        "organizationName": user.organization.name if user.organization else None,
        "organizationType": user.organization.type.value if user.organization else None,
        "lastActive": iso(user.last_active_at),
        "invite": "accepted" if user.password_hash else "pending",
        "createdAt": iso(user.created_at),
    }


def organization_json(db: Session, organization: Organization, *, snapshot: dict | None = None) -> dict:
    snapshot = snapshot if snapshot is not None else organization_summaries(db, [organization.id])[organization.id]
    users, events, next_expiry = snapshot["users"], snapshot["events"], snapshot["expiry"]
    return {
        "id": organization.id,
        "name": organization.name,
        "type": organization.type.value,
        "status": organization.status,
        "users": users,
        "events": events,
        "storageUsedBytes": organization.storage_used_bytes,
        "storageLimitBytes": organization.storage_limit_bytes,
        "storageUsedGB": round(organization.storage_used_bytes / GB, 2),
        "storageLimitGB": round(organization.storage_limit_bytes / GB, 2),
        "retentionDays": organization.retention_days,
        "expiry": iso(organization.expires_at),
        "nextDataExpiry": iso(next_expiry),
        "contactName": organization.contact_name,
        "contactEmail": organization.contact_email,
        "phone": organization.phone,
        "privacyContactEmail": organization.privacy_contact_email or "",
        "privacyContactEmailEffective": organization.privacy_contact_email or organization.contact_email,
        "participantPrivacyNotice": organization.participant_privacy_notice,
        "privacyNoticeVersion": organization.privacy_notice_version,
        "createdAt": iso(organization.created_at),
    }


def event_json(db: Session, event: Event, *, snapshot: dict | None = None) -> dict:
    snapshot = snapshot if snapshot is not None else event_summaries(db, [event.id])[event.id]
    photos, faces, participants, enrolled, matched, delivered = (
        snapshot[key] for key in ("photos", "faces", "participants", "enrolled", "matched", "delivered")
    )
    return {
        "id": event.id,
        "name": event.name,
        "description": event.description,
        "date": iso(event.event_date),
        "location": event.location,
        "retentionDays": event.retention_days,
        "expiresAt": iso(event.expires_at),
        "status": event.status,
        "photos": photos,
        "facesDetected": faces,
        "participants": participants,
        "enrolled": enrolled,
        "matched": matched,
        "delivered": delivered,
        "autoSendGallery": event.auto_send_gallery,
        "deliveryApprovedAt": iso(event.delivery_approved_at),
        "deliveryReadiness": event_delivery_readiness(db, event, snapshot=snapshot),
        "createdAt": iso(event.created_at),
    }


def participant_json(db: Session, participant: Participant, *, matches: int | None = None) -> dict:
    matches = matched_photo_count(db, participant.id) if matches is None else matches
    return {
        "id": participant.id,
        "eventId": participant.event_id,
        "event": participant.event.name,
        "name": participant.name,
        "email": participant.email,
        "enrollment": participant.enrollment_status,
        "delivery": participant.delivery_status,
        "matches": matches,
        "uploadedAt": iso(participant.created_at),
    }


def organization_summaries(db: Session, ids: list[str]) -> dict[str, dict]:
    result = {key: {"users": 0, "events": 0, "expiry": None} for key in ids}
    if not ids:
        return result
    for key, count in db.execute(
        select(User.organization_id, func.count(User.id))
        .where(User.organization_id.in_(ids))
        .group_by(User.organization_id)
    ):
        result[key]["users"] = count
    for key, count, expiry in db.execute(
        select(
            Event.organization_id,
            func.count(Event.id),
            func.min(Event.expires_at).filter(
                Event.expires_at >= date.today(), func.upper(Event.status).notin_(CLOSED_EVENT_STATUSES)
            ),
        )
        .where(Event.organization_id.in_(ids))
        .group_by(Event.organization_id)
    ):
        result[key].update(events=count, expiry=expiry)
    return result


def organizations_json(db: Session, rows: list[Organization]) -> list[dict]:
    summaries = organization_summaries(db, [row.id for row in rows])
    return [organization_json(db, row, snapshot=summaries[row.id]) for row in rows]


def event_summaries(db: Session, ids: list[str]) -> dict[str, dict]:
    result = {
        key: dict(
            photos=0,
            ready=0,
            failed=0,
            uploads=0,
            jobs=0,
            faces=0,
            participants=0,
            enrolled=0,
            matched=0,
            delivered=0,
            states={},
        )
        for key in ids
    }
    if not ids:
        return result
    groups = [
        (
            Photo,
            ["photos", "ready", "failed"],
            [
                func.count(Photo.id),
                func.count(Photo.id).filter(func.lower(Photo.processing_status).in_(READY_PHOTO_STATUSES)),
                func.count(Photo.id).filter(func.lower(Photo.processing_status).in_(("failed", "dead_lettered"))),
            ],
        ),
        (UniqueFace, ["faces"], [func.count(UniqueFace.id)]),
        (
            Participant,
            ["participants", "enrolled"],
            [
                func.count(Participant.id),
                func.count(Participant.id).filter(Participant.enrollment_status == "verified"),
            ],
        ),
        (
            FaceMatch,
            ["matched"],
            [func.count(func.distinct(FaceMatch.participant_id)).filter(FaceMatch.state == "high")],
        ),
        (
            UploadBatch,
            ["uploads"],
            [func.count(UploadBatch.id).filter(UploadBatch.status.notin_(("COMPLETE", "CANCELLED", "EXPIRED")))],
        ),
        (
            ProcessingJob,
            ["jobs"],
            [
                func.count(ProcessingJob.id).filter(
                    ProcessingJob.photo_id.is_not(None), func.lower(ProcessingJob.status).in_(ACTIVE_JOB_STATUSES)
                )
            ],
        ),
    ]
    for model, keys, expressions in groups:
        for key, *values in db.execute(
            select(model.event_id, *expressions).where(model.event_id.in_(ids)).group_by(model.event_id)
        ):
            result[key].update(zip(keys, values))
    for key, state, count in db.execute(
        select(Delivery.event_id, Delivery.status, func.count(Delivery.id))
        .where(Delivery.event_id.in_(ids))
        .group_by(Delivery.event_id, Delivery.status)
    ):
        result[key]["states"][state] = count
        if state == "delivered":
            result[key]["delivered"] = count
    return result


def events_json(db: Session, rows: list[Event]) -> list[dict]:
    summaries = event_summaries(db, [row.id for row in rows])
    return [event_json(db, row, snapshot=summaries[row.id]) for row in rows]


def participants_json(db: Session, rows: list[Participant]) -> list[dict]:
    ids = [row.id for row in rows]
    counts = (
        dict(
            db.execute(
                select(FaceMatch.participant_id, func.count(func.distinct(FaceDetection.photo_id)))
                .join(FaceDetection, FaceDetection.id == FaceMatch.detection_id)
                .where(FaceMatch.participant_id.in_(ids), FaceMatch.state == "high")
                .group_by(FaceMatch.participant_id)
            ).all()
        )
        if ids
        else {}
    )
    return [participant_json(db, row, matches=counts.get(row.id, 0)) for row in rows]
