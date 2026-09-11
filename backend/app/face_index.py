from __future__ import annotations

import math
from dataclasses import dataclass

from sqlalchemy import delete, func, select, text
from sqlalchemy.orm import Session, joinedload

from .config import settings
from .models import (
    Event,
    FaceDetection,
    FaceEnrollment,
    FaceMatch,
    GalleryExport,
    Organization,
    Participant,
    ProcessingJob,
    StorageUsageLedger,
    UniqueFace,
    UniqueFacePhoto,
    utcnow,
)


def cosine(left: list[float], right: list[float]) -> float:
    if len(left) != len(right) or not all(math.isfinite(value) for value in [*left, *right]):
        return 0.0
    dot = sum(a * b for a, b in zip(left, right))
    norm_left = math.sqrt(sum(value * value for value in left))
    norm_right = math.sqrt(sum(value * value for value in right))
    return max(-1.0, min(1.0, dot / (norm_left * norm_right))) if norm_left and norm_right else 0.0


def validate_embedding(embedding: list[float], dimensions: int = 512) -> None:
    if (
        not isinstance(embedding, list)
        or len(embedding) != dimensions
        or not all(isinstance(value, (int, float)) and math.isfinite(value) for value in embedding)
        or not any(embedding)
    ):
        raise ValueError("Face embedding must be a finite, nonzero vector of the expected dimension")


def embedding_sum(embeddings: list[list[float]]) -> list[float]:
    if not embeddings:
        return []
    dimensions = len(embeddings[0])
    result = [0.0] * dimensions
    for embedding in embeddings:
        validate_embedding(embedding, dimensions)
        norm = math.hypot(*embedding)
        result = [current + value / norm for current, value in zip(result, embedding)]
    return result


def normalized_centroid(embeddings: list[list[float]]) -> list[float]:
    total = embedding_sum(embeddings)
    norm = math.hypot(*total)
    return [value / norm for value in total] if norm else total


@dataclass(frozen=True)
class MatchDecision:
    participant_id: str | None
    state: str
    best_score: float
    second_best_score: float | None
    margin: float | None


def decide_match(
    embedding: list[float],
    enrollments: list[FaceEnrollment],
    quality_class: str = "GOOD",
) -> MatchDecision:
    ranked = sorted(
        (
            (cosine(embedding, enrollment.embedding), enrollment.participant_id)
            for enrollment in enrollments
            if enrollment.status == "valid" and enrollment.embedding
        ),
        reverse=True,
    )
    best_score, participant_id = ranked[0] if ranked else (0.0, None)
    runner_up = ranked[1][0] if len(ranked) > 1 else None
    margin = best_score - runner_up if runner_up is not None else (1.0 if ranked else None)
    threshold_boost = settings.low_resolution_threshold_boost if quality_class == "LOW_RESOLUTION" else 0.0
    if quality_class == "REJECTED":
        state = "low"
        participant_id = None
    elif (
        best_score >= settings.match_auto_threshold + threshold_boost
        and (margin or 0.0) >= settings.match_runner_up_margin
    ):
        state = "high"
    else:
        state = "low"
        participant_id = None
    return MatchDecision(
        participant_id=participant_id,
        state=state,
        best_score=max(0.0, best_score),
        second_best_score=runner_up,
        margin=margin,
    )


def lock_event_index(db: Session, event_id: str) -> None:
    """Serialize identity-cluster writes for an event across worker processes."""

    if db.bind and db.bind.dialect.name == "postgresql":
        db.execute(
            text("SELECT pg_advisory_xact_lock(hashtextextended(:event_id, 0))"),
            {"event_id": event_id},
        )


def prepare_photo_reindex(db: Session, event_id: str, photo_id: str) -> list[UniqueFace]:
    """Remove stale derived rows for a reprocessed photo and repair its clusters."""

    lock_event_index(db, event_id)
    existing_detections = db.execute(
        select(FaceDetection.id, FaceDetection.unique_face_id).where(FaceDetection.photo_id == photo_id)
    ).all()
    affected_ids = {cluster_id for _, cluster_id in existing_detections if cluster_id}
    if existing_detections:
        invalidate_event_exports(db, event_id)
    if affected_ids:
        db.execute(delete(UniqueFacePhoto).where(UniqueFacePhoto.photo_id == photo_id))
    db.execute(delete(FaceDetection).where(FaceDetection.photo_id == photo_id))
    db.flush()

    for unique_face_id in affected_ids:
        unique_face = db.get(UniqueFace, unique_face_id)
        if not unique_face:
            continue
        embeddings = db.scalars(
            select(FaceDetection.embedding).where(FaceDetection.unique_face_id == unique_face_id)
        ).all()
        if embeddings:
            centroid = normalized_centroid(embeddings)
            unique_face.centroid_embedding = centroid
            unique_face.centroid_vector = centroid
        unique_face.centroid_sum = embedding_sum(embeddings)
        unique_face.occurrence_count = len(embeddings)
        unique_face.updated_at = utcnow()
    db.flush()
    return list(db.scalars(select(UniqueFace).where(UniqueFace.event_id == event_id).with_for_update()).all())


def finish_photo_reindex(db: Session, unique_faces: list[UniqueFace]) -> None:
    for unique_face in unique_faces:
        if not unique_face.occurrence_count:
            db.delete(unique_face)
    db.flush()


def invalidate_event_exports(db: Session, event_id: str, *, participant_id: str | None = None) -> None:
    """Revoke cached photos and release quota while the caller holds the event lock."""
    from .integrations import storage

    db.flush()
    query = select(GalleryExport).where(GalleryExport.event_id == event_id)
    if participant_id:
        query = query.where(GalleryExport.participant_id == participant_id)
    exports = db.scalars(query).all()
    released = 0
    for export in exports:
        if export.storage_key:
            storage.delete(export.storage_key)
            released += export.size_bytes
        export.status = "EXPIRED"
        export.expires_at = utcnow()
        export.storage_key = None
        export.size_bytes = 0
        job = db.get(ProcessingJob, export.processing_job_id)
        if job and job.status in {"queued", "RETRY_SCHEDULED", "processing"}:
            job.status = "CANCEL_REQUESTED" if job.status == "processing" else "CANCELLED"
    if released:
        organization = db.scalar(
            select(Organization)
            .where(Organization.id == exports[0].organization_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        organization.storage_used_bytes = max(0, organization.storage_used_bytes - released)
        db.add(
            StorageUsageLedger(organization_id=organization.id, event_id=event_id, operation="DELETE", bytes=-released)
        )


def index_detection(
    db: Session,
    detection: FaceDetection,
    embedding: list[float],
    unique_faces: list[UniqueFace],
    photo_links: dict[str, UniqueFacePhoto],
) -> UniqueFace | None:
    """Attach a detection to its nearest identity cluster and materialize its photo link."""

    if detection.quality_class == "REJECTED":
        return None
    validate_embedding(embedding)
    compatible = [
        item
        for item in unique_faces
        if item.model_version == detection.embedding_model_version
        and item.event_id == detection.event_id
        and item.organization_id == detection.organization_id
    ]
    best = max(
        compatible,
        key=lambda item: cosine(embedding, item.centroid_embedding),
        default=None,
    )
    score = cosine(embedding, best.centroid_embedding) if best else -1.0
    if not best or score < settings.unique_face_cluster_threshold:
        centroid = normalized_centroid([embedding])
        best = UniqueFace(
            organization_id=detection.organization_id,
            event_id=detection.event_id,
            centroid_embedding=centroid,
            centroid_sum=centroid,
            centroid_vector=centroid,
            occurrence_count=1,
            model_name="adaface-ir101-ms1mv2",
            model_version=detection.embedding_model_version,
        )
        db.add(best)
        db.flush()
        unique_faces.append(best)
    else:
        total = best.centroid_sum
        if total is None:
            total = embedding_sum(
                list(db.scalars(select(FaceDetection.embedding).where(FaceDetection.unique_face_id == best.id)).all())
            )
        incoming = normalized_centroid([embedding])
        best.centroid_sum = [a + b for a, b in zip(total or [0.0] * len(incoming), incoming)]
        centroid = normalized_centroid([best.centroid_sum])
        best.centroid_embedding = centroid
        best.centroid_vector = centroid
        best.occurrence_count += 1
        best.updated_at = utcnow()

    detection.unique_face_id = best.id
    link = photo_links.get(best.id)
    if link:
        link.detection_count += 1
    else:
        link = UniqueFacePhoto(
            organization_id=detection.organization_id,
            event_id=detection.event_id,
            unique_face_id=best.id,
            photo_id=detection.photo_id,
            detection_count=1,
        )
        db.add(link)
        photo_links[best.id] = link
    return best


def refresh_enrollment_matches(
    db: Session,
    participant: Participant,
    embedding: list[float],
    previous_embedding: list[float] | None = None,
) -> dict[str, int]:
    """Match a newly enrolled face from the database index without reading photos."""

    validate_embedding(embedding)
    db.scalar(select(Event.id).where(Event.id == participant.event_id).with_for_update())
    lock_event_index(db, participant.event_id)
    db.flush()
    # Recheck individual detections and runner-up candidates before granting access.
    candidate_ids: set[str] = set()
    for query_embedding in [embedding, previous_embedding]:
        if query_embedding is None:
            continue
        validate_embedding(query_embedding)
        distance = FaceDetection.embedding_vector.cosine_distance(query_embedding)
        candidate_ids.update(
            db.scalars(
                select(FaceDetection.id).where(
                    FaceDetection.event_id == participant.event_id,
                    FaceDetection.organization_id == participant.organization_id,
                    FaceDetection.embedding_model_version == settings.embedder_model_version,
                    FaceDetection.embedding_vector.is_not(None),
                    distance <= 1 - max(0.0, settings.match_auto_threshold - settings.match_runner_up_margin),
                )
            ).all()
        )
    candidate_ids.update(
        db.scalars(
            select(FaceDetection.id)
            .join(FaceMatch, FaceMatch.detection_id == FaceDetection.id)
            .where(
                FaceMatch.event_id == participant.event_id,
                FaceMatch.participant_id == participant.id,
            )
        ).all()
    )
    if not candidate_ids:
        return {"unique_faces": 0, "photos": 0, "needs_review": 0}

    enrollments = list(
        db.scalars(
            select(FaceEnrollment)
            .join(Participant)
            .where(
                Participant.event_id == participant.event_id,
                Participant.organization_id == participant.organization_id,
                FaceEnrollment.status == "valid",
                FaceEnrollment.deleted_at.is_(None),
                FaceEnrollment.expires_at.is_(None) | (FaceEnrollment.expires_at > utcnow()),
                FaceEnrollment.model_name == "adaface-ir101-ms1mv2",
                FaceEnrollment.model_version == settings.embedder_model_version,
            )
        ).all()
    )
    detections = db.scalars(
        select(FaceDetection).where(FaceDetection.id.in_(candidate_ids)).options(joinedload(FaceDetection.match))
    ).all()
    matched_unique_faces: set[str] = set()
    matched_photos: set[str] = set()
    for detection in detections:
        compatible = enrollments if detection.embedding_model_version == settings.embedder_model_version else []
        decision = decide_match(detection.embedding, compatible, detection.quality_class)
        match = detection.match
        if not match:
            match = FaceMatch(
                organization_id=detection.organization_id,
                event_id=detection.event_id,
                detection_id=detection.id,
                confidence=decision.best_score,
                state=decision.state,
            )
            db.add(match)
        match.participant_id = decision.participant_id
        match.confidence = decision.best_score
        match.second_best_score = decision.second_best_score
        match.margin = decision.margin
        match.state = decision.state
        match.decision_source = "AUTO"
        match.model_name = "adaface-ir101-ms1mv2"
        match.model_version = settings.embedder_model_version
        match.threshold_profile_version = settings.threshold_profile_version
        if decision.participant_id == participant.id and decision.state == "high":
            if detection.unique_face_id:
                matched_unique_faces.add(detection.unique_face_id)
            matched_photos.add(detection.photo_id)
    invalidate_event_exports(db, participant.event_id)
    db.flush()
    return {
        "unique_faces": len(matched_unique_faces),
        "photos": len(matched_photos),
        "needs_review": 0,
    }


def unique_face_stats(
    db: Session,
    *,
    organization_id: str | None = None,
    event_id: str | None = None,
) -> dict[str, int]:
    """Return mutually exclusive identity counts, not detection-row counts."""

    face_filters = []
    detection_filters = [FaceDetection.unique_face_id.is_not(None)]
    if organization_id:
        face_filters.append(UniqueFace.organization_id == organization_id)
        detection_filters.append(FaceDetection.organization_id == organization_id)
    if event_id:
        face_filters.append(UniqueFace.event_id == event_id)
        detection_filters.append(FaceDetection.event_id == event_id)
    total = db.scalar(select(func.count(UniqueFace.id)).where(*face_filters)) or 0
    high = (
        db.scalar(
            select(func.count(func.distinct(FaceDetection.unique_face_id)))
            .join(FaceMatch, FaceMatch.detection_id == FaceDetection.id)
            .where(*detection_filters, FaceMatch.state == "high")
        )
        or 0
    )
    return {"unique_faces": total, "high": high, "review": 0, "low": total - high}
