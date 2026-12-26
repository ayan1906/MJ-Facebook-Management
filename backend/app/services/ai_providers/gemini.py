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

GEMINI_API_BASE_URL = "https://generativelanguage.googleapis.com/v1beta"


class GeminiAdapter(BaseAIProviderAdapter):
    """Native Google Gemini REST API adapter (uses x-goog-api-key header only)."""

    provider_key = "gemini"
    display_name = "Google Gemini"
    base_url = GEMINI_API_BASE_URL

    def __init__(
        self,
        *,
        timeout_seconds: float = DEFAULT_TIMEOUT_SECONDS,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        super().__init__(timeout_seconds=timeout_seconds, transport=transport)

    def _build_headers(self, api_key: str | None) -> dict[str, str]:
        cleaned_key = (api_key or "").strip()
        if not cleaned_key:
            raise AIProviderError(
                "API key is required for Google Gemini.",
                provider=self.provider_key,
                category="invalid_key",
            )
        return {
            "Content-Type": "application/json",
            "x-goog-api-key": cleaned_key,
        }

    def _normalize_model_id(self, model: str) -> str:
        cleaned = (model or "").strip()
        if cleaned.startswith("models/"):
            cleaned = cleaned.split("/", 1)[1].strip()
        if not cleaned:
            raise AIProviderError(
                "Model ID is required for Google Gemini.",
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
                    f"Google Gemini returned HTTP {resp.status_code}.",
                    provider=self.provider_key,
                    secret=secret,
                ) from exc
            raise AIProviderError(
                "Google Gemini returned malformed JSON.",
                provider=self.provider_key,
                category="malformed_response",
                status_code=resp.status_code,
                secret=secret,
            ) from exc

    async def list_models(self, api_key: str | None = None) -> list[AIModelInfo]:
        headers = self._build_headers(api_key)
        url = f"{self.base_url}/models"
        try:
            async with self._create_client() as client:
                resp = await client.get(url, headers=headers)
        except httpx.TimeoutException as exc:
            raise AIProviderError(
                "Google Gemini model request timed out.",
                provider=self.provider_key,
                category="timeout",
                secret=api_key,
            ) from exc
        except httpx.HTTPError as exc:
            raise AIProviderError(
                "Unable to reach Google Gemini API.",
                provider=self.provider_key,
                category="provider_error",
                secret=api_key,
            ) from exc

        data = self._parse_json_safe(resp, secret=api_key)
        if resp.status_code >= 400 or (isinstance(data, dict) and "error" in data):
            err_msg = self._extract_error_message(data, f"Google Gemini returned HTTP {resp.status_code}.")
            raise classify_http_error(
                resp.status_code,
                err_msg,
                provider=self.provider_key,
                secret=api_key,
            )

        raw_models = data.get("models") if isinstance(data, dict) else None
        if not isinstance(raw_models, list):
            raise AIProviderError(
                "Google Gemini returned an unexpected models payload.",
                provider=self.provider_key,
                category="malformed_response",
                secret=api_key,
            )

        models: list[AIModelInfo] = []
        for item in raw_models:
            if not isinstance(item, dict):
                continue
            methods = item.get("supportedGenerationMethods") or []
            if "generateContent" not in methods:
                continue
            raw_name = str(item.get("name") or "").strip()
            if not raw_name:
                continue
            model_id = raw_name.split("/", 1)[1] if raw_name.startswith("models/") else raw_name
            display_name = str(item.get("displayName") or model_id).strip()
            models.append(
                AIModelInfo(id=model_id, display_name=display_name, provider=self.provider_key)
            )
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
        model_id = self._normalize_model_id(model)
        headers = self._build_headers(api_key)
        sys_text = bound_system_instruction(system_instruction)
        turns = bound_prompt_messages(user_message, context_messages)

        contents = [
            {
                "role": "model" if turn["role"] == "assistant" else "user",
                "parts": [{"text": turn["content"]}],
            }
            for turn in turns
        ]

        payload: dict[str, Any] = {
            "contents": contents,
            "generationConfig": {
                "maxOutputTokens": clamp_max_tokens(max_output_tokens),
                "temperature": max(0.0, min(2.0, float(temperature))),
            },
        }
        if sys_text:
            payload["system_instruction"] = {"parts": [{"text": sys_text}]}

        url = f"{self.base_url}/models/{model_id}:generateContent"
        try:
            async with self._create_client() as client:
                resp = await client.post(url, headers=headers, json=payload)
        except httpx.TimeoutException as exc:
            raise AIProviderError(
                "Google Gemini request timed out.",
                provider=self.provider_key,
                category="timeout",
                secret=api_key,
            ) from exc
        except httpx.HTTPError as exc:
            raise AIProviderError(
                "Network error while contacting Google Gemini.",
                provider=self.provider_key,
                category="provider_error",
                secret=api_key,
            ) from exc

        data = self._parse_json_safe(resp, secret=api_key)
        if resp.status_code >= 400 or (isinstance(data, dict) and "error" in data):
            err_msg = self._extract_error_message(data, f"Google Gemini returned HTTP {resp.status_code}.")
            raise classify_http_error(
                resp.status_code,
                err_msg,
                provider=self.provider_key,
                secret=api_key,
            )

        candidates = data.get("candidates") if isinstance(data, dict) else None
        if not isinstance(candidates, list) or not candidates:
            raise AIProviderError(
                "Google Gemini returned no candidates.",
                provider=self.provider_key,
                category="empty_response",
                secret=api_key,
            )

        first = candidates[0] if isinstance(candidates[0], dict) else {}
        content = first.get("content") if isinstance(first.get("content"), dict) else {}
        parts = content.get("parts") or []
        text = "".join(
            str(p.get("text") or "")
            for p in parts
            if isinstance(p, dict) and p.get("text")
        ).strip()
        if not text:
            raise AIProviderError(
                "Google Gemini returned an empty reply.",
                provider=self.provider_key,
                category="empty_response",
                secret=api_key,
            )

        usage_raw = data.get("usageMetadata") if isinstance(data.get("usageMetadata"), dict) else {}
        usage: dict[str, int] = {}
        mapping = {
            "promptTokenCount": "prompt_tokens",
            "candidatesTokenCount": "completion_tokens",
            "totalTokenCount": "total_tokens",
        }
        for src_key, dst_key in mapping.items():
            val = usage_raw.get(src_key)
            if isinstance(val, int) and val >= 0:
                usage[dst_key] = val

        return AIGeneratedReply(
            text=text,
            provider=self.provider_key,
            model=model_id,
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
                    message="Connected to Google Gemini successfully.",
                    latency_ms=int((time.monotonic() - started) * 1000),
                )
            models = await self.list_models(api_key=api_key)
            return AIConnectionTestResult(
                ok=True,
                provider=self.provider_key,
                model=models[0].id if models else None,
                message=f"Connected to Google Gemini ({len(models)} models available).",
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
