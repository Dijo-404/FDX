from __future__ import annotations

import hashlib
import io
import logging
import os
import shutil
import socket
import tempfile
import time
import zipfile
from concurrent.futures import Future, ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone

from kafka import KafkaConsumer
from kafka.errors import KafkaError
from PIL import Image, ImageOps
from sqlalchemy import delete, func, select

from .config import settings
from .database import SessionLocal
from .face_index import decide_match, finish_photo_reindex, index_detection, prepare_photo_reindex, validate_embedding
from .integrations import dispatch_email, ml_faces, publish_event, queue_email, storage
from .main import audit, bootstrap
from .models import (
    Delivery,
    EmailOutbox,
    Event,
    FaceDetection,
    FaceEnrollment,
    FaceMatch,
    GalleryExport,
    Organization,
    OutboxEvent,
    Participant,
    ParticipantEnrollmentToken,
    Photo,
    ProcessingJob,
    RefreshSession,
    StorageReservation,
    StorageUsageLedger,
    UniqueFace,
    UploadBatch,
    User,
    UserRole,
    utcnow,
)
from .workflow import ACTIVE_JOB_STATUSES, READY_PHOTO_STATUSES, finalize_event_processing

WORKER_NAME = f"ml-{socket.gethostname()}-{os.getpid()}"
logger = logging.getLogger("fdx.worker")


class PermanentJobError(Exception):
    """An invalid input that must not consume the transient retry budget."""


def image_content_type(image: Image.Image) -> str | None:
    """Return the inference MIME type for a Pillow-verified image."""
    # Phones commonly encode multi-picture JPEGs. Pillow identifies these as
    # MPO, but the first frame is a standards-compliant JPEG image and is safe
    # to process through the same detector path.
    return {
        "JPEG": "image/jpeg",
        "MPO": "image/jpeg",
        "PNG": "image/png",
        "WEBP": "image/webp",
    }.get(image.format)


def process_gallery_export(job_id: str) -> None:
    with SessionLocal() as db:
        job = db.scalar(
            select(ProcessingJob)
            .where(
                ProcessingJob.id == job_id,
                ProcessingJob.job_type == "GALLERY_EXPORT",
                ProcessingJob.status.in_(["queued", "RETRY_SCHEDULED"]),
            )
            .with_for_update(skip_locked=True)
        )
        if not job or (job.next_attempt_at and job.next_attempt_at > utcnow()):
            return
        item = db.scalar(select(GalleryExport).where(GalleryExport.processing_job_id == job.id).with_for_update())
        if not item:
            return
        job.status = "processing"
        job.attempt += 1
        job.worker = WORKER_NAME
        job.started_at = utcnow()
        job.heartbeat_at = utcnow()
        item.status = "PROCESSING"
        db.commit()
        try:
            permitted_photos = {
                photo.id: photo
                for photo in db.scalars(
                    select(Photo)
                    .join(FaceDetection, FaceDetection.photo_id == Photo.id)
                    .join(FaceMatch, FaceMatch.detection_id == FaceDetection.id)
                    .where(
                        FaceMatch.event_id == item.event_id,
                        FaceMatch.participant_id == item.participant_id,
                        FaceMatch.state == "high",
                    )
                    .distinct()
                ).all()
            }
            if item.photo_ids is None:
                photos = list(permitted_photos.values())
            else:
                photos = [permitted_photos[photo_id] for photo_id in item.photo_ids if photo_id in permitted_photos]
                if len(photos) != len(item.photo_ids):
                    raise ValueError("One or more selected gallery photos are no longer available")
            # TemporaryFile always stores the archive on disk. Images and the
            # final upload use fixed chunks, so memory does not grow with ZIP size.
            with tempfile.TemporaryFile(mode="w+b") as archive:
                with zipfile.ZipFile(archive, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as bundle:
                    for index, photo in enumerate(photos, start=1):
                        filename = os.path.basename(photo.filename).replace("..", "_") or f"photo-{index}.jpg"
                        name = f"{index:04d}-{photo.id[:8]}-{filename}"
                        with (
                            storage.open_read(photo.storage_key) as source,
                            bundle.open(name, "w", force_zip64=True) as target,
                        ):
                            shutil.copyfileobj(source, target, length=1024 * 1024)
                archive_size = archive.tell()
                archive.seek(0)
                db.scalar(select(Event).where(Event.id == item.event_id).with_for_update())
                authorized_ids = set(
                    db.scalars(
                        select(FaceDetection.photo_id)
                        .join(FaceMatch, FaceMatch.detection_id == FaceDetection.id)
                        .where(
                            FaceMatch.event_id == item.event_id,
                            FaceMatch.participant_id == item.participant_id,
                            FaceMatch.state == "high",
                        )
                    ).all()
                )
                if not {photo.id for photo in photos}.issubset(authorized_ids):
                    raise PermanentJobError("Gallery access changed while the export was being prepared")
                db.refresh(job)
                if job.status == "CANCEL_REQUESTED":
                    job.status = "CANCELLED"
                    job.completed_at = utcnow()
                    item.status = "CANCELLED"
                    db.commit()
                    return
                organization = db.scalar(
                    select(Organization)
                    .where(Organization.id == item.organization_id)
                    .with_for_update()
                    .execution_options(populate_existing=True)
                )
                reserved = (
                    db.scalar(
                        select(func.coalesce(func.sum(StorageReservation.bytes), 0)).where(
                            StorageReservation.organization_id == item.organization_id,
                            StorageReservation.status == "RESERVED",
                            StorageReservation.expires_at > utcnow(),
                        )
                    )
                    or 0
                )
                if organization.storage_used_bytes + reserved + archive_size > organization.storage_limit_bytes:
                    raise ValueError("Organization storage quota would be exceeded by the gallery export")
                key = f"organizations/{item.organization_id}/events/{item.event_id}/exports/{item.id}.zip"
                storage.put_file(key, archive, "application/zip")
                item.storage_key = key
                item.size_bytes = archive_size
                item.status = "READY"
                item.completed_at = utcnow()
                item.error = None
                organization.storage_used_bytes += archive_size
                db.add(
                    StorageUsageLedger(
                        organization_id=item.organization_id,
                        event_id=item.event_id,
                        operation="ADD",
                        bytes=archive_size,
                    )
                )
                job.status = "completed"
                job.progress = 100
                job.progress_current = 100
                job.completed_at = utcnow()
                job.heartbeat_at = utcnow()
                db.commit()
        except Exception as exc:
            db.rollback()
            job = db.get(ProcessingJob, job_id)
            item = db.scalar(select(GalleryExport).where(GalleryExport.processing_job_id == job_id))
            retry_delays = [0, 30, 120, 600, 1800]
            retryable = bool(job and not isinstance(exc, PermanentJobError) and job.attempt < job.max_attempts)
            if job:
                job.status = "RETRY_SCHEDULED" if retryable else "DEAD_LETTERED"
                job.error = str(exc)
                job.next_attempt_at = (
                    utcnow() + timedelta(seconds=retry_delays[min(job.attempt, len(retry_delays) - 1)])
                    if retryable
                    else None
                )
                job.completed_at = None if retryable else utcnow()
            if item:
                item.status = "QUEUED" if retryable else "FAILED"
                item.error = str(exc)
            audit(
                db,
                None,
                "Gallery export failed",
                f"{job_id}: {exc}",
                "danger",
                item.organization_id if item else None,
            )
            db.commit()


def process_job(job_id: str) -> None:
    with SessionLocal() as db:
        job_type = db.scalar(select(ProcessingJob.job_type).where(ProcessingJob.id == job_id))
    if job_type == "GALLERY_EXPORT":
        process_gallery_export(job_id)
        return
    with SessionLocal() as db:
        job = db.scalar(
            select(ProcessingJob)
            .where(
                ProcessingJob.id == job_id,
                ProcessingJob.status.in_(["queued", "RETRY_SCHEDULED"]),
            )
            .with_for_update(skip_locked=True)
        )
        if not job:
            return
        if job.next_attempt_at and job.next_attempt_at > utcnow():
            return
        photo = db.scalar(select(Photo).where(Photo.id == job.photo_id).with_for_update(skip_locked=True))
        if not photo:
            return
        if photo.processing_status.lower() in READY_PHOTO_STATUSES:
            job.status = "completed"
            job.progress = job.progress_current = 100
            job.completed_at = utcnow()
            job.error = None
            job.next_attempt_at = None
            db.commit()
            return
        if db.scalar(
            select(ProcessingJob.id)
            .where(
                ProcessingJob.photo_id == photo.id,
                ProcessingJob.id != job.id,
                ProcessingJob.status.in_(["processing", "CANCEL_REQUESTED"]),
            )
            .limit(1)
        ):
            return
        job.status = "processing"
        job.progress = 10
        job.progress_current = 10
        job.attempt += 1
        claimed_attempt = job.attempt
        job.worker = WORKER_NAME
        job.started_at = utcnow()
        job.heartbeat_at = utcnow()
        photo.processing_status = "processing"
        db.commit()
        logger.info("Started %s job %s for media %s", job.job_type, job.id, photo.id)
        try:
            content, content_type = storage.read(photo.storage_key)
            if hashlib.sha256(content).hexdigest() != photo.sha256:
                raise PermanentJobError("Media checksum does not match the verified upload manifest")
            with Image.open(io.BytesIO(content)) as source:
                detected_type = image_content_type(source)
                if source.width * source.height > settings.max_image_pixels:
                    raise PermanentJobError("Media exceeds the configured pixel limit")
                source.verify()
            if detected_type not in {"image/jpeg", "image/png", "image/webp"}:
                raise PermanentJobError("Media magic bytes are not a supported image type")
            # Browser and operating-system MIME detection is frequently wrong
            # for otherwise valid images. The verified magic bytes are the
            # source of truth for inference and persisted metadata.
            if photo.content_type != detected_type:
                logger.warning(
                    "Correcting media %s content type from %s to %s",
                    photo.id,
                    photo.content_type,
                    detected_type,
                )
                photo.content_type = detected_type
            new_thumbnail = None
            if not photo.thumbnail_storage_key:
                with Image.open(io.BytesIO(content)) as source:
                    thumbnail = ImageOps.exif_transpose(source).convert("RGB")
                    thumbnail.thumbnail((640, 640))
                    output = io.BytesIO()
                    thumbnail.save(output, format="WEBP", quality=82, method=6)
                thumbnail_content = output.getvalue()
                thumbnail_key = (
                    f"organizations/{job.organization_id}/events/{job.event_id}/media/thumbnails/{photo.id}.webp"
                )
                new_thumbnail = (thumbnail_key, thumbnail_content)
            results = ml_faces(content, photo.filename, detected_type)
            # All event mutations use the same lock order as upload/approval.
            event = db.scalar(select(Event).where(Event.id == job.event_id).with_for_update())
            db.refresh(job)
            if (
                job.attempt != claimed_attempt
                or job.worker != WORKER_NAME
                or job.status not in {"processing", "CANCEL_REQUESTED"}
            ):
                return
            if job.status == "CANCEL_REQUESTED":
                job.status = "CANCELLED"
                job.completed_at = utcnow()
                photo.processing_status = "uploaded"
                db.commit()
                return
            if new_thumbnail:
                thumbnail_key, thumbnail_content = new_thumbnail
                organization = db.scalar(
                    select(Organization)
                    .where(Organization.id == job.organization_id)
                    .with_for_update()
                    .execution_options(populate_existing=True)
                )
                reserved = (
                    db.scalar(
                        select(func.coalesce(func.sum(StorageReservation.bytes), 0)).where(
                            StorageReservation.organization_id == job.organization_id,
                            StorageReservation.status == "RESERVED",
                            StorageReservation.expires_at > utcnow(),
                        )
                    )
                    or 0
                )
                if (
                    organization.storage_used_bytes + reserved + len(thumbnail_content)
                    > organization.storage_limit_bytes
                ):
                    raise PermanentJobError("Organization storage quota would be exceeded by photo thumbnail")
                storage.put(thumbnail_key, thumbnail_content, "image/webp")
                photo.thumbnail_storage_key = thumbnail_key
                photo.thumbnail_size_bytes = len(thumbnail_content)
                organization.storage_used_bytes += len(thumbnail_content)
                db.add(
                    StorageUsageLedger(
                        organization_id=job.organization_id,
                        event_id=job.event_id,
                        photo_id=photo.id,
                        operation="ADD",
                        bytes=len(thumbnail_content),
                    )
                )
            enrollments = db.scalars(
                select(FaceEnrollment)
                .join(Participant)
                .where(
                    Participant.event_id == job.event_id,
                    FaceEnrollment.status == "valid",
                    FaceEnrollment.deleted_at.is_(None),
                    FaceEnrollment.expires_at.is_(None) | (FaceEnrollment.expires_at > utcnow()),
                    FaceEnrollment.model_name == "adaface-ir101-ms1mv2",
                    FaceEnrollment.model_version == settings.embedder_model_version,
                )
            ).all()
            unique_faces = prepare_photo_reindex(db, job.event_id, photo.id)
            photo_links = {}
            for face_index, result in enumerate(results):
                validate_embedding(result["embedding"])
                box = result["box"]
                face_width = max(0, int(box.get("x_max", 0) - box.get("x_min", 0)))
                face_height = max(0, int(box.get("y_max", 0) - box.get("y_min", 0)))
                minimum_dimension = min(face_width, face_height)
                probability = float(box["probability"])
                if minimum_dimension < settings.minimum_face_size or probability < settings.minimum_detector_confidence:
                    quality_class = "REJECTED"
                elif minimum_dimension < settings.low_resolution_face_size:
                    quality_class = "LOW_RESOLUTION"
                else:
                    quality_class = "GOOD"
                detection = FaceDetection(
                    organization_id=job.organization_id,
                    event_id=job.event_id,
                    photo_id=photo.id,
                    face_index=face_index,
                    box=box,
                    landmarks=result.get("landmarks"),
                    face_width=face_width,
                    face_height=face_height,
                    embedding=result["embedding"],
                    embedding_vector=result["embedding"],
                    embedding_model_version=settings.embedder_model_version,
                    detector_confidence=probability,
                    quality_class=quality_class,
                    model_name="retinaface-r50",
                    model_version=settings.detector_model_version,
                )
                db.add(detection)
                db.flush()
                index_detection(
                    db,
                    detection,
                    result["embedding"],
                    unique_faces,
                    photo_links,
                )
                decision = decide_match(result["embedding"], enrollments, quality_class)
                db.add(
                    FaceMatch(
                        organization_id=job.organization_id,
                        event_id=job.event_id,
                        detection_id=detection.id,
                        participant_id=decision.participant_id,
                        confidence=decision.best_score,
                        second_best_score=decision.second_best_score,
                        margin=decision.margin,
                        state=decision.state,
                        decision_source="AUTO",
                        model_name="adaface-ir101-ms1mv2",
                        model_version=settings.embedder_model_version,
                        threshold_profile_version=settings.threshold_profile_version,
                    )
                )
            finish_photo_reindex(db, unique_faces)
            job.status = "completed"
            job.error = None
            job.next_attempt_at = None
            job.progress = 100
            job.progress_current = 100
            job.completed_at = utcnow()
            job.heartbeat_at = utcnow()
            photo.processing_status = "ready"
            db.add(
                OutboxEvent(
                    aggregate_type="processing_job",
                    aggregate_id=job.id,
                    organization_id=job.organization_id,
                    event_type="fdx.v2.ml.process.completed",
                    event_version=1,
                    correlation_id=job.correlation_id or job.id,
                    payload={
                        "job_id": job.id,
                        "media_id": photo.id,
                        "faces_detected": len(results),
                    },
                )
            )
            db.flush()
            event = db.scalar(select(Event).where(Event.id == job.event_id).with_for_update())
            finalize_event_processing(db, event)
            db.commit()
            logger.info("Completed job %s with %s detected faces", job.id, len(results))
        except Exception as exc:
            db.rollback()
            job = db.get(ProcessingJob, job_id)
            if job and (
                job.attempt != claimed_attempt
                or job.worker != WORKER_NAME
                or job.status not in {"processing", "CANCEL_REQUESTED"}
            ):
                return
            photo = db.get(Photo, job.photo_id) if job else None
            if job:
                retry_delays = [0, 30, 120, 600, 1800]
                retryable = not isinstance(exc, PermanentJobError) and job.attempt < job.max_attempts
                job.status = "RETRY_SCHEDULED" if retryable else "DEAD_LETTERED"
                job.error = str(exc)
                job.next_attempt_at = (
                    utcnow() + timedelta(seconds=retry_delays[min(job.attempt, len(retry_delays) - 1)])
                    if retryable
                    else None
                )
                job.completed_at = None if retryable else utcnow()
                if not retryable:
                    db.add(
                        OutboxEvent(
                            aggregate_type="processing_job",
                            aggregate_id=job.id,
                            organization_id=job.organization_id,
                            event_type="fdx.v2.ml.process.dlq",
                            event_version=1,
                            correlation_id=job.correlation_id or job.id,
                            payload={
                                "job_id": job.id,
                                "media_id": job.photo_id,
                                "error": str(exc),
                            },
                        )
                    )
            if photo:
                photo.processing_status = "queued" if job and job.status == "RETRY_SCHEDULED" else "failed"
            audit(
                db,
                None,
                "Processing job failed",
                f"{job_id}: {exc}",
                "danger",
                job.organization_id if job else None,
            )
            db.commit()
            logger.exception("Processing job %s failed: %s", job_id, exc)


def run_retention() -> None:
    from .v2 import lock_participant_enrollment

    with SessionLocal() as db:
        expired_exports = db.scalars(
            select(GalleryExport).where(
                GalleryExport.expires_at <= utcnow(),
                GalleryExport.storage_key.is_not(None),
            )
        ).all()
        for item in expired_exports:
            db.scalar(select(Event.id).where(Event.id == item.event_id).with_for_update())
            db.refresh(item)
            if not item.storage_key:
                db.commit()
                continue
            storage.delete(item.storage_key)
            organization = db.scalar(
                select(Organization)
                .where(Organization.id == item.organization_id)
                .with_for_update()
                .execution_options(populate_existing=True)
            )
            if organization:
                organization.storage_used_bytes = max(0, organization.storage_used_bytes - item.size_bytes)
            db.add(
                StorageUsageLedger(
                    organization_id=item.organization_id,
                    event_id=item.event_id,
                    operation="DELETE",
                    bytes=-item.size_bytes,
                )
            )
            item.storage_key = None
            item.size_bytes = 0
            item.status = "EXPIRED"
            db.commit()
        expired_organizations = db.scalars(
            select(Organization).where(
                Organization.expires_at < datetime.now(timezone.utc).date(),
                Organization.status == "active",
            )
        ).all()
        for organization in expired_organizations:
            organization.status = "expired"
            user_ids = select(User.id).where(User.organization_id == organization.id)
            db.query(RefreshSession).filter(
                RefreshSession.user_id.in_(user_ids),
                RefreshSession.revoked_at.is_(None),
            ).update({"revoked_at": utcnow()}, synchronize_session=False)
            audit(
                db,
                None,
                "Organization account expired",
                organization.name,
                organization_id=organization.id,
            )
        db.commit()
        expired_events = db.scalars(
            select(Event).where(
                (Event.expires_at < date.today()) | (Event.status.in_(["DELETION_PENDING", "deletion_pending"])),
                Event.status.notin_(["expired", "DELETED"])
                | select(UniqueFace.id).where(UniqueFace.event_id == Event.id).exists(),
            )
        ).all()
        for event in expired_events:
            for participant_id in db.scalars(
                select(Participant.id).where(Participant.event_id == event.id).order_by(Participant.id)
            ).all():
                lock_participant_enrollment(db, participant_id)
            event = db.scalar(
                select(Event).where(Event.id == event.id).with_for_update().execution_options(populate_existing=True)
            )
            if event.expires_at >= date.today() and event.status.upper() != "DELETION_PENDING":
                db.commit()
                continue
            deletion_requested = event.status.upper() == "DELETION_PENDING"
            photos = db.scalars(select(Photo).where(Photo.event_id == event.id)).all()
            released = sum(photo.size_bytes + photo.thumbnail_size_bytes for photo in photos)
            for photo in photos:
                storage.delete(photo.storage_key)
                if photo.thumbnail_storage_key:
                    storage.delete(photo.thumbnail_storage_key)
            enrollments = db.scalars(
                select(FaceEnrollment).join(Participant).where(Participant.event_id == event.id)
            ).all()
            for enrollment in enrollments:
                storage.delete(enrollment.storage_key)
            released += sum(enrollment.size_bytes for enrollment in enrollments)
            pending_tokens = db.scalars(
                select(ParticipantEnrollmentToken)
                .join(Participant)
                .where(
                    Participant.event_id == event.id,
                    ParticipantEnrollmentToken.pending_storage_key.is_not(None),
                )
            ).all()
            for token in pending_tokens:
                storage.delete(token.pending_storage_key)
            exports = db.scalars(
                select(GalleryExport).where(
                    GalleryExport.event_id == event.id,
                    GalleryExport.storage_key.is_not(None),
                )
            ).all()
            for export in exports:
                storage.delete(export.storage_key)
            released += sum(export.size_bytes for export in exports)
            if photos:
                db.execute(delete(Photo).where(Photo.id.in_([photo.id for photo in photos])))
            if enrollments:
                db.execute(
                    delete(FaceEnrollment).where(FaceEnrollment.id.in_([enrollment.id for enrollment in enrollments]))
                )
            db.execute(delete(Participant).where(Participant.event_id == event.id))
            db.execute(delete(UniqueFace).where(UniqueFace.event_id == event.id))
            organization = db.scalar(
                select(Organization)
                .where(Organization.id == event.organization_id)
                .with_for_update()
                .execution_options(populate_existing=True)
            )
            organization.storage_used_bytes = max(0, organization.storage_used_bytes - released)
            db.add(
                StorageUsageLedger(
                    organization_id=organization.id,
                    event_id=event.id,
                    operation="DELETE",
                    bytes=-released,
                )
            )
            event.status = "DELETED" if deletion_requested else "expired"
            audit(
                db,
                None,
                "Retention cleanup completed",
                f"{event.name}: {len(photos)} photos removed",
                organization_id=event.organization_id,
            )
            db.commit()
        db.flush()
        deleting_organizations = db.scalars(select(Organization).where(Organization.status == "deletion_pending")).all()
        for organization in deleting_organizations:
            active_events = (
                db.scalar(
                    select(func.count(Event.id)).where(
                        Event.organization_id == organization.id,
                        Event.status.notin_(["DELETED", "expired"]),
                    )
                )
                or 0
            )
            if active_events:
                continue
            # Remove event-owned imports and workflow records first so their
            # created_by references cannot block removal of tenant users.
            db.execute(delete(Event).where(Event.organization_id == organization.id))
            db.flush()
            db.execute(delete(User).where(User.organization_id == organization.id))
            organization.status = "deleted"
            organization.storage_used_bytes = 0
            audit(
                db,
                None,
                "Organization deletion completed",
                organization.name,
                organization_id=organization.id,
            )
        db.commit()


def main() -> None:
    logging.basicConfig(
        level=os.getenv("LOG_LEVEL", "INFO").upper(),
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )
    logging.getLogger("kafka").setLevel(logging.WARNING)
    bootstrap()
    consumer = None
    executor = ThreadPoolExecutor(
        max_workers=settings.worker_concurrency,
        thread_name_prefix="fdx-ml",
    )
    in_flight: set[Future] = set()
    last_consumer_attempt = 0.0
    last_retention = 0.0
    last_email_poll = 0.0
    last_queue_poll = 0.0
    last_outbox_poll = 0.0
    last_reservation_poll = 0.0
    last_notification_poll = 0.0
    last_recovery_poll = 0.0
    last_reconciliation = 0.0
    while True:
        now = time.monotonic()
        in_flight = {future for future in in_flight if not future.done()}
        if consumer is None and now - last_consumer_attempt > 5:
            last_consumer_attempt = now
            try:
                consumer = KafkaConsumer(
                    settings.kafka_topic,
                    "fdx.v2.ml.process.requested",
                    "fdx.v2.gallery.export.requested",
                    bootstrap_servers=settings.kafka_bootstrap_servers.split(","),
                    security_protocol=settings.kafka_security_protocol,
                    group_id="fdx-workers",
                    auto_offset_reset="earliest",
                    enable_auto_commit=True,
                    value_deserializer=lambda value: __import__("json").loads(value.decode()),
                )
            except KafkaError:
                print(
                    "Waiting for Kafka; PostgreSQL fallback remains active...",
                    flush=True,
                )
        if settings.retention_scheduler_enabled and now - last_retention > settings.retention_poll_seconds:
            run_retention()
            last_retention = now
        if now - last_email_poll > settings.email_poll_seconds:
            finalize_ready_events()
            retry_failed_emails()
            last_email_poll = now
        if now - last_outbox_poll > 2:
            publish_outbox_events()
            last_outbox_poll = now
        if now - last_reservation_poll > 60:
            expire_storage_reservations()
            last_reservation_poll = now
        if now - last_notification_poll > 3600:
            send_scheduled_notifications()
            last_notification_poll = now
        if now - last_recovery_poll > 60:
            recover_stuck_jobs()
            last_recovery_poll = now
        if now - last_reconciliation > 86400:
            reconcile_storage_usage()
            last_reconciliation = now
        if consumer is None:
            available_workers = settings.worker_concurrency - len(in_flight)
            if available_workers and now - last_queue_poll > 2:
                for job_id in pending_job_ids(available_workers):
                    in_flight.add(executor.submit(process_job, job_id))
                last_queue_poll = now
            time.sleep(1)
            continue
        try:
            available_workers = settings.worker_concurrency - len(in_flight)
            if not available_workers:
                time.sleep(0.05)
                continue
            batches = consumer.poll(timeout_ms=1_000, max_records=available_workers)
            submitted = 0
            for messages in batches.values():
                for message in messages:
                    if "job_id" in message.value:
                        in_flight.add(executor.submit(process_job, message.value["job_id"]))
                        submitted += 1
            # Kafka is the primary transport. Only consult PostgreSQL when no
            # Kafka work arrived, preserving a durable path for unpublished
            # or previously stranded jobs.
            available_workers = settings.worker_concurrency - len(in_flight)
            if not submitted and available_workers and now - last_queue_poll > 10:
                for job_id in pending_job_ids(available_workers):
                    in_flight.add(executor.submit(process_job, job_id))
                last_queue_poll = now
        except KafkaError:
            try:
                consumer.close(autocommit=False)
            except KafkaError:
                pass
            consumer = None


def finalize_ready_events() -> None:
    """Recover completion after cancellation, late enrollment, or a worker restart."""
    with SessionLocal() as db:
        missing_gallery = (
            select(FaceMatch.id)
            .join(Participant, Participant.id == FaceMatch.participant_id)
            .where(
                Participant.enrollment_status == "verified",
                FaceMatch.event_id == Event.id,
                FaceMatch.participant_id.is_not(None),
                FaceMatch.state == "high",
                ~select(Delivery.id)
                .where(Delivery.event_id == Event.id, Delivery.participant_id == FaceMatch.participant_id)
                .correlate(Event, FaceMatch)
                .exists(),
            )
            .exists()
        )
        unsent_gallery = (
            select(Delivery.id)
            .where(
                Delivery.event_id == Event.id,
                Delivery.status == "ready",
                Delivery.expires_at > utcnow(),
                select(Participant.id)
                .where(Participant.id == Delivery.participant_id, Participant.enrollment_status == "verified")
                .exists(),
                select(FaceMatch.id)
                .where(FaceMatch.participant_id == Delivery.participant_id, FaceMatch.state == "high")
                .exists(),
                ~select(EmailOutbox.id).where(EmailOutbox.delivery_id == Delivery.id).exists(),
            )
            .exists()
        )
        event_ids = db.scalars(
            select(Event.id)
            .where(
                Event.expires_at >= date.today(),
                Event.status.notin_(
                    ["EXPIRED", "expired", "ARCHIVED", "DELETED", "DELETION_PENDING", "deletion_pending"]
                ),
                (Event.status.in_(["PROCESSING", "UPLOADING", "ready"]))
                | (
                    (Event.status == "DELIVERING")
                    & ~select(Delivery.id).where(Delivery.event_id == Event.id, Delivery.status == "queued").exists()
                )
                | missing_gallery
                | (Event.auto_send_gallery & unsent_gallery),
                select(Photo.id).where(Photo.event_id == Event.id).exists(),
                ~select(Photo.id)
                .where(Photo.event_id == Event.id, func.lower(Photo.processing_status).notin_(READY_PHOTO_STATUSES))
                .exists(),
                ~select(UploadBatch.id)
                .where(
                    UploadBatch.event_id == Event.id, UploadBatch.status.notin_(["COMPLETE", "CANCELLED", "EXPIRED"])
                )
                .exists(),
                ~select(ProcessingJob.id)
                .where(
                    ProcessingJob.event_id == Event.id,
                    ProcessingJob.photo_id.is_not(None),
                    func.lower(ProcessingJob.status).in_(ACTIVE_JOB_STATUSES),
                )
                .exists(),
            )
            .order_by(Event.created_at, Event.id)
            .limit(100)
        ).all()
    for event_id in event_ids:
        with SessionLocal() as db:
            event = db.scalar(select(Event).where(Event.id == event_id).with_for_update(skip_locked=True))
            if event:
                finalize_event_processing(db, event)
                db.commit()


def retry_failed_emails() -> None:
    due = (
        (EmailOutbox.status == "queued")
        & (EmailOutbox.next_attempt_at.is_(None) | (EmailOutbox.next_attempt_at <= utcnow()))
    ) | (
        (EmailOutbox.status == "failed")
        & (EmailOutbox.attempts < settings.email_max_attempts)
        & (EmailOutbox.next_attempt_at <= utcnow())
    )
    with SessionLocal() as db:
        pending_ids = db.scalars(
            select(EmailOutbox.id)
            .where(due)
            .order_by(EmailOutbox.last_attempt_at.asc().nullsfirst(), EmailOutbox.created_at)
            .limit(100)
        ).all()
    for item_id in pending_ids:
        with SessionLocal() as db:
            item = db.get(EmailOutbox, item_id)
            if not item:
                continue
            # Serialize with upload/approval before claiming the mail, avoiding
            # a lock inversion between event finalization and email dispatch.
            if item.delivery_id:
                event_id = db.scalar(select(Delivery.event_id).where(Delivery.id == item.delivery_id))
                if not db.scalar(select(Event).where(Event.id == event_id).with_for_update(skip_locked=True)):
                    continue
            item = db.scalar(
                select(EmailOutbox)
                .where(EmailOutbox.id == item_id, due)
                .with_for_update(skip_locked=True)
                .execution_options(populate_existing=True)
            )
            if item:
                attempts_before = item.attempts
                dispatch_email(db, item)
                if item.attempts == attempts_before and item.status in {"queued", "failed"}:
                    # Paused galleries must not monopolize the first page of work.
                    item.next_attempt_at = utcnow() + timedelta(seconds=60)
                db.commit()


def send_scheduled_notifications() -> None:
    """Queue idempotent enrollment, expiry, and permanent-failure notices."""
    with SessionLocal() as db:
        today = utcnow().date()

        def send_once(organization_id: str, recipient: str, subject: str, html: str) -> None:
            existing = db.scalar(
                select(EmailOutbox.id).where(EmailOutbox.recipient == recipient, EmailOutbox.subject == subject)
            )
            if existing:
                return
            item = queue_email(db, organization_id, recipient, subject, html)
            dispatch_email(db, item)

        reminders = db.scalars(
            select(Participant).where(
                Participant.enrollment_status.in_(["invited", "opened"]),
                Participant.enrollment_expires_at > utcnow(),
                Participant.created_at <= utcnow() - timedelta(hours=24),
            )
        ).all()
        for participant in reminders:
            send_once(
                participant.organization_id,
                participant.email,
                f"Reminder: verify your face for {participant.event.name} [{participant.id}]",
                "<p>Your secure FDX enrollment is still incomplete. Use the original invitation before it expires.</p>",
            )

        administrators = db.scalars(select(User).where(User.role == UserRole.ORG_ADMIN, User.status == "active")).all()
        for administrator in administrators:
            organization = administrator.organization
            if organization.expires_at:
                days = (organization.expires_at - today).days
                if days in {7, 1}:
                    send_once(
                        organization.id,
                        administrator.email,
                        f"FDX account expires in {days} day(s) [{organization.id}]",
                        "<p>Your Organization's FDX access is approaching its configured expiry date.</p>",
                    )
            events = db.scalars(
                select(Event).where(
                    Event.organization_id == organization.id,
                    Event.expires_at.in_([today + timedelta(days=7), today + timedelta(days=1)]),
                    Event.status.notin_(["expired", "DELETED"]),
                )
            ).all()
            for event in events:
                days = (event.expires_at - today).days
                send_once(
                    organization.id,
                    administrator.email,
                    f"Event data expires in {days} day(s) [{event.id}]",
                    f"<p>Media and biometric data for {event.name} will be removed by its retention policy.</p>",
                )
            permanent_failures = db.scalars(
                select(EmailOutbox).where(
                    EmailOutbox.organization_id == organization.id,
                    EmailOutbox.status == "failed",
                    EmailOutbox.attempts >= settings.email_max_attempts,
                )
            ).all()
            for failure in permanent_failures:
                send_once(
                    organization.id,
                    administrator.email,
                    f"FDX email delivery requires attention [{failure.id}]",
                    f"<p>A message to {failure.recipient} could not be delivered after bounded retries.</p>",
                )
        db.commit()


def pending_job_ids(limit: int = 10) -> list[str]:
    """Return runnable jobs for the durable PostgreSQL fallback queue."""
    with SessionLocal() as db:
        return list(
            db.scalars(
                select(ProcessingJob.id)
                .where(
                    ProcessingJob.status.in_(["queued", "RETRY_SCHEDULED"]),
                    (ProcessingJob.next_attempt_at.is_(None)) | (ProcessingJob.next_attempt_at <= utcnow()),
                    ProcessingJob.created_at <= utcnow() - timedelta(seconds=5),
                )
                .order_by(ProcessingJob.created_at)
                .limit(limit)
            ).all()
        )


def publish_outbox_events() -> None:
    with SessionLocal() as db:
        rows = db.scalars(
            select(OutboxEvent)
            .where(OutboxEvent.published_at.is_(None))
            .order_by(OutboxEvent.created_at)
            .with_for_update(skip_locked=True)
            .limit(50)
        ).all()
        for row in rows:
            envelope = {
                "event_id": row.id,
                "event_type": row.event_type,
                "event_version": row.event_version,
                "occurred_at": row.created_at.isoformat(),
                "correlation_id": row.correlation_id,
                "organization_id": row.organization_id,
                "actor_type": "SYSTEM",
                "actor_id": None,
                "payload": row.payload,
                **({"job_id": row.payload.get("job_id")} if row.payload.get("job_id") else {}),
            }
            row.publish_attempts += 1
            if publish_event(row.event_type, envelope):
                row.published_at = utcnow()
                row.last_error = None
            else:
                row.last_error = "Kafka publication failed"
        db.commit()


def expire_storage_reservations() -> None:
    with SessionLocal() as db:
        rows = db.scalars(
            select(StorageReservation)
            .where(
                StorageReservation.status == "RESERVED",
                StorageReservation.expires_at <= utcnow(),
            )
            .with_for_update(skip_locked=True)
        ).all()
        for row in rows:
            row.status = "EXPIRED"
            db.add(
                StorageUsageLedger(
                    organization_id=row.organization_id,
                    event_id=row.event_id,
                    operation="RELEASE",
                    bytes=row.bytes,
                )
            )
            batch = db.get(UploadBatch, row.upload_batch_id)
            if batch and batch.status not in {"COMPLETE", "CANCELLED"}:
                batch.status = "CANCELLED"
                for record in batch.manifest or []:
                    if record.get("multipart_upload_id") and not record.get("multipart_completed"):
                        storage.abort_multipart_upload(record["storage_key"], record["multipart_upload_id"])
                    storage.delete(record["storage_key"])
        db.commit()


def recover_stuck_jobs() -> None:
    """Return abandoned work to the bounded retry queue."""
    with SessionLocal() as db:
        cutoff = utcnow() - timedelta(minutes=10)
        rows = db.scalars(
            select(ProcessingJob)
            .where(
                ProcessingJob.status.in_(["processing", "CANCEL_REQUESTED"]),
                ProcessingJob.heartbeat_at < cutoff,
            )
            .with_for_update(skip_locked=True)
        ).all()
        for job in rows:
            if job.status == "CANCEL_REQUESTED":
                job.status = "CANCELLED"
                job.completed_at = utcnow()
            elif job.attempt < job.max_attempts:
                job.status = "RETRY_SCHEDULED"
                job.next_attempt_at = utcnow()
                job.error = "Worker heartbeat expired; job recovered"
            else:
                job.status = "DEAD_LETTERED"
                job.completed_at = utcnow()
                job.error = "Worker heartbeat expired after maximum attempts"
            if job.photo_id:
                photo = db.get(Photo, job.photo_id)
                if photo:
                    photo.processing_status = (
                        "uploaded"
                        if job.status == "CANCELLED"
                        else "queued"
                        if job.status == "RETRY_SCHEDULED"
                        else "failed"
                    )
            audit(
                db,
                None,
                "Processing job recovered",
                f"{job.id}: {job.status}",
                organization_id=job.organization_id,
            )
        db.commit()


def reconcile_storage_usage() -> None:
    """Rebuild tenant storage counters from authoritative database records."""
    with SessionLocal() as db:
        for organization in db.scalars(select(Organization)).all():
            media_bytes = (
                db.scalar(
                    select(func.coalesce(func.sum(Photo.size_bytes + Photo.thumbnail_size_bytes), 0)).where(
                        Photo.organization_id == organization.id
                    )
                )
                or 0
            )
            enrollment_bytes = (
                db.scalar(
                    select(func.coalesce(func.sum(FaceEnrollment.size_bytes), 0)).where(
                        FaceEnrollment.organization_id == organization.id
                    )
                )
                or 0
            )
            export_bytes = (
                db.scalar(
                    select(func.coalesce(func.sum(GalleryExport.size_bytes), 0)).where(
                        GalleryExport.organization_id == organization.id,
                        GalleryExport.storage_key.is_not(None),
                    )
                )
                or 0
            )
            actual = int(media_bytes + enrollment_bytes + export_bytes)
            delta = actual - organization.storage_used_bytes
            if delta:
                organization.storage_used_bytes = actual
                db.add(
                    StorageUsageLedger(
                        organization_id=organization.id,
                        operation="RECONCILE",
                        bytes=delta,
                    )
                )
                audit(
                    db,
                    None,
                    "Storage usage reconciled",
                    f"adjusted by {delta} bytes",
                    organization_id=organization.id,
                )
        db.commit()


if __name__ == "__main__":
    main()
