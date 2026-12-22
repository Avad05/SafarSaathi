import hashlib
import hmac
import json

import pytest
from fastapi.testclient import TestClient

from app.channels import whatsapp
from app.config import settings
from app.main import app

SECRET = "test-secret"


@pytest.fixture
def sent(monkeypatch):
    """Capture replies instead of calling Meta."""
    replies = []

    async def fake_send(to, body):
        replies.append((to, body))

    monkeypatch.setattr(settings, "whatsapp_app_secret", SECRET)
    monkeypatch.setattr(settings, "whatsapp_verify_token", "verify-me")
    monkeypatch.setattr(whatsapp, "send_text", fake_send)
    return replies


def post(payload: dict, secret: str = SECRET):
    body = json.dumps(payload).encode()
    signature = hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
    headers = {"X-Hub-Signature-256": f"sha256={signature}"}
    return TestClient(app).post("/webhook", content=body, headers=headers)


def payload(**value) -> dict:
    return {"entry": [{"changes": [{"value": value}]}]}


def test_signed_message_is_echoed(sent):
    text = "अंधेरीहून चर्चगेटला जायचंय"
    message = {"id": "1", "from": "910000000000", "type": "text", "text": {"body": text}}
    assert post(payload(messages=[message])).status_code == 200
    assert sent == [("910000000000", f"You said: {text}")]


def test_wrong_signature_is_rejected(sent):
    message = {"id": "1", "from": "910000000000", "type": "text", "text": {"body": "hi"}}
    assert post(payload(messages=[message]), secret="wrong").status_code == 403
    assert sent == []


def test_missing_app_secret_rejects_everything(sent, monkeypatch):
    monkeypatch.setattr(settings, "whatsapp_app_secret", "")
    assert post(payload(messages=[]), secret="").status_code == 403


def test_delivery_receipts_are_ignored(sent):
    assert post(payload(statuses=[{"id": "1", "status": "delivered"}])).status_code == 200
    assert sent == []


def test_voice_and_location_are_recognised(sent):
    messages = [
        {"id": "1", "from": "91", "type": "audio", "audio": {"mime_type": "audio/ogg"}},
        {
            "id": "2",
            "from": "91",
            "type": "location",
            "location": {"latitude": 19.1, "longitude": 72.8},
        },
    ]
    assert post(payload(messages=messages)).status_code == 200
    assert [body for _, body in sent] == [
        "Voice note received (audio/ogg)",
        "Pin received: 19.1, 72.8",
    ]


@pytest.mark.parametrize("token, status", [("verify-me", 200), ("wrong", 403), ("", 403)])
def test_webhook_registration(sent, token, status):
    params = {"hub.mode": "subscribe", "hub.verify_token": token, "hub.challenge": "42"}
    response = TestClient(app).get("/webhook", params=params)
    assert response.status_code == status
    if status == 200:
        assert response.text == "42"
