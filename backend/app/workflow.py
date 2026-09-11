from __future__ import annotations

from datetime import date, datetime, timezone

from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .models import (
    Delivery,
    EmailOutbox,
    Event,
    FaceDetection,
    FaceMatch,
    Participant,
    Photo,
    ProcessingJob,
    UploadBatch,
)

READY_PHOTO_STATUSES = ("ready", "completed")
ACTIVE_JOB_STATUSES = ("queued", "processing", "retry_scheduled", "cancel_requested", "running")
CLOSED_EVENT_STATUSES = {"EXPIRED", "ARCHIVED", "DELETION_PENDING", "DELETED"}


def event_media_readiness(db: Session, event_id: str) -> tuple[int, int]:
    """Return total and successfully processed photo counts for an event."""
    total, ready = db.execute(
        select(
            func.count(Photo.id),
            func.count(Photo.id).filter(func.lower(Photo.processing_status).in_(READY_PHOTO_STATUSES)),
        ).where(Photo.event_id == event_id)
    ).one()
    return int(total or 0), int(ready or 0)


def event_delivery_readiness(db: Session, event: Event, *, snapshot: dict | None = None) -> dict:
    """Read the entire event, including uploads that have no Photo rows yet."""
    if snapshot is not None:
        total, ready, failed, uploads, jobs = (
            snapshot[key] for key in ("photos", "ready", "failed", "uploads", "jobs")
        )
    else:
        total, ready = event_media_readiness(db, event.id)
        failed = (
            db.scalar(
                select(func.count(Photo.id)).where(
                    Photo.event_id == event.id, func.lower(Photo.processing_status).in_(("failed", "dead_lettered"))
                )
            )
            or 0
        )
        uploads = (
            db.scalar(
                select(func.count(UploadBatch.id)).where(
                    UploadBatch.event_id == event.id, UploadBatch.status.notin_(("COMPLETE", "CANCELLED", "EXPIRED"))
                )
            )
            or 0
        )
        jobs = (
            db.scalar(
                select(func.count(ProcessingJob.id)).where(
                    ProcessingJob.event_id == event.id,
                    ProcessingJob.photo_id.is_not(None),
                    func.lower(ProcessingJob.status).in_(ACTIVE_JOB_STATUSES),
                )
            )
            or 0
        )
    eligible = bool(total and total == ready and not uploads and not jobs)
    if event.status.upper() in CLOSED_EVENT_STATUSES or event.expires_at < date.today():
        eligible, state = False, "unavailable"
    elif uploads:
        state = "uploading"
    elif failed:
        state = "processing_failed"
    elif not total:
        state = "no_photos"
    elif not eligible:
        state = "processing"
    else:
        matched = (
            snapshot["matched"]
            if snapshot is not None
            else db.scalar(
                select(FaceMatch.id)
                .where(FaceMatch.event_id == event.id, FaceMatch.participant_id.is_not(None), FaceMatch.state == "high")
                .limit(1)
            )
        )
        states = (
            snapshot["states"]
            if snapshot is not None
            else dict(
                db.execute(
                    select(Delivery.status, func.count(Delivery.id))
                    .where(Delivery.event_id == event.id)
                    .group_by(Delivery.status)
                ).all()
            )
        )
        if not matched:
            state = "no_matches"
        elif states.get("queued"):
            state = "delivering" if event.auto_send_gallery or event.delivery_approved_at else "awaiting_approval"
        elif states and sum(states.values()) == states.get("delivered", 0):
            state = "delivered"
        elif event.auto_send_gallery:
            state = "auto_send_pending"
        else:
            state = "awaiting_approval"
    return {
        "photosTotal": total,
        "photosReady": ready,
        "photosFailed": int(failed),
        "activeUploads": int(uploads),
        "activeJobs": int(jobs),
        "ready": eligible,
        "state": state,
    }


def require_event_delivery_ready(db: Session, event_id: str) -> Event:
    event = db.scalar(select(Event).where(Event.id == event_id).with_for_update())
    if not event:
        raise HTTPException(status_code=404, detail="Event was not found")
    readiness = event_delivery_readiness(db, event)
    if not readiness["ready"]:
        raise HTTPException(
            status_code=409,
            detail=(
                f"Event photos are still processing ({readiness['photosReady']}/{readiness['photosTotal']} ready; "
                f"{readiness['activeUploads']} active uploads, {readiness['activeJobs']} active jobs)"
            ),
        )
    return event


def matched_photo_count(db: Session, participant_id: str) -> int:
    return int(
        db.scalar(
            select(func.count(func.distinct(FaceDetection.photo_id)))
            .join(FaceMatch, FaceMatch.detection_id == FaceDetection.id)
            .where(FaceMatch.participant_id == participant_id, FaceMatch.state == "high")
        )
        or 0
    )


def prepare_event_galleries(db: Session, event: Event) -> list[Delivery]:
    """Caller must hold the event lock, serializing gallery creation and uploads."""
    from .auth import new_opaque_token

    rows = list(db.scalars(select(Delivery).where(Delivery.event_id == event.id)).all())
    existing = {row.participant_id for row in rows}
    participants = db.scalars(
        select(Participant.id)
        .join(FaceMatch, FaceMatch.participant_id == Participant.id)
        .where(FaceMatch.event_id == event.id, FaceMatch.state == "high", Participant.enrollment_status == "verified")
        .distinct()
    ).all()
    for participant_id in participants:
        if participant_id in existing:
            continue
        _, token_hash = new_opaque_token()
        expiry = datetime.combine(event.expires_at, datetime.max.time(), timezone.utc)
        if event.gallery_expires_at:
            expiry = min(expiry, event.gallery_expires_at)
        row = Delivery(
            organization_id=event.organization_id,
            event_id=event.id,
            participant_id=participant_id,
            gallery_token_hash=token_hash,
            status="ready",
            expires_at=expiry,
        )
        db.add(row)
        rows.append(row)
    db.flush()
    return rows


def queue_gallery_delivery(
    db: Session, delivery: Delivery, force: bool = False, *, ready_event: Event | None = None
) -> str | None:
    """Queue a durable result email; duplicate approvals never rotate live links.

    Only the worker dispatches gallery emails after this transaction commits.
    A deliberate resend can replace a sent/failed email, but never a pending one.
    """
    from .auth import new_opaque_token
    from .config import settings
    from .integrations import queue_email
    from .models import utcnow

    event = ready_event or require_event_delivery_ready(db, delivery.event_id)
    if delivery.expires_at <= utcnow() or delivery.participant.enrollment_status != "verified":
        return None
    mails = db.scalars(select(EmailOutbox).where(EmailOutbox.delivery_id == delivery.id)).all()
    if any(mail.status in {"queued", "sending"} for mail in mails):
        return None
    if not force and (mails or delivery.sent_at):
        return None
    count = matched_photo_count(db, delivery.participant_id)
    if not count:
        return None
    # A deliberate resend replaces old retryable messages as well as their token.
    for mail in mails:
        if mail.status == "failed":
            mail.status = "superseded"
            mail.next_attempt_at = None
    raw_token, token_hash = new_opaque_token()
    delivery.gallery_token_hash = token_hash
    delivery.status = "queued"
    delivery.participant.delivery_status = "queued"
    url = f"{settings.frontend_url}/gallery/{raw_token}"
    queue_email(
        db,
        delivery.organization_id,
        delivery.participant.email,
        f"Your photos from {event.name} are ready",
        f"<p>We found {count} photos containing you.</p><p><a href='{url}'>View My Photos</a></p>",
        delivery_id=delivery.id,
    )
    return url


def finalize_event_processing(db: Session, event: Event) -> int:
    """Build complete galleries and queue automatic results under the event lock."""
    if not event_delivery_readiness(db, event)["ready"]:
        return 0
    rows = prepare_event_galleries(db, event)
    queued = 0
    if event.auto_send_gallery:
        for row in rows:
            if queue_gallery_delivery(db, row, ready_event=event):
                queued += 1
    if any(row.status == "queued" for row in rows):
        event.status = "DELIVERING"
    elif rows and all(row.status == "delivered" for row in rows):
        event.status = "DELIVERED"
    else:
        event.status = "READY_TO_DELIVER"
    return queued
