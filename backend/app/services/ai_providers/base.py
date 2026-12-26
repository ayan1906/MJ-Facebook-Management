from abc import ABC, abstractmethod
from dataclasses import dataclass, field
import re
from typing import Any
import uuid

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.encryption import TokenEncryptionError, decrypt_token
from app.models.ai_config import WorkspaceAICredential

SUPPORTED_PROVIDERS: tuple[str, ...] = ("gemini", "openrouter", "openai", "xkiro")

DEFAULT_TIMEOUT_SECONDS = 20.0
DEFAULT_MAX_OUTPUT_TOKENS = 300
HARD_MAX_OUTPUT_TOKENS = 1024
MAX_SYSTEM_INSTRUCTION_CHARS = 8000
MAX_USER_MESSAGE_CHARS = 4000
MAX_CONTEXT_MESSAGE_CHARS = 1500
MAX_CONTEXT_MESSAGES = 12
MAX_TOTAL_PROMPT_CHARS = 12000

_SECRET_PATTERNS = (
    re.compile(r"\bsk-[A-Za-z0-9_-]{8,}\b"),
    re.compile(r"\bAIza[A-Za-z0-9_-]{12,}\b"),
    re.compile(r"(?i)(bearer\s+)[A-Za-z0-9._~+/=-]{8,}"),
    re.compile(r"(?i)(x-goog-api-key|x-api-key|api[_-]?key)([:=]\s*)[^\s,'\";]{6,}"),
)


def sanitize_error_text(text: str, *, secret: str | None = None, max_len: int = 320) -> str:
    """Strip any API key or token-like fragment from upstream provider error messages."""
    cleaned = str(text or "").strip()
    if not cleaned:
        return "AI provider request failed."
    if secret and len(secret.strip()) >= 6:
        cleaned = cleaned.replace(secret.strip(), "[REDACTED]")
    cleaned = _SECRET_PATTERNS[0].sub("[REDACTED]", cleaned)
    cleaned = _SECRET_PATTERNS[1].sub("[REDACTED]", cleaned)
    cleaned = _SECRET_PATTERNS[2].sub(r"\1[REDACTED]", cleaned)
    cleaned = _SECRET_PATTERNS[3].sub(r"\1\2[REDACTED]", cleaned)
    cleaned = " ".join(cleaned.split())
    return cleaned[:max_len]


class AIProviderError(RuntimeError):
    """Safe, sanitized error raised by AI provider adapters (never exposes keys or prompts)."""

    def __init__(
        self,
        message: str,
        *,
        provider: str,
        category: str = "provider_error",
        status_code: int | None = None,
        secret: str | None = None,
    ):
        safe_msg = sanitize_error_text(message, secret=secret)
        super().__init__(safe_msg)
        self.provider = provider
        self.category = category
        self.status_code = status_code


@dataclass(frozen=True, slots=True)
class AIModelInfo:
    """Normalized model metadata returned by list_models()."""

    id: str
    display_name: str
    provider: str


@dataclass(frozen=True, slots=True)
class AIGeneratedReply:
    """Normalized generation result returned by generate_reply()."""

    text: str
    provider: str
    model: str
    usage: dict[str, int] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class AIConnectionTestResult:
    """Normalized connection test result returned by test_connection()."""

    ok: bool
    provider: str
    model: str | None = None
    message: str = ""
    latency_ms: int = 0
    error_category: str | None = None


def bound_system_instruction(instruction: str | None) -> str:
    """Normalize and cap system instruction length safely."""
    text = (instruction or "").strip()
    if len(text) > MAX_SYSTEM_INSTRUCTION_CHARS:
        return text[:MAX_SYSTEM_INSTRUCTION_CHARS]
    return text


def bound_prompt_messages(
    user_message: str,
    context_messages: list[dict[str, str]] | None = None,
) -> list[dict[str, str]]:
    """Return bounded, normalized chat messages [{role: 'user'|'assistant', content: str}]."""
    cleaned_user = (user_message or "").strip()[:MAX_USER_MESSAGE_CHARS]
    if not cleaned_user:
        raise AIProviderError(
            "Incoming message text is empty.",
            provider="base",
            category="invalid_request",
        )

    turns: list[dict[str, str]] = []
    budget_remaining = max(0, MAX_TOTAL_PROMPT_CHARS - len(cleaned_user))
    for item in (context_messages or [])[-MAX_CONTEXT_MESSAGES:]:
        if not isinstance(item, dict):
            continue
        role = str(item.get("role") or "").strip().lower()
        if role not in {"user", "assistant"}:
            continue
        content = str(item.get("content") or "").strip()[:MAX_CONTEXT_MESSAGE_CHARS]
        if not content:
            continue
        if len(content) > budget_remaining:
            break
        turns.append({"role": role, "content": content})
        budget_remaining -= len(content)

    turns.append({"role": "user", "content": cleaned_user})
    return turns


def clamp_max_tokens(value: int | None) -> int:
    if value is None:
        return DEFAULT_MAX_OUTPUT_TOKENS
    return max(1, min(HARD_MAX_OUTPUT_TOKENS, int(value)))


def classify_http_error(
    status_code: int,
    raw_message: str,
    *,
    provider: str,
    secret: str | None = None,
) -> AIProviderError:
    """Map HTTP status codes into normalized, sanitized AIProviderError categories."""
    msg_lower = (raw_message or "").lower()
    if status_code in {401, 403}:
        return AIProviderError(
            raw_message or "Invalid or unauthorized API key.",
            provider=provider,
            category="invalid_key",
            status_code=status_code,
            secret=secret,
        )
    if status_code == 429:
        return AIProviderError(
            raw_message or "Rate limit exceeded by AI provider.",
            provider=provider,
            category="rate_limit",
            status_code=status_code,
            secret=secret,
        )
    if status_code == 404 or ("model" in msg_lower and ("not found" in msg_lower or "does not exist" in msg_lower)):
        return AIProviderError(
            raw_message or "Requested AI model was not found.",
            provider=provider,
            category="model_not_found",
            status_code=status_code,
            secret=secret,
        )
    if status_code == 400:
        if "api key" in msg_lower and ("invalid" in msg_lower or "not valid" in msg_lower):
            return AIProviderError(
                raw_message or "Invalid API key.",
                provider=provider,
                category="invalid_key",
                status_code=status_code,
                secret=secret,
            )
        return AIProviderError(
            raw_message or "Invalid request sent to AI provider.",
            provider=provider,
            category="invalid_request",
            status_code=status_code,
            secret=secret,
        )
    return AIProviderError(
        raw_message or f"AI provider returned HTTP {status_code}.",
        provider=provider,
        category="provider_error",
        status_code=status_code,
        secret=secret,
    )


def decrypt_workspace_api_key(
    db: Session,
    workspace_id: uuid.UUID,
    provider: str,
) -> tuple[WorkspaceAICredential, str]:
    """Load and decrypt a workspace's stored AI API key strictly scoped by workspace_id."""
    provider_key = (provider or "").strip().lower()
    if provider_key not in SUPPORTED_PROVIDERS:
        raise AIProviderError(
            f"Unsupported AI provider '{provider_key}'.",
            provider=provider_key or "unknown",
            category="unknown_provider",
        )
    cred = db.scalar(
        select(WorkspaceAICredential).where(
            WorkspaceAICredential.workspace_id == workspace_id,
            WorkspaceAICredential.provider == provider_key,
        )
    )
    if cred is None or not cred.encrypted_api_key:
        raise AIProviderError(
            f"No API key configured for provider '{provider_key}' in this workspace.",
            provider=provider_key,
            category="invalid_key",
        )
    try:
        api_key = decrypt_token(cred.encrypted_api_key)
    except TokenEncryptionError as exc:
        raise AIProviderError(
            "Stored AI API key could not be decrypted.",
            provider=provider_key,
            category="invalid_key",
        ) from exc
    return cred, api_key


class BaseAIProviderAdapter(ABC):
    """Shared async interface for all supported AI providers."""

    provider_key: str
    display_name: str
    base_url: str

    def __init__(
        self,
        *,
        timeout_seconds: float = DEFAULT_TIMEOUT_SECONDS,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.timeout_seconds = float(timeout_seconds)
        self._transport = transport

    def _create_client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(
            timeout=self.timeout_seconds,
            transport=self._transport,
        )

    @abstractmethod
    async def list_models(self, api_key: str | None = None) -> list[AIModelInfo]:
        """Retrieve available models dynamically from the provider."""

    @abstractmethod
    async def generate_reply(
        self,
        *,
        api_key: str,
        model: str,
        user_message: str,
        system_instruction: str | None = None,
        context_messages: list[dict[str, str]] | None = None,
        max_output_tokens: int = DEFAULT_MAX_OUTPUT_TOKENS,
        temperature: float = 0.4,
    ) -> AIGeneratedReply:
        """Generate a normalized text reply using the selected provider and model."""

    @abstractmethod
    async def test_connection(
        self,
        *,
        api_key: str,
        model: str | None = None,
    ) -> AIConnectionTestResult:
        """Verify credentials (and optionally a model) without leaking secrets."""

    def _extract_error_message(self, data: Any, fallback: str) -> str:
        if isinstance(data, dict):
            err = data.get("error")
            if isinstance(err, dict) and err.get("message"):
                return str(err["message"])
            if isinstance(err, str) and err.strip():
                return err.strip()
            if data.get("message"):
                return str(data["message"])
        return fallback
