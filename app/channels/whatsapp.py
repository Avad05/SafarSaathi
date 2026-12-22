"""WhatsApp Cloud API: verify, receive and send messages."""

import hashlib
import hmac
import logging

import httpx
from fastapi import APIRouter, BackgroundTasks, HTTPException, Query, Request, Response

from app.config import settings

log = logging.getLogger(__name__)
router = APIRouter()

GRAPH_URL = "https://graph.facebook.com/v26.0"


def signature_ok(body: bytes, header: str | None) -> bool:
    """Meta signs each webhook body with our app secret. Without a secret, reject everything."""
    if not settings.whatsapp_app_secret or not header:
        return False
    expected = hmac.new(settings.whatsapp_app_secret.encode(), body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(f"sha256={expected}".encode(), header.encode())


def incoming_messages(payload: dict) -> list[dict]:
    """Pull out user messages. Delivery receipts arrive on the same webhook and are skipped."""
    return [
        message
        for entry in payload.get("entry", [])
        for change in entry.get("changes", [])
        for message in change.get("value", {}).get("messages", [])
    ]


def echo_text(message: dict) -> str:
    """Sprint 0 only: describe what arrived. Sprint 1 replaces this with the orchestrator."""
    match message.get("type"):
        case "text":
            return f"You said: {message['text']['body']}"
        case "audio":
            return f"Voice note received ({message['audio'].get('mime_type', 'unknown format')})"
        case "location":
            pin = message["location"]
            return f"Pin received: {pin['latitude']}, {pin['longitude']}"
        case other:
            return f"I can't read '{other}' messages yet."


async def send_text(to: str, body: str) -> None:
    async with httpx.AsyncClient(timeout=10) as client:
        response = await client.post(
            f"{GRAPH_URL}/{settings.whatsapp_phone_number_id}/messages",
            headers={"Authorization": f"Bearer {settings.whatsapp_token}"},
            json={
                "messaging_product": "whatsapp",
                "to": to,
                "type": "text",
                "text": {"body": body},
            },
        )
    if response.is_error:
        # Meta's error text doesn't include the message or our token
        log.error("WhatsApp send failed: %s %s", response.status_code, response.text)


@router.get("/webhook")
def verify(
    mode: str = Query("", alias="hub.mode"),
    token: str = Query("", alias="hub.verify_token"),
    challenge: str = Query("", alias="hub.challenge"),
) -> Response:
    expected = settings.whatsapp_verify_token
    if mode == "subscribe" and expected and hmac.compare_digest(token.encode(), expected.encode()):
        return Response(challenge, media_type="text/plain")
    raise HTTPException(403)


@router.post("/webhook")
async def receive(request: Request, background: BackgroundTasks) -> dict:
    body = await request.body()
    if not signature_ok(body, request.headers.get("X-Hub-Signature-256")):
        raise HTTPException(403)
    # Answer Meta at once and reply afterwards; slow webhooks are sent again
    for message in incoming_messages(await request.json()):
        background.add_task(send_text, message["from"], echo_text(message))
    return {"status": "ok"}
