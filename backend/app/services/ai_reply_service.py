import asyncio
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
import logging
from typing import Any
import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.encryption import TokenEncryptionError, decrypt_token
from app.models.ai_config import WorkspaceAICredential
from app.models.comment import Comment
from app.models.messenger import MessengerMessage
from app.models.reply_setting import ReplySetting
from app.services.ai_providers import (
    AIProviderError,
    SUPPORTED_PROVIDERS,
    get_provider_adapter,
    sanitize_error_text,
)

logger = logging.getLogger(__name__)

ALLOWED_REPLY_MODES: tuple[str, ...] = ("ai_reply", "auto_reply", "manual")
ALLOWED_CHANNELS: tuple[str, ...] = ("comment", "messenger")

MAX_AI_REPLY_CHARS = 2000
DEFAULT_COMMENT_MAX_OUTPUT_TOKENS = 1000
DEFAULT_MESSENGER_MAX_OUTPUT_TOKENS = 1000
MESSENGER_CONTEXT_LIMIT = 12


def build_default_system_prompt(
    *,
    channel: str,
    page_name: str,
    page_category: str | None = None,
    custom_instruction: str | None = None,
) -> str:
    """Build a multi-page aware default system prompt combined with custom workspace instructions."""
    clean_name = " ".join((page_name or "").split()).strip()[:120]
    clean_cat = " ".join((page_category or "").split()).strip()[:80]
    cat_suffix = f" ({clean_cat})" if clean_cat else ""

    channel_label = "Facebook post comments" if channel == "comment" else "Facebook Messenger"
    length_guidance = (
        "Keep replies short and natural (1-2 casual sentences) like a real admin replying to a comment."
        if channel == "comment"
        else "Keep replies short, natural, and clear (1-3 sentences). Use the previous conversation messages to stay in context and never repeat yourself."
    )

    base = (
        f'You are a real, friendly human admin managing the Facebook Page "{clean_name}"{cat_suffix}. '
        f'Reply in {channel_label} strictly on behalf of "{clean_name}" — '
        "never confuse it with any other Page, never mention being an AI or a page management system, "
        f"and never invent unstated prices, stock, or policies. {length_guidance}"
    )
    custom = (custom_instruction or "").strip()
    if not custom:
        return base
    return f"{base}\n\nAdditional Page instructions:\n{custom}"[:4000]


@dataclass(frozen=True, slots=True)
class AIReplyResult:
    """Safe, normalized result returned by the AI reply orchestration service."""

    ok: bool
    text: str | None = None
    provider: str | None = None
    model: str | None = None
    error_category: str | None = None
    error_message: str | None = None
    usage: dict[str, int] = field(default_factory=dict)


def resolve_reply_mode(
    override_mode: str | None,
    workspace_default_mode: str | None,
) -> str:
    """Resolve effective reply mode with strict priority.

    Priority:
    1. Per-item reply_mode_override (if valid)
    2. Workspace channel default mode (if valid)
    3. Existing default behavior ('auto_reply')
    """
    override = (override_mode or "").strip().lower()
    if override in ALLOWED_REPLY_MODES:
        return override

    default = (workspace_default_mode or "").strip().lower()
    if default in ALLOWED_REPLY_MODES:
        return default

    return "auto_reply"


def build_comment_context(
    comment: Comment,
    *,
    post_text: str | None = None,
    parent_comment_text: str | None = None,
) -> list[dict[str, str]]:
    """Build bounded post-aware context for a natural, non-generic Facebook comment reply."""
    sections: list[str] = []
    caption = (post_text or comment.post_title or "").strip()
    if caption:
        sections.append(f"Facebook post caption:\n{caption[:1000]}")
    else:
        sections.append(
            "Facebook post caption: (not available — respond only to the comment without inventing post details)"
        )

    parent_text = (parent_comment_text or "").strip()
    if parent_text:
        sections.append(f"Parent comment being replied to:\n{parent_text[:350]}")

    customer_name = (comment.customer_name or "").strip()
    if customer_name and customer_name.lower() != "facebook user":
        sections.append(f"Commenter name: {customer_name[:80]}")

    sections.append(
        "Context guidance: Reply directly to what the user said in relation to this exact post. "
        "Keep it natural, warm, and human like a real Page admin in the same language as the commenter "
        "(Bangla, Banglish, or English). Avoid robotic or generic AI phrases. "
        "Never invent prices, specs, or promises not stated in the post caption."
    )
    return [{"role": "user", "content": "\n\n".join(sections)[:1500]}]


def build_messenger_context(
    db: Session,
    conversation_id: uuid.UUID,
    *,
    workspace_id: uuid.UUID,
    exclude_message_id: uuid.UUID | None = None,
    limit: int = MESSENGER_CONTEXT_LIMIT,
) -> list[dict[str, str]]:
    """Build bounded chronological conversation context strictly scoped by workspace."""
    query = select(MessengerMessage).where(
        MessengerMessage.workspace_id == workspace_id,
        MessengerMessage.conversation_id == conversation_id,
        MessengerMessage.delivery_status != "failed",
    )
    if exclude_message_id is not None:
        query = query.where(MessengerMessage.id != exclude_message_id)

    rows = db.scalars(
        query.order_by(MessengerMessage.event_timestamp.desc(), MessengerMessage.created_at.desc())
        .limit(max(1, min(12, limit)))
    ).all()

    turns: list[dict[str, str]] = []
    for row in reversed(rows):
        body = (row.body or "").strip()
        if not body:
            continue
        role = "user" if row.sender_type == "customer" else "assistant"
        turns.append({"role": role, "content": body[:1500]})
    return turns


def validate_generated_reply(raw_text: str | None) -> tuple[str | None, str | None]:
    """Validate and normalize AI-generated reply text before sending to Meta."""
    if not isinstance(raw_text, str):
        return None, "invalid_response"
    cleaned = raw_text.replace("\x00", "").strip()
    if not cleaned:
        return None, "empty_response"
    if len(cleaned) > MAX_AI_REPLY_CHARS:
        # Trim cleanly to a word boundary within Meta's safe length limit
        trimmed = cleaned[:MAX_AI_REPLY_CHARS].rsplit(" ", 1)[0].strip()
        cleaned = trimmed or cleaned[:MAX_AI_REPLY_CHARS]
    return cleaned, None


def _run_async(coro: Any) -> Any:
    """Execute an async provider call safely from synchronous automation workers."""
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(coro)

    with ThreadPoolExecutor(max_workers=1) as pool:
        return pool.submit(asyncio.run, coro).result()


def generate_ai_reply_for_channel(
    db: Session,
    *,
    workspace_id: uuid.UUID,
    channel: str,
    user_message: str,
    reply_setting: ReplySetting | None = None,
    context_messages: list[dict[str, str]] | None = None,
    max_output_tokens: int | None = None,
    page_name: str | None = None,
    page_category: str | None = None,
) -> AIReplyResult:
    """Generate a workspace-scoped AI reply for a Comment or Messenger event.

    Guarantees:
    - Never uses global/shared API keys.
    - Never silently falls back to another provider or default model.
    - Never logs API keys, system instructions, or full message content.
    - Returns sanitized failure metadata on any configuration or provider error.
    """
    channel_key = (channel or "").strip().lower()
    if channel_key not in ALLOWED_CHANNELS:
        return AIReplyResult(
            ok=False,
            error_category="invalid_channel",
            error_message="Unsupported channel for AI reply generation.",
        )

    cleaned_input = (user_message or "").strip()
    if not cleaned_input:
        return AIReplyResult(
            ok=False,
            error_category="invalid_request",
            error_message="Incoming message text is empty.",
        )

    setting = reply_setting or db.scalar(
        select(ReplySetting).where(ReplySetting.workspace_id == workspace_id)
    )
    if setting is None:
        return AIReplyResult(
            ok=False,
            error_category="missing_settings",
            error_message="Workspace AI reply settings are not configured.",
        )

    provider_key = (setting.active_ai_provider or "").strip().lower()
    if not provider_key or provider_key not in SUPPORTED_PROVIDERS:
        logger.warning(
            "ai_reply_skipped_config workspace=%s channel=%s reason=missing_provider",
            workspace_id,
            channel_key,
        )
        return AIReplyResult(
            ok=False,
            provider=provider_key or None,
            error_category="missing_provider",
            error_message="No active AI provider is configured for this workspace.",
        )

    cred = db.scalar(
        select(WorkspaceAICredential).where(
            WorkspaceAICredential.workspace_id == workspace_id,
            WorkspaceAICredential.provider == provider_key,
        )
    )
    if cred is None or not cred.encrypted_api_key:
        logger.warning(
            "ai_reply_skipped_config workspace=%s channel=%s provider=%s reason=missing_credential",
            workspace_id,
            channel_key,
            provider_key,
        )
        return AIReplyResult(
            ok=False,
            provider=provider_key,
            error_category="missing_credential",
            error_message=f"No API key is saved for provider '{provider_key}' in this workspace.",
        )

    model_id = (cred.selected_model or "").strip()
    if not model_id:
        logger.warning(
            "ai_reply_skipped_config workspace=%s channel=%s provider=%s reason=missing_model",
            workspace_id,
            channel_key,
            provider_key,
        )
        return AIReplyResult(
            ok=False,
            provider=provider_key,
            error_category="missing_model",
            error_message=f"No AI model is selected for provider '{provider_key}'.",
        )

    try:
        api_key = decrypt_token(cred.encrypted_api_key)
    except TokenEncryptionError:
        logger.error(
            "ai_reply_decrypt_failed workspace=%s channel=%s provider=%s",
            workspace_id,
            channel_key,
            provider_key,
        )
        return AIReplyResult(
            ok=False,
            provider=provider_key,
            model=model_id,
            error_category="invalid_key",
            error_message="Stored AI API key could not be decrypted.",
        )

    custom_instruction = (
        setting.comment_ai_instruction
        if channel_key == "comment"
        else setting.messenger_ai_instruction
    )
    instruction = (
        build_default_system_prompt(
            channel=channel_key,
            page_name=page_name,
            page_category=page_category,
            custom_instruction=custom_instruction,
        )
        if page_name and page_name.strip()
        else custom_instruction
    )
    token_limit = (
        max_output_tokens
        if max_output_tokens is not None
        else (
            DEFAULT_COMMENT_MAX_OUTPUT_TOKENS
            if channel_key == "comment"
            else DEFAULT_MESSENGER_MAX_OUTPUT_TOKENS
        )
    )

    try:
        adapter = get_provider_adapter(provider_key)
        generated = _run_async(
            adapter.generate_reply(
                api_key=api_key,
                model=model_id,
                user_message=cleaned_input,
                system_instruction=instruction,
                context_messages=context_messages,
                max_output_tokens=token_limit,
            )
        )
    except AIProviderError as exc:
        safe_msg = sanitize_error_text(str(exc), secret=api_key)
        logger.warning(
            "ai_reply_failed workspace=%s channel=%s provider=%s model=%s category=%s",
            workspace_id,
            channel_key,
            provider_key,
            model_id,
            exc.category,
        )
        return AIReplyResult(
            ok=False,
            provider=provider_key,
            model=model_id,
            error_category=exc.category or "provider_error",
            error_message=safe_msg,
        )
    except Exception:
        logger.warning(
            "ai_reply_failed workspace=%s channel=%s provider=%s model=%s category=provider_error",
            workspace_id,
            channel_key,
            provider_key,
            model_id,
        )
        return AIReplyResult(
            ok=False,
            provider=provider_key,
            model=model_id,
            error_category="provider_error",
            error_message="Unexpected error while generating AI reply.",
        )

    validated_text, validation_err = validate_generated_reply(generated.text)
    if validation_err or not validated_text:
        logger.warning(
            "ai_reply_invalid_output workspace=%s channel=%s provider=%s model=%s category=%s",
            workspace_id,
            channel_key,
            provider_key,
            model_id,
            validation_err or "empty_response",
        )
        return AIReplyResult(
            ok=False,
            provider=provider_key,
            model=model_id,
            error_category=validation_err or "empty_response",
            error_message="AI provider returned an empty or invalid response.",
        )

    # Reject accidental key echo from a misbehaving upstream provider
    if api_key and len(api_key) >= 6 and api_key in validated_text:
        logger.warning(
            "ai_reply_blocked_secret_echo workspace=%s channel=%s provider=%s model=%s",
            workspace_id,
            channel_key,
            provider_key,
            model_id,
        )
        return AIReplyResult(
            ok=False,
            provider=provider_key,
            model=model_id,
            error_category="invalid_response",
            error_message="AI response failed safety validation.",
        )

    logger.info(
        "ai_reply_generated workspace=%s channel=%s provider=%s model=%s reply_len=%d",
        workspace_id,
        channel_key,
        generated.provider,
        generated.model,
        len(validated_text),
    )
    return AIReplyResult(
        ok=True,
        text=validated_text,
        provider=generated.provider,
        model=generated.model,
        usage=dict(generated.usage or {}),
    )
