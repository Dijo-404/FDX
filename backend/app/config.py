from __future__ import annotations

import math
import os
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[2]


def required_env(name: str) -> str:
    value = os.getenv(name, "").strip()
    if not value:
        raise RuntimeError(f"{name} must be set in the environment")
    return value


@dataclass(frozen=True)
class Settings:
    database_url: str = required_env("DATABASE_URL")
    redis_url: str = os.getenv("REDIS_URL", "redis://127.0.0.1:6379/0")
    kafka_bootstrap_servers: str = os.getenv("KAFKA_BOOTSTRAP_SERVERS", "127.0.0.1:9092")
    kafka_topic: str = os.getenv("KAFKA_TOPIC", "fdx.photo.processing")
    kafka_security_protocol: str = os.getenv("KAFKA_SECURITY_PROTOCOL", "PLAINTEXT")
    worker_concurrency: int = max(1, int(os.getenv("WORKER_CONCURRENCY", "4")))
    jwt_secret: str = required_env("JWT_SECRET")
    jwt_issuer: str = os.getenv("JWT_ISSUER", "fdx-api")
    jwt_audience: str = os.getenv("JWT_AUDIENCE", "fdx-web")
    access_token_minutes: int = int(os.getenv("ACCESS_TOKEN_MINUTES", "15"))
    refresh_token_days: int = int(os.getenv("REFRESH_TOKEN_DAYS", "7"))
    invitation_token_hours: int = int(os.getenv("INVITATION_TOKEN_HOURS", "72"))
    password_reset_minutes: int = int(os.getenv("PASSWORD_RESET_MINUTES", "30"))
    enrollment_token_days: int = int(os.getenv("ENROLLMENT_TOKEN_DAYS", "1"))
    gallery_token_days: int = int(os.getenv("GALLERY_TOKEN_DAYS", "7"))
    frontend_url: str = os.getenv("FRONTEND_URL", "http://127.0.0.1:8080")
    ml_service_url: str = os.getenv("ML_SERVICE_URL", "http://127.0.0.1:3000")
    storage_backend: str = os.getenv("STORAGE_BACKEND", "local")
    storage_root: Path = Path(os.getenv("STORAGE_ROOT", str(ROOT / "data" / "storage")))
    s3_bucket: str = os.getenv("S3_BUCKET", "")
    s3_region: str = os.getenv("AWS_REGION", "ap-south-1")
    email_provider: str = os.getenv("EMAIL_PROVIDER") or ("resend" if os.getenv("RESEND_API_KEY") else "outbox")
    email_from: str = os.getenv("EMAIL_FROM", "FDX <noreply@fdx.local>")
    resend_api_key: str = os.getenv("RESEND_API_KEY", "")
    super_admin_email: str = os.getenv("FDX_SUPER_ADMIN_EMAIL", "superadmin@fdx.io")
    super_admin_password: str = required_env("FDX_SUPER_ADMIN_PASSWORD")
    environment: str = os.getenv("FDX_ENVIRONMENT", "development")
    retention_scheduler_enabled: bool = os.getenv("RETENTION_SCHEDULER_ENABLED", "true").lower() in {"1", "true", "yes"}
    retention_poll_seconds: int = int(os.getenv("RETENTION_POLL_SECONDS", "60"))
    email_poll_seconds: int = int(os.getenv("EMAIL_POLL_SECONDS", "5"))
    email_max_attempts: int = int(os.getenv("EMAIL_MAX_ATTEMPTS", "5"))
    consent_policy_version: str = os.getenv("CONSENT_POLICY_VERSION", "2026-08-13")
    upload_reservation_minutes: int = int(os.getenv("UPLOAD_RESERVATION_MINUTES", "60"))
    max_upload_bytes: int = int(os.getenv("MAX_UPLOAD_BYTES", str(100 * 1024**3)))
    max_media_file_bytes: int = int(os.getenv("MAX_MEDIA_FILE_BYTES", str(100 * 1024**2)))
    max_enrollment_bytes: int = int(os.getenv("MAX_ENROLLMENT_BYTES", str(15 * 1024**2)))
    max_image_pixels: int = int(os.getenv("MAX_IMAGE_PIXELS", "100000000"))
    multipart_threshold_bytes: int = int(os.getenv("MULTIPART_THRESHOLD_BYTES", str(20 * 1024**2)))
    multipart_part_bytes: int = int(os.getenv("MULTIPART_PART_BYTES", str(8 * 1024**2)))
    match_auto_threshold: float = float(os.getenv("MATCH_AUTO_THRESHOLD", "0.86"))
    match_runner_up_margin: float = float(os.getenv("MATCH_RUNNER_UP_MARGIN", "0.10"))
    unique_face_cluster_threshold: float = float(os.getenv("UNIQUE_FACE_CLUSTER_THRESHOLD", "0.75"))
    minimum_face_size: int = int(os.getenv("MINIMUM_FACE_SIZE", "40"))
    low_resolution_face_size: int = int(os.getenv("LOW_RESOLUTION_FACE_SIZE", "80"))
    minimum_detector_confidence: float = float(os.getenv("MINIMUM_DETECTOR_CONFIDENCE", "0.60"))
    low_resolution_threshold_boost: float = float(os.getenv("LOW_RESOLUTION_THRESHOLD_BOOST", "0.05"))
    threshold_profile_version: str = os.getenv("THRESHOLD_PROFILE_VERSION", "strict-auto-v2")
    detector_model_version: str = os.getenv("FDX_DETECTOR_MODEL_VERSION", "retinaface-r50-v1")
    embedder_model_version: str = os.getenv("FDX_EMBEDDER_MODEL_VERSION", "adaface-ir101-ms1mv2-v1")
    detector_model_sha256: str = os.getenv(
        "FDX_DETECTOR_MODEL_SHA256",
        "654ad685bd297afb5146d0149fea606b093757ed828ab4dbb1616b491a3cd7ac",
    )
    embedder_model_sha256: str = os.getenv(
        "FDX_EMBEDDER_MODEL_SHA256",
        "5c309e1a647af07d3e7bcff0b42690dd0bc98ac2351ba1757a352e58092a2d95",
    )
    email_webhook_secret: str = os.getenv("EMAIL_WEBHOOK_SECRET", "")

    def __post_init__(self) -> None:
        if self.environment not in {"development", "test", "production"}:
            raise ValueError("FDX_ENVIRONMENT must be development, test, or production")
        if self.storage_backend not in {"local", "s3"}:
            raise ValueError("STORAGE_BACKEND must be local or s3")
        if self.email_provider not in {"outbox", "resend", "ses"}:
            raise ValueError("EMAIL_PROVIDER must be outbox, resend, or ses")
        if self.storage_backend == "s3" and not self.s3_bucket.strip():
            raise ValueError("S3_BUCKET is required for S3 storage")
        for name in (
            "match_auto_threshold",
            "match_runner_up_margin",
            "unique_face_cluster_threshold",
            "minimum_detector_confidence",
            "low_resolution_threshold_boost",
        ):
            value = getattr(self, name)
            if not math.isfinite(value) or not 0 <= value <= 1:
                raise ValueError(f"{name.upper()} must be finite and between 0 and 1")
        if self.match_auto_threshold <= 0 or self.unique_face_cluster_threshold <= 0:
            raise ValueError("Face matching and clustering thresholds must be positive")
        if self.environment != "production":
            return
        if len(self.jwt_secret) < 32:
            raise ValueError("Production requires a unique JWT_SECRET of at least 32 characters")
        if len(self.super_admin_password) < 12:
            raise ValueError("Production requires FDX_SUPER_ADMIN_PASSWORD of at least 12 characters")
        frontend = urlsplit(self.frontend_url)
        if frontend.scheme != "https" or not frontend.hostname or frontend.username or frontend.password:
            raise ValueError("Production requires an HTTPS FRONTEND_URL without embedded credentials")
        if self.email_provider == "outbox":
            raise ValueError("Production requires EMAIL_PROVIDER=resend or ses")
        if self.email_provider == "resend" and not self.resend_api_key.strip():
            raise ValueError("RESEND_API_KEY is required for Resend email delivery")
        if len(self.email_webhook_secret) < 32:
            raise ValueError("Production email providers require EMAIL_WEBHOOK_SECRET of at least 32 characters")


settings = Settings()
