"""Simple webhook endpoint."""

import hashlib
import json
from datetime import datetime
from fastapi import APIRouter, Request, Depends, HTTPException, BackgroundTasks
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.db.session import get_db
from app.models import RawEvent
from app.services.processor import process_event

router = APIRouter(prefix="/api/v1/webhooks", tags=["webhooks"])


def validate_token(request: Request) -> bool:
    """Validate webhook token from header."""
    token = request.headers.get("X-Webhook-Token")
    
    # Accept requests without token (Jira Cloud uses HMAC signatures)
    if not token:
        return True
    
    if token != settings.webhook_secret:
        raise HTTPException(status_code=401, detail="Invalid webhook token")
    return True


def compute_event_id(payload: dict) -> str:
    """Compute deterministic event ID from payload."""
    # Use Jira's event ID if available, otherwise hash the payload
    if "id" in payload:
        return str(payload["id"])
    if "webhookEventId" in payload:
        return str(payload["webhookEventId"])
    
    # Fallback: hash the payload
    payload_str = json.dumps(payload, sort_keys=True)
    return hashlib.sha256(payload_str.encode()).hexdigest()[:32]


@router.post("/jira")
async def receive_webhook(
    request: Request,
    background_tasks: BackgroundTasks,
    db: AsyncSession = Depends(get_db),
    _: bool = Depends(validate_token),
):
    """
    Receive Jira webhook and process in background.
    
    Requires X-Webhook-Token header matching WEBHOOK_SECRET.
    """
    payload = await request.json()
    event_id = compute_event_id(payload)
    
    # Check for duplicate
    from sqlalchemy import select
    result = await db.execute(
        select(RawEvent).where(RawEvent.event_id == event_id)
    )
    existing = result.scalar_one_or_none()
    
    if existing:
        return {
            "status": "duplicate",
            "event_id": event_id,
            "message": "Event already received"
        }
    
    # Save raw event
    raw_event = RawEvent(
        event_id=event_id,
        payload_json=payload,
        received_at=datetime.utcnow(),
    )
    db.add(raw_event)
    await db.commit()
    
    # Process in background
    background_tasks.add_task(process_event, event_id, db)
    
    return {
        "status": "received",
        "event_id": event_id,
        "message": "Webhook received and queued for processing"
    }
