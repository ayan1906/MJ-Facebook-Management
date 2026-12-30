from datetime import datetime, timedelta, timezone
import json
from typing import Any, Optional
import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.permissions import (
    ROLE_ADMIN,
    ROLE_MODERATOR,
    ROLE_OWNER,
    WorkspaceRoleContext,
    require_workspace_role,
)
from app.core.security import get_current_user
from app.database.session import get_db
from app.models.facebook_page import FacebookPage
from app.models.messenger import MessengerConversation, MessengerMessage
from app.models.messenger_reply_rule import MessengerReplyRule
from app.models.reply_setting import ReplySetting
from app.models.user import User
from app.services.messenger_automation_service import (
    MESSAGING_WINDOW_HOURS,
    is_within_messaging_window,
    retry_failed_messenger_message,
    send_manual_messenger_reply,
    sync_messenger_for_page,
)
from app.services.usage_service import SubscriptionLimitExceededError, enforce_usage_limit

router = APIRouter(prefix="/messenger", tags=["messenger"])
require_messenger_rule_editor = require_workspace_role(ROLE_OWNER, ROLE_ADMIN, ROLE_MODERATOR)


class MessengerReplyRequest(BaseModel):
    message: str = Field(min_length=1, max_length=2000)


class ConversationAutoReplyToggle(BaseModel):
    ai_auto_reply_enabled: bool


class MessengerSettingsUpdate(BaseModel):
    messenger_auto_reply: Optional[bool] = None
    default_messenger_reply: Optional[str] = Field(default=None, max_length=2000)


class MessengerRuleCreate(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    keyword: str = Field(min_length=1, max_length=160)
    reply_text: str = Field(min_length=1, max_length=2000)
    match_type: str = Field(default="contains", pattern="^(contains|exact|postback)$")
    priority: int = Field(default=100, ge=1, le=1000)
    is_enabled: bool = True
    facebook_page_id: Optional[uuid.UUID] = None


class MessengerRuleUpdate(BaseModel):
    name: Optional[str] = Field(default=None, min_length=1, max_length=120)
    keyword: Optional[str] = Field(default=None, min_length=1, max_length=160)
    reply_text: Optional[str] = Field(default=None, min_length=1, max_length=2000)
    match_type: Optional[str] = Field(default=None, pattern="^(contains|exact|postback)$")
    priority: Optional[int] = Field(default=None, ge=1, le=1000)
    is_enabled: Optional[bool] = None
    facebook_page_id: Optional[uuid.UUID] = None


def _get_or_create_setting(db: Session, workspace_id: uuid.UUID) -> ReplySetting:
    setting = db.scalar(select(ReplySetting).where(ReplySetting.workspace_id == workspace_id))
    if setting is None:
        setting = ReplySetting(
            workspace_id=workspace_id,
            comment_auto_reply=False,
            messenger_auto_reply=False,
        )
        db.add(setting)
        db.commit()
        db.refresh(setting)
    return setting


def _verify_page_ownership(
    db: Session,
    workspace_id: uuid.UUID,
    facebook_page_id: uuid.UUID | None,
) -> None:
    if facebook_page_id is None:
        return
    page = db.scalar(select(FacebookPage).where(FacebookPage.id == facebook_page_id))
    if page is None or page.workspace_id != workspace_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Selected Facebook Page does not belong to your workspace.",
        )


def _window_expires_at(conv: MessengerConversation) -> Optional[str]:
    if conv.last_customer_message_at is None:
        return None
    ts = conv.last_customer_message_at
    if ts.tzinfo is None:
        ts = ts.replace(tzinfo=timezone.utc)
    return (ts + timedelta(hours=MESSAGING_WINDOW_HOURS)).isoformat()


def _serialize_conversation(conv: MessengerConversation, page_name: str | None) -> dict[str, Any]:
    now = datetime.now(timezone.utc)
    return {
        "id": str(conv.id),
        "facebook_page_id": str(conv.facebook_page_id),
        "page_name": page_name,
        "customer_name": conv.customer_name,
        "ai_auto_reply_enabled": conv.ai_auto_reply_enabled,
        "status": conv.status,
        "unread_count": int(conv.unread_count or 0),
        "last_message_preview": conv.last_message_preview or "",
        "last_message_at": conv.last_message_at.isoformat() if conv.last_message_at else None,
        "last_customer_message_at": conv.last_customer_message_at.isoformat()
        if conv.last_customer_message_at
        else None,
        "within_messaging_window": is_within_messaging_window(conv, now),
        "messaging_window_expires_at": _window_expires_at(conv),
    }


def _serialize_message(msg: MessengerMessage) -> dict[str, Any]:
    attachments = []
    if msg.attachments_json:
        try:
            attachments = json.loads(msg.attachments_json)
        except ValueError:
            attachments = []
    return {
        "id": str(msg.id),
        "sender_type": msg.sender_type,
        "message_type": msg.message_type,
        "body": msg.body,
        "postback_payload": msg.postback_payload,
        "attachments": attachments,
        "meta_message_id": msg.meta_message_id,
        "reply_mode": msg.reply_mode,
        "ai_provider": msg.ai_provider,
        "ai_model": msg.ai_model,
        "matched_rule_name": msg.matched_rule_name,
        "delivery_status": msg.delivery_status,
        "error_message": msg.error_message,
        "retry_count": int(msg.retry_count or 0),
        "timestamp": (msg.event_timestamp or msg.created_at).isoformat(),
    }


def _serialize_rule(rule: MessengerReplyRule) -> dict[str, Any]:
    return {
        "id": str(rule.id),
        "facebook_page_id": str(rule.facebook_page_id) if rule.facebook_page_id else None,
        "name": rule.name,
        "keyword": rule.keyword,
        "reply_text": rule.reply_text,
        "match_type": rule.match_type,
        "priority": rule.priority,
        "is_enabled": rule.is_enabled,
        "created_at": rule.created_at.isoformat(),
        "updated_at": rule.updated_at.isoformat(),
    }


@router.post("/sync")
def sync_messenger_messages(
    page_id: Optional[uuid.UUID] = None,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Fetch real recent Messenger conversations from Meta Graph API for the workspace."""
    settings = get_settings()
    stmt = select(FacebookPage).where(
        FacebookPage.workspace_id == current_user.workspace_id,
        FacebookPage.is_connected.is_(True),
    )
    if page_id is not None:
        stmt = stmt.where(FacebookPage.id == page_id)
    pages = db.scalars(stmt).all()
    if page_id is not None and not pages:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Facebook Page not found in your workspace.",
        )

    results = [
        sync_messenger_for_page(
            db,
            p,
            conv_limit=settings.meta_messenger_sync_conv_limit,
            message_limit=settings.meta_messenger_sync_message_limit,
        )
        for p in pages
    ]
    return {
        "pages": results,
        "new_messages": sum(int(r.get("new_messages") or 0) for r in results),
        "replied": sum(int(r.get("replied") or 0) for r in results),
        "failed": sum(int(r.get("failed") or 0) for r in results),
    }


@router.get("/conversations")
def list_conversations(
    page_id: Optional[uuid.UUID] = None,
    status_filter: Optional[str] = Query(default=None, alias="status"),
    search: Optional[str] = Query(default=None, max_length=120),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=30, ge=1, le=100),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """List workspace-scoped Messenger conversations with search, filters, and pagination."""
    stmt = (
        select(
            MessengerConversation,
            FacebookPage.name.label("page_name"),
            func.count(MessengerConversation.id).over().label("total_count"),
        )
        .join(FacebookPage, FacebookPage.id == MessengerConversation.facebook_page_id)
        .where(MessengerConversation.workspace_id == current_user.workspace_id)
    )
    if page_id is not None:
        stmt = stmt.where(MessengerConversation.facebook_page_id == page_id)
    if status_filter and status_filter != "all":
        stmt = stmt.where(MessengerConversation.status == status_filter)
    if search and search.strip():
        pattern = f"%{search.strip()}%"
        stmt = stmt.where(
            or_(
                MessengerConversation.customer_name.ilike(pattern),
                MessengerConversation.last_message_preview.ilike(pattern),
            )
        )

    rows = db.execute(
        stmt.order_by(
            MessengerConversation.last_message_at.desc().nullslast(),
            MessengerConversation.created_at.desc(),
        )
        .offset((page - 1) * page_size)
        .limit(page_size)
    ).all()

    total = int(rows[0].total_count) if rows else 0
    return {
        "items": [
            _serialize_conversation(r.MessengerConversation, r.page_name) for r in rows
        ],
        "total": total,
        "page": page,
        "page_size": page_size,
    }


@router.get("/conversations/{conversation_id}")
def get_conversation_detail(
    conversation_id: uuid.UUID,
    mark_read: bool = Query(default=True),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Return a single Messenger conversation and its chronological messages."""
    row = db.execute(
        select(MessengerConversation, FacebookPage.name.label("page_name"))
        .join(FacebookPage, FacebookPage.id == MessengerConversation.facebook_page_id)
        .where(MessengerConversation.id == conversation_id)
    ).one_or_none()
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Conversation not found.")
    conv = row.MessengerConversation
    if conv.workspace_id != current_user.workspace_id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied.")

    if mark_read and (conv.unread_count or 0) > 0:
        conv.unread_count = 0
        db.commit()

    messages = db.scalars(
        select(MessengerMessage)
        .where(
            MessengerMessage.conversation_id == conv.id,
            MessengerMessage.workspace_id == current_user.workspace_id,
        )
        .order_by(
            MessengerMessage.event_timestamp.asc().nullslast(),
            MessengerMessage.created_at.asc(),
        )
        .limit(200)
    ).all()

    return {
        "conversation": _serialize_conversation(conv, row.page_name),
        "messages": [_serialize_message(m) for m in messages],
    }


@router.post("/conversations/{conversation_id}/reply")
def reply_to_conversation(
    conversation_id: uuid.UUID,
    payload: MessengerReplyRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Send a manual Messenger reply via Meta Send API (24-hour window enforced)."""
    conv = db.scalar(
        select(MessengerConversation).where(MessengerConversation.id == conversation_id)
    )
    if conv is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Conversation not found.")
    if conv.workspace_id != current_user.workspace_id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied.")

    page = db.scalar(select(FacebookPage).where(FacebookPage.id == conv.facebook_page_id))
    if page is None or not page.is_connected:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Associated Facebook Page is not connected.",
        )
    if not is_within_messaging_window(conv):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Outside Meta's 24-hour standard messaging window. Wait for the customer to message again.",
        )

    msg = send_manual_messenger_reply(db, page, conv, payload.message)
    if msg.delivery_status != "sent":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=msg.error_message or "Failed to send Messenger reply.",
        )
    return _serialize_message(msg)


@router.post("/messages/{message_id}/retry")
def retry_messenger_message(
    message_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Retry a failed outgoing Messenger message."""
    msg = db.scalar(select(MessengerMessage).where(MessengerMessage.id == message_id))
    if msg is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Message not found.")
    if msg.workspace_id != current_user.workspace_id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied.")

    conv = db.scalar(
        select(MessengerConversation).where(MessengerConversation.id == msg.conversation_id)
    )
    if conv is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Associated conversation is missing.",
        )
    if conv.workspace_id != current_user.workspace_id or msg.conversation_id != conv.id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied.")

    page = db.scalar(select(FacebookPage).where(FacebookPage.id == conv.facebook_page_id))
    if page is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Associated Facebook Page is missing.",
        )
    if page.workspace_id != current_user.workspace_id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied.")

    try:
        updated = retry_failed_messenger_message(db, page, conv, msg)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    if updated.delivery_status != "sent":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=updated.error_message or "Retry failed.",
        )
    return _serialize_message(updated)


@router.patch("/conversations/{conversation_id}/auto-reply")
def toggle_conversation_auto_reply(
    conversation_id: uuid.UUID,
    payload: ConversationAutoReplyToggle,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Enable or disable Messenger auto-reply for a specific conversation."""
    row = db.execute(
        select(MessengerConversation, FacebookPage.name.label("page_name"))
        .join(FacebookPage, FacebookPage.id == MessengerConversation.facebook_page_id)
        .where(MessengerConversation.id == conversation_id)
    ).one_or_none()
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Conversation not found.")
    conv = row.MessengerConversation
    if conv.workspace_id != current_user.workspace_id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied.")

    conv.ai_auto_reply_enabled = payload.ai_auto_reply_enabled
    db.commit()
    db.refresh(conv)
    return _serialize_conversation(conv, row.page_name)


@router.get("/settings")
def get_messenger_settings(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Return workspace Messenger auto-reply settings (independent from comments)."""
    setting = _get_or_create_setting(db, current_user.workspace_id)
    return {
        "messenger_auto_reply": setting.messenger_auto_reply,
        "default_messenger_reply": setting.default_messenger_reply or "",
    }


@router.put("/settings")
def update_messenger_settings(
    payload: MessengerSettingsUpdate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Update workspace Messenger auto-reply settings."""
    setting = _get_or_create_setting(db, current_user.workspace_id)
    fields = payload.model_fields_set
    if "messenger_auto_reply" in fields and payload.messenger_auto_reply is not None:
        setting.messenger_auto_reply = payload.messenger_auto_reply
    if "default_messenger_reply" in fields:
        text = (payload.default_messenger_reply or "").strip()
        setting.default_messenger_reply = text or None
    db.commit()
    db.refresh(setting)
    return {
        "messenger_auto_reply": setting.messenger_auto_reply,
        "default_messenger_reply": setting.default_messenger_reply or "",
    }


@router.get("/rules")
def list_messenger_rules(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """List workspace Messenger reply rules sorted by priority descending."""
    rules = db.scalars(
        select(MessengerReplyRule)
        .where(MessengerReplyRule.workspace_id == current_user.workspace_id)
        .order_by(MessengerReplyRule.priority.desc(), MessengerReplyRule.created_at.asc())
    ).all()
    return {"items": [_serialize_rule(r) for r in rules]}


@router.post("/rules", status_code=status.HTTP_201_CREATED)
def create_messenger_rule(
    payload: MessengerRuleCreate,
    ctx: WorkspaceRoleContext = Depends(require_messenger_rule_editor),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Create a Messenger keyword/postback reply rule scoped to the workspace."""
    _verify_page_ownership(db, ctx.workspace_id, payload.facebook_page_id)
    try:
        enforce_usage_limit(db, ctx.workspace_id, "automation_rules", increment=1)
    except SubscriptionLimitExceededError as exc:
        raise HTTPException(
            status_code=exc.http_status,
            detail=exc.to_payload(),
        ) from exc
    rule = MessengerReplyRule(
        workspace_id=ctx.workspace_id,
        facebook_page_id=payload.facebook_page_id,
        name=payload.name.strip(),
        keyword=payload.keyword.strip(),
        reply_text=payload.reply_text.strip(),
        match_type=payload.match_type,
        priority=payload.priority,
        is_enabled=payload.is_enabled,
    )
    db.add(rule)
    db.commit()
    db.refresh(rule)
    return _serialize_rule(rule)


@router.patch("/rules/{rule_id}")
def update_messenger_rule(
    rule_id: uuid.UUID,
    payload: MessengerRuleUpdate,
    ctx: WorkspaceRoleContext = Depends(require_messenger_rule_editor),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Update a Messenger reply rule owned by the workspace."""
    rule = db.scalar(select(MessengerReplyRule).where(MessengerReplyRule.id == rule_id))
    if rule is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Rule not found.")
    if rule.workspace_id != ctx.workspace_id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied.")

    fields = payload.model_fields_set
    if "facebook_page_id" in fields:
        _verify_page_ownership(db, ctx.workspace_id, payload.facebook_page_id)
        rule.facebook_page_id = payload.facebook_page_id
    if "name" in fields and payload.name is not None:
        rule.name = payload.name.strip()
    if "keyword" in fields and payload.keyword is not None:
        rule.keyword = payload.keyword.strip()
    if "reply_text" in fields and payload.reply_text is not None:
        rule.reply_text = payload.reply_text.strip()
    if "match_type" in fields and payload.match_type is not None:
        rule.match_type = payload.match_type
    if "priority" in fields and payload.priority is not None:
        rule.priority = payload.priority
    if "is_enabled" in fields and payload.is_enabled is not None:
        rule.is_enabled = payload.is_enabled

    db.commit()
    db.refresh(rule)
    return _serialize_rule(rule)


@router.delete("/rules/{rule_id}")
def delete_messenger_rule(
    rule_id: uuid.UUID,
    ctx: WorkspaceRoleContext = Depends(require_messenger_rule_editor),
    db: Session = Depends(get_db),
) -> dict[str, bool]:
    """Delete a Messenger reply rule owned by the workspace."""
    rule = db.scalar(select(MessengerReplyRule).where(MessengerReplyRule.id == rule_id))
    if rule is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Rule not found.")
    if rule.workspace_id != ctx.workspace_id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied.")

    db.delete(rule)
    db.commit()
    return {"deleted": True}
