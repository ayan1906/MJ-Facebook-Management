from datetime import datetime, timezone
import json
import hmac
from typing import Any

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, Request, status
from fastapi.responses import PlainTextResponse
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.database.session import get_db
from app.models.webhook_event import MetaWebhookEvent
from app.services.comment_automation_service import (
    parse_page_feed_comment_events,
    process_stored_webhook_event,
    verify_webhook_signature,
)

router = APIRouter(prefix="/webhooks", tags=["webhooks"])


@router.get("/meta", response_class=PlainTextResponse)
def verify_meta_webhook(
    hub_mode: str = Query(default="", alias="hub.mode"),
    hub_verify_token: str = Query(default="", alias="hub.verify_token"),
    hub_challenge: str = Query(default="", alias="hub.challenge"),
) -> PlainTextResponse:
    """Official Meta Webhook verification handshake endpoint."""
    expected_token = get_settings().meta_webhook_verify_token.strip()
    if (
        expected_token
        and hub_mode == "subscribe"
        and hub_verify_token
        and hmac.compare_digest(hub_verify_token, expected_token)
    ):
        return PlainTextResponse(content=hub_challenge, status_code=200)

    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail="Webhook verification failed.",
    )


@router.post("/meta")
async def receive_meta_webhook(
    request: Request,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Verify HMAC-SHA256 signature, persist events idempotently, and process asynchronously."""
    raw_body = await request.body()
    sig_header = request.headers.get("X-Hub-Signature-256")
    if not verify_webhook_signature(raw_body, sig_header):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Invalid webhook signature.",
        )

    try:
        payload = json.loads(raw_body.decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid JSON webhook payload.",
        ) from exc

    events = parse_page_feed_comment_events(payload)
    accepted_ids = []
    duplicate_count = 0

    for ev in events:
        existing = db.scalar(
            select(MetaWebhookEvent.id).where(MetaWebhookEvent.event_key == ev["event_key"])
        )
        if existing is not None:
            duplicate_count += 1
            continue

        serializable = dict(ev)
        if isinstance(serializable.get("comment_created_at"), datetime):
            serializable["comment_created_at"] = serializable["comment_created_at"].isoformat()

        record = MetaWebhookEvent(
            event_key=ev["event_key"],
            fb_page_id=ev["fb_page_id"],
            field=ev["field"],
            verb=ev.get("verb"),
            status="accepted",
            payload_json=json.dumps(serializable),
            processed_at=None,
        )
        db.add(record)
        try:
            db.flush()
            accepted_ids.append(record.id)
        except IntegrityError:
            db.rollback()
            duplicate_count += 1

    if accepted_ids:
        db.commit()
        for event_id in accepted_ids:
            background_tasks.add_task(process_stored_webhook_event, event_id)

    return {
        "status": "accepted",
        "accepted": len(accepted_ids),
        "duplicates": duplicate_count,
    }
