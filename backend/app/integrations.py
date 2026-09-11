from __future__ import annotations

import json
import logging
import mimetypes
import shutil
from collections.abc import Iterator
from contextlib import closing, contextmanager
from datetime import timedelta
from pathlib import PurePosixPath
from typing import BinaryIO
from urllib.parse import quote

import boto3
import httpx
from boto3.s3.transfer import TransferConfig
from fastapi import HTTPException, Request
from kafka import KafkaAdminClient, KafkaProducer
from kafka.errors import KafkaError
from redis import Redis
from redis.exceptions import RedisError
from sqlalchemy import select
from sqlalchemy.orm import Session

from .config import settings
from .models import Delivery, EmailOutbox, Event, utcnow

logger = logging.getLogger("fdx.integrations")


async def read_request_body(request: Request, max_bytes: int) -> bytes:
    """Bound memory even when Content-Length is absent or dishonest."""
    content = bytearray()
    async for chunk in request.stream():
        if len(content) + len(chunk) > max_bytes:
            raise HTTPException(status_code=413, detail="Upload exceeds the configured maximum")
        content.extend(chunk)
    return bytes(content)


def content_disposition(filename: str, disposition: str = "attachment") -> str:
    """Keep user filenames out of header syntax, preserving Unicode via RFC 5987."""
    name = PurePosixPath(filename.replace("\\", "/")).name
    name = "".join(character for character in name if ord(character) >= 32 and ord(character) != 127) or "download"
    fallback = "".join(
        character if character.isascii() and character.isalnum() or character in ".-_ " else "_" for character in name
    )
    return f"{disposition}; filename=\"{fallback}\"; filename*=UTF-8''{quote(name, safe='')}"


class Storage:
    def __init__(self):
        self.backend = settings.storage_backend
        self.root = settings.storage_root.resolve()
        self.root.mkdir(parents=True, exist_ok=True)
        self.s3 = boto3.client("s3", region_name=settings.s3_region) if self.backend == "s3" else None

    def put(self, key: str, content: bytes, content_type: str) -> None:
        if self.s3:
            self.s3.put_object(
                Bucket=settings.s3_bucket,
                Key=key,
                Body=content,
                ContentType=content_type,
            )
            return
        target = (self.root / key).resolve()
        if self.root not in target.parents:
            raise ValueError("Invalid storage key")
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(content)

    def put_file(self, key: str, source: BinaryIO, content_type: str) -> None:
        """Upload from the current file position without materializing the file."""
        if self.s3:
            self.s3.upload_fileobj(
                source,
                settings.s3_bucket,
                key,
                ExtraArgs={"ContentType": content_type},
                Config=TransferConfig(
                    multipart_threshold=8 * 1024 * 1024,
                    multipart_chunksize=8 * 1024 * 1024,
                    max_concurrency=1,
                    use_threads=False,
                ),
            )
            return
        target = (self.root / key).resolve()
        if self.root not in target.parents:
            raise ValueError("Invalid storage key")
        target.parent.mkdir(parents=True, exist_ok=True)
        with target.open("wb") as destination:
            shutil.copyfileobj(source, destination, length=1024 * 1024)

    @contextmanager
    def open_read(self, key: str) -> Iterator[BinaryIO]:
        """Close local files and S3 response bodies even when a transfer fails."""
        if self.s3:
            response = self.s3.get_object(Bucket=settings.s3_bucket, Key=key)
            with closing(response["Body"]) as source:
                yield source
            return
        target = (self.root / key).resolve()
        if self.root not in target.parents or not target.is_file():
            raise FileNotFoundError(key)
        with target.open("rb") as source:
            yield source

    def iter_bytes(self, key: str, chunk_size: int = 1024 * 1024) -> Iterator[bytes]:
        with self.open_read(key) as source:
            while chunk := source.read(chunk_size):
                yield chunk

    def read(self, key: str) -> tuple[bytes, str]:
        if self.s3:
            response = self.s3.get_object(Bucket=settings.s3_bucket, Key=key)
            return response["Body"].read(), response.get("ContentType") or "application/octet-stream"
        target = (self.root / key).resolve()
        if self.root not in target.parents or not target.is_file():
            raise FileNotFoundError(key)
        content_type = {
            ".jpg": "image/jpeg",
            ".jpeg": "image/jpeg",
            ".png": "image/png",
            ".webp": "image/webp",
            ".zip": "application/zip",
        }.get(target.suffix.lower())
        return target.read_bytes(), content_type or mimetypes.guess_type(target.name)[0] or "application/octet-stream"

    def delete(self, key: str) -> None:
        if self.s3:
            self.s3.delete_object(Bucket=settings.s3_bucket, Key=key)
            return
        target = (self.root / key).resolve()
        if self.root in target.parents:
            target.unlink(missing_ok=True)

    def presign_put(self, key: str, content_type: str, expires: int = 900) -> str | None:
        if not self.s3:
            return None
        return self.s3.generate_presigned_url(
            "put_object",
            Params={
                "Bucket": settings.s3_bucket,
                "Key": key,
                "ContentType": content_type,
            },
            ExpiresIn=expires,
        )

    def create_multipart_upload(
        self,
        key: str,
        content_type: str,
        size_bytes: int,
        part_size: int,
        expires: int = 900,
    ) -> dict | None:
        if not self.s3:
            return None
        upload = self.s3.create_multipart_upload(
            Bucket=settings.s3_bucket,
            Key=key,
            ContentType=content_type,
        )
        upload_id = upload["UploadId"]
        part_count = (size_bytes + part_size - 1) // part_size
        parts = [
            {
                "part_number": part_number,
                "upload_url": self.s3.generate_presigned_url(
                    "upload_part",
                    Params={
                        "Bucket": settings.s3_bucket,
                        "Key": key,
                        "UploadId": upload_id,
                        "PartNumber": part_number,
                    },
                    ExpiresIn=expires,
                ),
            }
            for part_number in range(1, part_count + 1)
        ]
        return {"upload_id": upload_id, "part_size": part_size, "parts": parts}

    def complete_multipart_upload(self, key: str, upload_id: str, parts: list[dict]) -> None:
        if not self.s3:
            raise RuntimeError("Multipart uploads require S3 storage")
        self.s3.complete_multipart_upload(
            Bucket=settings.s3_bucket,
            Key=key,
            UploadId=upload_id,
            MultipartUpload={
                "Parts": [
                    {"PartNumber": part["part_number"], "ETag": part["etag"]}
                    for part in sorted(parts, key=lambda item: item["part_number"])
                ]
            },
        )

    def abort_multipart_upload(self, key: str, upload_id: str) -> None:
        if self.s3:
            self.s3.abort_multipart_upload(
                Bucket=settings.s3_bucket,
                Key=key,
                UploadId=upload_id,
            )

    def presign_get(self, key: str, expires: int = 600, filename: str | None = None) -> str | None:
        if not self.s3:
            return None
        params = {"Bucket": settings.s3_bucket, "Key": key}
        if filename:
            params["ResponseContentDisposition"] = content_disposition(filename)
        return self.s3.generate_presigned_url("get_object", Params=params, ExpiresIn=expires)

    def stat(self, key: str) -> dict:
        if self.s3:
            result = self.s3.head_object(Bucket=settings.s3_bucket, Key=key)
            return {
                "size": result["ContentLength"],
                "content_type": result.get("ContentType") or "application/octet-stream",
                "etag": result.get("ETag", "").strip('"'),
            }
        target = (self.root / key).resolve()
        if self.root not in target.parents or not target.is_file():
            raise FileNotFoundError(key)
        return {
            "size": target.stat().st_size,
            "content_type": mimetypes.guess_type(target.name)[0] or "application/octet-stream",
            "etag": None,
        }


storage = Storage()


def publish_job(payload: dict) -> bool:
    return publish_event(settings.kafka_topic, payload)


def publish_event(topic: str, payload: dict) -> bool:
    try:
        producer = KafkaProducer(
            bootstrap_servers=settings.kafka_bootstrap_servers.split(","),
            security_protocol=settings.kafka_security_protocol,
            value_serializer=lambda value: json.dumps(value).encode(),
            request_timeout_ms=2500,
            api_version_auto_timeout_ms=2500,
        )
        producer.send(topic, payload).get(timeout=5)
        producer.close()
        return True
    except KafkaError as exc:
        logger.error("Kafka publish failed: %s", exc)
        return False


def cache_delete(*keys: str) -> None:
    try:
        Redis.from_url(settings.redis_url, socket_connect_timeout=1).delete(*keys)
    except RedisError:
        pass


def queue_email(
    db: Session,
    organization_id: str | None,
    recipient: str,
    subject: str,
    html: str,
    delivery_id: str | None = None,
) -> EmailOutbox:
    item = EmailOutbox(
        organization_id=organization_id,
        delivery_id=delivery_id,
        recipient=recipient,
        subject=subject,
        html=html,
        provider=settings.email_provider,
    )
    db.add(item)
    db.flush()
    return item


def dispatch_email(db: Session, item: EmailOutbox) -> None:
    if item.delivery_id:
        from .auth import event_public_access_active
        from .workflow import event_delivery_readiness, matched_photo_count

        delivery = db.get(Delivery, item.delivery_id)
        if not delivery:
            item.status = "superseded"
            return
        event = db.scalar(select(Event).where(Event.id == delivery.event_id).with_for_update())
        if (
            not event
            or not event_public_access_active(event)
            or delivery.expires_at <= utcnow()
            or delivery.participant.enrollment_status != "verified"
            or not matched_photo_count(db, delivery.participant_id)
        ):
            item.status = "superseded"
            item.next_attempt_at = None
            delivery.status = "failed"
            delivery.participant.delivery_status = "failed"
            return
        if not event_delivery_readiness(db, event)["ready"] or not (
            event.auto_send_gallery or event.delivery_approved_at
        ):
            return
    item.attempts += 1
    item.last_attempt_at = utcnow()
    try:
        if settings.email_provider == "resend":
            if not settings.resend_api_key:
                raise RuntimeError("RESEND_API_KEY is not configured")
            response = httpx.post(
                "https://api.resend.com/emails",
                headers={
                    "Authorization": f"Bearer {settings.resend_api_key}",
                    "Idempotency-Key": f"fdx-email/{item.id}",
                },
                json={
                    "from": settings.email_from,
                    "to": [item.recipient],
                    "subject": item.subject,
                    "html": item.html,
                },
                timeout=20,
            )
            response.raise_for_status()
            item.provider_id = response.json().get("id")
        elif settings.email_provider == "ses":
            response = boto3.client("sesv2", region_name=settings.s3_region).send_email(
                FromEmailAddress=settings.email_from,
                Destination={"ToAddresses": [item.recipient]},
                Content={
                    "Simple": {
                        "Subject": {"Data": item.subject},
                        "Body": {"Html": {"Data": item.html}},
                    }
                },
            )
            item.provider_id = response.get("MessageId")
        else:
            # A persistent local outbox is the delivery adapter for development.
            item.provider_id = f"outbox:{item.id}"
        item.status = "sent"
        item.sent_at = utcnow()
        item.next_attempt_at = None
        item.error = None
        if item.delivery_id:
            delivery = db.get(Delivery, item.delivery_id)
            if delivery:
                delivery.status = "delivered"
                delivery.sent_at = item.sent_at
                delivery.participant.delivery_status = "delivered"
    except Exception as exc:  # provider failures remain visible and retryable
        item.status = "failed"
        item.error = str(exc)
        if item.delivery_id:
            delivery = db.get(Delivery, item.delivery_id)
            if delivery:
                delivery.status = "failed"
                delivery.sent_at = None
                delivery.participant.delivery_status = "failed"
        if item.attempts < settings.email_max_attempts:
            delay_minutes = min(60, 2 ** max(0, item.attempts - 1))
            item.next_attempt_at = utcnow() + timedelta(minutes=delay_minutes)
    db.flush()


def ml_embedding(content: bytes, filename: str, content_type: str) -> dict:
    response = httpx.post(
        f"{settings.ml_service_url}/find_faces",
        params={
            "face_plugins": "calculator",
            "det_prob_threshold": 0.8,
            "limit": 1,
            "input_mode": "cropped",
        },
        files={"file": (filename, content, content_type)},
        timeout=300,
    )
    response.raise_for_status()
    return response.json()["result"][0]


def ml_faces(content: bytes, filename: str, content_type: str) -> list[dict]:
    response = httpx.post(
        f"{settings.ml_service_url}/find_faces",
        params={"face_plugins": "calculator", "det_prob_threshold": 0.6},
        files={"file": (filename, content, content_type)},
        timeout=300,
    )
    if response.status_code == 400 and response.json().get("message") == "No face is found in the given image":
        return []
    response.raise_for_status()
    return response.json().get("result", [])


def dependency_health() -> list[dict]:
    services = []
    if settings.email_provider == "resend":
        configured = bool(settings.resend_api_key and "@" in settings.email_from)
        email_detail = "Resend API credentials configured" if configured else "Resend credentials are incomplete"
    elif settings.email_provider == "ses":
        configured = bool(settings.email_from and "@" in settings.email_from)
        email_detail = f"AWS SES configured in {settings.s3_region}" if configured else "AWS SES sender is incomplete"
    else:
        configured = settings.environment != "production"
        email_detail = (
            "Persistent development outbox" if configured else "Production cannot use the local outbox provider"
        )
    services.append(
        {
            "name": "Email",
            "detail": email_detail,
            "status": "healthy" if configured else "degraded",
        }
    )
    redis = None
    try:
        redis = Redis.from_url(settings.redis_url, socket_connect_timeout=1, decode_responses=True)
        redis.ping()
        services.append(
            {
                "name": "Redis",
                "detail": "Cache and rate limiting available",
                "status": "healthy",
            }
        )
    except RedisError:
        services.append({"name": "Redis", "detail": "Cache and rate limiting unavailable", "status": "degraded"})
    if redis:
        try:
            cached = redis.get("fdx:health:dependencies")
            if cached:
                return [*services, *json.loads(cached)]
        except (RedisError, json.JSONDecodeError):
            pass
    dependencies = []
    try:
        response = httpx.get(f"{settings.ml_service_url}/healthcheck", timeout=2)
        response.raise_for_status()
        provider = response.json().get("execution_provider", "available")
        dependencies.append({"name": "ML Workers", "detail": provider, "status": "healthy"})
    except Exception:
        dependencies.append(
            {"name": "ML Workers", "detail": "Face processing service unavailable", "status": "degraded"}
        )
    try:
        admin = KafkaAdminClient(
            bootstrap_servers=settings.kafka_bootstrap_servers.split(","),
            security_protocol=settings.kafka_security_protocol,
            request_timeout_ms=2000,
            api_version_auto_timeout_ms=2000,
        )
        topics = admin.list_topics()
        admin.close()
        dependencies.append(
            {
                "name": "Kafka",
                "detail": f"{len(topics)} topics available",
                "status": "healthy",
            }
        )
    except Exception:
        dependencies.append({"name": "Kafka", "detail": "Processing broker unavailable", "status": "degraded"})
    if redis:
        try:
            redis.setex("fdx:health:dependencies", 10, json.dumps(dependencies))
        except RedisError:
            pass
    return [*services, *dependencies]
