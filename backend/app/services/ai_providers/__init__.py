import httpx

from app.services.ai_providers.base import (
    AIConnectionTestResult,
    AIGeneratedReply,
    AIModelInfo,
    AIProviderError,
    BaseAIProviderAdapter,
    DEFAULT_TIMEOUT_SECONDS,
    SUPPORTED_PROVIDERS,
    decrypt_workspace_api_key,
    sanitize_error_text,
)
from app.services.ai_providers.gemini import GeminiAdapter
from app.services.ai_providers.openai_compat import (
    OpenAICompatibleAdapter,
    create_openai_adapter,
    create_openrouter_adapter,
    create_xkiro_adapter,
)


def get_provider_adapter(
    provider_key: str,
    *,
    timeout_seconds: float = DEFAULT_TIMEOUT_SECONDS,
    transport: httpx.AsyncBaseTransport | None = None,
) -> BaseAIProviderAdapter:
    """Factory returning the requested AI provider adapter (never silently falls back)."""
    key = (provider_key or "").strip().lower()
    if key == "gemini":
        return GeminiAdapter(timeout_seconds=timeout_seconds, transport=transport)
    if key == "openai":
        return create_openai_adapter(timeout_seconds=timeout_seconds, transport=transport)
    if key == "openrouter":
        return create_openrouter_adapter(timeout_seconds=timeout_seconds, transport=transport)
    if key == "xkiro":
        return create_xkiro_adapter(timeout_seconds=timeout_seconds, transport=transport)
    raise AIProviderError(
        f"Unsupported AI provider '{key}'. Supported providers: {', '.join(SUPPORTED_PROVIDERS)}.",
        provider=key or "unknown",
        category="unknown_provider",
    )


__all__ = [
    "AIConnectionTestResult",
    "AIGeneratedReply",
    "AIModelInfo",
    "AIProviderError",
    "BaseAIProviderAdapter",
    "GeminiAdapter",
    "OpenAICompatibleAdapter",
    "SUPPORTED_PROVIDERS",
    "decrypt_workspace_api_key",
    "get_provider_adapter",
    "sanitize_error_text",
]
