from datetime import datetime, timedelta, timezone
import hashlib
import json
import logging
import threading
from typing import Any
import uuid

from sqlalchemy import or_, select
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.encryption import TokenEncryptionError, decrypt_token
from app.database.session import SessionLocal
from app.integrations.meta_graph import (
    MetaGraphError,
    fetch_messenger_user_profile,
    fetch_page_recent_messenger_conversations,
    get_page_webhook_subscriptions,
    send_messenger_message,
    subscribe_page_webhooks,
)
from app.models.facebook_page import FacebookPage
from app.models.messenger import MessengerConversation, MessengerMessage
from app.models.messenger_reply_rule import MessengerReplyRule
from app.models.reply_log import ReplyLog
from app.models.reply_setting import ReplySetting
from app.models.webhook_event import MetaWebhookEvent
from app.services.ai_reply_service import (
    DEFAULT_MESSENGER_MAX_OUTPUT_TOKENS,
    build_messenger_context,
    generate_ai_reply_for_channel,
    resolve_reply_mode,
)
from app.services.contact_capture_service import upsert_customer_contact_from_event
from app.services.usage_service import (
    SubscriptionLimitExceededError,
    enforce_usage_limit,
    increment_usage,
)

logger = logging.getLogger(__name__)

MESSENGER_REQUIRED_PERMISSIONS = [
    "pages_show_list",
    "pages_messaging",
    "pages_manage_metadata",
]

MESSENGER_WEBHOOK_FIELDS = [
    "messages",
    "messaging_postbacks",
    "message_deliveries",
    "message_reads",
]

MESSAGING_WINDOW_HOURS = 24


def _ensure_utc(dt: datetime) -> datetime:
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=timezone.utc)


def _parse_ms_timestamp(value: Any) -> datetime | None:
    if isinstance(value, (int, float)) and value > 0:
        # Meta Messenger webhook timestamps are typically milliseconds since epoch
        seconds = value / 1000.0 if value > 1e12 else value
        return datetime.fromtimestamp(seconds, tz=timezone.utc)
    if isinstance(value, str) and value.strip():
        try:
            iso = value.strip().replace("Z", "+00:00")
            dt = datetime.fromisoformat(iso)
            return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
        except ValueError:
            return None
    return None


def _safe_preview(text: str, limit: int = 240) -> str:
    collapsed = " ".join((text or "").split())
    if len(collapsed) <= limit:
        return collapsed
    return collapsed[: limit - 3] + "..."


def _sanitize_attachments(raw_attachments: Any) -> list[dict[str, Any]]:
    if not isinstance(raw_attachments, list):
        return []
    safe: list[dict[str, Any]] = []
    for att in raw_attachments[:10]:
        if not isinstance(att, dict):
            continue
        payload = att.get("payload") if isinstance(att.get("payload"), dict) else {}
        item: dict[str, Any] = {
            "type": str(att.get("type") or "file"),
        }
        if isinstance(payload.get("url"), str):
            item["url"] = payload["url"]
        if isinstance(payload.get("title"), str):
            item["title"] = payload["title"][:160]
        safe.append(item)
    return safe


def check_page_messenger_readiness(
    page: FacebookPage,
    *,
    require_webhook: bool = True,
) -> tuple[bool, list[str]]:
    """Return (is_ready, blocker_messages) for enabling Messenger auto-reply on a Page."""
    blockers: list[str] = []
    if not page.is_connected or page.connection_status != "connected":
        blockers.append("Facebook Page is not actively connected.")
    if not page.encrypted_page_access_token or page.token_is_valid is False:
        blockers.append("Valid Page access token is required.")

    if require_webhook:
        subscribed_fields = (
            json.loads(page.webhook_subscribed_fields) if page.webhook_subscribed_fields else []
        )
        if not page.webhook_subscribed or "messages" not in subscribed_fields:
            blockers.append("Page webhook subscription for 'messages' events is not active.")

    granted = set(json.loads(page.granted_permissions) if page.granted_permissions else [])
    missing = [p for p in MESSENGER_REQUIRED_PERMISSIONS if p not in granted]
    if missing:
        blockers.append(f"Missing required permissions: {', '.join(missing)}.")

    return len(blockers) == 0, blockers


def sync_page_all_webhook_subscriptions(
    db: Session,
    page: FacebookPage,
    *,
    include_messenger: bool = True,
) -> tuple[FacebookPage, MetaGraphError | None]:
    """Subscribe a Page to feed + Messenger webhook fields without breaking comment automation."""
    now = datetime.now(timezone.utc)
    if not page.encrypted_page_access_token:
        page.webhook_subscribed = False
        page.webhook_last_error = "Valid Page token is missing. Please reconnect Facebook."
        db.commit()
        return page, MetaGraphError(page.webhook_last_error, category="needs_reauth", is_auth_error=True)

    try:
        token = decrypt_token(page.encrypted_page_access_token)
    except TokenEncryptionError:
        page.webhook_subscribed = False
        page.webhook_last_error = "Stored Page authorization could not be decrypted."
        db.commit()
        return page, MetaGraphError(page.webhook_last_error, category="needs_reauth", is_auth_error=True)

    requested_fields = ["feed"]
    if include_messenger:
        requested_fields.extend(MESSENGER_WEBHOOK_FIELDS)

    try:
        subscribe_page_webhooks(page.fb_page_id, token, fields=requested_fields)
        fields = get_page_webhook_subscriptions(page.fb_page_id, token)
        has_any = "feed" in fields or "messages" in fields
        page.webhook_subscribed = has_any
        page.webhook_subscribed_fields = json.dumps(fields)
        page.webhook_subscribed_at = now if has_any else page.webhook_subscribed_at
        if "feed" not in fields:
            page.automation_enabled = False
        if "messages" not in fields:
            page.messenger_automation_enabled = False
        missing_notes = []
        if "feed" not in fields:
            missing_notes.append("'feed'")
        if include_messenger and "messages" not in fields:
            missing_notes.append("'messages'")
        page.webhook_last_error = (
            f"Meta did not confirm subscription for: {', '.join(missing_notes)}."
            if missing_notes
            else None
        )
        db.commit()
        return page, None
    except MetaGraphError as exc:
        page.webhook_last_error = str(exc)
        if exc.category == "needs_reauth":
            page.connection_status = "needs_reauthorization"
            page.token_is_valid = False
            page.automation_enabled = False
            page.messenger_automation_enabled = False
            page.webhook_subscribed = False
        elif exc.category == "permission_missing":
            page.connection_status = "permission_missing"
            page.automation_enabled = False
            page.messenger_automation_enabled = False
            page.webhook_subscribed = False
        db.commit()
        return page, exc


def is_within_messaging_window(
    conversation: MessengerConversation,
    now: datetime | None = None,
) -> bool:
    """Enforce Meta's 24-hour standard messaging window based ONLY on last customer event."""
    if conversation.last_customer_message_at is None:
        return False
    ref_now = now or datetime.now(timezone.utc)
    last_ts = conversation.last_customer_message_at
    if last_ts.tzinfo is None:
        last_ts = last_ts.replace(tzinfo=timezone.utc)
    return (ref_now - last_ts) <= timedelta(hours=MESSAGING_WINDOW_HOURS)


def parse_page_messaging_events(payload: dict[str, Any]) -> list[dict[str, Any]]:
    """Extract official Meta Messenger events from entry[].messaging[].

    Strictly ignores message echoes (is_echo=True), Page self-messages, and feed comment events.
    """
    if str(payload.get("object") or "").lower() != "page":
        return []

    events: list[dict[str, Any]] = []
    for entry in payload.get("entry") or []:
        if not isinstance(entry, dict):
            continue
        fb_page_id = str(entry.get("id") or "").strip()
        if not fb_page_id:
            continue

        for item in entry.get("messaging") or []:
            if not isinstance(item, dict):
                continue
            sender = item.get("sender") if isinstance(item.get("sender"), dict) else {}
            recipient = item.get("recipient") if isinstance(item.get("recipient"), dict) else {}
            sender_id = str(sender.get("id") or "").strip()
            recipient_id = str(recipient.get("id") or "").strip()
            raw_ts = item.get("timestamp")
            event_dt = _parse_ms_timestamp(raw_ts)

            # 1. Incoming message
            if isinstance(item.get("message"), dict):
                msg = item["message"]
                # Always ignore echoes generated by our own Page
                if msg.get("is_echo") is True or (sender_id and sender_id == fb_page_id):
                    continue
                if not sender_id:
                    continue

                mid = str(msg.get("mid") or "").strip()
                text = str(msg.get("text") or "")
                attachments = _sanitize_attachments(msg.get("attachments"))
                quick_reply = (
                    msg.get("quick_reply") if isinstance(msg.get("quick_reply"), dict) else {}
                )
                postback_payload = (
                    str(quick_reply.get("payload")).strip()
                    if quick_reply.get("payload")
                    else None
                )
                if not text and not attachments and not postback_payload:
                    continue

                msg_type = "text" if text else ("postback" if postback_payload else "attachment")
                key_raw = f"msg:{fb_page_id}:{mid or f'{sender_id}:{raw_ts}:{len(text)}'}"
                event_key = hashlib.sha256(key_raw.encode("utf-8")).hexdigest()

                events.append(
                    {
                        "event_key": event_key,
                        "fb_page_id": fb_page_id,
                        "field": "messages",
                        "verb": "message",
                        "psid": sender_id,
                        "recipient_id": recipient_id or fb_page_id,
                        "meta_message_id": mid or None,
                        "message_type": msg_type,
                        "text": text,
                        "postback_payload": postback_payload,
                        "attachments": attachments,
                        "event_timestamp": event_dt,
                    }
                )
                continue

            # 2. Messaging postback (button / Get Started / persistent menu)
            if isinstance(item.get("postback"), dict):
                pb = item["postback"]
                if not sender_id or sender_id == fb_page_id:
                    continue
                pb_payload = str(pb.get("payload") or "").strip()
                pb_title = str(pb.get("title") or "").strip()
                pb_mid = str(pb.get("mid") or "").strip()
                if not pb_payload and not pb_title:
                    continue

                key_raw = f"pb:{fb_page_id}:{pb_mid or f'{sender_id}:{raw_ts}:{pb_payload}'}"
                event_key = hashlib.sha256(key_raw.encode("utf-8")).hexdigest()

                events.append(
                    {
                        "event_key": event_key,
                        "fb_page_id": fb_page_id,
                        "field": "messaging_postbacks",
                        "verb": "postback",
                        "psid": sender_id,
                        "recipient_id": recipient_id or fb_page_id,
                        "meta_message_id": pb_mid or None,
                        "message_type": "postback",
                        "text": pb_title or pb_payload,
                        "postback_payload": pb_payload or None,
                        "attachments": [],
                        "event_timestamp": event_dt,
                    }
                )
                continue

            # 3. Read receipt watermark
            if isinstance(item.get("read"), dict) and sender_id and sender_id != fb_page_id:
                watermark = item["read"].get("watermark")
                if isinstance(watermark, (int, float)):
                    wm = int(watermark)
                    key_raw = f"read:{fb_page_id}:{sender_id}:{wm}"
                    events.append(
                        {
                            "event_key": hashlib.sha256(key_raw.encode("utf-8")).hexdigest(),
                            "fb_page_id": fb_page_id,
                            "field": "message_reads",
                            "verb": "read",
                            "psid": sender_id,
                            "recipient_id": recipient_id or fb_page_id,
                            "watermark": wm,
                            "event_timestamp": event_dt,
                        }
                    )
                continue

            # 4. Delivery receipt watermark
            if isinstance(item.get("delivery"), dict) and sender_id and sender_id != fb_page_id:
                watermark = item["delivery"].get("watermark")
                if isinstance(watermark, (int, float)):
                    wm = int(watermark)
                    key_raw = f"deliv:{fb_page_id}:{sender_id}:{wm}"
                    events.append(
                        {
                            "event_key": hashlib.sha256(key_raw.encode("utf-8")).hexdigest(),
                            "fb_page_id": fb_page_id,
                            "field": "message_deliveries",
                            "verb": "delivery",
                            "psid": sender_id,
                            "recipient_id": recipient_id or fb_page_id,
                            "watermark": wm,
                            "event_timestamp": event_dt,
                        }
                    )

    return events


def match_messenger_rule(
    db: Session,
    workspace_id: uuid.UUID,
    facebook_page_id: uuid.UUID,
    message_text: str,
    postback_payload: str | None = None,
) -> MessengerReplyRule | None:
    """Return the highest-priority enabled Messenger rule matching text or postback payload."""
    normalized_text = " ".join((message_text or "").split()).lower()
    normalized_payload = (postback_payload or "").strip().lower()
    if not normalized_text and not normalized_payload:
        return None

    rules = db.scalars(
        select(MessengerReplyRule)
        .where(
            MessengerReplyRule.workspace_id == workspace_id,
            MessengerReplyRule.is_enabled.is_(True),
            or_(
                MessengerReplyRule.facebook_page_id.is_(None),
                MessengerReplyRule.facebook_page_id == facebook_page_id,
            ),
        )
        .order_by(MessengerReplyRule.priority.desc(), MessengerReplyRule.created_at.asc())
    ).all()

    for rule in rules:
        kw = " ".join((rule.keyword or "").split()).lower()
        if not kw:
            continue
        match_type = (rule.match_type or "contains").lower()
        if match_type == "exact":
            if (normalized_payload and normalized_payload == kw) or (
                normalized_text and normalized_text == kw
            ):
                return rule
        elif match_type == "postback":
            if normalized_payload and normalized_payload == kw:
                return rule
        else:
            if (normalized_text and kw in normalized_text) or (
                normalized_payload and kw == normalized_payload
            ):
                return rule
    return None


def _get_or_create_conversation(
    db: Session,
    page: FacebookPage,
    psid: str,
    *,
    enrich_profile: bool = True,
    known_name: str | None = None,
) -> MessengerConversation:
    conv = db.scalar(
        select(MessengerConversation).where(
            MessengerConversation.facebook_page_id == page.id,
            MessengerConversation.psid == psid,
        )
    )
    if conv is not None:
        if known_name and conv.customer_name == "Messenger User":
            conv.customer_name = known_name[:150]
        return conv

    fb_thread_id = f"{page.fb_page_id}:{psid}"
    conv = db.scalar(
        select(MessengerConversation).where(MessengerConversation.fb_thread_id == fb_thread_id)
    )
    if conv is not None:
        if not conv.psid:
            conv.psid = psid
        if known_name and conv.customer_name == "Messenger User":
            conv.customer_name = known_name[:150]
        return conv

    customer_name = (known_name or "").strip()[:150] or "Messenger User"
    if customer_name == "Messenger User" and enrich_profile and page.encrypted_page_access_token:
        try:
            tok = decrypt_token(page.encrypted_page_access_token)
            prof = fetch_messenger_user_profile(psid, tok)
            if prof.get("name"):
                customer_name = str(prof["name"])[:150]
        except (TokenEncryptionError, MetaGraphError):
            # Profile lookup is optional and often restricted in dev mode
            pass

    conv = MessengerConversation(
        workspace_id=page.workspace_id,
        facebook_page_id=page.id,
        fb_thread_id=fb_thread_id,
        psid=psid,
        customer_name=customer_name,
        ai_auto_reply_enabled=True,
        status="waiting",
        unread_count=0,
    )
    db.add(conv)
    try:
        with db.begin_nested():
            db.flush()
    except IntegrityError:
        conv = db.scalar(
            select(MessengerConversation).where(
                MessengerConversation.facebook_page_id == page.id,
                MessengerConversation.psid == psid,
            )
        )
        if conv is None:
            raise
    return conv


def _record_messenger_reply_log(
    db: Session,
    *,
    conversation: MessengerConversation,
    outgoing_msg: MessengerMessage,
    original_text: str,
    status: str,
    reply_mode: str | None = None,
    ai_provider: str | None = None,
    ai_model: str | None = None,
    rule_used: str | None = None,
    meta_reply_id: str | None = None,
    error_message: str | None = None,
) -> None:
    db.add(
        ReplyLog(
            workspace_id=conversation.workspace_id,
            facebook_page_id=conversation.facebook_page_id,
            messenger_message_id=outgoing_msg.id,
            platform="messenger",
            reply_mode=reply_mode,
            ai_provider=ai_provider,
            ai_model=ai_model,
            customer_name=conversation.customer_name,
            original_text=original_text or "(attachment)",
            generated_reply=outgoing_msg.body or None,
            rule_used=rule_used,
            meta_reply_id=meta_reply_id,
            status=status,
            error_message=error_message,
        )
    )


def _record_messenger_ai_failure(
    db: Session,
    page: FacebookPage,
    conversation: MessengerConversation,
    *,
    original_text: str,
    error_category: str,
    error_message: str,
    ai_provider: str | None = None,
    ai_model: str | None = None,
    update_conversation_status: bool = True,
) -> MessengerMessage:
    """Persist a failed AI Messenger attempt safely without calling Meta or falling back."""
    now = datetime.now(timezone.utc)
    formatted_error = f"[{error_category}] {error_message}"
    failed_msg = MessengerMessage(
        workspace_id=conversation.workspace_id,
        facebook_page_id=page.id,
        conversation_id=conversation.id,
        sender_type="bot",
        message_type="text",
        body="",
        reply_mode="ai_reply",
        ai_provider=ai_provider,
        ai_model=ai_model,
        matched_rule_name="AI Reply",
        delivery_status="failed",
        error_message=formatted_error,
        event_timestamp=now,
    )
    db.add(failed_msg)
    db.flush()
    if update_conversation_status:
        conversation.status = "failed"
    _record_messenger_reply_log(
        db,
        conversation=conversation,
        outgoing_msg=failed_msg,
        original_text=original_text,
        status="failed",
        reply_mode="ai_reply",
        ai_provider=ai_provider,
        ai_model=ai_model,
        rule_used="AI Reply",
        error_message=formatted_error,
    )
    db.commit()
    return failed_msg


def _send_outgoing_message(
    db: Session,
    page: FacebookPage,
    conversation: MessengerConversation,
    reply_text: str,
    *,
    original_text: str,
    mode: str,
    log_reply_mode: str | None = None,
    ai_provider: str | None = None,
    ai_model: str | None = None,
    rule_id: uuid.UUID | None = None,
    rule_name: str | None = None,
    existing_msg: MessengerMessage | None = None,
) -> MessengerMessage:
    """Enforce 24h window, decrypt token server-side, call Meta Send API, persist state & ReplyLog."""
    now = datetime.now(timezone.utc)
    cleaned_reply = (reply_text or "").strip()
    resolved_log_mode = log_reply_mode or (
        "ai_reply" if mode == "ai_reply" else ("manual" if mode == "manual" else "auto_reply")
    )

    if existing_msg is not None and existing_msg.meta_message_id:
        logger.info(
            "messenger_reply_skipped_already_sent conv=%s workspace=%s mid=%s",
            conversation.id,
            conversation.workspace_id,
            existing_msg.meta_message_id,
        )
        return existing_msg

    if conversation.workspace_id != page.workspace_id:
        logger.warning(
            "messenger_workspace_mismatch conv=%s conv_ws=%s page_ws=%s",
            conversation.id,
            conversation.workspace_id,
            page.workspace_id,
        )
        failed = existing_msg or MessengerMessage(
            workspace_id=conversation.workspace_id,
            facebook_page_id=conversation.facebook_page_id,
            conversation_id=conversation.id,
            sender_type="bot" if mode in {"auto", "ai_reply"} else "agent",
            message_type="text",
            body="",
            reply_mode=mode,
            ai_provider=ai_provider,
            ai_model=ai_model,
            matched_rule_name=rule_name,
            delivery_status="failed",
            event_timestamp=now,
        )
        failed.delivery_status = "failed"
        failed.error_message = (
            "[workspace_mismatch] Conversation workspace does not match Facebook Page workspace."
        )
        if existing_msg is None:
            db.add(failed)
            db.flush()
        db.commit()
        return failed

    if existing_msg is None:
        outgoing = MessengerMessage(
            workspace_id=conversation.workspace_id,
            facebook_page_id=page.id,
            conversation_id=conversation.id,
            sender_type="bot" if mode in {"auto", "ai_reply"} else "agent",
            message_type="text",
            body=cleaned_reply,
            reply_mode=mode,
            ai_provider=ai_provider,
            ai_model=ai_model,
            matched_rule_id=rule_id,
            matched_rule_name=rule_name,
            delivery_status="pending",
            event_timestamp=now,
        )
        db.add(outgoing)
        db.flush()
    else:
        outgoing = existing_msg
        outgoing.body = cleaned_reply
        outgoing.reply_mode = mode
        if ai_provider is not None:
            outgoing.ai_provider = ai_provider
        if ai_model is not None:
            outgoing.ai_model = ai_model
        outgoing.matched_rule_id = rule_id
        outgoing.matched_rule_name = rule_name
        outgoing.delivery_status = "pending"
        outgoing.error_message = None

    # Strict 24-hour standard messaging window check before calling Meta
    if not conversation.psid:
        outgoing.delivery_status = "failed"
        outgoing.error_message = "Customer PSID is missing for this conversation."
        _record_messenger_reply_log(
            db,
            conversation=conversation,
            outgoing_msg=outgoing,
            original_text=original_text,
            status="failed",
            reply_mode=resolved_log_mode,
            ai_provider=ai_provider,
            ai_model=ai_model,
            rule_used=rule_name,
            error_message=outgoing.error_message,
        )
        db.commit()
        return outgoing

    if not is_within_messaging_window(conversation, now):
        outgoing.delivery_status = "failed"
        outgoing.error_message = (
            "Outside Meta's 24-hour standard messaging window. Wait for the customer to message again."
        )
        _record_messenger_reply_log(
            db,
            conversation=conversation,
            outgoing_msg=outgoing,
            original_text=original_text,
            status="failed",
            reply_mode=resolved_log_mode,
            ai_provider=ai_provider,
            ai_model=ai_model,
            rule_used=rule_name,
            error_message=outgoing.error_message,
        )
        db.commit()
        return outgoing

    if not page.encrypted_page_access_token:
        outgoing.delivery_status = "failed"
        outgoing.error_message = "Page authorization is missing. Please reconnect Facebook."
        _record_messenger_reply_log(
            db,
            conversation=conversation,
            outgoing_msg=outgoing,
            original_text=original_text,
            status="failed",
            reply_mode=resolved_log_mode,
            ai_provider=ai_provider,
            ai_model=ai_model,
            rule_used=rule_name,
            error_message=outgoing.error_message,
        )
        db.commit()
        return outgoing

    try:
        token = decrypt_token(page.encrypted_page_access_token)
    except TokenEncryptionError:
        outgoing.delivery_status = "failed"
        outgoing.error_message = "Stored Page authorization could not be decrypted."
        _record_messenger_reply_log(
            db,
            conversation=conversation,
            outgoing_msg=outgoing,
            original_text=original_text,
            status="failed",
            reply_mode=resolved_log_mode,
            ai_provider=ai_provider,
            ai_model=ai_model,
            rule_used=rule_name,
            error_message=outgoing.error_message,
        )
        db.commit()
        return outgoing

    # Enforce workspace daily Messenger reply quota BEFORE calling Meta (failed/over-limit sends never consume quota)
    try:
        enforce_usage_limit(db, conversation.workspace_id, "messenger", increment=1)
    except SubscriptionLimitExceededError as exc:
        outgoing.delivery_status = "failed"
        outgoing.error_message = f"[{exc.error_code}] {exc.message}"
        _record_messenger_reply_log(
            db,
            conversation=conversation,
            outgoing_msg=outgoing,
            original_text=original_text,
            status="skipped",
            reply_mode=resolved_log_mode,
            ai_provider=ai_provider,
            ai_model=ai_model,
            rule_used=rule_name,
            error_message=outgoing.error_message,
        )
        db.commit()
        return outgoing

    db.commit()

    try:
        res = send_messenger_message(page.fb_page_id, token, conversation.psid, cleaned_reply)
    except MetaGraphError as exc:
        outgoing.delivery_status = "failed"
        outgoing.error_message = str(exc)
        conversation.status = "failed"
        if exc.category == "temporary_error":
            outgoing.retry_count = (outgoing.retry_count or 0) + 1
        elif exc.category == "needs_reauth":
            page.connection_status = "needs_reauthorization"
            page.token_is_valid = False
            page.automation_enabled = False
            page.messenger_automation_enabled = False
            page.last_error = "Facebook authorization expired or was revoked. Please reconnect."
        elif exc.category == "permission_missing":
            page.connection_status = "permission_missing"
            page.messenger_automation_enabled = False
            page.last_error = "Required Facebook Messenger permissions are missing. Please reconnect."
        _record_messenger_reply_log(
            db,
            conversation=conversation,
            outgoing_msg=outgoing,
            original_text=original_text,
            status="failed",
            reply_mode=resolved_log_mode,
            ai_provider=ai_provider,
            ai_model=ai_model,
            rule_used=rule_name,
            error_message=outgoing.error_message,
        )
        db.commit()
        logger.warning(
            "messenger_reply_failed page=%s workspace=%s conv=%s mode=%s category=%s code=%s subcode=%s",
            page.fb_page_id,
            conversation.workspace_id,
            conversation.id,
            resolved_log_mode,
            exc.category,
            exc.code,
            exc.subcode,
        )
        return outgoing

    # Meta accepted the message. Fail closed if the local DB commit fails so we never resend blindly.
    sent_at = datetime.now(timezone.utc)
    outgoing.delivery_status = "sent"
    outgoing.meta_message_id = res.get("message_id")
    outgoing.error_message = None
    outgoing.event_timestamp = sent_at
    conversation.status = "replied"
    conversation.last_message_at = sent_at
    conversation.last_message_preview = _safe_preview(cleaned_reply)
    _record_messenger_reply_log(
        db,
        conversation=conversation,
        outgoing_msg=outgoing,
        original_text=original_text,
        status="replied",
        reply_mode=resolved_log_mode,
        ai_provider=ai_provider,
        ai_model=ai_model,
        rule_used=rule_name,
        meta_reply_id=outgoing.meta_message_id,
    )
    # Count quota strictly after Meta confirms success (same transaction)
    increment_usage(db, conversation.workspace_id, "messenger", amount=1, commit=False)
    try:
        db.commit()
    except SQLAlchemyError:
        db.rollback()
        logger.error(
            "messenger_reply_ambiguous_commit_failed page=%s workspace=%s conv=%s mode=%s mid=%s",
            page.fb_page_id,
            conversation.workspace_id,
            conversation.id,
            resolved_log_mode,
            res.get("message_id"),
        )
        # Re-read committed state (remains 'pending') and fail closed without retrying
        db.refresh(outgoing)
        return outgoing

    logger.info(
        "messenger_reply_sent page=%s workspace=%s conv=%s mode=%s rule=%s mid=%s",
        page.fb_page_id,
        conversation.workspace_id,
        conversation.id,
        resolved_log_mode,
        rule_name,
        outgoing.meta_message_id,
    )
    return outgoing


def process_messenger_event(
    db: Session,
    event_data: dict[str, Any],
    *,
    enrich_profile: bool = True,
    require_webhook: bool = True,
) -> MessengerMessage | MessengerConversation | None:
    """Process a parsed Meta Messenger event idempotently with workspace isolation."""
    now = datetime.now(timezone.utc)
    fb_page_id = event_data.get("fb_page_id") or ""
    verb = event_data.get("verb") or ""
    psid = event_data.get("psid") or ""

    if not fb_page_id or not psid:
        return None

    # Match strictly to an existing connected Page in DB (never trust arbitrary Page IDs)
    page = db.scalar(
        select(FacebookPage).where(
            FacebookPage.fb_page_id == fb_page_id,
            FacebookPage.is_connected.is_(True),
        )
    )
    if page is None:
        logger.info("messenger_ignored_unknown_page page=%s verb=%s", fb_page_id, verb)
        return None

    # Handle read / delivery watermarks without creating message rows
    if verb in {"read", "delivery"}:
        conv = db.scalar(
            select(MessengerConversation).where(
                MessengerConversation.facebook_page_id == page.id,
                MessengerConversation.psid == psid,
            )
        )
        if conv is None:
            return None
        wm = event_data.get("watermark")
        if isinstance(wm, int):
            if verb == "read" and (conv.last_read_watermark is None or wm > conv.last_read_watermark):
                conv.last_read_watermark = wm
            elif verb == "delivery" and (
                conv.last_delivery_watermark is None or wm > conv.last_delivery_watermark
            ):
                conv.last_delivery_watermark = wm
            db.commit()
        return conv

    if verb not in {"message", "postback"}:
        return None

    meta_mid = event_data.get("meta_message_id")
    if meta_mid:
        existing_msg = db.scalar(
            select(MessengerMessage).where(MessengerMessage.meta_message_id == meta_mid)
        )
        if existing_msg is not None:
            return existing_msg

    conv = _get_or_create_conversation(db, page, psid, enrich_profile=enrich_profile)
    event_ts = event_data.get("event_timestamp") or now
    text = str(event_data.get("text") or "")
    postback_payload = event_data.get("postback_payload")
    attachments = event_data.get("attachments") or []

    incoming = MessengerMessage(
        workspace_id=page.workspace_id,
        facebook_page_id=page.id,
        conversation_id=conv.id,
        meta_message_id=meta_mid or None,
        sender_type="customer",
        message_type=event_data.get("message_type") or ("postback" if verb == "postback" else "text"),
        body=text or ("(attachment)" if attachments else ""),
        postback_payload=postback_payload,
        attachments_json=json.dumps(attachments) if attachments else None,
        reply_mode="incoming",
        delivery_status="received",
        event_timestamp=event_ts,
    )
    db.add(incoming)
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        if meta_mid:
            return db.scalar(
                select(MessengerMessage).where(MessengerMessage.meta_message_id == meta_mid)
            )
        return None

    # Update conversation timestamps (customer event opens/resets the 24-hour window)
    ev_utc = _ensure_utc(event_ts)
    conv.last_message_at = ev_utc
    if conv.last_customer_message_at is None or ev_utc > _ensure_utc(conv.last_customer_message_at):
        conv.last_customer_message_at = ev_utc
    conv.last_message_preview = _safe_preview(incoming.body)
    conv.unread_count = (conv.unread_count or 0) + 1
    conv.status = "waiting"
    db.commit()

    logger.info(
        "messenger_inbound_saved page=%s workspace=%s conv=%s verb=%s msg_len=%d",
        fb_page_id,
        page.workspace_id,
        conv.id,
        verb,
        len(text),
    )

    # Non-blocking zero-token customer lead/contact extraction (phone, email, labeled address)
    if text.strip():
        try:
            upsert_customer_contact_from_event(
                db,
                workspace_id=page.workspace_id,
                facebook_page_id=page.id,
                external_user_id=psid,
                customer_name=conv.customer_name,
                message_text=text,
                source_channel="messenger",
                source_ref_id=meta_mid,
                contacted_at=ev_utc,
            )
        except Exception:
            db.rollback()
            logger.warning("customer_contact_capture_failed channel=messenger conv=%s", conv.id)

    # Check global Messenger switch, per-Page Messenger switch, per-conversation toggle & readiness
    reply_setting = db.scalar(
        select(ReplySetting).where(ReplySetting.workspace_id == page.workspace_id)
    )
    effective_mode = resolve_reply_mode(
        conv.reply_mode_override,
        reply_setting.messenger_reply_mode if reply_setting is not None else None,
    )
    if effective_mode == "manual":
        return incoming

    if reply_setting is None:
        return incoming

    # Legacy global messenger_auto_reply toggle applies ONLY to auto_reply mode, NOT ai_reply mode.
    if effective_mode == "auto_reply" and not reply_setting.messenger_auto_reply:
        return incoming

    if not page.messenger_automation_enabled or not conv.ai_auto_reply_enabled:
        return incoming

    is_ready, _blockers = check_page_messenger_readiness(page, require_webhook=require_webhook)
    if not is_ready:
        return incoming

    if effective_mode == "ai_reply":
        # Strict 24-hour standard messaging window check before calling AI or Meta
        if not is_within_messaging_window(conv, now):
            _record_messenger_ai_failure(
                db,
                page,
                conv,
                original_text=incoming.body,
                error_category="outside_window",
                error_message="Outside Meta's 24-hour standard messaging window. Wait for the customer to message again.",
                ai_provider=reply_setting.active_ai_provider,
                update_conversation_status=False,
            )
            return incoming

        context_messages = build_messenger_context(
            db,
            conv.id,
            workspace_id=page.workspace_id,
            exclude_message_id=incoming.id,
        )
        ai_res = generate_ai_reply_for_channel(
            db,
            workspace_id=page.workspace_id,
            channel="messenger",
            user_message=incoming.body,
            reply_setting=reply_setting,
            context_messages=context_messages,
            max_output_tokens=DEFAULT_MESSENGER_MAX_OUTPUT_TOKENS,
            page_name=page.name,
            page_category=page.category,
        )
        if not ai_res.ok or not ai_res.text:
            _record_messenger_ai_failure(
                db,
                page,
                conv,
                original_text=incoming.body,
                error_category=ai_res.error_category or "provider_error",
                error_message=ai_res.error_message or "AI reply generation failed.",
                ai_provider=ai_res.provider,
                ai_model=ai_res.model,
            )
            return incoming

        _send_outgoing_message(
            db,
            page,
            conv,
            ai_res.text,
            original_text=incoming.body,
            mode="ai_reply",
            log_reply_mode="ai_reply",
            ai_provider=ai_res.provider,
            ai_model=ai_res.model,
            rule_id=None,
            rule_name="AI Reply",
        )
        return incoming

    matched_rule = match_messenger_rule(db, page.workspace_id, page.id, text, postback_payload)
    logger.info(
        "messenger_rule_eval page=%s workspace=%s conv=%s matched_rule=%s",
        fb_page_id,
        page.workspace_id,
        conv.id,
        matched_rule.name if matched_rule else None,
    )
    if matched_rule is not None:
        _send_outgoing_message(
            db,
            page,
            conv,
            matched_rule.reply_text,
            original_text=incoming.body,
            mode="auto",
            log_reply_mode="auto_reply",
            rule_id=matched_rule.id,
            rule_name=matched_rule.name,
        )
        return incoming

    default_reply = (reply_setting.default_messenger_reply or "").strip()
    if default_reply:
        _send_outgoing_message(
            db,
            page,
            conv,
            default_reply,
            original_text=incoming.body,
            mode="auto",
            log_reply_mode="auto_reply",
            rule_id=None,
            rule_name="Default Reply",
        )
    return incoming


def send_manual_messenger_reply(
    db: Session,
    page: FacebookPage,
    conversation: MessengerConversation,
    message_text: str,
) -> MessengerMessage:
    """Send a manual reply from Messenger Inbox via Meta Send API (24h window enforced)."""
    last_customer_msg = db.scalar(
        select(MessengerMessage.body)
        .where(
            MessengerMessage.conversation_id == conversation.id,
            MessengerMessage.sender_type == "customer",
        )
        .order_by(MessengerMessage.event_timestamp.desc(), MessengerMessage.created_at.desc())
        .limit(1)
    )
    return _send_outgoing_message(
        db,
        page,
        conversation,
        message_text,
        original_text=last_customer_msg or "",
        mode="manual",
        log_reply_mode="manual",
        rule_id=None,
        rule_name="Manual Reply",
    )


def retry_failed_messenger_message(
    db: Session,
    page: FacebookPage,
    conversation: MessengerConversation,
    msg: MessengerMessage,
) -> MessengerMessage:
    """Retry sending a safely retryable failed outgoing Messenger message without duplicates."""
    if msg.sender_type == "customer":
        raise ValueError("Cannot retry an incoming customer message.")
    if msg.delivery_status == "sent":
        return msg
    if msg.meta_message_id:
        raise ValueError(
            "This message already has a recorded Meta message ID and cannot be retried."
        )
    if msg.delivery_status in {"pending", "processing"}:
        raise ValueError(
            "This message is currently pending/processing or has an ambiguous send state. Reconcile before retrying."
        )
    if msg.reply_mode == "ai_reply" and not (msg.body or "").strip():
        raise ValueError(
            "AI reply generation failed previously. Send a manual reply or configure AI settings."
        )
    last_customer_msg = db.scalar(
        select(MessengerMessage.body)
        .where(
            MessengerMessage.conversation_id == conversation.id,
            MessengerMessage.sender_type == "customer",
        )
        .order_by(MessengerMessage.event_timestamp.desc(), MessengerMessage.created_at.desc())
        .limit(1)
    )
    retry_mode = msg.reply_mode if msg.reply_mode in {"auto", "manual", "ai_reply"} else "manual"
    return _send_outgoing_message(
        db,
        page,
        conversation,
        msg.body,
        original_text=last_customer_msg or "",
        mode=retry_mode,
        log_reply_mode="ai_reply" if retry_mode == "ai_reply" else ("manual" if retry_mode == "manual" else "auto_reply"),
        ai_provider=msg.ai_provider,
        ai_model=msg.ai_model,
        rule_id=msg.matched_rule_id,
        rule_name=msg.matched_rule_name,
        existing_msg=msg,
    )


def process_stored_messenger_webhook_event(webhook_event_id: uuid.UUID) -> None:
    """Background worker entrypoint processing a stored Messenger MetaWebhookEvent safely."""
    if SessionLocal is None:
        return
    with SessionLocal() as db:
        ev = db.scalar(select(MetaWebhookEvent).where(MetaWebhookEvent.id == webhook_event_id))
        if ev is None or ev.status == "processed":
            return
        ev.status = "processing"
        db.commit()
        try:
            event_data = json.loads(ev.payload_json)
            if event_data.get("event_timestamp"):
                event_data["event_timestamp"] = _parse_ms_timestamp(event_data["event_timestamp"])
            result = process_messenger_event(db, event_data)
            ev.status = "processed" if result is not None else "ignored"
            ev.processed_at = datetime.now(timezone.utc)
            ev.error_message = None
            db.commit()
        except Exception as exc:
            logger.exception("Failed processing Messenger webhook event %s", webhook_event_id)
            ev.status = "failed"
            ev.error_message = str(exc)
            ev.processed_at = datetime.now(timezone.utc)
            db.commit()


def sync_messenger_for_page(
    db: Session,
    page: FacebookPage,
    *,
    conv_limit: int = 15,
    message_limit: int = 10,
) -> dict[str, Any]:
    """Fetch real recent Messenger conversations from Meta Graph API and process new messages.

    Only triggers auto-reply on the single latest message of a thread when it is:
    - from the customer (not the Page),
    - genuinely new (mid not already in DB), and
    - within Meta's 24-hour standard messaging window.
    """
    summary = {
        "page_id": str(page.id),
        "page_name": page.name,
        "conversations_checked": 0,
        "new_messages": 0,
        "replied": 0,
        "failed": 0,
        "error": None,
    }
    if not page.encrypted_page_access_token or not page.is_connected:
        summary["error"] = "Page is not actively connected."
        return summary

    try:
        token = decrypt_token(page.encrypted_page_access_token)
    except TokenEncryptionError:
        summary["error"] = "Stored Page authorization could not be decrypted."
        return summary

    try:
        threads = fetch_page_recent_messenger_conversations(
            page.fb_page_id,
            token,
            conv_limit=conv_limit,
            message_limit=message_limit,
        )
    except MetaGraphError as exc:
        logger.warning(
            "messenger_sync_fetch_failed page=%s category=%s code=%s subcode=%s",
            page.fb_page_id,
            exc.category,
            exc.code,
            exc.subcode,
        )
        if exc.category == "app_access_blocked":
            page.connection_status = "temporarily_unavailable"
            page.last_health_check_status = "app_access_blocked"
            page.last_error = (
                "Meta blocked API access for this app or developer account "
                "(code 200 / subcode 5258005). Sync paused automatically until resolved."
            )
            db.commit()
        elif exc.category == "needs_reauth":
            page.connection_status = "needs_reauthorization"
            page.token_is_valid = False
            page.last_health_check_status = "needs_reauth"
            page.last_error = "Facebook authorization expired or was revoked. Sync paused until reconnected."
            db.commit()
        summary["error"] = str(exc)
        summary["error_category"] = exc.category
        return summary

    summary["conversations_checked"] = len(threads)
    if not threads:
        return summary

    all_mids = [
        m["meta_message_id"]
        for th in threads
        for m in th.get("messages") or []
        if m.get("meta_message_id")
    ]
    existing_mids = (
        set(
            db.scalars(
                select(MessengerMessage.meta_message_id).where(
                    MessengerMessage.meta_message_id.in_(all_mids)
                )
            ).all()
        )
        if all_mids
        else set()
    )

    now = datetime.now(timezone.utc)
    for th in threads:
        msgs = th.get("messages") or []
        if not msgs:
            continue
        psid = th["psid"]
        customer_name = th.get("customer_name") or "Messenger User"
        latest_msg = msgs[-1]
        latest_mid = latest_msg["meta_message_id"]

        # Persist any earlier unseen messages (and Page-sent messages) without firing spam replies
        for m in msgs:
            mid = m["meta_message_id"]
            if mid in existing_mids:
                continue
            is_latest_customer = (
                mid == latest_mid and not m["is_from_page"]
            )
            if is_latest_customer:
                # Handled below via process_messenger_event so auto-reply rules run cleanly
                continue

            conv = _get_or_create_conversation(
                db,
                page,
                psid,
                enrich_profile=False,
                known_name=customer_name,
            )
            ev_ts = m.get("event_timestamp") or now
            body_text = str(m.get("text") or "")
            atts = m.get("attachments") or []
            row = MessengerMessage(
                workspace_id=page.workspace_id,
                facebook_page_id=page.id,
                conversation_id=conv.id,
                meta_message_id=mid,
                sender_type="agent" if m["is_from_page"] else "customer",
                message_type="text" if body_text else ("attachment" if atts else "text"),
                body=body_text or ("(attachment)" if atts else ""),
                attachments_json=json.dumps(atts) if atts else None,
                reply_mode="manual" if m["is_from_page"] else "incoming",
                delivery_status="sent" if m["is_from_page"] else "received",
                event_timestamp=ev_ts,
            )
            db.add(row)
            try:
                with db.begin_nested():
                    db.flush()
                ev_utc = _ensure_utc(ev_ts)
                if conv.last_message_at is None or ev_utc >= _ensure_utc(conv.last_message_at):
                    conv.last_message_at = ev_utc
                    conv.last_message_preview = _safe_preview(row.body)
                    if m["is_from_page"]:
                        conv.status = "replied"
                if not m["is_from_page"] and (
                    conv.last_customer_message_at is None
                    or ev_utc > _ensure_utc(conv.last_customer_message_at)
                ):
                    conv.last_customer_message_at = ev_utc
                existing_mids.add(mid)
                summary["new_messages"] += 1
            except IntegrityError:
                existing_mids.add(mid)
        db.commit()

        # Process the latest message ONLY if it's a genuinely new customer message
        if latest_mid not in existing_mids and not latest_msg["is_from_page"]:
            ev_data = {
                "fb_page_id": page.fb_page_id,
                "field": "messages",
                "verb": "message",
                "psid": psid,
                "recipient_id": page.fb_page_id,
                "meta_message_id": latest_mid,
                "message_type": "text" if latest_msg.get("text") else "attachment",
                "text": str(latest_msg.get("text") or ""),
                "postback_payload": None,
                "attachments": latest_msg.get("attachments") or [],
                "event_timestamp": latest_msg.get("event_timestamp") or now,
            }
            # Polled messages arrived via Graph API directly, so webhook subscription is not required to reply.
            saved_in = process_messenger_event(
                db,
                ev_data,
                enrich_profile=False,
                require_webhook=False,
            )
            if saved_in is not None:
                existing_mids.add(latest_mid)
                summary["new_messages"] += 1
                # Ensure customer display name from Graph participants is stored
                if customer_name != "Messenger User":
                    conv = db.scalar(
                        select(MessengerConversation).where(
                            MessengerConversation.id == saved_in.conversation_id
                        )
                    )
                    if conv is not None and conv.customer_name == "Messenger User":
                        conv.customer_name = customer_name[:150]
                        db.commit()
                # Count whether an outgoing reply was created right after this inbound message
                out = db.scalar(
                    select(MessengerMessage)
                    .where(
                        MessengerMessage.conversation_id == saved_in.conversation_id,
                        MessengerMessage.sender_type == "bot",
                        MessengerMessage.created_at >= saved_in.created_at,
                    )
                    .order_by(MessengerMessage.created_at.desc())
                    .limit(1)
                )
                if out is not None:
                    if out.delivery_status == "sent":
                        summary["replied"] += 1
                    elif out.delivery_status == "failed":
                        summary["failed"] += 1

    if summary["new_messages"] > 0:
        logger.info(
            "messenger_sync_done page=%s convs=%d new=%d replied=%d failed=%d",
            page.fb_page_id,
            summary["conversations_checked"],
            summary["new_messages"],
            summary["replied"],
            summary["failed"],
        )
    return summary


_messenger_sync_lock = threading.Lock()


def run_periodic_messenger_sync() -> int:
    """Poll connected Pages for real new Messenger conversations when webhooks are unavailable."""
    settings = get_settings()
    if not settings.is_meta_oauth_configured or SessionLocal is None:
        return 0
    if not _messenger_sync_lock.acquire(blocking=False):
        return 0

    total_new = 0
    try:
        with SessionLocal() as db:
            pages = db.scalars(
                select(FacebookPage).where(
                    FacebookPage.is_connected.is_(True),
                    FacebookPage.connection_status == "connected",
                    FacebookPage.token_is_valid.is_not(False),
                    FacebookPage.encrypted_page_access_token.is_not(None),
                )
            ).all()

            for page in pages:
                try:
                    res = sync_messenger_for_page(
                        db,
                        page,
                        conv_limit=settings.meta_messenger_sync_conv_limit,
                        message_limit=settings.meta_messenger_sync_message_limit,
                    )
                    total_new += int(res.get("new_messages") or 0)
                except Exception:
                    logger.exception("Unexpected error during Messenger sync for page %s", page.id)
    finally:
        _messenger_sync_lock.release()

    return total_new


async def messenger_sync_monitor_loop(stop_event) -> None:
    """Lightweight asyncio loop syncing real Messenger messages periodically (staggered)."""
    import asyncio

    interval = max(30, get_settings().meta_messenger_sync_interval_seconds)
    # Stagger away from comment sync (45s vs 120s) so both loops never burst Meta together
    try:
        await asyncio.wait_for(stop_event.wait(), timeout=120)
    except asyncio.TimeoutError:
        pass

    while not stop_event.is_set():
        try:
            await asyncio.to_thread(run_periodic_messenger_sync)
        except Exception:
            logger.exception("Messenger sync monitor iteration failed.")
        try:
            await asyncio.wait_for(stop_event.wait(), timeout=interval)
        except asyncio.TimeoutError:
            continue
