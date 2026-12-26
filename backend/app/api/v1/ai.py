from datetime import datetime, timezone
import logging
from typing import Any, Optional
import uuid

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.encryption import TokenEncryptionError, encrypt_token
from app.core.security import get_current_user
from app.database.session import get_db
from app.models.ai_config import WorkspaceAICredential
from app.models.knowledge import KnowledgeItem
from app.models.reply_setting import ReplySetting
from app.models.user import User
from app.services.ai_providers import (
    AIProviderError,
    SUPPORTED_PROVIDERS,
    decrypt_workspace_api_key,
    get_provider_adapter,
    sanitize_error_text,
)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/ai", tags=["ai"])

ALLOWED_REPLY_MODES = ("ai_reply", "auto_reply", "manual")
MAX_INSTRUCTION_CHARS = 4000
MAX_PROFILE_CONTEXT_CHARS = 6000
AI_PROFILE_CATEGORY = "ai_profile"
AI_PROFILE_TITLE = "Business & User Profile"
PROVIDER_DISPLAY_NAMES = {
    "gemini": "Google Gemini",
    "openai": "OpenAI",
    "openrouter": "OpenRouter",
    "xkiro": "xKiro",
}


class ProviderCredentialUpsert(BaseModel):
    api_key: Optional[str] = Field(default=None, min_length=1, max_length=512)
    selected_model: Optional[str] = Field(default=None, max_length=160)

    @field_validator("api_key")
    @classmethod
    def _strip_key(cls, value: Optional[str]) -> Optional[str]:
        if value is None:
            return None
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("API key cannot be blank.")
        return cleaned

    @field_validator("selected_model")
    @classmethod
    def _strip_model(cls, value: Optional[str]) -> Optional[str]:
        if value is None:
            return None
        return value.strip()


class ProviderTestRequest(BaseModel):
    model: Optional[str] = Field(default=None, max_length=160)


class PromptEnhanceRequest(BaseModel):
    target: str = Field(pattern="^(profile|comment|messenger)$")
    draft_text: str = Field(min_length=3, max_length=MAX_PROFILE_CONTEXT_CHARS)

    @field_validator("draft_text")
    @classmethod
    def _strip_draft(cls, value: str) -> str:
        cleaned = (value or "").strip()
        if len(cleaned) < 3:
            raise ValueError("Write a short note or detail first (at least 3 characters).")
        return cleaned


PROMPT_ENHANCER_META_PROMPTS: dict[str, str] = {
    "profile": (
        "You are an expert prompt engineer for a Facebook Page management SaaS. "
        "Convert the user's rough notes (English, Bangla, or Banglish) into a clean, concise, "
        "structured Business & User Profile context block that an AI admin can use to answer customer questions.\n"
        "Strict rules:\n"
        "- Preserve 100% of real facts, brand names, prices, phone numbers, addresses, hours, and policies verbatim.\n"
        "- NEVER invent or guess missing prices, phone numbers, links, stock, or policies.\n"
        "- Omit empty/missing fields completely instead of leaving blank placeholders.\n"
        "- Organize with short bullet labels (e.g. Brand, Purpose, Products & Pricing, Delivery, Hours, Order Process, Contact, Policies).\n"
        "- Keep it compact to minimize future token usage.\n"
        "- Output ONLY the final structured profile text (no intro, no markdown fences, no commentary)."
    ),
    "comment": (
        "You are an expert prompt engineer specializing in natural, human-sounding Facebook comment auto-reply instructions. "
        "Convert the user's rough notes (English, Bangla, or Banglish) into a clear, concise, production-ready system instruction "
        "for replying to Facebook post comments.\n"
        "Strict rules:\n"
        "- Detect and preserve every keyword, language preference (e.g. always Bangla / Banglish / English), tone, emoji preference, and business rule from the user's input.\n"
        "- Enforce: read the exact Facebook post caption + comment, answer specifically (never generic), keep replies short (1-2 casual human sentences), never sound robotic or mention being an AI, never invent unstated prices/facts.\n"
        "- If details are missing from the post, instruct the admin to politely invite the user to inbox naturally.\n"
        "- Keep it tight and well-structured to save tokens.\n"
        "- Output ONLY the final system instruction text (no intro, no markdown fences, no commentary)."
    ),
    "messenger": (
        "You are an expert prompt engineer specializing in natural, human-sounding Facebook Messenger chat instructions. "
        "Convert the user's rough notes (English, Bangla, or Banglish) into a clear, concise, production-ready system instruction "
        "for replying to Facebook Messenger chats.\n"
        "Strict rules:\n"
        "- Detect and preserve every keyword, language preference (e.g. always Bangla / Banglish / English), tone, emoji preference, and business rule from the user's input.\n"
        "- Enforce: read previous conversation messages to maintain context without repeating questions, keep replies short and helpful (1-3 casual human sentences), never sound robotic or mention being an AI, never invent unstated prices/facts.\n"
        "- Handle complaints/urgent queries calmly and empathetically.\n"
        "- Keep it tight and well-structured to save tokens.\n"
        "- Output ONLY the final system instruction text (no intro, no markdown fences, no commentary)."
    ),
}


class AISettingsUpdate(BaseModel):
    active_ai_provider: Optional[str] = Field(default=None, max_length=32)
    selected_model: Optional[str] = Field(default=None, max_length=160)
    comment_reply_mode: Optional[str] = Field(default=None, max_length=24)
    messenger_reply_mode: Optional[str] = Field(default=None, max_length=24)
    comment_ai_instruction: Optional[str] = Field(default=None, max_length=MAX_INSTRUCTION_CHARS)
    messenger_ai_instruction: Optional[str] = Field(default=None, max_length=MAX_INSTRUCTION_CHARS)
    ai_profile_context: Optional[str] = Field(default=None, max_length=MAX_PROFILE_CONTEXT_CHARS)


def _normalize_provider(provider: str) -> str:
    key = (provider or "").strip().lower()
    if key not in SUPPORTED_PROVIDERS:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Unsupported AI provider. Allowed: {', '.join(SUPPORTED_PROVIDERS)}.",
        )
    return key


def _validate_model_for_provider(provider_key: str, model: str | None) -> str | None:
    if model is None:
        return None
    cleaned = model.strip()
    if not cleaned:
        return None
    if len(cleaned) > 160:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Model ID must be 160 characters or fewer.",
        )
    if provider_key == "xkiro" and "/" not in cleaned:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="xKiro model IDs must include a vendor prefix (e.g. 'vendor/model').",
        )
    return cleaned


def _validate_reply_mode(mode: str | None) -> str:
    cleaned = (mode or "").strip().lower()
    if cleaned not in ALLOWED_REPLY_MODES:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Invalid reply mode. Allowed: {', '.join(ALLOWED_REPLY_MODES)}.",
        )
    return cleaned


def _get_or_create_reply_setting(db: Session, workspace_id: uuid.UUID) -> ReplySetting:
    setting = db.scalar(select(ReplySetting).where(ReplySetting.workspace_id == workspace_id))
    if setting is None:
        setting = ReplySetting(
            workspace_id=workspace_id,
            comment_auto_reply=False,
            messenger_auto_reply=False,
            comment_reply_mode="auto_reply",
            messenger_reply_mode="auto_reply",
        )
        db.add(setting)
        db.commit()
        db.refresh(setting)
    return setting


def _serialize_provider_status(
    provider_key: str,
    cred: WorkspaceAICredential | None,
    active_provider: str | None,
) -> dict[str, Any]:
    """Return strictly safe provider metadata — NEVER raw or encrypted API keys."""
    has_key = bool(cred is not None and cred.encrypted_api_key)
    return {
        "provider": provider_key,
        "display_name": PROVIDER_DISPLAY_NAMES.get(provider_key, provider_key),
        "has_key": has_key,
        "key_last4": cred.key_last4 if has_key and cred is not None else None,
        "selected_model": cred.selected_model if cred is not None else None,
        "is_active": bool(active_provider and active_provider == provider_key),
        "last_tested_at": cred.last_tested_at.isoformat()
        if cred is not None and cred.last_tested_at
        else None,
        "last_test_status": cred.last_test_status if cred is not None else None,
        "last_test_error": cred.last_test_error if cred is not None else None,
    }


def _list_workspace_providers_payload(
    db: Session,
    workspace_id: uuid.UUID,
    active_provider: str | None,
) -> list[dict[str, Any]]:
    rows = db.scalars(
        select(WorkspaceAICredential).where(WorkspaceAICredential.workspace_id == workspace_id)
    ).all()
    by_provider = {row.provider: row for row in rows}
    return [
        _serialize_provider_status(p, by_provider.get(p), active_provider)
        for p in SUPPORTED_PROVIDERS
    ]


def _map_provider_error_to_http(exc: AIProviderError) -> HTTPException:
    if exc.category == "invalid_key":
        return HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=sanitize_error_text(str(exc)),
        )
    if exc.category == "rate_limit":
        return HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=sanitize_error_text(str(exc)),
        )
    if exc.category == "timeout":
        return HTTPException(
            status_code=status.HTTP_504_GATEWAY_TIMEOUT,
            detail=sanitize_error_text(str(exc)),
        )
    if exc.category in {"model_not_found", "invalid_request", "unknown_provider"}:
        return HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=sanitize_error_text(str(exc)),
        )
    return HTTPException(
        status_code=status.HTTP_502_BAD_GATEWAY,
        detail=sanitize_error_text(str(exc)),
    )


def _get_ai_profile_context(db: Session, workspace_id: uuid.UUID) -> str:
    row = db.scalar(
        select(KnowledgeItem).where(
            KnowledgeItem.workspace_id == workspace_id,
            KnowledgeItem.category == AI_PROFILE_CATEGORY,
        )
    )
    return (row.content or "").strip() if row is not None else ""


def _upsert_ai_profile_context(
    db: Session,
    workspace_id: uuid.UUID,
    content: str | None,
) -> None:
    cleaned = (content or "").strip()
    row = db.scalar(
        select(KnowledgeItem).where(
            KnowledgeItem.workspace_id == workspace_id,
            KnowledgeItem.category == AI_PROFILE_CATEGORY,
        )
    )
    if not cleaned:
        if row is not None:
            db.delete(row)
        return
    if row is None:
        db.add(
            KnowledgeItem(
                workspace_id=workspace_id,
                category=AI_PROFILE_CATEGORY,
                title=AI_PROFILE_TITLE,
                content=cleaned,
            )
        )
    else:
        row.content = cleaned


def _build_settings_response(
    db: Session,
    workspace_id: uuid.UUID,
    setting: ReplySetting,
) -> dict[str, Any]:
    providers = _list_workspace_providers_payload(db, workspace_id, setting.active_ai_provider)
    active_meta = next(
        (p for p in providers if p["provider"] == setting.active_ai_provider),
        None,
    )
    return {
        "active_ai_provider": setting.active_ai_provider,
        "selected_model": active_meta["selected_model"] if active_meta else None,
        "comment_reply_mode": setting.comment_reply_mode or "auto_reply",
        "messenger_reply_mode": setting.messenger_reply_mode or "auto_reply",
        "comment_ai_instruction": setting.comment_ai_instruction or "",
        "messenger_ai_instruction": setting.messenger_ai_instruction or "",
        "ai_profile_context": _get_ai_profile_context(db, workspace_id),
        "providers": providers,
    }


@router.get("/providers")
def list_ai_providers(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """List all supported AI providers and safe credential status for the current workspace."""
    setting = _get_or_create_reply_setting(db, current_user.workspace_id)
    return {
        "active_ai_provider": setting.active_ai_provider,
        "items": _list_workspace_providers_payload(
            db, current_user.workspace_id, setting.active_ai_provider
        ),
    }


@router.put("/providers/{provider}")
def upsert_ai_provider_credential(
    provider: str,
    payload: ProviderCredentialUpsert,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Save or update an encrypted AI provider API key and/or model for the current workspace."""
    provider_key = _normalize_provider(provider)
    validated_model = _validate_model_for_provider(provider_key, payload.selected_model)
    fields = payload.model_fields_set

    cred = db.scalar(
        select(WorkspaceAICredential).where(
            WorkspaceAICredential.workspace_id == current_user.workspace_id,
            WorkspaceAICredential.provider == provider_key,
        )
    )

    if cred is None and not payload.api_key:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="API key is required when configuring a provider for the first time.",
        )

    if cred is None:
        cred = WorkspaceAICredential(
            workspace_id=current_user.workspace_id,
            provider=provider_key,
        )
        db.add(cred)

    if "api_key" in fields and payload.api_key is not None:
        try:
            encrypted = encrypt_token(payload.api_key)
        except TokenEncryptionError as exc:
            logger.error("ai_key_encrypt_failed workspace=%s provider=%s", current_user.workspace_id, provider_key)
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="Server encryption is not properly configured.",
            ) from exc
        cred.encrypted_api_key = encrypted
        cred.key_last4 = payload.api_key[-4:] if len(payload.api_key) >= 4 else payload.api_key
        # Reset stale test results whenever the credential changes
        cred.last_tested_at = None
        cred.last_test_status = None
        cred.last_test_error = None

    if "selected_model" in fields:
        cred.selected_model = validated_model

    try:
        db.commit()
        db.refresh(cred)
    except SQLAlchemyError as exc:
        db.rollback()
        logger.exception("ai_credential_save_failed workspace=%s provider=%s", current_user.workspace_id, provider_key)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to save AI provider credential.",
        ) from exc

    setting = _get_or_create_reply_setting(db, current_user.workspace_id)
    logger.info("ai_credential_saved workspace=%s provider=%s has_model=%s", current_user.workspace_id, provider_key, bool(cred.selected_model))
    return _serialize_provider_status(provider_key, cred, setting.active_ai_provider)


@router.delete("/providers/{provider}")
def delete_ai_provider_credential(
    provider: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Delete a saved AI provider credential from the current workspace."""
    provider_key = _normalize_provider(provider)
    cred = db.scalar(
        select(WorkspaceAICredential).where(
            WorkspaceAICredential.workspace_id == current_user.workspace_id,
            WorkspaceAICredential.provider == provider_key,
        )
    )
    if cred is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"No saved credential found for provider '{provider_key}'.",
        )

    setting = _get_or_create_reply_setting(db, current_user.workspace_id)
    if setting.active_ai_provider == provider_key:
        setting.active_ai_provider = None

    try:
        db.delete(cred)
        db.commit()
    except SQLAlchemyError as exc:
        db.rollback()
        logger.exception("ai_credential_delete_failed workspace=%s provider=%s", current_user.workspace_id, provider_key)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to delete AI provider credential.",
        ) from exc

    logger.info("ai_credential_deleted workspace=%s provider=%s", current_user.workspace_id, provider_key)
    return {
        "deleted": True,
        "provider": provider_key,
        "active_ai_provider": setting.active_ai_provider,
    }


@router.get("/providers/{provider}/models")
async def list_ai_provider_models(
    provider: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Fetch normalized available models dynamically from the configured provider."""
    provider_key = _normalize_provider(provider)
    api_key: str | None = None

    if provider_key == "xkiro":
        # xKiro GET /v1/models is public; decrypt saved key if present
        cred = db.scalar(
            select(WorkspaceAICredential).where(
                WorkspaceAICredential.workspace_id == current_user.workspace_id,
                WorkspaceAICredential.provider == provider_key,
            )
        )
        if cred is not None and cred.encrypted_api_key:
            try:
                _, api_key = decrypt_workspace_api_key(db, current_user.workspace_id, provider_key)
            except AIProviderError:
                api_key = None
    else:
        try:
            _, api_key = decrypt_workspace_api_key(db, current_user.workspace_id, provider_key)
        except AIProviderError as exc:
            raise _map_provider_error_to_http(exc) from exc

    adapter = get_provider_adapter(provider_key)
    try:
        models = await adapter.list_models(api_key=api_key)
    except AIProviderError as exc:
        raise _map_provider_error_to_http(exc) from exc

    return {
        "provider": provider_key,
        "items": [
            {"id": m.id, "display_name": m.display_name, "provider": m.provider}
            for m in models
        ],
    }


@router.post("/providers/{provider}/test")
async def test_ai_provider_connection(
    provider: str,
    payload: ProviderTestRequest | None = None,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Test a saved AI provider credential without activating or changing the active provider."""
    provider_key = _normalize_provider(provider)
    try:
        cred, api_key = decrypt_workspace_api_key(db, current_user.workspace_id, provider_key)
    except AIProviderError as exc:
        raise _map_provider_error_to_http(exc) from exc

    requested_model = payload.model if payload and payload.model else cred.selected_model
    model_to_test = _validate_model_for_provider(provider_key, requested_model)

    adapter = get_provider_adapter(provider_key)
    result = await adapter.test_connection(api_key=api_key, model=model_to_test)

    now = datetime.now(timezone.utc)
    cred.last_tested_at = now
    cred.last_test_status = "ok" if result.ok else "failed"
    cred.last_test_error = None if result.ok else sanitize_error_text(result.message, secret=api_key)

    try:
        db.commit()
    except SQLAlchemyError as exc:
        db.rollback()
        logger.exception("ai_test_persist_failed workspace=%s provider=%s", current_user.workspace_id, provider_key)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to record connection test result.",
        ) from exc

    logger.info(
        "ai_connection_tested workspace=%s provider=%s ok=%s category=%s",
        current_user.workspace_id,
        provider_key,
        result.ok,
        result.error_category,
    )
    return {
        "ok": result.ok,
        "provider": provider_key,
        "model": result.model,
        "message": sanitize_error_text(result.message, secret=api_key),
        "latency_ms": result.latency_ms,
        "error_category": result.error_category,
        "last_tested_at": now.isoformat(),
        "last_test_status": cred.last_test_status,
    }


@router.get("/settings")
def get_ai_reply_settings(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Return workspace AI reply settings and safe provider metadata."""
    setting = _get_or_create_reply_setting(db, current_user.workspace_id)
    return _build_settings_response(db, current_user.workspace_id, setting)


@router.put("/settings")
def update_ai_reply_settings(
    payload: AISettingsUpdate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Update workspace AI provider activation, channel reply modes, and system instructions."""
    setting = _get_or_create_reply_setting(db, current_user.workspace_id)
    fields = payload.model_fields_set

    if "active_ai_provider" in fields:
        if payload.active_ai_provider is None or not payload.active_ai_provider.strip():
            setting.active_ai_provider = None
        else:
            provider_key = _normalize_provider(payload.active_ai_provider)
            cred = db.scalar(
                select(WorkspaceAICredential).where(
                    WorkspaceAICredential.workspace_id == current_user.workspace_id,
                    WorkspaceAICredential.provider == provider_key,
                )
            )
            if cred is None or not cred.encrypted_api_key:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=f"Save an API key for '{provider_key}' before activating it.",
                )
            setting.active_ai_provider = provider_key

    if "selected_model" in fields:
        target_provider = setting.active_ai_provider
        if not target_provider:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Select and activate an AI provider before setting a model.",
            )
        validated_model = _validate_model_for_provider(target_provider, payload.selected_model)
        cred = db.scalar(
            select(WorkspaceAICredential).where(
                WorkspaceAICredential.workspace_id == current_user.workspace_id,
                WorkspaceAICredential.provider == target_provider,
            )
        )
        if cred is None or not cred.encrypted_api_key:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"No saved credential found for provider '{target_provider}'.",
            )
        cred.selected_model = validated_model

    if "comment_reply_mode" in fields and payload.comment_reply_mode is not None:
        setting.comment_reply_mode = _validate_reply_mode(payload.comment_reply_mode)

    if "messenger_reply_mode" in fields and payload.messenger_reply_mode is not None:
        setting.messenger_reply_mode = _validate_reply_mode(payload.messenger_reply_mode)

    if "comment_ai_instruction" in fields:
        setting.comment_ai_instruction = (payload.comment_ai_instruction or "").strip() or None

    if "messenger_ai_instruction" in fields:
        setting.messenger_ai_instruction = (payload.messenger_ai_instruction or "").strip() or None

    if "ai_profile_context" in fields:
        _upsert_ai_profile_context(db, current_user.workspace_id, payload.ai_profile_context)

    try:
        db.commit()
        db.refresh(setting)
    except SQLAlchemyError as exc:
        db.rollback()
        logger.exception("ai_settings_update_failed workspace=%s", current_user.workspace_id)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to update AI reply settings.",
        ) from exc

    logger.info(
        "ai_settings_updated workspace=%s active=%s comment_mode=%s messenger_mode=%s",
        current_user.workspace_id,
        setting.active_ai_provider,
        setting.comment_reply_mode,
        setting.messenger_reply_mode,
    )
    return _build_settings_response(db, current_user.workspace_id, setting)


@router.post("/enhance-prompt")
async def enhance_ai_prompt(
    payload: PromptEnhanceRequest,
    current_user: User = Depends(get_current_user),
) -> dict[str, Any]:
    """Transform rough user notes into a polished, token-efficient system prompt using platform xKiro."""
    settings = get_settings()
    helper_key = settings.prompt_helper_api_key.strip()
    helper_provider = (settings.prompt_helper_provider or "xkiro").strip().lower()
    helper_model = (settings.prompt_helper_model or "qwen/qwen3-max:free").strip()

    if not helper_key:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Prompt enhancer service is not configured on the server yet.",
        )

    meta_system = PROMPT_ENHANCER_META_PROMPTS[payload.target]
    max_chars = (
        MAX_PROFILE_CONTEXT_CHARS
        if payload.target == "profile"
        else MAX_INSTRUCTION_CHARS
    )

    try:
        adapter = get_provider_adapter(helper_provider)
        generated = await adapter.generate_reply(
            api_key=helper_key,
            model=helper_model,
            user_message=f"User's rough notes:\n{payload.draft_text}",
            system_instruction=meta_system,
            max_output_tokens=1000,
            temperature=0.3,
        )
    except AIProviderError as exc:
        logger.warning(
            "ai_prompt_enhance_failed workspace=%s target=%s provider=%s category=%s",
            current_user.workspace_id,
            payload.target,
            helper_provider,
            exc.category,
        )
        raise _map_provider_error_to_http(exc) from exc

    enhanced = (generated.text or "").strip()
    if enhanced.startswith("```") and enhanced.endswith("```"):
        lines = enhanced.splitlines()
        if len(lines) >= 2:
            enhanced = "\n".join(lines[1:-1]).strip()
    if not enhanced:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Prompt enhancer returned an empty response. Please try again.",
        )

    logger.info(
        "ai_prompt_enhanced workspace=%s target=%s provider=%s model=%s out_len=%d",
        current_user.workspace_id,
        payload.target,
        generated.provider,
        generated.model,
        len(enhanced),
    )
    return {
        "target": payload.target,
        "enhanced_text": enhanced[:max_chars],
    }
