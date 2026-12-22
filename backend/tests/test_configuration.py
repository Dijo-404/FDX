import os
import subprocess
import sys
from dataclasses import replace

import httpx
import pytest
from app import integrations
from app.config import settings


@pytest.fixture
def production_settings():
    return replace(
        settings,
        environment="production",
        jwt_secret="a" * 48,
        super_admin_password="valid-test-passphrase",
        frontend_url="https://photos.example.com",
        email_provider="ses",
        email_webhook_secret="b" * 48,
    )


@pytest.mark.parametrize(
    "changes, expected",
    [
        ({"environment": "prod"}, "FDX_ENVIRONMENT"),
        ({"storage_backend": "ss3"}, "STORAGE_BACKEND"),
        ({"storage_backend": "s3", "s3_bucket": ""}, "S3_BUCKET"),
        ({"email_provider": "sendgrid"}, "EMAIL_PROVIDER"),
        ({"match_auto_threshold": float("nan")}, "MATCH_AUTO_THRESHOLD"),
        ({"unique_face_cluster_threshold": 0}, "thresholds must be positive"),
        ({"match_runner_up_margin": 1.1}, "MATCH_RUNNER_UP_MARGIN"),
    ],
)
def test_invalid_configuration_fails_before_services_start(changes, expected):
    with pytest.raises(ValueError, match=expected):
        replace(settings, **changes)


@pytest.mark.parametrize(
    "changes, expected",
    [
        ({"jwt_secret": "short"}, "JWT_SECRET"),
        ({"super_admin_password": "short"}, "FDX_SUPER_ADMIN_PASSWORD"),
        ({"frontend_url": "http://photos.example.com"}, "HTTPS FRONTEND_URL"),
        ({"frontend_url": "https://user:secret@photos.example.com"}, "HTTPS FRONTEND_URL"),
        ({"email_provider": "outbox"}, "EMAIL_PROVIDER"),
        ({"email_provider": "resend", "resend_api_key": ""}, "RESEND_API_KEY"),
        ({"email_webhook_secret": ""}, "EMAIL_WEBHOOK_SECRET"),
    ],
)
def test_production_rejects_incomplete_configuration(production_settings, changes, expected):
    with pytest.raises(ValueError, match=expected):
        replace(production_settings, **changes)


@pytest.mark.parametrize(
    "provider, key, expected",
    [("", "", "outbox"), ("", "re_test", "resend"), ("outbox", "re_test", "outbox")],
)
def test_resend_key_enables_email_unless_a_provider_is_chosen(provider, key, expected):
    result = subprocess.run(
        [sys.executable, "-c", "from app.config import settings; print(settings.email_provider)"],
        env={**os.environ, "EMAIL_PROVIDER": provider, "RESEND_API_KEY": key},
        capture_output=True,
        text=True,
        check=True,
    )
    assert result.stdout.strip() == expected


def test_production_accepts_configured_email_and_storage(production_settings):
    configured = replace(
        production_settings,
        email_provider="resend",
        resend_api_key="test-provider-key",
        storage_backend="s3",
        s3_bucket="fdx-test-bucket",
    )
    assert configured.environment == "production"


def test_no_face_response_is_a_valid_empty_photo(monkeypatch):
    response = httpx.Response(
        400,
        json={"message": "No face is found in the given image"},
        request=httpx.Request("POST", "http://ml/find_faces"),
    )
    monkeypatch.setattr(integrations.httpx, "post", lambda *args, **kwargs: response)
    assert integrations.ml_faces(b"photo", "photo.jpg", "image/jpeg") == []


def test_invalid_image_is_not_silently_marked_processed(monkeypatch):
    response = httpx.Response(
        400,
        json={"message": "400 Bad Request: Unable to decode image"},
        request=httpx.Request("POST", "http://ml/find_faces"),
    )
    monkeypatch.setattr(integrations.httpx, "post", lambda *args, **kwargs: response)
    with pytest.raises(httpx.HTTPStatusError):
        integrations.ml_faces(b"invalid-image", "photo.jpg", "image/jpeg")
