import time
from typing import Any

import httpx

from app.services.ai_providers.base import (
    AIConnectionTestResult,
    AIGeneratedReply,
    AIModelInfo,
    AIProviderError,
    BaseAIProviderAdapter,
    DEFAULT_MAX_OUTPUT_TOKENS,
    DEFAULT_TIMEOUT_SECONDS,
    bound_prompt_messages,
    bound_system_instruction,
    clamp_max_tokens,
    classify_http_error,
)


class OpenAICompatibleAdapter(BaseAIProviderAdapter):
    """Shared async adapter for OpenAI, OpenRouter, and xKiro Chat Completions APIs."""

    def __init__(
        self,
        *,
        provider_key: str,
        display_name: str,
        base_url: str,
        require_key_for_models: bool = True,
        require_vendor_prefix: bool = False,
        extra_headers: dict[str, str] | None = None,
        timeout_seconds: float = DEFAULT_TIMEOUT_SECONDS,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        super().__init__(timeout_seconds=timeout_seconds, transport=transport)
        self.provider_key = provider_key
        self.display_name = display_name
        self.base_url = base_url.rstrip("/")
        self.require_key_for_models = require_key_for_models
        self.require_vendor_prefix = require_vendor_prefix
        self.extra_headers = dict(extra_headers or {})

    def _build_headers(self, api_key: str | None, *, include_auth: bool = True) -> dict[str, str]:
        headers = {"Content-Type": "application/json", **self.extra_headers}
        if include_auth:
            cleaned_key = (api_key or "").strip()
            if not cleaned_key:
                raise AIProviderError(
                    f"API key is required for {self.display_name}.",
                    provider=self.provider_key,
                    category="invalid_key",
                )
            headers["Authorization"] = f"Bearer {cleaned_key}"
        return headers

    def _validate_model(self, model: str) -> str:
        cleaned = (model or "").strip()
        if not cleaned:
            raise AIProviderError(
                f"Model ID is required for {self.display_name}.",
                provider=self.provider_key,
                category="model_not_found",
            )
        if self.require_vendor_prefix and "/" not in cleaned:
            raise AIProviderError(
                f"{self.display_name} model IDs must include a vendor prefix (e.g. 'vendor/model').",
                provider=self.provider_key,
                category="model_not_found",
            )
        return cleaned

    def _parse_json_safe(self, resp: httpx.Response, *, secret: str | None) -> Any:
        try:
            return resp.json()
        except ValueError as exc:
            if resp.status_code >= 400:
                raise classify_http_error(
                    resp.status_code,
                    f"{self.display_name} returned HTTP {resp.status_code}.",
                    provider=self.provider_key,
                    secret=secret,
                ) from exc
            raise AIProviderError(
                f"{self.display_name} returned malformed JSON.",
                provider=self.provider_key,
                category="malformed_response",
                status_code=resp.status_code,
                secret=secret,
            ) from exc

    async def list_models(self, api_key: str | None = None) -> list[AIModelInfo]:
        include_auth = self.require_key_for_models or bool((api_key or "").strip())
        headers = self._build_headers(api_key, include_auth=include_auth)
        url = f"{self.base_url}/models"
        try:
            async with self._create_client() as client:
                resp = await client.get(url, headers=headers)
        except httpx.TimeoutException as exc:
            raise AIProviderError(
                f"{self.display_name} model request timed out.",
                provider=self.provider_key,
                category="timeout",
                secret=api_key,
            ) from exc
        except httpx.HTTPError as exc:
            raise AIProviderError(
                f"Unable to reach {self.display_name} API.",
                provider=self.provider_key,
                category="provider_error",
                secret=api_key,
            ) from exc

        data = self._parse_json_safe(resp, secret=api_key)
        if resp.status_code >= 400:
            err_msg = self._extract_error_message(data, f"{self.display_name} returned HTTP {resp.status_code}.")
            raise classify_http_error(
                resp.status_code,
                err_msg,
                provider=self.provider_key,
                secret=api_key,
            )

        raw_list = data.get("data") if isinstance(data, dict) else None
        if not isinstance(raw_list, list):
            raise AIProviderError(
                f"{self.display_name} returned an unexpected models payload.",
                provider=self.provider_key,
                category="malformed_response",
                secret=api_key,
            )

        models: list[AIModelInfo] = []
        for item in raw_list:
            if not isinstance(item, dict):
                continue
            mid = str(item.get("id") or "").strip()
            if not mid:
                continue
            label = str(item.get("name") or mid).strip()
            models.append(AIModelInfo(id=mid, display_name=label, provider=self.provider_key))
        models.sort(key=lambda m: m.id.lower())
        return models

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
        cleaned_model = self._validate_model(model)
        headers = self._build_headers(api_key, include_auth=True)
        sys_text = bound_system_instruction(system_instruction)
        turns = bound_prompt_messages(user_message, context_messages)

        messages: list[dict[str, str]] = []
        if sys_text:
            messages.append({"role": "system", "content": sys_text})
        messages.extend(turns)

        payload = {
            "model": cleaned_model,
            "messages": messages,
            "max_tokens": clamp_max_tokens(max_output_tokens),
            "temperature": max(0.0, min(2.0, float(temperature))),
        }

        url = f"{self.base_url}/chat/completions"
        try:
            async with self._create_client() as client:
                resp = await client.post(url, headers=headers, json=payload)
        except httpx.TimeoutException as exc:
            raise AIProviderError(
                f"{self.display_name} request timed out.",
                provider=self.provider_key,
                category="timeout",
                secret=api_key,
            ) from exc
        except httpx.HTTPError as exc:
            raise AIProviderError(
                f"Network error while contacting {self.display_name}.",
                provider=self.provider_key,
                category="provider_error",
                secret=api_key,
            ) from exc

        data = self._parse_json_safe(resp, secret=api_key)
        if resp.status_code >= 400 or (isinstance(data, dict) and "error" in data):
            err_msg = self._extract_error_message(data, f"{self.display_name} returned HTTP {resp.status_code}.")
            raise classify_http_error(
                resp.status_code,
                err_msg,
                provider=self.provider_key,
                secret=api_key,
            )

        choices = data.get("choices") if isinstance(data, dict) else None
        if not isinstance(choices, list) or not choices:
            raise AIProviderError(
                f"{self.display_name} returned no choices.",
                provider=self.provider_key,
                category="empty_response",
                secret=api_key,
            )

        first = choices[0] if isinstance(choices[0], dict) else {}
        message_obj = first.get("message") if isinstance(first.get("message"), dict) else {}
        raw_content = message_obj.get("content")
        if isinstance(raw_content, list):
            parts = [
                str(p.get("text") or "")
                for p in raw_content
                if isinstance(p, dict) and p.get("text")
            ]
            text = "".join(parts).strip()
        else:
            text = str(raw_content or "").strip()

        if not text:
            raise AIProviderError(
                f"{self.display_name} returned an empty reply.",
                provider=self.provider_key,
                category="empty_response",
                secret=api_key,
            )

        usage_raw = data.get("usage") if isinstance(data.get("usage"), dict) else {}
        usage: dict[str, int] = {}
        for key in ("prompt_tokens", "completion_tokens", "total_tokens"):
            val = usage_raw.get(key)
            if isinstance(val, int) and val >= 0:
                usage[key] = val
        details = usage_raw.get("prompt_tokens_details")
        if isinstance(details, dict) and isinstance(details.get("cached_tokens"), int):
            usage["cached_tokens"] = details["cached_tokens"]

        return AIGeneratedReply(
            text=text,
            provider=self.provider_key,
            model=str(data.get("model") or cleaned_model),
            usage=usage,
        )

    async def test_connection(
        self,
        *,
        api_key: str,
        model: str | None = None,
    ) -> AIConnectionTestResult:
        started = time.monotonic()
        try:
            if model and model.strip():
                res = await self.generate_reply(
                    api_key=api_key,
                    model=model.strip(),
                    user_message="Reply with OK.",
                    max_output_tokens=16,
                    temperature=0.0,
                )
                return AIConnectionTestResult(
                    ok=True,
                    provider=self.provider_key,
                    model=res.model,
                    message=f"Connected to {self.display_name} successfully.",
                    latency_ms=int((time.monotonic() - started) * 1000),
                )
            models = await self.list_models(api_key=api_key)
            return AIConnectionTestResult(
                ok=True,
                provider=self.provider_key,
                model=models[0].id if models else None,
                message=f"Connected to {self.display_name} ({len(models)} models available).",
                latency_ms=int((time.monotonic() - started) * 1000),
            )
        except AIProviderError as exc:
            return AIConnectionTestResult(
                ok=False,
                provider=self.provider_key,
                model=model,
                message=str(exc),
                latency_ms=int((time.monotonic() - started) * 1000),
                error_category=exc.category,
            )


def create_openai_adapter(
    *,
    timeout_seconds: float = DEFAULT_TIMEOUT_SECONDS,
    transport: httpx.AsyncBaseTransport | None = None,
) -> OpenAICompatibleAdapter:
    """Official OpenAI Chat Completions API adapter."""
    return OpenAICompatibleAdapter(
        provider_key="openai",
        display_name="OpenAI",
        base_url="https://api.openai.com/v1",
        require_key_for_models=True,
        require_vendor_prefix=False,
        timeout_seconds=timeout_seconds,
        transport=transport,
    )


def create_openrouter_adapter(
    *,
    timeout_seconds: float = DEFAULT_TIMEOUT_SECONDS,
    transport: httpx.AsyncBaseTransport | None = None,
) -> OpenAICompatibleAdapter:
    """Official OpenRouter OpenAI-compatible API adapter."""
    return OpenAICompatibleAdapter(
        provider_key="openrouter",
        display_name="OpenRouter",
        base_url="https://openrouter.ai/api/v1",
        require_key_for_models=True,
        require_vendor_prefix=False,
        extra_headers={"X-Title": "MJ Management"},
        timeout_seconds=timeout_seconds,
        transport=transport,
    )


def create_xkiro_adapter(
    *,
    timeout_seconds: float = DEFAULT_TIMEOUT_SECONDS,
    transport: httpx.AsyncBaseTransport | None = None,
) -> OpenAICompatibleAdapter:
    """Verified xKiro OpenAI-compatible API adapter (https://api.xkiro.com/v1).

    Note: xKiro requires vendor-prefixed model IDs (e.g. 'vendor/model').
    Bare model names return HTTP 404. Public GET /v1/models requires no API key.
    """
    return OpenAICompatibleAdapter(
        provider_key="xkiro",
        display_name="xKiro",
        base_url="https://api.xkiro.com/v1",
        require_key_for_models=False,
        require_vendor_prefix=True,
        timeout_seconds=timeout_seconds,
        transport=transport,
    )
