from datetime import datetime, timezone
import hashlib
import hmac
import json
import logging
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
    fetch_comment_details,
    fetch_page_recent_comments,
    fetch_post_context,
    get_page_webhook_subscriptions,
    reply_to_comment,
    send_private_reply_for_comment,
    subscribe_page_webhooks,
)
from app.models.comment import Comment
from app.models.comment_reply_rule import CommentReplyRule
from app.models.facebook_page import FacebookPage
from app.models.reply_log import ReplyLog
from app.models.reply_setting import ReplySetting
from app.models.webhook_event import MetaWebhookEvent
from app.services.ai_reply_service import (
    DEFAULT_COMMENT_MAX_OUTPUT_TOKENS,
    build_comment_context,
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

COMMENT_REQUIRED_PERMISSIONS = [
    "pages_show_list",
    "pages_read_engagement",
    "pages_read_user_content",
    "pages_manage_engagement",
    "pages_manage_metadata",
]


def verify_webhook_signature(raw_body: bytes, signature_header: str | None) -> bool:
    """Verify Meta X-Hub-Signature-256 header using HMAC-SHA256 and META_APP_SECRET."""
    secret = get_settings().meta_app_secret.strip()
    if not secret or not signature_header or not signature_header.startswith("sha256="):
        return False
    provided = signature_header.split("=", 1)[1].strip()
    expected = hmac.new(secret.encode("utf-8"), raw_body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(provided, expected)


def check_page_automation_readiness(page: FacebookPage) -> tuple[bool, list[str]]:
    """Return (is_ready, blocker_messages) for enabling comment auto-reply on a Page."""
    blockers: list[str] = []
    if not page.is_connected or page.connection_status != "connected":
        blockers.append("Facebook Page is not actively connected.")
    if not page.encrypted_page_access_token or page.token_is_valid is False:
        blockers.append("Valid Page access token is required.")

    subscribed_fields = (
        json.loads(page.webhook_subscribed_fields) if page.webhook_subscribed_fields else []
    )
    if not page.webhook_subscribed or "feed" not in subscribed_fields:
        blockers.append("Page webhook subscription for 'feed' events is not active.")

    granted = set(json.loads(page.granted_permissions) if page.granted_permissions else [])
    missing = [p for p in COMMENT_REQUIRED_PERMISSIONS if p not in granted]
    if missing:
        blockers.append(f"Missing required permissions: {', '.join(missing)}.")

    return len(blockers) == 0, blockers


def sync_page_webhook_subscription(
    db: Session,
    page: FacebookPage,
) -> tuple[FacebookPage, MetaGraphError | None]:
    """Subscribe the Page to Meta 'feed' webhook events and persist the verified status."""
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

    try:
        subscribe_page_webhooks(page.fb_page_id, token, fields=["feed"])
        fields = get_page_webhook_subscriptions(page.fb_page_id, token)
        has_feed = "feed" in fields
        page.webhook_subscribed = has_feed
        page.webhook_subscribed_fields = json.dumps(fields)
        page.webhook_subscribed_at = now if has_feed else page.webhook_subscribed_at
        page.webhook_last_error = (
            None
            if has_feed
            else "Meta did not confirm 'feed' webhook subscription. Check Page permissions and Webhook setup."
        )
        if not has_feed:
            page.automation_enabled = False
        db.commit()
        return page, None
    except MetaGraphError as exc:
        page.webhook_last_error = str(exc)
        if exc.category == "needs_reauth":
            page.connection_status = "needs_reauthorization"
            page.token_is_valid = False
            page.automation_enabled = False
            page.webhook_subscribed = False
        elif exc.category == "permission_missing":
            page.connection_status = "permission_missing"
            page.automation_enabled = False
            page.webhook_subscribed = False
        db.commit()
        return page, exc


def parse_timestamp(value: Any) -> datetime | None:
    if isinstance(value, (int, float)) and value > 0:
        return datetime.fromtimestamp(value, tz=timezone.utc)
    if isinstance(value, str) and value.strip():
        try:
            iso = value.strip().replace("Z", "+00:00")
            dt = datetime.fromisoformat(iso)
            return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
        except ValueError:
            return None
    return None


def _short_post_title(post_text: str | None, limit: int = 255) -> str | None:
    cleaned = " ".join((post_text or "").split())
    if not cleaned:
        return None
    if len(cleaned) <= limit:
        return cleaned
    return cleaned[: limit - 3].rstrip() + "..."


def parse_page_feed_comment_events(payload: dict[str, Any]) -> list[dict[str, Any]]:
    """Extract supported Facebook Page feed comment events from an official Meta webhook payload."""
    if str(payload.get("object") or "").lower() != "page":
        return []

    events: list[dict[str, Any]] = []
    for entry in payload.get("entry") or []:
        if not isinstance(entry, dict):
            continue
        fb_page_id = str(entry.get("id") or "").strip()
        if not fb_page_id:
            continue
        for change in entry.get("changes") or []:
            if not isinstance(change, dict):
                continue
            if str(change.get("field") or "").lower() != "feed":
                continue
            val = change.get("value") or {}
            if not isinstance(val, dict):
                continue
            if str(val.get("item") or "").lower() != "comment":
                continue
            verb = str(val.get("verb") or "add").lower()
            comment_id = str(val.get("comment_id") or val.get("id") or "").strip()
            if not comment_id:
                continue

            post_obj = val.get("post") if isinstance(val.get("post"), dict) else {}
            post_id = str(val.get("post_id") or post_obj.get("id") or "").strip() or None
            post_text = (
                str(post_obj.get("message") or post_obj.get("story") or val.get("post_message") or "").strip()
                or None
            )

            sender_obj = val.get("from") if isinstance(val.get("from"), dict) else {}
            sender_id = str(sender_obj.get("id") or val.get("sender_id") or "").strip() or None
            sender_name = str(sender_obj.get("name") or val.get("sender_name") or "").strip() or None
            message = str(val.get("message") or "")
            created_raw = val.get("created_time")
            if isinstance(created_raw, str) and created_raw.strip().isdigit():
                created_raw = int(created_raw.strip())

            key_raw = f"{fb_page_id}:{comment_id}:{verb}:{created_raw or ''}:{message}"
            event_key = hashlib.sha256(key_raw.encode("utf-8")).hexdigest()

            events.append(
                {
                    "event_key": event_key,
                    "fb_page_id": fb_page_id,
                    "field": "feed",
                    "verb": verb,
                    "fb_comment_id": comment_id,
                    "fb_post_id": post_id,
                    "post_text": post_text,
                    "parent_comment_id": str(val.get("parent_id") or "").strip() or None,
                    "sender_id": sender_id,
                    "sender_name": sender_name,
                    "message": message,
                    "comment_created_at": parse_timestamp(created_raw),
                }
            )
    return events


def _rule_matches_comment(rule: CommentReplyRule, normalized_text: str) -> bool:
    """Return True if rule matches comment_text (supports 'any' and comma-separated keywords)."""
    if (rule.match_type or "keyword").lower() == "any":
        return True
    if not normalized_text:
        return False
    raw_kw = rule.keyword or ""
    parts = [" ".join(part.split()).lower() for part in raw_kw.split(",")]
    return any(kw and kw in normalized_text for kw in parts)


def match_post_specific_rule(
    db: Session,
    workspace_id: uuid.UUID,
    facebook_page_id: uuid.UUID,
    fb_post_id: str | None,
    comment_text: str,
) -> CommentReplyRule | None:
    """Return highest-priority enabled rule targeting a specific Facebook post.

    Keyword rules beat catch-all 'any' rules at the same priority.
    """
    post_id = (fb_post_id or "").strip()
    if not post_id:
        return None
    normalized = " ".join((comment_text or "").split()).lower()

    rules = list(
        db.scalars(
            select(CommentReplyRule)
            .where(
                CommentReplyRule.workspace_id == workspace_id,
                CommentReplyRule.is_enabled.is_(True),
                CommentReplyRule.fb_post_id == post_id,
                or_(
                    CommentReplyRule.facebook_page_id.is_(None),
                    CommentReplyRule.facebook_page_id == facebook_page_id,
                ),
            )
            .order_by(CommentReplyRule.priority.desc(), CommentReplyRule.created_at.asc())
        ).all()
    )
    # Prefer specific keyword rules over 'any' catch-all rules at equal priority
    rules.sort(key=lambda r: (-(r.priority or 0), 1 if (r.match_type or "keyword") == "any" else 0))

    for rule in rules:
        if _rule_matches_comment(rule, normalized):
            return rule
    return None


def match_reply_rule(
    db: Session,
    workspace_id: uuid.UUID,
    facebook_page_id: uuid.UUID,
    comment_text: str,
) -> CommentReplyRule | None:
    """Return the highest-priority enabled all-post rule matching comment_text (case-insensitive)."""
    normalized = " ".join((comment_text or "").split()).lower()
    if not normalized:
        return None

    rules = list(
        db.scalars(
            select(CommentReplyRule)
            .where(
                CommentReplyRule.workspace_id == workspace_id,
                CommentReplyRule.is_enabled.is_(True),
                or_(
                    CommentReplyRule.fb_post_id.is_(None),
                    CommentReplyRule.fb_post_id == "",
                ),
                or_(
                    CommentReplyRule.facebook_page_id.is_(None),
                    CommentReplyRule.facebook_page_id == facebook_page_id,
                ),
            )
            .order_by(CommentReplyRule.priority.desc(), CommentReplyRule.created_at.asc())
        ).all()
    )
    rules.sort(key=lambda r: (-(r.priority or 0), 1 if (r.match_type or "keyword") == "any" else 0))

    for rule in rules:
        if _rule_matches_comment(rule, normalized):
            return rule
    return None


def _send_private_reply_for_comment(
    db: Session,
    page: FacebookPage,
    comment: Comment,
    message_text: str,
    *,
    rule: CommentReplyRule,
) -> bool:
    """Send a one-time Messenger private reply (inbox DM) for a comment idempotently."""
    cleaned = (message_text or "").strip()
    if not cleaned:
        comment.private_reply_status = "failed"
        comment.private_reply_error = "Private reply message is empty."
        db.commit()
        return False

    if comment.private_reply_id:
        return True

    if comment.workspace_id != page.workspace_id or not page.encrypted_page_access_token:
        comment.private_reply_status = "failed"
        comment.private_reply_error = "Valid Page authorization is required to send inbox replies."
        _record_reply_log(
            db,
            comment=comment,
            status="failed",
            reply_mode="private_reply",
            rule_used=f"{rule.name} (Inbox)",
            error_message=comment.private_reply_error,
        )
        db.commit()
        return False

    try:
        token = decrypt_token(page.encrypted_page_access_token)
    except TokenEncryptionError:
        comment.private_reply_status = "failed"
        comment.private_reply_error = "Stored Page authorization could not be decrypted."
        _record_reply_log(
            db,
            comment=comment,
            status="failed",
            reply_mode="private_reply",
            rule_used=f"{rule.name} (Inbox)",
            error_message=comment.private_reply_error,
        )
        db.commit()
        return False

    try:
        res = send_private_reply_for_comment(
            page.fb_page_id,
            token,
            comment.fb_comment_id,
            cleaned,
        )
    except MetaGraphError as exc:
        comment.private_reply_status = "failed"
        comment.private_reply_error = str(exc)
        _record_reply_log(
            db,
            comment=comment,
            status="failed",
            reply_mode="private_reply",
            rule_used=f"{rule.name} (Inbox)",
            error_message=comment.private_reply_error,
        )
        db.commit()
        logger.warning(
            "comment_private_reply_failed comment_id=%s workspace=%s rule=%s category=%s",
            comment.fb_comment_id,
            comment.workspace_id,
            rule.name,
            exc.category,
        )
        return False

    comment.private_reply_status = "sent"
    comment.private_reply_id = res.get("message_id")
    comment.private_reply_error = None
    db.add(
        ReplyLog(
            workspace_id=comment.workspace_id,
            facebook_page_id=comment.facebook_page_id,
            comment_id=comment.id,
            platform="comment",
            reply_mode="private_reply",
            customer_name=comment.customer_name,
            original_text=comment.comment_text,
            generated_reply=cleaned,
            rule_used=f"{rule.name} (Inbox)",
            meta_reply_id=comment.private_reply_id,
            status="replied",
        )
    )
    try:
        db.commit()
    except SQLAlchemyError:
        db.rollback()
        logger.error(
            "comment_private_reply_commit_failed comment_id=%s workspace=%s msg_id=%s",
            comment.fb_comment_id,
            comment.workspace_id,
            res.get("message_id"),
        )
        db.refresh(comment)
        return True

    logger.info(
        "comment_private_reply_sent comment_id=%s workspace=%s rule=%s msg_id=%s",
        comment.fb_comment_id,
        comment.workspace_id,
        rule.name,
        comment.private_reply_id,
    )
    return True


def _record_reply_log(
    db: Session,
    *,
    comment: Comment,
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
            workspace_id=comment.workspace_id,
            facebook_page_id=comment.facebook_page_id,
            comment_id=comment.id,
            platform="comment",
            reply_mode=reply_mode,
            ai_provider=ai_provider,
            ai_model=ai_model,
            customer_name=comment.customer_name,
            original_text=comment.comment_text,
            generated_reply=comment.reply_text,
            rule_used=rule_used,
            meta_reply_id=meta_reply_id,
            status=status,
            error_message=error_message,
        )
    )


def _send_reply_for_comment(
    db: Session,
    page: FacebookPage,
    comment: Comment,
    reply_text: str,
    *,
    mode: str,
    log_reply_mode: str | None = None,
    ai_provider: str | None = None,
    ai_model: str | None = None,
    rule_id: uuid.UUID | None = None,
    rule_name: str | None = None,
) -> Comment:
    """Decrypt Page token inside backend, send Graph API reply, persist state & ReplyLog."""
    now = datetime.now(timezone.utc)
    resolved_log_mode = log_reply_mode or (
        "ai_reply" if mode == "ai_reply" else ("manual" if mode == "manual" else "auto_reply")
    )

    if comment.meta_reply_id:
        logger.info(
            "comment_reply_skipped_already_sent comment_id=%s workspace=%s meta_reply_id=%s",
            comment.fb_comment_id,
            comment.workspace_id,
            comment.meta_reply_id,
        )
        return comment

    if comment.workspace_id != page.workspace_id:
        comment.reply_status = "failed"
        comment.error_message = "[workspace_mismatch] Comment workspace does not match Facebook Page workspace."
        comment.processed_at = now
        logger.warning(
            "comment_workspace_mismatch comment_id=%s comment_ws=%s page_ws=%s",
            comment.fb_comment_id,
            comment.workspace_id,
            page.workspace_id,
        )
        db.commit()
        return comment

    if not page.encrypted_page_access_token:
        comment.reply_status = "failed"
        comment.error_message = "Page authorization is missing. Please reconnect Facebook."
        comment.processed_at = now
        _record_reply_log(
            db,
            comment=comment,
            status="failed",
            reply_mode=resolved_log_mode,
            ai_provider=ai_provider,
            ai_model=ai_model,
            rule_used=rule_name,
            error_message=comment.error_message,
        )
        db.commit()
        return comment

    try:
        token = decrypt_token(page.encrypted_page_access_token)
    except TokenEncryptionError:
        comment.reply_status = "failed"
        comment.error_message = "Stored Page authorization could not be decrypted."
        comment.processed_at = now
        _record_reply_log(
            db,
            comment=comment,
            status="failed",
            reply_mode=resolved_log_mode,
            ai_provider=ai_provider,
            ai_model=ai_model,
            rule_used=rule_name,
            error_message=comment.error_message,
        )
        db.commit()
        return comment

    # Enforce workspace daily comment reply quota BEFORE calling Meta (failed/over-limit sends never consume quota)
    try:
        enforce_usage_limit(db, comment.workspace_id, "comments", increment=1)
    except SubscriptionLimitExceededError as exc:
        comment.reply_status = "skipped"
        comment.reply_mode = mode
        comment.error_message = f"[{exc.error_code}] {exc.message}"
        comment.processed_at = now
        _record_reply_log(
            db,
            comment=comment,
            status="skipped",
            reply_mode=resolved_log_mode,
            ai_provider=ai_provider,
            ai_model=ai_model,
            rule_used=rule_name,
            error_message=comment.error_message,
        )
        db.commit()
        return comment

    # Transition to processing before external call to reduce duplicate risk
    comment.reply_status = "processing"
    comment.reply_mode = mode
    if ai_provider is not None:
        comment.ai_provider = ai_provider
    if ai_model is not None:
        comment.ai_model = ai_model
    comment.matched_rule_id = rule_id
    comment.matched_rule_name = rule_name
    comment.reply_text = reply_text.strip()
    db.commit()

    try:
        res = reply_to_comment(comment.fb_comment_id, token, comment.reply_text)
    except MetaGraphError as exc:
        comment.reply_status = "failed"
        comment.error_message = str(exc)
        comment.processed_at = datetime.now(timezone.utc)
        if exc.category == "temporary_error":
            comment.retry_count = (comment.retry_count or 0) + 1
        elif exc.category == "needs_reauth":
            page.connection_status = "needs_reauthorization"
            page.token_is_valid = False
            page.automation_enabled = False
            page.last_error = "Facebook authorization expired or was revoked. Please reconnect."
        elif exc.category == "permission_missing":
            page.connection_status = "permission_missing"
            page.automation_enabled = False
            page.last_error = "Required Facebook permissions are missing. Please reconnect."
        _record_reply_log(
            db,
            comment=comment,
            status="failed",
            reply_mode=resolved_log_mode,
            ai_provider=ai_provider,
            ai_model=ai_model,
            rule_used=rule_name,
            error_message=comment.error_message,
        )
        db.commit()
        logger.warning(
            "comment_reply_failed comment_id=%s workspace=%s mode=%s category=%s code=%s subcode=%s",
            comment.fb_comment_id,
            comment.workspace_id,
            resolved_log_mode,
            exc.category,
            exc.code,
            exc.subcode,
        )
        return comment

    # Meta accepted the reply. Fail closed if the local DB commit fails so we never resend blindly.
    comment.reply_status = "replied"
    comment.meta_reply_id = res.get("id")
    comment.error_message = None
    comment.processed_at = datetime.now(timezone.utc)
    _record_reply_log(
        db,
        comment=comment,
        status="replied",
        reply_mode=resolved_log_mode,
        ai_provider=ai_provider,
        ai_model=ai_model,
        rule_used=rule_name,
        meta_reply_id=comment.meta_reply_id,
    )
    # Count quota strictly after Meta confirms success (same transaction)
    increment_usage(db, comment.workspace_id, "comments", amount=1, commit=False)
    try:
        db.commit()
    except SQLAlchemyError:
        db.rollback()
        logger.error(
            "comment_reply_ambiguous_commit_failed comment_id=%s workspace=%s mode=%s meta_reply_id=%s",
            comment.fb_comment_id,
            comment.workspace_id,
            resolved_log_mode,
            res.get("id"),
        )
        # Re-read committed state (remains 'processing') and fail closed without retrying
        db.refresh(comment)
        return comment

    logger.info(
        "comment_reply_sent comment_id=%s workspace=%s mode=%s rule=%s meta_reply_id=%s",
        comment.fb_comment_id,
        comment.workspace_id,
        resolved_log_mode,
        rule_name,
        comment.meta_reply_id,
    )
    return comment


def process_comment_event(
    db: Session,
    event_data: dict[str, Any],
    *,
    enrich_from_meta: bool = True,
) -> Comment | None:
    """Process one parsed Page feed comment event safely with full idempotency and isolation."""
    now = datetime.now(timezone.utc)
    fb_page_id = event_data["fb_page_id"]
    fb_comment_id = event_data["fb_comment_id"]
    verb = event_data.get("verb") or "add"

    # Match strictly to an existing connected Page in DB (never trust arbitrary Page IDs)
    page = db.scalar(
        select(FacebookPage).where(
            FacebookPage.fb_page_id == fb_page_id,
            FacebookPage.is_connected.is_(True),
        )
    )
    if page is None:
        logger.info("Ignoring webhook event for unknown/disconnected page %s", fb_page_id)
        return None

    existing = db.scalar(select(Comment).where(Comment.fb_comment_id == fb_comment_id))

    if verb == "remove":
        if existing is not None:
            existing.is_deleted = True
            existing.event_type = "remove"
            if existing.reply_status in {"pending", "failed"}:
                existing.reply_status = "skipped"
                existing.error_message = "Comment was deleted on Facebook."
            existing.processed_at = now
            db.commit()
        return existing

    if verb == "edited":
        if existing is not None:
            if event_data.get("message"):
                existing.comment_text = event_data["message"]
            existing.event_type = "edited"
            db.commit()
            return existing
        # If unseen comment edit arrives, record safely as skipped rather than replying unexpectedly
        comment = Comment(
            workspace_id=page.workspace_id,
            facebook_page_id=page.id,
            fb_comment_id=fb_comment_id,
            fb_post_id=event_data.get("fb_post_id"),
            parent_comment_id=event_data.get("parent_comment_id"),
            sender_id=event_data.get("sender_id"),
            customer_name=event_data.get("sender_name") or "Facebook User",
            comment_text=event_data.get("message") or "",
            event_type="edited",
            comment_created_at=event_data.get("comment_created_at"),
            received_at=now,
            reply_status="skipped",
            reply_mode="auto",
            error_message="Skipped edit event for previously unseen comment.",
            processed_at=now,
        )
        db.add(comment)
        db.commit()
        return comment

    if verb != "add":
        return None

    # Duplicate comment protection
    if existing is not None:
        return existing

    # Prevent replying to our own automated replies (infinite loop protection)
    own_reply_match = db.scalar(
        select(Comment.id).where(Comment.meta_reply_id == fb_comment_id)
    )
    if own_reply_match is not None:
        return None

    # Fetch missing message / sender info from Meta if absent
    message = event_data.get("message") or ""
    sender_id = event_data.get("sender_id")
    sender_name = event_data.get("sender_name")
    parent_id = event_data.get("parent_comment_id")
    parent_comment_text = (event_data.get("parent_comment_text") or "").strip() or None
    post_text = (event_data.get("post_text") or "").strip() or None
    comment_created_at = event_data.get("comment_created_at")

    if enrich_from_meta and (not message or not sender_id) and page.encrypted_page_access_token:
        try:
            tok = decrypt_token(page.encrypted_page_access_token)
            details = fetch_comment_details(fb_comment_id, tok)
            message = message or details.get("message") or ""
            sender_id = sender_id or details.get("sender_id")
            sender_name = sender_name or details.get("sender_name")
            parent_id = parent_id or details.get("parent_comment_id")
            parent_comment_text = parent_comment_text or details.get("parent_comment_text")
            if comment_created_at is None:
                comment_created_at = parse_timestamp(details.get("created_time"))
        except (TokenEncryptionError, MetaGraphError) as exc:
            logger.warning("Could not enrich comment %s: %s", fb_comment_id, exc)

    comment = Comment(
        workspace_id=page.workspace_id,
        facebook_page_id=page.id,
        fb_comment_id=fb_comment_id,
        fb_post_id=event_data.get("fb_post_id"),
        parent_comment_id=parent_id,
        post_title=_short_post_title(post_text),
        sender_id=sender_id,
        customer_name=sender_name or "Facebook User",
        comment_text=message,
        event_type="add",
        comment_created_at=comment_created_at,
        received_at=now,
        reply_status="pending",
        reply_mode="auto",
    )
    db.add(comment)
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        return db.scalar(select(Comment).where(Comment.fb_comment_id == fb_comment_id))

    # Never reply to Page's own comments
    if sender_id and sender_id == page.fb_page_id:
        comment.reply_status = "skipped"
        comment.error_message = "Ignored comment created by the Page itself."
        comment.processed_at = now
        db.commit()
        return comment

    if not message.strip():
        comment.reply_status = "skipped"
        comment.error_message = "Comment has no text content."
        comment.processed_at = now
        db.commit()
        return comment

    # Non-blocking zero-token customer lead/contact extraction (phone, email, labeled address)
    try:
        upsert_customer_contact_from_event(
            db,
            workspace_id=page.workspace_id,
            facebook_page_id=page.id,
            external_user_id=sender_id,
            customer_name=comment.customer_name,
            message_text=message,
            source_channel="comment",
            source_ref_id=fb_comment_id,
            contacted_at=comment_created_at or now,
        )
    except Exception:
        db.rollback()
        logger.warning("customer_contact_capture_failed channel=comment comment_id=%s", fb_comment_id)

    reply_setting = db.scalar(
        select(ReplySetting).where(ReplySetting.workspace_id == page.workspace_id)
    )
    effective_mode = resolve_reply_mode(
        comment.reply_mode_override,
        reply_setting.comment_reply_mode if reply_setting is not None else None,
    )
    if effective_mode == "manual":
        comment.reply_status = "skipped"
        comment.reply_mode = "manual"
        comment.error_message = "Reply mode is set to manual; awaiting manual reply."
        comment.processed_at = now
        db.commit()
        return comment

    # Legacy global comment_auto_reply toggle applies ONLY to auto_reply mode, NOT ai_reply mode.
    if effective_mode == "auto_reply" and reply_setting is not None and not reply_setting.comment_auto_reply:
        comment.reply_status = "skipped"
        comment.error_message = "Global comment auto-reply is disabled."
        comment.processed_at = now
        db.commit()
        return comment

    if not page.automation_enabled:
        comment.reply_status = "skipped"
        comment.error_message = "Automation is disabled for this Facebook Page."
        comment.processed_at = now
        db.commit()
        return comment

    is_ready, blockers = check_page_automation_readiness(page)
    if not is_ready:
        comment.reply_status = "skipped"
        comment.error_message = " ".join(blockers)
        comment.processed_at = now
        db.commit()
        return comment

    # 1. Post-specific rules run FIRST (supports Inbox DM / Private Reply, Public Reply, or Both)
    post_rule = match_post_specific_rule(db, page.workspace_id, page.id, comment.fb_post_id, message)
    if post_rule is not None:
        action = (post_rule.action_type or "comment_reply").lower()
        logger.info(
            "comment_post_rule_matched page=%s workspace=%s post_id=%s comment_id=%s rule=%s action=%s",
            fb_page_id,
            page.workspace_id,
            comment.fb_post_id,
            fb_comment_id,
            post_rule.name,
            action,
        )
        if action == "private_reply":
            comment.matched_rule_id = post_rule.id
            comment.matched_rule_name = post_rule.name
            comment.reply_mode = "private_reply"
            ok = _send_private_reply_for_comment(
                db,
                page,
                comment,
                post_rule.private_reply_text or "",
                rule=post_rule,
            )
            comment.reply_text = (post_rule.private_reply_text or "").strip() if ok else comment.reply_text
            comment.reply_status = "replied" if ok else "failed"
            comment.error_message = None if ok else comment.private_reply_error
            comment.processed_at = datetime.now(timezone.utc)
            db.commit()
            return comment

        if action == "comment_reply":
            return _send_reply_for_comment(
                db,
                page,
                comment,
                post_rule.reply_text,
                mode="auto",
                log_reply_mode="auto_reply",
                rule_id=post_rule.id,
                rule_name=post_rule.name,
            )

        if action == "both":
            dm_ok = _send_private_reply_for_comment(
                db,
                page,
                comment,
                post_rule.private_reply_text or "",
                rule=post_rule,
            )
            custom_public = (post_rule.reply_text or "").strip()
            if custom_public:
                return _send_reply_for_comment(
                    db,
                    page,
                    comment,
                    custom_public,
                    mode="auto",
                    log_reply_mode="auto_reply",
                    rule_id=post_rule.id,
                    rule_name=post_rule.name,
                )
            if effective_mode != "ai_reply":
                comment.matched_rule_id = post_rule.id
                comment.matched_rule_name = post_rule.name
                comment.reply_mode = "private_reply"
                comment.reply_status = "replied" if dm_ok else "failed"
                comment.error_message = None if dm_ok else comment.private_reply_error
                comment.processed_at = datetime.now(timezone.utc)
                db.commit()
                return comment
            # If public reply text is blank and workspace is in AI mode, fall through to post-aware AI reply!

    # 2. Normal flow (all posts without a matching post-specific rule)
    if effective_mode == "ai_reply":
        # Fetch full post caption on-demand for webhook events so AI replies are post-aware
        if enrich_from_meta and not post_text and comment.fb_post_id and page.encrypted_page_access_token:
            try:
                tok = decrypt_token(page.encrypted_page_access_token)
                post_ctx = fetch_post_context(comment.fb_post_id, tok)
                post_text = (post_ctx.get("post_text") or "").strip() or None
                if post_text and not comment.post_title:
                    comment.post_title = _short_post_title(post_text)
            except (TokenEncryptionError, MetaGraphError) as exc:
                logger.warning("Could not fetch post context for %s: %s", comment.fb_post_id, exc)

        # Transition to processing before AI generation to reduce duplicate risk
        comment.reply_status = "processing"
        comment.reply_mode = "ai_reply"
        db.commit()

        ai_res = generate_ai_reply_for_channel(
            db,
            workspace_id=page.workspace_id,
            channel="comment",
            user_message=message,
            reply_setting=reply_setting,
            context_messages=build_comment_context(
                comment,
                post_text=post_text,
                parent_comment_text=parent_comment_text,
            ),
            max_output_tokens=DEFAULT_COMMENT_MAX_OUTPUT_TOKENS,
            page_name=page.name,
            page_category=page.category,
        )
        comment.ai_provider = ai_res.provider
        comment.ai_model = ai_res.model
        if not ai_res.ok or not ai_res.text:
            category = ai_res.error_category or "provider_error"
            safe_err = ai_res.error_message or "AI reply generation failed."
            comment.reply_status = "failed"
            comment.reply_mode = "ai_reply"
            comment.error_message = f"[{category}] {safe_err}"
            comment.processed_at = datetime.now(timezone.utc)
            _record_reply_log(
                db,
                comment=comment,
                status="failed",
                reply_mode="ai_reply",
                ai_provider=ai_res.provider,
                ai_model=ai_res.model,
                rule_used="AI Reply",
                error_message=comment.error_message,
            )
            db.commit()
            return comment

        return _send_reply_for_comment(
            db,
            page,
            comment,
            ai_res.text,
            mode="ai_reply",
            log_reply_mode="ai_reply",
            ai_provider=ai_res.provider,
            ai_model=ai_res.model,
            rule_id=None,
            rule_name="AI Reply",
        )

    matched_rule = match_reply_rule(db, page.workspace_id, page.id, message)
    logger.info(
        "comment_rule_eval page=%s workspace=%s comment_id=%s matched_rule=%s msg_len=%d",
        fb_page_id,
        page.workspace_id,
        fb_comment_id,
        matched_rule.name if matched_rule else None,
        len(message),
    )
    if matched_rule is not None:
        return _send_reply_for_comment(
            db,
            page,
            comment,
            matched_rule.reply_text,
            mode="auto",
            log_reply_mode="auto_reply",
            rule_id=matched_rule.id,
            rule_name=matched_rule.name,
        )

    default_reply = (reply_setting.default_comment_reply or "").strip() if reply_setting else ""
    if default_reply:
        return _send_reply_for_comment(
            db,
            page,
            comment,
            default_reply,
            mode="auto",
            log_reply_mode="auto_reply",
            rule_id=None,
            rule_name="Default Reply",
        )

    comment.reply_status = "skipped"
    comment.error_message = "No matching keyword rule or default reply configured."
    comment.processed_at = now
    db.commit()
    return comment


def send_manual_comment_reply(
    db: Session,
    page: FacebookPage,
    comment: Comment,
    message: str,
) -> Comment:
    """Send a manual reply from the Comment Manager through Meta Graph API."""
    if comment.is_deleted:
        raise ValueError("Cannot reply to a deleted comment.")
    return _send_reply_for_comment(
        db,
        page,
        comment,
        message,
        mode="manual",
        log_reply_mode="manual",
        rule_id=None,
        rule_name="Manual Reply",
    )


def retry_failed_comment(db: Session, page: FacebookPage, comment: Comment) -> Comment:
    """Retry sending a reply for a safely retryable failed comment without duplicate Meta sends."""
    if comment.is_deleted:
        raise ValueError("Cannot retry a deleted comment.")
    if comment.reply_status == "replied":
        return comment
    if comment.meta_reply_id:
        raise ValueError(
            "This comment already has a recorded Meta reply ID and cannot be retried."
        )
    if comment.reply_status == "processing":
        raise ValueError(
            "This comment reply is currently processing or has an ambiguous send state. Reconcile before retrying."
        )

    text = (comment.reply_text or "").strip()
    rule_id = comment.matched_rule_id
    rule_name = comment.matched_rule_name
    if not text:
        if comment.reply_mode == "ai_reply":
            raise ValueError(
                "AI reply generation failed previously. Send a manual reply or configure AI settings."
            )
        matched = match_reply_rule(db, page.workspace_id, page.id, comment.comment_text)
        if matched is not None:
            text = matched.reply_text
            rule_id = matched.id
            rule_name = matched.name
        else:
            setting = db.scalar(
                select(ReplySetting).where(ReplySetting.workspace_id == page.workspace_id)
            )
            text = (setting.default_comment_reply or "").strip() if setting else ""
            rule_name = "Default Reply" if text else None

    if not text:
        raise ValueError("No reply text available. Configure a rule or default reply first.")

    retry_mode = comment.reply_mode or "auto"
    return _send_reply_for_comment(
        db,
        page,
        comment,
        text,
        mode=retry_mode,
        log_reply_mode="ai_reply" if retry_mode == "ai_reply" else ("manual" if retry_mode == "manual" else "auto_reply"),
        ai_provider=comment.ai_provider,
        ai_model=comment.ai_model,
        rule_id=rule_id,
        rule_name=rule_name,
    )


def process_stored_webhook_event(webhook_event_id: uuid.UUID) -> None:
    """Background worker entrypoint that processes a stored MetaWebhookEvent safely."""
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
            if event_data.get("comment_created_at"):
                event_data["comment_created_at"] = parse_timestamp(event_data["comment_created_at"])
            result = process_comment_event(db, event_data)
            ev.status = "processed" if result is not None else "ignored"
            ev.processed_at = datetime.now(timezone.utc)
            ev.error_message = None
            db.commit()
        except Exception as exc:
            logger.exception("Failed processing webhook event %s", webhook_event_id)
            ev.status = "failed"
            ev.error_message = str(exc)
            ev.processed_at = datetime.now(timezone.utc)
            db.commit()


def sync_comments_for_page(
    db: Session,
    page: FacebookPage,
    *,
    post_limit: int = 10,
    comment_limit: int = 25,
) -> dict[str, Any]:
    """Fetch real recent comments from Meta Graph API and run the idempotent reply pipeline."""
    summary = {
        "page_id": str(page.id),
        "page_name": page.name,
        "fetched": 0,
        "new_comments": 0,
        "replied": 0,
        "skipped": 0,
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
        events = fetch_page_recent_comments(
            page.fb_page_id,
            token,
            post_limit=post_limit,
            comment_limit=comment_limit,
        )
    except MetaGraphError as exc:
        logger.warning(
            "comment_sync_fetch_failed page=%s category=%s code=%s subcode=%s",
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

    summary["fetched"] = len(events)
    if not events:
        return summary

    # Batch check existing comment IDs to count genuinely new items cleanly
    fetched_ids = [ev["fb_comment_id"] for ev in events]
    existing_ids = set(
        db.scalars(select(Comment.fb_comment_id).where(Comment.fb_comment_id.in_(fetched_ids))).all()
    )
    own_reply_ids = set(
        db.scalars(select(Comment.meta_reply_id).where(Comment.meta_reply_id.in_(fetched_ids))).all()
    )

    for ev in events:
        cid = ev["fb_comment_id"]
        if cid in existing_ids or cid in own_reply_ids:
            continue
        comment = process_comment_event(db, ev, enrich_from_meta=False)
        if comment is None:
            continue
        summary["new_comments"] += 1
        if comment.reply_status == "replied":
            summary["replied"] += 1
        elif comment.reply_status == "failed":
            summary["failed"] += 1
        else:
            summary["skipped"] += 1

    if summary["new_comments"] > 0:
        logger.info(
            "comment_sync_done page=%s fetched=%d new=%d replied=%d skipped=%d failed=%d",
            page.fb_page_id,
            summary["fetched"],
            summary["new_comments"],
            summary["replied"],
            summary["skipped"],
            summary["failed"],
        )
    return summary


_comment_sync_lock = None


def _get_comment_sync_lock():
    import threading
    global _comment_sync_lock
    if _comment_sync_lock is None:
        _comment_sync_lock = threading.Lock()
    return _comment_sync_lock


def run_periodic_comment_sync() -> int:
    """Poll connected Pages for real new Facebook comments when webhooks are unavailable."""
    settings = get_settings()
    if not settings.is_meta_oauth_configured or SessionLocal is None:
        return 0
    lock = _get_comment_sync_lock()
    if not lock.acquire(blocking=False):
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
                    res = sync_comments_for_page(
                        db,
                        page,
                        post_limit=settings.meta_comment_sync_post_limit,
                        comment_limit=settings.meta_comment_sync_comment_limit,
                    )
                    total_new += int(res.get("new_comments") or 0)
                except Exception:
                    logger.exception("Unexpected error during comment sync for page %s", page.id)
    finally:
        lock.release()

    return total_new


async def comment_sync_monitor_loop(stop_event) -> None:
    """Lightweight asyncio loop syncing real Facebook comments periodically (staggered)."""
    import asyncio

    interval = max(30, get_settings().meta_comment_sync_interval_seconds)
    # Stagger startup away from Messenger sync so Cloud IP never bursts Meta on restart
    try:
        await asyncio.wait_for(stop_event.wait(), timeout=45)
    except asyncio.TimeoutError:
        pass

    while not stop_event.is_set():
        try:
            await asyncio.to_thread(run_periodic_comment_sync)
        except Exception:
            logger.exception("Comment sync monitor iteration failed.")
        try:
            await asyncio.wait_for(stop_event.wait(), timeout=interval)
        except asyncio.TimeoutError:
            continue
