from typing import Any, Optional
import uuid

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.permissions import (
    ROLE_ADMIN,
    ROLE_MODERATOR,
    ROLE_OWNER,
    WorkspaceRoleContext,
    require_workspace_role,
)
from app.core.security import get_current_user
from app.database.session import get_db
from app.models.comment_reply_rule import CommentReplyRule
from app.models.facebook_page import FacebookPage
from app.models.reply_setting import ReplySetting
from app.models.user import User
from app.services.usage_service import SubscriptionLimitExceededError, enforce_usage_limit

router = APIRouter(prefix="/settings", tags=["settings"])
require_rule_editor = require_workspace_role(ROLE_OWNER, ROLE_ADMIN, ROLE_MODERATOR)


class ReplySettingUpdate(BaseModel):
    comment_auto_reply: Optional[bool] = None
    default_comment_reply: Optional[str] = Field(default=None, max_length=2000)
    reply_delay_seconds: Optional[int] = Field(default=None, ge=0, le=300)


ALLOWED_MATCH_TYPES = ("keyword", "any")
ALLOWED_ACTION_TYPES = ("comment_reply", "private_reply", "both")


class RuleCreate(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    keyword: str = Field(default="", max_length=160)
    reply_text: str = Field(default="", max_length=2000)
    match_type: str = Field(default="keyword", max_length=24)
    action_type: str = Field(default="comment_reply", max_length=32)
    private_reply_text: Optional[str] = Field(default=None, max_length=2000)
    fb_post_id: Optional[str] = Field(default=None, max_length=128)
    post_title: Optional[str] = Field(default=None, max_length=255)
    priority: int = Field(default=100, ge=1, le=1000)
    is_enabled: bool = True
    facebook_page_id: Optional[uuid.UUID] = None


class RuleUpdate(BaseModel):
    name: Optional[str] = Field(default=None, min_length=1, max_length=120)
    keyword: Optional[str] = Field(default=None, max_length=160)
    reply_text: Optional[str] = Field(default=None, max_length=2000)
    match_type: Optional[str] = Field(default=None, max_length=24)
    action_type: Optional[str] = Field(default=None, max_length=32)
    private_reply_text: Optional[str] = Field(default=None, max_length=2000)
    fb_post_id: Optional[str] = Field(default=None, max_length=128)
    post_title: Optional[str] = Field(default=None, max_length=255)
    priority: Optional[int] = Field(default=None, ge=1, le=1000)
    is_enabled: Optional[bool] = None
    facebook_page_id: Optional[uuid.UUID] = None


def _validate_rule_fields(
    *,
    match_type: str,
    keyword: str,
    action_type: str,
    reply_text: str,
    private_reply_text: str | None,
) -> tuple[str, str, str, str, str | None]:
    mt = (match_type or "keyword").strip().lower()
    if mt not in ALLOWED_MATCH_TYPES:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="match_type must be 'keyword' or 'any'.",
        )
    at = (action_type or "comment_reply").strip().lower()
    if at not in ALLOWED_ACTION_TYPES:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="action_type must be 'comment_reply', 'private_reply', or 'both'.",
        )
    kw = (keyword or "").strip()
    if mt == "keyword" and not kw:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Keyword is required when match_type is 'keyword'.",
        )
    if mt == "any" and not kw:
        kw = "*"

    pub = (reply_text or "").strip()
    priv = (private_reply_text or "").strip() or None
    if at == "comment_reply" and not pub:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Public reply text is required for 'comment_reply' rules.",
        )
    if at in ("private_reply", "both") and not priv:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Inbox message (private_reply_text) is required for inbox reply rules.",
        )
    return mt, kw, at, pub, priv


def _get_or_create_setting(db: Session, workspace_id: uuid.UUID) -> ReplySetting:
    setting = db.scalar(select(ReplySetting).where(ReplySetting.workspace_id == workspace_id))
    if setting is None:
        setting = ReplySetting(workspace_id=workspace_id, comment_auto_reply=False)
        db.add(setting)
        db.commit()
        db.refresh(setting)
    return setting


def _serialize_rule(rule: CommentReplyRule) -> dict[str, Any]:
    return {
        "id": str(rule.id),
        "facebook_page_id": str(rule.facebook_page_id) if rule.facebook_page_id else None,
        "fb_post_id": rule.fb_post_id,
        "post_title": rule.post_title,
        "name": rule.name,
        "match_type": rule.match_type or "keyword",
        "keyword": rule.keyword,
        "action_type": rule.action_type or "comment_reply",
        "reply_text": rule.reply_text or "",
        "private_reply_text": rule.private_reply_text or "",
        "priority": rule.priority,
        "is_enabled": rule.is_enabled,
        "created_at": rule.created_at.isoformat(),
        "updated_at": rule.updated_at.isoformat(),
    }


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


@router.get("/reply")
def get_reply_settings(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Return workspace comment auto-reply settings."""
    setting = _get_or_create_setting(db, current_user.workspace_id)
    return {
        "comment_auto_reply": setting.comment_auto_reply,
        "default_comment_reply": setting.default_comment_reply or "",
        "reply_delay_seconds": setting.reply_delay_seconds,
        "ai_reply_mode": setting.ai_reply_mode,
        "ai_provider_configured": False,
    }


@router.put("/reply")
def update_reply_settings(
    payload: ReplySettingUpdate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Update workspace comment auto-reply settings."""
    setting = _get_or_create_setting(db, current_user.workspace_id)
    fields = payload.model_fields_set

    if "comment_auto_reply" in fields and payload.comment_auto_reply is not None:
        setting.comment_auto_reply = payload.comment_auto_reply
    if "default_comment_reply" in fields:
        text = (payload.default_comment_reply or "").strip()
        setting.default_comment_reply = text or None
    if "reply_delay_seconds" in fields and payload.reply_delay_seconds is not None:
        setting.reply_delay_seconds = payload.reply_delay_seconds

    db.commit()
    db.refresh(setting)
    return {
        "comment_auto_reply": setting.comment_auto_reply,
        "default_comment_reply": setting.default_comment_reply or "",
        "reply_delay_seconds": setting.reply_delay_seconds,
        "ai_reply_mode": setting.ai_reply_mode,
        "ai_provider_configured": False,
    }


@router.get("/rules")
def list_reply_rules(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """List workspace keyword reply rules sorted by priority descending."""
    rules = db.scalars(
        select(CommentReplyRule)
        .where(CommentReplyRule.workspace_id == current_user.workspace_id)
        .order_by(CommentReplyRule.priority.desc(), CommentReplyRule.created_at.asc())
    ).all()
    return {"items": [_serialize_rule(r) for r in rules]}


@router.post("/rules", status_code=status.HTTP_201_CREATED)
def create_reply_rule(
    payload: RuleCreate,
    ctx: WorkspaceRoleContext = Depends(require_rule_editor),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Create a keyword or post-specific comment/inbox reply rule."""
    _verify_page_ownership(db, ctx.workspace_id, payload.facebook_page_id)
    try:
        enforce_usage_limit(db, ctx.workspace_id, "automation_rules", increment=1)
    except SubscriptionLimitExceededError as exc:
        raise HTTPException(
            status_code=exc.http_status,
            detail=exc.to_payload(),
        ) from exc
    mt, kw, at, pub, priv = _validate_rule_fields(
        match_type=payload.match_type,
        keyword=payload.keyword,
        action_type=payload.action_type,
        reply_text=payload.reply_text,
        private_reply_text=payload.private_reply_text,
    )
    fb_post_id = (payload.fb_post_id or "").strip() or None
    post_title = (payload.post_title or "").strip()[:255] or None
    rule = CommentReplyRule(
        workspace_id=ctx.workspace_id,
        facebook_page_id=payload.facebook_page_id,
        fb_post_id=fb_post_id,
        post_title=post_title if fb_post_id else None,
        name=payload.name.strip(),
        match_type=mt,
        keyword=kw,
        action_type=at,
        reply_text=pub,
        private_reply_text=priv,
        priority=payload.priority,
        is_enabled=payload.is_enabled,
    )
    db.add(rule)
    db.commit()
    db.refresh(rule)
    return _serialize_rule(rule)


@router.patch("/rules/{rule_id}")
def update_reply_rule(
    rule_id: uuid.UUID,
    payload: RuleUpdate,
    ctx: WorkspaceRoleContext = Depends(require_rule_editor),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Update a keyword or post-specific comment/inbox reply rule."""
    rule = db.scalar(select(CommentReplyRule).where(CommentReplyRule.id == rule_id))
    if rule is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Rule not found.")
    if rule.workspace_id != ctx.workspace_id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied.")

    fields = payload.model_fields_set
    if "facebook_page_id" in fields:
        _verify_page_ownership(db, ctx.workspace_id, payload.facebook_page_id)
        rule.facebook_page_id = payload.facebook_page_id
    if "fb_post_id" in fields:
        rule.fb_post_id = (payload.fb_post_id or "").strip() or None
        if not rule.fb_post_id:
            rule.post_title = None
    if "post_title" in fields and rule.fb_post_id:
        rule.post_title = (payload.post_title or "").strip()[:255] or None
    if "name" in fields and payload.name is not None:
        rule.name = payload.name.strip()
    if "priority" in fields and payload.priority is not None:
        rule.priority = payload.priority
    if "is_enabled" in fields and payload.is_enabled is not None:
        rule.is_enabled = payload.is_enabled

    if any(k in fields for k in ("match_type", "keyword", "action_type", "reply_text", "private_reply_text")):
        mt, kw, at, pub, priv = _validate_rule_fields(
            match_type=payload.match_type if "match_type" in fields and payload.match_type is not None else (rule.match_type or "keyword"),
            keyword=payload.keyword if "keyword" in fields and payload.keyword is not None else (rule.keyword or ""),
            action_type=payload.action_type if "action_type" in fields and payload.action_type is not None else (rule.action_type or "comment_reply"),
            reply_text=payload.reply_text if "reply_text" in fields and payload.reply_text is not None else (rule.reply_text or ""),
            private_reply_text=payload.private_reply_text if "private_reply_text" in fields else rule.private_reply_text,
        )
        rule.match_type = mt
        rule.keyword = kw
        rule.action_type = at
        rule.reply_text = pub
        rule.private_reply_text = priv

    db.commit()
    db.refresh(rule)
    return _serialize_rule(rule)


@router.delete("/rules/{rule_id}")
def delete_reply_rule(
    rule_id: uuid.UUID,
    ctx: WorkspaceRoleContext = Depends(require_rule_editor),
    db: Session = Depends(get_db),
) -> dict[str, bool]:
    """Delete a keyword reply rule owned by the authenticated workspace."""
    rule = db.scalar(select(CommentReplyRule).where(CommentReplyRule.id == rule_id))
    if rule is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Rule not found.")
    if rule.workspace_id != ctx.workspace_id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied.")

    db.delete(rule)
    db.commit()
    return {"deleted": True}
