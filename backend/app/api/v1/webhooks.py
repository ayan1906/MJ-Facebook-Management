import base64
from datetime import datetime, timezone
import hashlib
import hmac
import json
import logging
from typing import Any
from urllib.parse import parse_qs

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, Request, status
from fastapi.responses import PlainTextResponse
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.database.session import get_db
from app.models.webhook_event import MetaWebhookEvent
from app.services.comment_automation_service import (
    parse_page_feed_comment_events,
    process_stored_webhook_event,
    verify_webhook_signature,
)
from app.services.messenger_automation_service import (
    parse_page_messaging_events,
    process_stored_messenger_webhook_event,
)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/webhooks", tags=["webhooks"])


def _summarize_payload_shape(payload: dict[str, Any]) -> list[str]:
    """Return safe structural summary of webhook payload (no message text or PII)."""
    obj = str(payload.get("object") or "unknown")
    summary: list[str] = []
    for entry in payload.get("entry") or []:
        page_id = str(entry.get("id") or "?")
        changes = entry.get("changes") or []
        messaging = entry.get("messaging") or []
        for ch in changes:
            field = str(ch.get("field") or "?")
            val = ch.get("value") if isinstance(ch.get("value"), dict) else {}
            item = str(val.get("item") or "?")
            verb = str(val.get("verb") or "?")
            has_cid = bool(val.get("comment_id") or val.get("id"))
            summary.append(
                f"object={obj} page={page_id} field={field} item={item} verb={verb} has_comment_id={has_cid}"
            )
        for ms in messaging:
            if not isinstance(ms, dict):
                continue
            if isinstance(ms.get("message"), dict):
                is_echo = bool(ms["message"].get("is_echo"))
                summary.append(
                    f"object={obj} page={page_id} field=messages is_echo={is_echo} has_mid={bool(ms['message'].get('mid'))}"
                )
            elif isinstance(ms.get("postback"), dict):
                summary.append(f"object={obj} page={page_id} field=messaging_postbacks")
            elif isinstance(ms.get("read"), dict):
                summary.append(f"object={obj} page={page_id} field=message_reads")
            elif isinstance(ms.get("delivery"), dict):
                summary.append(f"object={obj} page={page_id} field=message_deliveries")
        if not changes and not messaging:
            summary.append(f"object={obj} page={page_id} changes=0 messaging=0")
    return summary or [f"object={obj} entries=0"]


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
        logger.info("meta_webhook_verify status=ok")
        return PlainTextResponse(content=hub_challenge, status_code=200)

    logger.warning("meta_webhook_verify status=failed mode=%s", hub_mode)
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
    logger.info("meta_webhook_received bytes=%d has_sig=%s", len(raw_body), bool(sig_header))

    if not verify_webhook_signature(raw_body, sig_header):
        logger.warning("meta_webhook_signature status=invalid bytes=%d", len(raw_body))
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Invalid webhook signature.",
        )

    try:
        payload = json.loads(raw_body.decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as exc:
        logger.warning("meta_webhook_json status=invalid")
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid JSON webhook payload.",
        ) from exc

    shape = _summarize_payload_shape(payload) if isinstance(payload, dict) else ["non_dict"]
    comment_events = parse_page_feed_comment_events(payload) if isinstance(payload, dict) else []
    messenger_events = parse_page_messaging_events(payload) if isinstance(payload, dict) else []
    logger.info(
        "meta_webhook_parsed comments=%d messenger=%d shape=%s",
        len(comment_events),
        len(messenger_events),
        "; ".join(shape[:5]),
    )

    accepted_comments = []
    accepted_messenger = []
    duplicate_count = 0

    def _persist_events(ev_list: list[dict[str, Any]], channel: str, target_ids: list) -> None:
        nonlocal duplicate_count
        for ev in ev_list:
            existing = db.scalar(
                select(MetaWebhookEvent.id).where(MetaWebhookEvent.event_key == ev["event_key"])
            )
            if existing is not None:
                duplicate_count += 1
                logger.info(
                    "meta_webhook_duplicate channel=%s page=%s verb=%s",
                    channel,
                    ev["fb_page_id"],
                    ev.get("verb"),
                )
                continue

            serializable = dict(ev)
            for dt_key in ("comment_created_at", "event_timestamp"):
                if isinstance(serializable.get(dt_key), datetime):
                    serializable[dt_key] = serializable[dt_key].isoformat()

            record = MetaWebhookEvent(
                event_key=ev["event_key"],
                fb_page_id=ev["fb_page_id"],
                field=ev["field"],
                verb=ev.get("verb"),
                status="accepted",
                payload_json=json.dumps(serializable),
                processed_at=None,
            )
            # Savepoint so a single duplicate never rolls back earlier accepted events
            try:
                with db.begin_nested():
                    db.add(record)
                    db.flush()
                target_ids.append(record.id)
            except IntegrityError:
                duplicate_count += 1
                logger.info(
                    "meta_webhook_duplicate_race channel=%s page=%s",
                    channel,
                    ev["fb_page_id"],
                )

    _persist_events(comment_events, "comment", accepted_comments)
    _persist_events(messenger_events, "messenger", accepted_messenger)

    total_accepted = len(accepted_comments) + len(accepted_messenger)
    if total_accepted:
        try:
            db.commit()
        except SQLAlchemyError as exc:
            db.rollback()
            logger.exception(
                "meta_webhook_commit_failed count=%d err=%s",
                total_accepted,
                type(exc).__name__,
            )
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="Failed to persist webhook events.",
            ) from exc

        logger.info(
            "meta_webhook_committed comments=%d messenger=%d duplicates=%d",
            len(accepted_comments),
            len(accepted_messenger),
            duplicate_count,
        )
        for event_id in accepted_comments:
            background_tasks.add_task(process_stored_webhook_event, event_id)
        for event_id in accepted_messenger:
            background_tasks.add_task(process_stored_messenger_webhook_event, event_id)
    else:
        logger.info("meta_webhook_noop accepted=0 duplicates=%d", duplicate_count)

    return {
        "status": "accepted",
        "accepted": total_accepted,
        "duplicates": duplicate_count,
    }


def _b64url_decode(value: str) -> bytes:
    padding = "=" * ((4 - (len(value) % 4)) % 4)
    return base64.urlsafe_b64decode(value + padding)


def _verify_meta_signed_request(signed_request: str, app_secret: str) -> dict[str, Any]:
    """Verify Meta's HMAC-SHA256 signed_request parameter in constant time.

    Never exposes app_secret or raw signed_request payloads in error details.
    """
    cleaned = (signed_request or "").strip()
    if not cleaned or "." not in cleaned:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Missing or malformed signed_request.",
        )

    parts = cleaned.split(".", 1)
    encoded_sig, encoded_payload = parts[0].strip(), parts[1].strip()
    if not encoded_sig or not encoded_payload:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Missing or malformed signed_request.",
        )

    try:
        received_sig = _b64url_decode(encoded_sig)
        raw_payload = _b64url_decode(encoded_payload)
        payload = json.loads(raw_payload.decode("utf-8"))
    except (ValueError, UnicodeDecodeError) as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid signed_request encoding.",
        ) from exc

    if not isinstance(payload, dict):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid signed_request payload.",
        )

    alg = str(payload.get("algorithm") or "").upper()
    if alg != "HMAC-SHA256":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Unsupported signed_request algorithm.",
        )

    expected_sig = hmac.new(
        app_secret.encode("utf-8"),
        encoded_payload.encode("utf-8"),
        hashlib.sha256,
    ).digest()
    if not hmac.compare_digest(received_sig, expected_sig):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid signed_request signature.",
        )

    meta_user_id = str(payload.get("user_id") or "").strip()
    if not meta_user_id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="signed_request is missing user_id.",
        )
    return payload


async def _extract_signed_request(request: Request) -> str:
    """Extract `signed_request` from form-urlencoded or JSON callback bodies."""
    content_type = (request.headers.get("content-type") or "").lower()
    raw_body = await request.body()
    if not raw_body:
        return ""

    if "application/json" in content_type:
        try:
            body_json = json.loads(raw_body.decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            return ""
        if isinstance(body_json, dict):
            return str(body_json.get("signed_request") or "").strip()
        return ""

    # Meta sends callbacks as application/x-www-form-urlencoded by default.
    try:
        parsed_form = parse_qs(raw_body.decode("utf-8"), keep_blank_values=False)
    except UnicodeDecodeError:
        return ""
    values = parsed_form.get("signed_request") or []
    return str(values[0]).strip() if values else ""


def _record_meta_callback_event(
    db: Session,
    *,
    kind: str,
    prefix: str,
    payload: dict[str, Any],
) -> str:
    meta_user_id = str(payload["user_id"]).strip()
    issued_at = str(payload.get("issued_at") or "").strip()
    user_digest = hashlib.sha256(meta_user_id.encode("utf-8")).hexdigest()[:16]
    code_digest = hashlib.sha256(
        f"{kind}:{meta_user_id}:{issued_at}".encode("utf-8")
    ).hexdigest()[:16]
    confirmation_code = f"{prefix}-{code_digest}"
    event_key = f"{kind}:{user_digest}:{issued_at or '0'}"

    existing = db.scalar(
        select(MetaWebhookEvent.id).where(MetaWebhookEvent.event_key == event_key)
    )
    if existing is None:
        safe_record = {
            "kind": kind,
            "user_id_sha256_prefix": user_digest,
            "issued_at": issued_at or None,
            "confirmation_code": confirmation_code,
            "received_at": datetime.now(timezone.utc).isoformat(),
            "note": (
                "Meta app-scoped user callback recorded. "
                "Verify ownership and clean up any linked workspace data."
            ),
        }
        record = MetaWebhookEvent(
            event_key=event_key,
            fb_page_id=None,
            field=kind,
            verb="callback",
            status="accepted",
            payload_json=json.dumps(safe_record),
            processed_at=None,
        )
        try:
            db.add(record)
            db.commit()
        except IntegrityError:
            db.rollback()
        except SQLAlchemyError as exc:
            db.rollback()
            logger.exception("meta_callback_commit_failed kind=%s err=%s", kind, type(exc).__name__)
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="Unable to record Meta callback request.",
            ) from exc

    logger.info(
        "meta_callback_verified kind=%s confirmation_code=%s user_hash=%s",
        kind,
        confirmation_code,
        user_digest,
    )
    return confirmation_code


@router.post("/meta/deauthorize")
async def meta_deauthorize_callback(
    request: Request,
    db: Session = Depends(get_db),
) -> dict[str, str]:
    """Verify and record Meta's Deauthorization Callback signed_request."""
    app_secret = get_settings().meta_app_secret.strip()
    if not app_secret:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Meta App Secret is not configured.",
        )

    signed_request = await _extract_signed_request(request)
    payload = _verify_meta_signed_request(signed_request, app_secret)
    confirmation_code = _record_meta_callback_event(
        db,
        kind="deauthorize",
        prefix="mj-deauth",
        payload=payload,
    )
    return {
        "status": "deauthorized",
        "confirmation_code": confirmation_code,
    }


@router.post("/meta/data-deletion")
async def meta_data_deletion_callback(
    request: Request,
    db: Session = Depends(get_db),
) -> dict[str, str]:
    """Verify Meta's Data Deletion Request callback and return required JSON.

    Meta expects:
      { "url": "<status_url>", "confirmation_code": "<alphanumeric_code>" }
    """
    settings = get_settings()
    app_secret = settings.meta_app_secret.strip()
    if not app_secret:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Meta App Secret is not configured.",
        )

    signed_request = await _extract_signed_request(request)
    payload = _verify_meta_signed_request(signed_request, app_secret)
    confirmation_code = _record_meta_callback_event(
        db,
        kind="data_deletion",
        prefix="mj-del",
        payload=payload,
    )
    frontend_base = settings.frontend_url.rstrip("/")
    return {
        "url": f"{frontend_base}/data-deletion?code={confirmation_code}",
        "confirmation_code": confirmation_code,
    }
