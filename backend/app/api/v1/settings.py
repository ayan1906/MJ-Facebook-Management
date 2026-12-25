from typing import Any, Optional
import uuid

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.security import get_current_user
from app.database.session import get_db
from app.models.comment_reply_rule import CommentReplyRule
from app.models.facebook_page import FacebookPage
from app.models.reply_setting import ReplySetting
from app.models.user import User

router = APIRouter(prefix="/settings", tags=["settings"])


class ReplySettingUpdate(BaseModel):
    comment_auto_reply: Optional[bool] = None
    default_comment_reply: Optional[str] = Field(default=None, max_length=2000)
    reply_delay_seconds: Optional[int] = Field(default=None, ge=0, le=300)


class RuleCreate(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    keyword: str = Field(min_length=1, max_length=160)
    reply_text: str = Field(min_length=1, max_length=2000)
    priority: int = Field(default=100, ge=1, le=1000)
    is_enabled: bool = True
    facebook_page_id: Optional[uuid.UUID] = None


class RuleUpdate(BaseModel):
    name: Optional[str] = Field(default=None, min_length=1, max_length=120)
    keyword: Optional[str] = Field(default=None, min_length=1, max_length=160)
    reply_text: Optional[str] = Field(default=None, min_length=1, max_length=2000)
    priority: Optional[int] = Field(default=None, ge=1, le=1000)
    is_enabled: Optional[bool] = None
    facebook_page_id: Optional[uuid.UUID] = None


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
        "name": rule.name,
        "keyword": rule.keyword,
        "reply_text": rule.reply_text,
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
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Create a keyword reply rule scoped to the authenticated workspace."""
    _verify_page_ownership(db, current_user.workspace_id, payload.facebook_page_id)
    rule = CommentReplyRule(
        workspace_id=current_user.workspace_id,
        facebook_page_id=payload.facebook_page_id,
        name=payload.name.strip(),
        keyword=payload.keyword.strip(),
        reply_text=payload.reply_text.strip(),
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
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Update a keyword reply rule owned by the authenticated workspace."""
    rule = db.scalar(select(CommentReplyRule).where(CommentReplyRule.id == rule_id))
    if rule is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Rule not found.")
    if rule.workspace_id != current_user.workspace_id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied.")

    fields = payload.model_fields_set
    if "facebook_page_id" in fields:
        _verify_page_ownership(db, current_user.workspace_id, payload.facebook_page_id)
        rule.facebook_page_id = payload.facebook_page_id
    if "name" in fields and payload.name is not None:
        rule.name = payload.name.strip()
    if "keyword" in fields and payload.keyword is not None:
        rule.keyword = payload.keyword.strip()
    if "reply_text" in fields and payload.reply_text is not None:
        rule.reply_text = payload.reply_text.strip()
    if "priority" in fields and payload.priority is not None:
        rule.priority = payload.priority
    if "is_enabled" in fields and payload.is_enabled is not None:
        rule.is_enabled = payload.is_enabled

    db.commit()
    db.refresh(rule)
    return _serialize_rule(rule)


@router.delete("/rules/{rule_id}")
def delete_reply_rule(
    rule_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, bool]:
    """Delete a keyword reply rule owned by the authenticated workspace."""
    rule = db.scalar(select(CommentReplyRule).where(CommentReplyRule.id == rule_id))
    if rule is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Rule not found.")
    if rule.workspace_id != current_user.workspace_id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied.")

    db.delete(rule)
    db.commit()
    return {"deleted": True}
