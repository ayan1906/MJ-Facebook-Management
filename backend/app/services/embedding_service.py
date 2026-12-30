"""Workspace-scoped embedding provider abstraction for AI Knowledge RAG.

Supported embedding providers:
- gemini     -> text-embedding-004 (768 dims)
- openai     -> text-embedding-3-small (1536 dims)
- openrouter -> openai/text-embedding-3-small (1536 dims)

Unsupported:
- xkiro (chat-completions only; does not expose a compatible embeddings API)

Guarantees:
- Strictly uses the workspace's own encrypted API keys from WorkspaceAICredential.
- Never falls back to global keys or fake/mock embeddings.
- Never logs or leaks API keys.
"""

from __future__ import annotations

from dataclasses import dataclass
import uuid

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.encryption import TokenEncryptionError, decrypt_token
from app.models.ai_config import WorkspaceAICredential
from app.models.reply_setting import ReplySetting
from app.services.ai_providers import sanitize_error_text

EMBEDDING_PROVIDER_MODELS: dict[str, str] = {
    "gemini": "text-embedding-004",
    "openai": "text-embedding-3-small",
    "openrouter": "openai/text-embedding-3-small",
}
EMBEDDING_PROVIDER_ORDER: tuple[str, ...] = ("gemini", "openai", "openrouter")
UNSUPPORTED_EMBEDDING_PROVIDERS: frozenset[str] = frozenset({"xkiro"})


class EmbeddingProviderError(RuntimeError):
    """Safe embedding error that never exposes API keys."""

    def __init__(self, message: str, *, category: str = "embedding_error") -> None:
        super().__init__(message)
        self.category = category


@dataclass(frozen=True, slots=True)
class WorkspaceEmbeddingConfig:
    provider: str
    model: str
    api_key: str


def resolve_workspace_embedding_config(
    db: Session,
    workspace_id: uuid.UUID,
    *,
    preferred_provider: str | None = None,
) -> WorkspaceEmbeddingConfig:
    """Resolve a workspace-owned embedding provider credential.

    Checks the caller's preferred/active provider first (when it supports embeddings),
    then any other saved embedding-capable credential in the SAME workspace.
    """
    candidates: list[str] = []
    if preferred_provider:
        pref = preferred_provider.strip().lower()
        if pref in EMBEDDING_PROVIDER_MODELS:
            candidates.append(pref)
    else:
        setting = db.scalar(select(ReplySetting).where(ReplySetting.workspace_id == workspace_id))
        active = (setting.active_ai_provider or "").strip().lower() if setting else ""
        if active in EMBEDDING_PROVIDER_MODELS:
            candidates.append(active)

    for prov in EMBEDDING_PROVIDER_ORDER:
        if prov not in candidates:
            candidates.append(prov)

    creds = list(
        db.scalars(
            select(WorkspaceAICredential).where(
                WorkspaceAICredential.workspace_id == workspace_id,
                WorkspaceAICredential.provider.in_(candidates),
                WorkspaceAICredential.encrypted_api_key.is_not(None),
            )
        ).all()
    )
    cred_by_provider = {c.provider: c for c in creds}

    for prov in candidates:
        cred = cred_by_provider.get(prov)
        if cred is None or not cred.encrypted_api_key:
            continue
        try:
            api_key = decrypt_token(cred.encrypted_api_key)
        except TokenEncryptionError as exc:
            raise EmbeddingProviderError(
                f"Saved API key for '{prov}' could not be decrypted.",
                category="invalid_key",
            ) from exc
        if api_key.strip():
            return WorkspaceEmbeddingConfig(
                provider=prov,
                model=EMBEDDING_PROVIDER_MODELS[prov],
                api_key=api_key.strip(),
            )

    raise EmbeddingProviderError(
        "No embedding-capable API key (Gemini, OpenAI, or OpenRouter) is saved in this workspace. "
        "Note: XKIRO supports chat completions only and cannot generate embeddings.",
        category="embedding_not_configured",
    )


def get_embedding_readiness(db: Session, workspace_id: uuid.UUID) -> dict:
    """Return safe, secret-free embedding readiness metadata for UI display."""
    try:
        cfg = resolve_workspace_embedding_config(db, workspace_id)
        return {
            "ready": True,
            "provider": cfg.provider,
            "model": cfg.model,
            "supported_providers": list(EMBEDDING_PROVIDER_ORDER),
            "unsupported_providers": sorted(UNSUPPORTED_EMBEDDING_PROVIDERS),
            "message": None,
        }
    except EmbeddingProviderError as exc:
        return {
            "ready": False,
            "provider": None,
            "model": None,
            "supported_providers": list(EMBEDDING_PROVIDER_ORDER),
            "unsupported_providers": sorted(UNSUPPORTED_EMBEDDING_PROVIDERS),
            "message": str(exc),
        }


def _embed_gemini(api_key: str, model: str, texts: list[str]) -> list[list[float]]:
    vectors: list[list[float]] = []
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:batchEmbedContents"
    payload = {
        "requests": [
            {
                "model": f"models/{model}",
                "content": {"parts": [{"text": text}]},
            }
            for text in texts
        ]
    }
    try:
        with httpx.Client(timeout=httpx.Timeout(30.0, connect=6.0)) as client:
            resp = client.post(url, params={"key": api_key}, json=payload)
    except httpx.HTTPError as exc:
        raise EmbeddingProviderError(
            "Unable to reach Gemini embedding API.",
            category="provider_unreachable",
        ) from exc

    if resp.status_code >= 400:
        raise EmbeddingProviderError(
            sanitize_error_text(f"Gemini embedding request failed (HTTP {resp.status_code}).", secret=api_key),
            category="provider_error",
        )
    data = resp.json()
    for item in data.get("embeddings") or []:
        vals = item.get("values")
        if not isinstance(vals, list) or not vals:
            raise EmbeddingProviderError("Gemini returned an empty embedding vector.", category="invalid_response")
        vectors.append([float(v) for v in vals])
    if len(vectors) != len(texts):
        raise EmbeddingProviderError("Gemini returned a mismatched number of embeddings.", category="invalid_response")
    return vectors


def _embed_openai_compatible(
    url: str,
    api_key: str,
    model: str,
    texts: list[str],
    provider_label: str,
) -> list[list[float]]:
    try:
        with httpx.Client(timeout=httpx.Timeout(30.0, connect=6.0)) as client:
            resp = client.post(
                url,
                headers={"Authorization": f"Bearer {api_key}"},
                json={"model": model, "input": texts},
            )
    except httpx.HTTPError as exc:
        raise EmbeddingProviderError(
            f"Unable to reach {provider_label} embedding API.",
            category="provider_unreachable",
        ) from exc

    if resp.status_code >= 400:
        raise EmbeddingProviderError(
            sanitize_error_text(
                f"{provider_label} embedding request failed (HTTP {resp.status_code}).",
                secret=api_key,
            ),
            category="provider_error",
        )
    data = resp.json()
    items = sorted(data.get("data") or [], key=lambda x: int(x.get("index", 0)))
    vectors: list[list[float]] = []
    for item in items:
        vals = item.get("embedding")
        if not isinstance(vals, list) or not vals:
            raise EmbeddingProviderError(
                f"{provider_label} returned an empty embedding vector.",
                category="invalid_response",
            )
        vectors.append([float(v) for v in vals])
    if len(vectors) != len(texts):
        raise EmbeddingProviderError(
            f"{provider_label} returned a mismatched number of embeddings.",
            category="invalid_response",
        )
    return vectors


def generate_embeddings(
    config: WorkspaceEmbeddingConfig,
    texts: list[str],
) -> list[list[float]]:
    """Generate real dense embeddings for a non-empty list of texts."""
    if not texts:
        return []
    if config.provider == "gemini":
        return _embed_gemini(config.api_key, config.model, texts)
    if config.provider == "openai":
        return _embed_openai_compatible(
            "https://api.openai.com/v1/embeddings",
            config.api_key,
            config.model,
            texts,
            "OpenAI",
        )
    if config.provider == "openrouter":
        return _embed_openai_compatible(
            "https://openrouter.ai/api/v1/embeddings",
            config.api_key,
            config.model,
            texts,
            "OpenRouter",
        )
    raise EmbeddingProviderError(
        f"Provider '{config.provider}' does not support embeddings.",
        category="unsupported_provider",
    )
