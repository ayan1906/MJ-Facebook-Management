"""Private PDF storage adapter supporting Supabase Storage REST API and local filesystem.

Backends (`KNOWLEDGE_STORAGE_BACKEND`):
- auto (default): use Supabase when BOTH `SUPABASE_URL` and `SUPABASE_SERVICE_ROLE_KEY`
  are configured; otherwise use the local non-public filesystem directory.
- supabase: require Supabase credentials and NEVER silently fall back to local storage.
- local: always use the local non-public filesystem directory (dev/tests).

Security guarantees:
- Strict object key format: `ws_<workspace_uuid_hex>/<random_uuid_hex>.pdf`.
- Workspace ownership prefix verified before every read and delete call.
- Private bucket only (`public = false`); never generates or returns public URLs.
- Never logs or leaks `SUPABASE_SERVICE_ROLE_KEY`, Authorization headers, PDF bytes,
  or full signed/object URLs.
- Ambiguous upload timeouts trigger best-effort cleanup of the generated object key.
"""

from __future__ import annotations

import logging
import os
from pathlib import Path
import re
import uuid

import httpx

from app.core.config import get_settings

logger = logging.getLogger(__name__)

_OBJECT_KEY_RE = re.compile(r"^ws_([0-9a-f]{32})/([0-9a-f]{32})\.pdf$")
_ALLOWED_BACKENDS = frozenset({"auto", "supabase", "local"})
_DEFAULT_BUCKET = "mj-private-knowledge"
_UPLOAD_TIMEOUT = httpx.Timeout(30.0, connect=6.0)
_IO_TIMEOUT = httpx.Timeout(20.0, connect=6.0)


class KnowledgeStorageError(RuntimeError):
    """Sanitized storage error safe to surface to API layers without leaking secrets."""

    def __init__(self, message: str, *, category: str = "storage_error") -> None:
        super().__init__(message)
        self.category = category


def _sanitize_secret(message: str, secret: str) -> str:
    if secret and len(secret) >= 4:
        return message.replace(secret, "[REDACTED]")
    return message


def resolve_storage_backend() -> str:
    """Resolve effective storage backend ('supabase' or 'local')."""
    settings = get_settings()
    mode = (settings.knowledge_storage_backend or "auto").strip().lower()
    if mode not in _ALLOWED_BACKENDS:
        raise KnowledgeStorageError(
            "Invalid KNOWLEDGE_STORAGE_BACKEND configuration. Use 'auto', 'supabase', or 'local'.",
            category="invalid_config",
        )
    has_creds = bool(
        (settings.supabase_url or "").strip()
        and (settings.supabase_service_role_key or "").strip()
    )
    if mode == "supabase":
        if not has_creds:
            raise KnowledgeStorageError(
                "Supabase storage backend requires SUPABASE_URL and SUPABASE_SERVICE_ROLE_KEY.",
                category="missing_credentials",
            )
        return "supabase"
    if mode == "local":
        return "local"
    return "supabase" if has_creds else "local"


def _get_supabase_config() -> tuple[str, str, str]:
    settings = get_settings()
    base_url = (settings.supabase_url or "").strip().rstrip("/")
    service_key = (settings.supabase_service_role_key or "").strip()
    bucket = (settings.supabase_knowledge_bucket or _DEFAULT_BUCKET).strip()
    if not base_url or not service_key:
        raise KnowledgeStorageError(
            "Supabase storage credentials are not configured.",
            category="missing_credentials",
        )
    if not bucket or "/" in bucket or ".." in bucket:
        raise KnowledgeStorageError(
            "Invalid SUPABASE_KNOWLEDGE_BUCKET configuration.",
            category="invalid_config",
        )
    return base_url, service_key, bucket


def _auth_headers(service_key: str, *, content_type: str | None = None) -> dict[str, str]:
    headers = {
        "Authorization": f"Bearer {service_key}",
        "apikey": service_key,
    }
    if content_type:
        headers["Content-Type"] = content_type
    return headers


def generate_object_key(workspace_id: uuid.UUID) -> str:
    return f"ws_{workspace_id.hex}/{uuid.uuid4().hex}.pdf"


def validate_object_key(storage_key: str, workspace_id: uuid.UUID | None = None) -> str:
    """Strictly validate object key format and optional workspace ownership prefix."""
    cleaned = (storage_key or "").strip()
    match = _OBJECT_KEY_RE.fullmatch(cleaned)
    if not match:
        raise KnowledgeStorageError(
            "Invalid private storage key format.",
            category="invalid_key",
        )
    if workspace_id is not None and match.group(1) != workspace_id.hex:
        raise KnowledgeStorageError(
            "Storage key does not belong to the requested workspace.",
            category="workspace_mismatch",
        )
    return cleaned


def get_private_storage_root() -> Path:
    """Return the non-public directory used for local dev/test PDF storage."""
    configured = (os.getenv("PRIVATE_KNOWLEDGE_STORAGE_DIR") or "").strip()
    if configured:
        root = Path(configured).resolve()
    else:
        root = (Path(__file__).resolve().parents[2] / "private_storage" / "knowledge_pdfs").resolve()
    root.mkdir(parents=True, exist_ok=True)
    return root


def _resolve_local_path(storage_key: str, workspace_id: uuid.UUID | None = None) -> Path:
    validated = validate_object_key(storage_key, workspace_id=workspace_id)
    root = get_private_storage_root()
    candidate = (root / validated).resolve()
    if root not in candidate.parents:
        raise KnowledgeStorageError("Invalid private storage key.", category="invalid_key")
    return candidate


def _delete_supabase_object(storage_key: str, *, base_url: str, service_key: str, bucket: str) -> None:
    url = f"{base_url}/storage/v1/object/{bucket}/{storage_key}"
    try:
        with httpx.Client(timeout=_IO_TIMEOUT) as client:
            resp = client.delete(url, headers=_auth_headers(service_key))
    except httpx.HTTPError:
        logger.warning("supabase_pdf_delete_unreachable bucket=%s", bucket)
        return

    if resp.status_code in (200, 204, 404):
        return
    logger.warning(
        "supabase_pdf_delete_failed bucket=%s status=%d",
        bucket,
        resp.status_code,
    )


def save_private_pdf(workspace_id: uuid.UUID, pdf_bytes: bytes) -> str:
    """Persist PDF bytes privately and return the validated storage object key."""
    if not pdf_bytes:
        raise KnowledgeStorageError("Uploaded PDF file is empty.", category="invalid_file")

    storage_key = generate_object_key(workspace_id)
    backend = resolve_storage_backend()

    if backend == "local":
        path = _resolve_local_path(storage_key, workspace_id=workspace_id)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(pdf_bytes)
        return storage_key

    base_url, service_key, bucket = _get_supabase_config()
    url = f"{base_url}/storage/v1/object/{bucket}/{storage_key}"
    headers = _auth_headers(service_key, content_type="application/pdf")
    headers["x-upsert"] = "false"

    try:
        with httpx.Client(timeout=_UPLOAD_TIMEOUT) as client:
            resp = client.post(url, headers=headers, content=pdf_bytes)
    except (httpx.ConnectError, httpx.ConnectTimeout) as exc:
        logger.warning("supabase_pdf_upload_connect_failed bucket=%s", bucket)
        raise KnowledgeStorageError(
            "Unable to reach private file storage. Please try again.",
            category="storage_unreachable",
        ) from exc
    except httpx.HTTPError as exc:
        # Ambiguous timeout/disconnect after dispatch: attempt best-effort cleanup of the key.
        logger.warning("supabase_pdf_upload_timeout bucket=%s action=cleanup_attempted", bucket)
        _delete_supabase_object(
            storage_key,
            base_url=base_url,
            service_key=service_key,
            bucket=bucket,
        )
        raise KnowledgeStorageError(
            "File upload timed out before storage confirmed completion. Please try again.",
            category="storage_timeout",
        ) from exc

    if resp.status_code not in (200, 201):
        safe_err = _sanitize_secret(
            f"Private PDF upload failed (HTTP {resp.status_code}).",
            service_key,
        )
        logger.warning("supabase_pdf_upload_failed bucket=%s status=%d", bucket, resp.status_code)
        if resp.status_code in (401, 403):
            raise KnowledgeStorageError(
                "Private file storage rejected authorization.",
                category="storage_auth_error",
            )
        raise KnowledgeStorageError(safe_err, category="storage_error")

    return storage_key


def read_private_pdf(storage_key: str, workspace_id: uuid.UUID | None = None) -> bytes:
    """Download private PDF bytes after strictly validating object key and workspace prefix."""
    validated = validate_object_key(storage_key, workspace_id=workspace_id)
    backend = resolve_storage_backend()

    if backend == "local":
        path = _resolve_local_path(validated, workspace_id=workspace_id)
        if not path.is_file():
            raise KnowledgeStorageError(
                "Stored PDF file is missing from private storage.",
                category="not_found",
            )
        return path.read_bytes()

    base_url, service_key, bucket = _get_supabase_config()
    url = f"{base_url}/storage/v1/object/authenticated/{bucket}/{validated}"
    try:
        with httpx.Client(timeout=_IO_TIMEOUT) as client:
            resp = client.get(url, headers=_auth_headers(service_key))
    except httpx.HTTPError as exc:
        logger.warning("supabase_pdf_download_unreachable bucket=%s", bucket)
        raise KnowledgeStorageError(
            "Unable to reach private file storage. Please try again.",
            category="storage_unreachable",
        ) from exc

    if resp.status_code == 404:
        raise KnowledgeStorageError(
            "Stored PDF file is missing from private storage.",
            category="not_found",
        )
    if resp.status_code != 200:
        logger.warning("supabase_pdf_download_failed bucket=%s status=%d", bucket, resp.status_code)
        if resp.status_code in (401, 403):
            raise KnowledgeStorageError(
                "Private file storage rejected authorization.",
                category="storage_auth_error",
            )
        raise KnowledgeStorageError(
            _sanitize_secret(f"Private PDF download failed (HTTP {resp.status_code}).", service_key),
            category="storage_error",
        )

    return resp.content


def delete_private_pdf(storage_key: str, workspace_id: uuid.UUID | None = None) -> None:
    """Delete a private PDF after validating key & workspace prefix. 404 is treated as success."""
    validated = validate_object_key(storage_key, workspace_id=workspace_id)
    backend = resolve_storage_backend()

    if backend == "local":
        try:
            path = _resolve_local_path(validated, workspace_id=workspace_id)
            if path.is_file():
                path.unlink()
        except OSError:
            logger.warning("local_pdf_delete_failed")
        return

    base_url, service_key, bucket = _get_supabase_config()
    _delete_supabase_object(
        validated,
        base_url=base_url,
        service_key=service_key,
        bucket=bucket,
    )
