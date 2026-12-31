import base64
from datetime import datetime, timedelta, timezone
import json
import logging
from typing import Any, Optional
from urllib.parse import parse_qs, urlparse
import uuid
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, Header, HTTPException, Query, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, or_, select, update
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.orm import Session, joinedload

from app.core.encryption import decrypt_token
from app.core.permissions import (
    ROLE_ADMIN,
    ROLE_MODERATOR,
    ROLE_OWNER,
    WorkspaceRoleContext,
    require_workspace_role,
)
from app.core.security import get_current_user
from app.database.session import get_db
from app.integrations.meta_graph import (
    MetaGraphError,
    delete_facebook_page_post,
    list_facebook_page_scheduled_post_ids,
    publish_facebook_page_media_upload,
    publish_facebook_page_post,
    update_facebook_page_post,
)
from app.models.facebook_page import FacebookPage
from app.models.scheduled_post import SCHEDULED_POST_STATUSES, ScheduledPost
from app.models.user import User
from app.models.workspace import Workspace
from app.services.subscription_service import ensure_utc
from app.services.usage_service import (
    SubscriptionLimitExceededError,
    enforce_usage_limit,
    increment_usage,
)

logger = logging.getLogger("mj.scheduled_posts")
router = APIRouter(prefix="/scheduled-posts", tags=["scheduled-posts"])

CREATE_ALLOWED_STATUSES = ("draft", "scheduled")
DHAKA_TZ = ZoneInfo("Asia/Dhaka")
_IMAGE_EXTENSIONS = (".jpg", ".jpeg", ".png", ".gif", ".webp", ".bmp")
_IMAGE_FORMAT_VALUES = {"jpg", "jpeg", "png", "gif", "webp", "bmp"}
require_post_editor = require_workspace_role(ROLE_OWNER, ROLE_ADMIN, ROLE_MODERATOR)


def _parse_granted_permissions(raw: Optional[str]) -> set[str]:
    """Parse Facebook Page granted permissions safely from JSON array or legacy CSV.

    Returns a normalized lowercase set of permission names.
    Malformed, None, empty, or unexpected structures fail closed as an empty set.
    """
    if not isinstance(raw, str):
        return set()
    cleaned = raw.strip()
    if not cleaned:
        return set()

    try:
        parsed = json.loads(cleaned)
    except ValueError:
        # Reject corrupted JSON-like payloads instead of falling back to CSV splitting.
        if cleaned[0] in "[{":
            return set()
        return {part.strip().lower() for part in cleaned.split(",") if part.strip()}

    if isinstance(parsed, list):
        return {
            item.strip().lower()
            for item in parsed
            if isinstance(item, str) and item.strip()
        }
    if isinstance(parsed, str):
        inner = parsed.strip()
        if not inner or inner[0] in "[{":
            return set()
        return {part.strip().lower() for part in inner.split(",") if part.strip()}
    return set()


def _validate_scheduled_for_future(raw_dt: datetime) -> datetime:
    """Validate that scheduled_for is in the future in Asia/Dhaka timezone.

    Naive timestamps are interpreted as Asia/Dhaka local time before comparing
    against the current Asia/Dhaka time, and returned normalized to UTC.
    """
    if raw_dt.tzinfo is None:
        dt_dhaka = raw_dt.replace(tzinfo=DHAKA_TZ)
    else:
        dt_dhaka = raw_dt.astimezone(DHAKA_TZ)

    now_dhaka = datetime.now(DHAKA_TZ)
    if dt_dhaka <= now_dhaka:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Scheduled time must be in the future (Asia/Dhaka timezone).",
        )
    return dt_dhaka.astimezone(timezone.utc)


def _classify_media_url(url: Optional[str]) -> tuple[Optional[str], Optional[str]]:
    """Split a stored media_url into (image_url, link_url) for Meta publishing."""
    if not url:
        return None, None
    cleaned = url.strip()
    if not cleaned:
        return None, None

    parsed = urlparse(cleaned)
    path_lower = (parsed.path or "").lower()
    if path_lower.endswith(_IMAGE_EXTENSIONS):
        return cleaned, None

    query = parse_qs(parsed.query or "")
    for key in ("format", "fm", "ext"):
        for val in query.get(key, []):
            if val.strip().lower().lstrip(".") in _IMAGE_FORMAT_VALUES:
                return cleaned, None

    return None, cleaned


def _derive_post_type(media_url: Optional[str]) -> str:
    """Return normalized post type ('image', 'link', or 'text') from media_url."""
    image_url, link_url = _classify_media_url(media_url)
    if image_url:
        return "image"
    if link_url:
        return "link"
    return "text"


def _parse_date_boundary(raw: str, *, end_of_day: bool) -> datetime:
    """Parse YYYY-MM-DD in Asia/Dhaka timezone and return UTC boundary datetime."""
    cleaned = (raw or "").strip()
    try:
        parsed = datetime.strptime(cleaned, "%Y-%m-%d")
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Date filters must use YYYY-MM-DD format.",
        ) from exc
    if end_of_day:
        dt_dhaka = parsed.replace(hour=23, minute=59, second=59, microsecond=999999, tzinfo=DHAKA_TZ)
    else:
        dt_dhaka = parsed.replace(hour=0, minute=0, second=0, microsecond=0, tzinfo=DHAKA_TZ)
    return dt_dhaka.astimezone(timezone.utc)


class ScheduledPostCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: Optional[str] = Field(default=None, max_length=160)
    content: str = Field(min_length=1, max_length=5000)
    media_url: Optional[str] = Field(default=None, max_length=500)
    facebook_page_id: Optional[uuid.UUID] = None
    scheduled_for: Optional[datetime] = None
    status: str = Field(default="scheduled", max_length=24)


class ScheduledPostUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: Optional[str] = Field(default=None, max_length=160)
    content: Optional[str] = Field(default=None, min_length=1, max_length=5000)
    media_url: Optional[str] = Field(default=None, max_length=500)
    facebook_page_id: Optional[uuid.UUID] = None
    scheduled_for: Optional[datetime] = None
    status: Optional[str] = Field(default=None, max_length=24)


ALLOWED_UPLOAD_IMAGE_TYPES = {
    "image/jpeg": ".jpg",
    "image/png": ".png",
    "image/gif": ".gif",
    "image/webp": ".webp",
    "image/bmp": ".bmp",
}
ALLOWED_UPLOAD_VIDEO_TYPES = {
    "video/mp4": ".mp4",
    "video/quicktime": ".mov",
    "video/webm": ".webm",
    "video/x-msvideo": ".avi",
    "video/mpeg": ".mpeg",
}
MAX_IMAGE_UPLOAD_BYTES = 8 * 1024 * 1024
MAX_VIDEO_UPLOAD_BYTES = 20 * 1024 * 1024


class PublishMediaNowRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    facebook_page_id: uuid.UUID
    draft_id: Optional[uuid.UUID] = None
    title: Optional[str] = Field(default=None, max_length=160)
    content: str = Field(default="", max_length=5000)
    filename: str = Field(min_length=1, max_length=180)
    content_type: str = Field(min_length=3, max_length=80)
    media_base64: str = Field(min_length=1)
    scheduled_for: Optional[datetime] = None
    status: Optional[str] = Field(default="published", max_length=24)
    idempotency_key: Optional[str] = Field(default=None, max_length=128)


class DuplicatePostRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    idempotency_key: Optional[str] = Field(default=None, max_length=128)


def _decode_and_validate_media_upload(
    filename: str,
    content_type: str,
    media_base64: str,
) -> tuple[bytes, str, str, str]:
    """Validate MIME type, size cap, and base64 payload for direct image/video uploads."""
    mime = (content_type or "").split(";", 1)[0].strip().lower()
    if mime in ALLOWED_UPLOAD_IMAGE_TYPES:
        media_kind = "image"
        max_bytes = MAX_IMAGE_UPLOAD_BYTES
        fallback_ext = ALLOWED_UPLOAD_IMAGE_TYPES[mime]
    elif mime in ALLOWED_UPLOAD_VIDEO_TYPES:
        media_kind = "video"
        max_bytes = MAX_VIDEO_UPLOAD_BYTES
        fallback_ext = ALLOWED_UPLOAD_VIDEO_TYPES[mime]
    else:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Unsupported file type. Upload a JPG, PNG, GIF, WEBP, BMP image or MP4, MOV, WEBM, AVI, MPEG video.",
        )

    raw_b64 = (media_base64 or "").strip()
    if "," in raw_b64 and raw_b64.lower().startswith("data:"):
        raw_b64 = raw_b64.split(",", 1)[1].strip()
    # Reject obviously oversized payloads before decoding into memory.
    if len(raw_b64) > ((max_bytes * 4) // 3) + 128:
        max_mb = max_bytes // (1024 * 1024)
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail=f"Uploaded {media_kind} exceeds the {max_mb} MB limit.",
        )

    try:
        media_bytes = base64.b64decode(raw_b64, validate=True)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid uploaded media encoding.",
        ) from exc

    if not media_bytes:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Uploaded media file is empty.",
        )
    if len(media_bytes) > max_bytes:
        max_mb = max_bytes // (1024 * 1024)
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail=f"Uploaded {media_kind} exceeds the {max_mb} MB limit.",
        )

    safe_name = (filename or "").strip().replace("\\", "/").split("/")[-1][:120]
    if not safe_name:
        safe_name = f"upload{fallback_ext}"
    return media_bytes, safe_name, mime, media_kind


class PublishNowRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    facebook_page_id: uuid.UUID
    title: Optional[str] = Field(default=None, max_length=160)
    content: str = Field(default="", max_length=5000)
    media_url: Optional[str] = Field(default=None, max_length=500)
    link_url: Optional[str] = Field(default=None, max_length=500)
    idempotency_key: Optional[str] = Field(default=None, max_length=128)


class ResolveReviewRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    resolution: str = Field(max_length=32)  # 'mark_published' | 'allow_retry' | 'cancel'
    confirm_checked_facebook: bool = False
    meta_post_id: Optional[str] = Field(default=None, max_length=128)
    note: Optional[str] = Field(default=None, max_length=300)


def _normalize_idempotency_key(
    body_key: Optional[str],
    header_key: Optional[str],
) -> Optional[str]:
    raw = (body_key or header_key or "").strip()
    if not raw:
        return None
    if len(raw) > 128:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="idempotency_key must be 128 characters or fewer.",
        )
    return raw


def _existing_idempotent_response(
    db: Session,
    workspace_id: uuid.UUID,
    idempotency_key: str,
) -> Optional[dict[str, Any]]:
    existing = db.scalar(
        select(ScheduledPost)
        .options(joinedload(ScheduledPost.facebook_page))
        .where(
            ScheduledPost.workspace_id == workspace_id,
            ScheduledPost.idempotency_key == idempotency_key,
        )
    )
    if existing is None:
        return None
    if existing.status in ("published", "scheduled") and existing.meta_post_id:
        out = _serialize_scheduled_post(existing)
        out["meta_post_id"] = existing.meta_post_id
        out["idempotent_replay"] = True
        return out
    if existing.status == "publishing":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="A publish request with this idempotency key is already in progress.",
        )
    if existing.status == "needs_review":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Previous publish attempt had an uncertain result. Verify on Facebook before retrying.",
        )
    raise HTTPException(
        status_code=status.HTTP_409_CONFLICT,
        detail="A previous request with this idempotency key did not succeed. Submit a new post attempt with a fresh key.",
    )


def _existing_duplicate_idempotent_response(
    db: Session,
    workspace_id: uuid.UUID,
    idempotency_key: str,
) -> Optional[dict[str, Any]]:
    existing = db.scalar(
        select(ScheduledPost)
        .options(
            joinedload(ScheduledPost.facebook_page),
            joinedload(ScheduledPost.created_by),
        )
        .where(
            ScheduledPost.workspace_id == workspace_id,
            ScheduledPost.idempotency_key == idempotency_key,
        )
    )
    if existing is None:
        return None
    out = _serialize_scheduled_post(existing)
    out["idempotent_replay"] = True
    return out


def _validate_page_for_publish(page: FacebookPage) -> str:
    """Validate that a connected Page can publish posts and return its decrypted token."""
    if not page.is_connected or page.connection_status == "disconnected":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Selected Facebook Page is disconnected. Ask the workspace owner to reconnect it.",
        )
    if page.token_is_valid is False:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Facebook Page token is invalid or expired. Ask the workspace owner to reconnect it.",
        )
    if not page.encrypted_page_access_token:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="No Page access token stored for this Facebook Page.",
        )
    perms = _parse_granted_permissions(page.granted_permissions)
    if "pages_manage_posts" not in perms:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="This Facebook Page is missing the 'pages_manage_posts' permission. Ask the workspace owner to reconnect the Page to enable posting.",
        )
    try:
        return decrypt_token(page.encrypted_page_access_token)
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Unable to decrypt the stored Facebook Page access token.",
        ) from exc


def _validate_media_url(raw: Optional[str]) -> Optional[str]:
    if raw is None:
        return None
    cleaned = raw.strip()
    if not cleaned:
        return None
    parsed = urlparse(cleaned)
    if parsed.scheme.lower() not in ("http", "https") or not parsed.netloc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="media_url must be a valid http:// or https:// URL.",
        )
    return cleaned


def _verify_page_ownership(
    db: Session,
    workspace_id: uuid.UUID,
    facebook_page_id: Optional[uuid.UUID],
) -> Optional[FacebookPage]:
    if facebook_page_id is None:
        return None
    page = db.scalar(
        select(FacebookPage).where(
            FacebookPage.id == facebook_page_id,
            FacebookPage.workspace_id == workspace_id,
        )
    )
    if page is None:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Selected Facebook Page does not belong to your workspace.",
        )
    return page


def _serialize_scheduled_post(post: ScheduledPost) -> dict[str, Any]:
    creator = getattr(post, "created_by", None)
    created_by_name = None
    if creator is not None:
        created_by_name = (creator.full_name or "").strip() or creator.email
    return {
        "id": str(post.id),
        "workspace_id": str(post.workspace_id),
        "facebook_page_id": str(post.facebook_page_id) if post.facebook_page_id else None,
        "page_name": post.facebook_page.name if post.facebook_page is not None else None,
        "created_by_user_id": str(post.created_by_user_id) if post.created_by_user_id else None,
        "created_by_name": created_by_name,
        "title": post.title,
        "content": post.content,
        "media_url": post.media_url,
        "post_type": _derive_post_type(post.media_url),
        "scheduled_for": ensure_utc(post.scheduled_for).isoformat() if post.scheduled_for else None,
        "status": post.status,
        "error_message": post.error_message,
        "published_at": ensure_utc(post.published_at).isoformat() if post.published_at else None,
        "meta_post_id": post.meta_post_id,
        "attempt_count": int(post.attempt_count or 0),
        "next_retry_at": ensure_utc(post.next_retry_at).isoformat() if post.next_retry_at else None,
        "created_at": ensure_utc(post.created_at).isoformat() if post.created_at else None,
        "updated_at": ensure_utc(post.updated_at).isoformat() if post.updated_at else None,
    }


def _sync_due_native_scheduled_posts(db: Session, workspace_id: uuid.UUID) -> int:
    """Flip due Meta-natively-scheduled posts to 'published' once Meta releases them."""
    now_utc = datetime.now(timezone.utc)
    due_posts = list(
        db.scalars(
            select(ScheduledPost)
            .options(joinedload(ScheduledPost.facebook_page))
            .where(
                ScheduledPost.workspace_id == workspace_id,
                ScheduledPost.status == "scheduled",
                ScheduledPost.meta_post_id.isnot(None),
                ScheduledPost.scheduled_for <= now_utc,
            )
            .order_by(ScheduledPost.scheduled_for.asc())
            .limit(25)
        ).all()
    )
    if not due_posts:
        return 0

    posts_by_page: dict[uuid.UUID, list[ScheduledPost]] = {}
    for post in due_posts:
        if post.facebook_page_id is None:
            continue
        posts_by_page.setdefault(post.facebook_page_id, []).append(post)

    changed = 0
    for page_posts in posts_by_page.values():
        page = page_posts[0].facebook_page
        if page is None or not page.is_connected or not page.encrypted_page_access_token:
            continue
        try:
            page_token = decrypt_token(page.encrypted_page_access_token)
            still_scheduled = list_facebook_page_scheduled_post_ids(page.fb_page_id, page_token)
        except (MetaGraphError, Exception):
            # Transient error or invalid token: keep current state and retry on next poll.
            continue

        for post in page_posts:
            meta_id = (post.meta_post_id or "").strip()
            meta_suffix = meta_id.split("_", 1)[1] if "_" in meta_id else meta_id
            if meta_id and meta_id not in still_scheduled and meta_suffix not in still_scheduled:
                post.status = "published"
                post.published_at = ensure_utc(post.scheduled_for) or now_utc
                changed += 1

    if changed:
        db.commit()
    return changed


@router.get("")
def list_scheduled_posts(
    status_filter: Optional[str] = Query(default=None, alias="status"),
    facebook_page_id: Optional[uuid.UUID] = Query(default=None),
    search: Optional[str] = Query(default=None, max_length=120),
    date_from: Optional[str] = Query(default=None, max_length=16),
    date_to: Optional[str] = Query(default=None, max_length=16),
    sort: Optional[str] = Query(default=None, max_length=16),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """List scheduled posts strictly scoped to the authenticated workspace."""
    normalized_status = status_filter.strip().lower() if status_filter else None
    if normalized_status != "draft":
        _sync_due_native_scheduled_posts(db, current_user.workspace_id)

    stmt = (
        select(ScheduledPost)
        .options(
            joinedload(ScheduledPost.facebook_page),
            joinedload(ScheduledPost.created_by),
        )
        .where(ScheduledPost.workspace_id == current_user.workspace_id)
    )
    if normalized_status and normalized_status != "all":
        if normalized_status not in SCHEDULED_POST_STATUSES:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Invalid status filter. Use one of: {', '.join(SCHEDULED_POST_STATUSES)}.",
            )
        stmt = stmt.where(ScheduledPost.status == normalized_status)
    if facebook_page_id is not None:
        stmt = stmt.where(ScheduledPost.facebook_page_id == facebook_page_id)
    if search and search.strip():
        term = f"%{search.strip()}%"
        stmt = stmt.where(
            or_(
                ScheduledPost.title.ilike(term),
                ScheduledPost.content.ilike(term),
            )
        )

    date_col = ScheduledPost.updated_at if normalized_status == "draft" else ScheduledPost.scheduled_for
    if date_from and date_from.strip():
        stmt = stmt.where(date_col >= _parse_date_boundary(date_from, end_of_day=False))
    if date_to and date_to.strip():
        stmt = stmt.where(date_col <= _parse_date_boundary(date_to, end_of_day=True))

    sort_key = (sort or "").strip().lower()
    if sort_key and sort_key not in ("newest", "oldest"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid sort option. Use 'newest' or 'oldest'.",
        )
    if sort_key == "newest":
        order_clauses = (date_col.desc(), ScheduledPost.created_at.desc())
    elif sort_key == "oldest":
        order_clauses = (date_col.asc(), ScheduledPost.created_at.asc())
    else:
        order_clauses = (ScheduledPost.scheduled_for.asc(), ScheduledPost.created_at.desc())

    total = int(db.scalar(select(func.count()).select_from(stmt.subquery())) or 0)
    rows = list(
        db.scalars(
            stmt.order_by(*order_clauses)
            .offset((page - 1) * page_size)
            .limit(page_size)
        ).all()
    )
    return {
        "items": [_serialize_scheduled_post(r) for r in rows],
        "total": total,
        "page": page,
        "page_size": page_size,
    }


@router.get("/{post_id}")
def get_scheduled_post(
    post_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Return one scheduled post strictly scoped to the authenticated workspace."""
    post = db.scalar(
        select(ScheduledPost)
        .options(
            joinedload(ScheduledPost.facebook_page),
            joinedload(ScheduledPost.created_by),
        )
        .where(
            ScheduledPost.id == post_id,
            ScheduledPost.workspace_id == current_user.workspace_id,
        )
    )
    if post is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Scheduled post not found.",
        )
    return _serialize_scheduled_post(post)


@router.post("", status_code=status.HTTP_201_CREATED)
def create_scheduled_post(
    payload: ScheduledPostCreate,
    ctx: WorkspaceRoleContext = Depends(require_post_editor),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Create a scheduled post or draft, atomically enforcing MONTHLY_POST_LIMIT_REACHED."""
    post_status = (payload.status or "scheduled").strip().lower()
    if post_status not in CREATE_ALLOWED_STATUSES:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Initial status must be 'draft' or 'scheduled'.",
        )
    cleaned_content = payload.content.strip()
    if not cleaned_content:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Post content is required.",
        )
    cleaned_title = (payload.title or "").strip() or None
    cleaned_media = _validate_media_url(payload.media_url)
    if payload.scheduled_for is None:
        if post_status == "draft":
            scheduled_for_utc = datetime.now(timezone.utc) + timedelta(days=1)
        else:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Scheduled time is required for scheduled posts.",
            )
    else:
        scheduled_for_utc = _validate_scheduled_for_future(payload.scheduled_for)

    page = _verify_page_ownership(db, ctx.workspace_id, payload.facebook_page_id)

    # Serialize concurrent scheduled-post creation per workspace on PostgreSQL.
    db.scalar(
        select(Workspace.id)
        .where(Workspace.id == ctx.workspace_id)
        .with_for_update()
    )

    try:
        enforce_usage_limit(
            db,
            ctx.workspace_id,
            "scheduled_posts",
            increment=1,
            commit_expiry=False,
        )
    except SubscriptionLimitExceededError as exc:
        db.rollback()
        raise HTTPException(
            status_code=exc.http_status,
            detail=exc.to_payload(),
        ) from exc

    post = ScheduledPost(
        workspace_id=ctx.workspace_id,
        facebook_page_id=page.id if page is not None else None,
        created_by_user_id=ctx.user_id,
        title=cleaned_title,
        content=cleaned_content,
        media_url=cleaned_media,
        scheduled_for=scheduled_for_utc,
        status=post_status,
    )
    db.add(post)
    db.flush()

    # Atomically consume monthly scheduled_posts quota in the exact same transaction.
    increment_usage(db, ctx.workspace_id, "scheduled_posts", amount=1, commit=False)
    db.commit()
    post = db.scalar(
        select(ScheduledPost)
        .options(
            joinedload(ScheduledPost.facebook_page),
            joinedload(ScheduledPost.created_by),
        )
        .where(ScheduledPost.id == post.id)
    )
    assert post is not None
    return _serialize_scheduled_post(post)


@router.post("/{post_id}/duplicate", status_code=status.HTTP_201_CREATED)
def duplicate_scheduled_post(
    post_id: uuid.UUID,
    payload: Optional[DuplicatePostRequest] = None,
    idempotency_key_header: Optional[str] = Header(default=None, alias="Idempotency-Key"),
    ctx: WorkspaceRoleContext = Depends(require_post_editor),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Duplicate an existing post or draft as a new workspace-scoped draft.

    Supports optional `idempotency_key` (JSON body or `Idempotency-Key` header)
    backed by `uq_scheduled_posts_ws_idempotency_key` so retries never create
    multiple copies or consume quota more than once.
    """
    idem_key = _normalize_idempotency_key(
        payload.idempotency_key if payload is not None else None,
        idempotency_key_header,
    )
    if idem_key:
        replay = _existing_duplicate_idempotent_response(db, ctx.workspace_id, idem_key)
        if replay is not None:
            return replay

    source = db.scalar(
        select(ScheduledPost).where(
            ScheduledPost.id == post_id,
            ScheduledPost.workspace_id == ctx.workspace_id,
        )
    )
    if source is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Draft not found.",
        )

    page = _verify_page_ownership(db, ctx.workspace_id, source.facebook_page_id)

    db.scalar(
        select(Workspace.id)
        .where(Workspace.id == ctx.workspace_id)
        .with_for_update()
    )
    if idem_key:
        replay = _existing_duplicate_idempotent_response(db, ctx.workspace_id, idem_key)
        if replay is not None:
            return replay

    try:
        enforce_usage_limit(
            db,
            ctx.workspace_id,
            "scheduled_posts",
            increment=1,
            commit_expiry=False,
        )
    except SubscriptionLimitExceededError as exc:
        db.rollback()
        raise HTTPException(
            status_code=exc.http_status,
            detail=exc.to_payload(),
        ) from exc

    base_title = (source.title or "").strip()
    copy_title = f"{base_title[:153]} (Copy)" if base_title else "Untitled Draft (Copy)"
    now_utc = datetime.now(timezone.utc)
    default_future = now_utc + timedelta(days=1)
    source_sched = ensure_utc(source.scheduled_for) if source.scheduled_for else None
    next_sched = source_sched if (source_sched and source_sched > now_utc) else default_future

    copy_post = ScheduledPost(
        workspace_id=ctx.workspace_id,
        facebook_page_id=page.id if page is not None else None,
        created_by_user_id=ctx.user_id,
        title=copy_title[:160],
        content=source.content,
        media_url=source.media_url,
        scheduled_for=next_sched,
        status="draft",
        idempotency_key=idem_key,
        attempt_count=0,
    )
    db.add(copy_post)
    try:
        db.flush()
        increment_usage(db, ctx.workspace_id, "scheduled_posts", amount=1, commit=False)
        db.commit()
    except IntegrityError:
        db.rollback()
        if idem_key:
            replay = _existing_duplicate_idempotent_response(db, ctx.workspace_id, idem_key)
            if replay is not None:
                return replay
        raise

    copy_post = db.scalar(
        select(ScheduledPost)
        .options(
            joinedload(ScheduledPost.facebook_page),
            joinedload(ScheduledPost.created_by),
        )
        .where(ScheduledPost.id == copy_post.id)
    )
    assert copy_post is not None
    return _serialize_scheduled_post(copy_post)


@router.post("/publish-now", status_code=status.HTTP_201_CREATED)
def publish_post_now(
    payload: PublishNowRequest,
    idempotency_key_header: Optional[str] = Header(default=None, alias="Idempotency-Key"),
    ctx: WorkspaceRoleContext = Depends(require_post_editor),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Publish a post immediately to a connected Facebook Page via Meta Graph API.

    OWNER, ADMIN, and MODERATOR can publish through the workspace's encrypted
    Page access token (never exposed to the caller). VIEWER is denied (403).
    Supports optional `idempotency_key` (body or `Idempotency-Key` header) to
    prevent duplicate publishing on double-clicks or repeated HTTP requests.
    """
    idem_key = _normalize_idempotency_key(payload.idempotency_key, idempotency_key_header)
    if idem_key:
        replay = _existing_idempotent_response(db, ctx.workspace_id, idem_key)
        if replay is not None:
            return replay

    cleaned_content = (payload.content or "").strip()
    cleaned_media = _validate_media_url(payload.media_url)
    cleaned_link = _validate_media_url(payload.link_url)
    if not cleaned_content and not cleaned_media and not cleaned_link:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Add post text, a link URL, or an image URL before publishing.",
        )

    page = _verify_page_ownership(db, ctx.workspace_id, payload.facebook_page_id)
    if page is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Facebook Page not found in your workspace.",
        )
    page_token = _validate_page_for_publish(page)

    db.scalar(
        select(Workspace.id)
        .where(Workspace.id == ctx.workspace_id)
        .with_for_update()
    )
    try:
        enforce_usage_limit(
            db,
            ctx.workspace_id,
            "scheduled_posts",
            increment=1,
            commit_expiry=False,
        )
    except SubscriptionLimitExceededError as exc:
        db.rollback()
        raise HTTPException(
            status_code=exc.http_status,
            detail=exc.to_payload(),
        ) from exc

    now = datetime.now(timezone.utc)
    post: Optional[ScheduledPost] = None
    if idem_key:
        post = ScheduledPost(
            workspace_id=ctx.workspace_id,
            facebook_page_id=page.id,
            created_by_user_id=ctx.user_id,
            title=(payload.title or "").strip() or None,
            content=cleaned_content or cleaned_link or "(Photo post)",
            media_url=cleaned_media or cleaned_link,
            scheduled_for=now,
            status="publishing",
            locked_at=now,
            locked_by=f"api-now-{uuid.uuid4().hex[:8]}",
            attempt_count=1,
            idempotency_key=idem_key,
        )
        db.add(post)
        try:
            db.commit()
            db.refresh(post)
        except IntegrityError:
            db.rollback()
            replay = _existing_idempotent_response(db, ctx.workspace_id, idem_key)
            if replay is not None:
                return replay
            raise

    meta_post_id: Optional[str] = None
    error_message: Optional[str] = None
    post_status = "published"
    published_at: Optional[datetime] = now

    try:
        result = publish_facebook_page_post(
            page.fb_page_id,
            page_token,
            message=cleaned_content,
            link=cleaned_link,
            image_url=cleaned_media,
        )
        meta_post_id = result.get("meta_post_id")
    except MetaGraphError as exc:
        post_status = "needs_review" if exc.category == "ambiguous_timeout" else "failed"
        published_at = None
        error_message = str(exc)
    except Exception:
        post_status = "needs_review"
        published_at = None
        error_message = "Unexpected error during publishing. Verify on Facebook before retrying."

    if post is None:
        post = ScheduledPost(
            workspace_id=ctx.workspace_id,
            facebook_page_id=page.id,
            created_by_user_id=ctx.user_id,
            title=(payload.title or "").strip() or None,
            content=cleaned_content or cleaned_link or "(Photo post)",
            media_url=cleaned_media or cleaned_link,
            scheduled_for=now,
            status=post_status,
            error_message=error_message,
            published_at=published_at,
            meta_post_id=meta_post_id,
            attempt_count=1,
        )
        db.add(post)
        db.flush()
    else:
        post.status = post_status
        post.error_message = error_message
        post.published_at = published_at
        post.meta_post_id = meta_post_id
        post.next_retry_at = None
        post.locked_at = None
        post.locked_by = None

    if post_status == "published":
        increment_usage(db, ctx.workspace_id, "scheduled_posts", amount=1, commit=False)
    try:
        db.commit()
    except SQLAlchemyError as exc:
        db.rollback()
        logger.critical(
            "publish_now_db_finalize_failed post=%s ws=%s meta_post_id=%s status=%s",
            getattr(post, "id", None),
            ctx.workspace_id,
            meta_post_id,
            post_status,
        )
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Post was sent to Facebook, but saving the status failed. Check Facebook before retrying.",
        ) from exc

    db.refresh(post)
    post.facebook_page = page

    if post_status in ("failed", "needs_review"):
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=error_message or "Failed to publish post to Facebook.",
        )

    out = _serialize_scheduled_post(post)
    out["meta_post_id"] = meta_post_id
    return out


@router.post("/publish-media-now", status_code=status.HTTP_201_CREATED)
def publish_media_post_now(
    payload: PublishMediaNowRequest,
    idempotency_key_header: Optional[str] = Header(default=None, alias="Idempotency-Key"),
    ctx: WorkspaceRoleContext = Depends(require_post_editor),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Publish immediately OR natively schedule an uploaded image/video on Facebook."""
    idem_key = _normalize_idempotency_key(payload.idempotency_key, idempotency_key_header)
    if idem_key:
        replay = _existing_idempotent_response(db, ctx.workspace_id, idem_key)
        if replay is not None:
            return replay

    cleaned_content = (payload.content or "").strip()
    media_bytes, safe_name, mime, media_kind = _decode_and_validate_media_upload(
        payload.filename,
        payload.content_type,
        payload.media_base64,
    )

    now = datetime.now(timezone.utc)
    requested_mode = (payload.status or "published").strip().lower()
    if requested_mode not in ("published", "scheduled"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Media upload status must be 'published' or 'scheduled'.",
        )

    scheduled_for_utc = now
    scheduled_unix: Optional[int] = None
    if requested_mode == "scheduled":
        if payload.scheduled_for is None:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="scheduled_for is required when scheduling an uploaded image or video.",
            )
        scheduled_for_utc = _validate_scheduled_for_future(payload.scheduled_for)
        delta_seconds = (scheduled_for_utc - now).total_seconds()
        if delta_seconds < 600:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Facebook requires scheduled image/video uploads to be at least 10 minutes in the future (Asia/Dhaka timezone).",
            )
        if delta_seconds > 75 * 86400:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Scheduled image/video uploads must be within 75 days in the future.",
            )
        scheduled_unix = int(scheduled_for_utc.timestamp())

    page = _verify_page_ownership(db, ctx.workspace_id, payload.facebook_page_id)
    if page is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Facebook Page not found in your workspace.",
        )
    page_token = _validate_page_for_publish(page)

    promoting_draft = payload.draft_id is not None
    post: Optional[ScheduledPost] = None
    if promoting_draft:
        draft = db.scalar(
            select(ScheduledPost).where(
                ScheduledPost.id == payload.draft_id,
                ScheduledPost.workspace_id == ctx.workspace_id,
            )
        )
        if draft is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Draft not found.",
            )
        if draft.status != "draft" or draft.meta_post_id is not None:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Only unpublished drafts can be promoted with a new media upload.",
            )
        claim_values: dict[str, Any] = {
            "status": "publishing",
            "locked_at": now,
            "locked_by": f"api-media-{uuid.uuid4().hex[:8]}",
            "next_retry_at": None,
            "attempt_count": ScheduledPost.attempt_count + 1,
        }
        if idem_key:
            claim_values["idempotency_key"] = idem_key
        try:
            claim_res = db.execute(
                update(ScheduledPost)
                .where(
                    ScheduledPost.id == payload.draft_id,
                    ScheduledPost.workspace_id == ctx.workspace_id,
                    ScheduledPost.status == "draft",
                    ScheduledPost.meta_post_id.is_(None),
                )
                .values(**claim_values)
                .execution_options(synchronize_session=False)
            )
            db.commit()
        except IntegrityError:
            db.rollback()
            if idem_key:
                replay = _existing_idempotent_response(db, ctx.workspace_id, idem_key)
                if replay is not None:
                    return replay
            raise
        if int(claim_res.rowcount or 0) != 1:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="This draft is already being published or has already been published.",
            )
        post = db.scalar(
            select(ScheduledPost).where(
                ScheduledPost.id == payload.draft_id,
                ScheduledPost.workspace_id == ctx.workspace_id,
            )
        )
        assert post is not None
    else:
        db.scalar(
            select(Workspace.id)
            .where(Workspace.id == ctx.workspace_id)
            .with_for_update()
        )
        try:
            enforce_usage_limit(
                db,
                ctx.workspace_id,
                "scheduled_posts",
                increment=1,
                commit_expiry=False,
            )
        except SubscriptionLimitExceededError as exc:
            db.rollback()
            raise HTTPException(
                status_code=exc.http_status,
                detail=exc.to_payload(),
            ) from exc

        if idem_key:
            post = ScheduledPost(
                workspace_id=ctx.workspace_id,
                facebook_page_id=page.id,
                created_by_user_id=ctx.user_id,
                title=(payload.title or "").strip() or None,
                content=cleaned_content or f"({media_kind.capitalize()} post: {safe_name})",
                media_url=None,
                scheduled_for=scheduled_for_utc,
                status="publishing",
                locked_at=now,
                locked_by=f"api-media-{uuid.uuid4().hex[:8]}",
                attempt_count=1,
                idempotency_key=idem_key,
            )
            db.add(post)
            try:
                db.commit()
                db.refresh(post)
            except IntegrityError:
                db.rollback()
                replay = _existing_idempotent_response(db, ctx.workspace_id, idem_key)
                if replay is not None:
                    return replay
                raise

    meta_post_id: Optional[str] = None
    hosted_media_url: Optional[str] = None
    error_message: Optional[str] = None
    post_status = requested_mode
    published_at: Optional[datetime] = now if requested_mode == "published" else None

    try:
        result = publish_facebook_page_media_upload(
            page.fb_page_id,
            page_token,
            media_bytes=media_bytes,
            filename=safe_name,
            content_type=mime,
            media_kind=media_kind,
            message=cleaned_content,
            title=(payload.title or "").strip() or None,
            scheduled_publish_time=scheduled_unix,
        )
        meta_post_id = result.get("meta_post_id")
        hosted_media_url = (result.get("media_url") or "").strip()[:500] or None
    except MetaGraphError as exc:
        if exc.category == "ambiguous_timeout":
            post_status = "needs_review"
        else:
            post_status = "draft" if promoting_draft else "failed"
        published_at = None
        error_message = str(exc)
    except Exception:
        post_status = "needs_review"
        published_at = None
        error_message = "Unexpected error during media upload. Verify on Facebook before retrying."

    if not hosted_media_url and meta_post_id:
        hosted_media_url = f"https://www.facebook.com/{meta_post_id}"[:500]

    if post is None:
        post = ScheduledPost(
            workspace_id=ctx.workspace_id,
            facebook_page_id=page.id,
            created_by_user_id=ctx.user_id,
            title=(payload.title or "").strip() or None,
            content=cleaned_content or f"({media_kind.capitalize()} post: {safe_name})",
            media_url=hosted_media_url,
            scheduled_for=scheduled_for_utc,
            status=post_status,
            error_message=error_message,
            published_at=published_at,
            meta_post_id=meta_post_id,
            attempt_count=1,
        )
        db.add(post)
        db.flush()
    elif promoting_draft:
        if post_status in ("published", "scheduled"):
            post.facebook_page_id = page.id
            post.title = (payload.title or "").strip() or None
            post.content = cleaned_content or f"({media_kind.capitalize()} post: {safe_name})"
            post.media_url = hosted_media_url
            post.scheduled_for = scheduled_for_utc
            post.published_at = published_at
            post.meta_post_id = meta_post_id
            post.error_message = None
        else:
            # Preserve original draft content/media/schedule safely on failure.
            post.error_message = error_message
            if post_status == "draft":
                post.idempotency_key = None
        post.status = post_status
        post.next_retry_at = None
        post.locked_at = None
        post.locked_by = None
    else:
        post.media_url = hosted_media_url
        post.status = post_status
        post.error_message = error_message
        post.published_at = published_at
        post.meta_post_id = meta_post_id
        post.next_retry_at = None
        post.locked_at = None
        post.locked_by = None

    if not promoting_draft and post_status in ("published", "scheduled"):
        increment_usage(db, ctx.workspace_id, "scheduled_posts", amount=1, commit=False)
    try:
        db.commit()
    except SQLAlchemyError as exc:
        db.rollback()
        logger.critical(
            "publish_media_db_finalize_failed post=%s ws=%s meta_post_id=%s status=%s",
            getattr(post, "id", None),
            ctx.workspace_id,
            meta_post_id,
            post_status,
        )
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Media was sent to Facebook, but saving the status failed. Check Facebook before retrying.",
        ) from exc

    db.refresh(post)
    post.facebook_page = page

    if post_status in ("failed", "needs_review") or (promoting_draft and post_status == "draft"):
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=error_message or f"Failed to upload {media_kind} to Facebook.",
        )

    out = _serialize_scheduled_post(post)
    out["meta_post_id"] = meta_post_id
    return out


@router.post("/{post_id}/publish")
def publish_existing_post(
    post_id: uuid.UUID,
    ctx: WorkspaceRoleContext = Depends(require_post_editor),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Publish a saved draft/scheduled/failed post immediately to Facebook."""
    post = db.scalar(
        select(ScheduledPost)
        .options(joinedload(ScheduledPost.facebook_page))
        .where(
            ScheduledPost.id == post_id,
            ScheduledPost.workspace_id == ctx.workspace_id,
        )
    )
    if post is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Scheduled post not found.",
        )
    if post.status == "published" or post.meta_post_id:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This post has already been published or scheduled on Facebook.",
        )
    if post.status == "publishing":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This post is currently being published. Please wait.",
        )
    if post.status == "needs_review":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Previous publish attempt had an uncertain result. Verify on Facebook before retrying.",
        )
    if post.facebook_page_id is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Assign a connected Facebook Page before publishing.",
        )

    page = _verify_page_ownership(db, ctx.workspace_id, post.facebook_page_id)
    assert page is not None
    page_token = _validate_page_for_publish(page)

    now_utc = datetime.now(timezone.utc)
    manual_lock_owner = f"api-manual-{uuid.uuid4().hex[:8]}"
    claim_res = db.execute(
        update(ScheduledPost)
        .where(
            ScheduledPost.id == post_id,
            ScheduledPost.workspace_id == ctx.workspace_id,
            ScheduledPost.status.in_(("draft", "scheduled", "failed")),
            ScheduledPost.meta_post_id.is_(None),
        )
        .values(
            status="publishing",
            locked_at=now_utc,
            locked_by=manual_lock_owner,
            next_retry_at=None,
            attempt_count=ScheduledPost.attempt_count + 1,
        )
        .execution_options(synchronize_session=False)
    )
    db.commit()
    if int(claim_res.rowcount or 0) != 1:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This post is already being published or has already been published.",
        )

    db.refresh(post)
    image_url, link_url = _classify_media_url(post.media_url)
    try:
        result = publish_facebook_page_post(
            page.fb_page_id,
            page_token,
            message=post.content,
            link=link_url,
            image_url=image_url,
        )
    except MetaGraphError as exc:
        post.status = "needs_review" if exc.category == "ambiguous_timeout" else "failed"
        post.error_message = str(exc)
        post.next_retry_at = None
        post.locked_at = None
        post.locked_by = None
        db.commit()
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=str(exc),
        ) from exc
    except Exception as exc:
        post.status = "needs_review"
        post.error_message = "Unexpected error during publishing. Verify on Facebook before retrying."
        post.next_retry_at = None
        post.locked_at = None
        post.locked_by = None
        db.commit()
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=post.error_message,
        ) from exc

    meta_post_id = result.get("meta_post_id")
    published_at = datetime.now(timezone.utc)
    post.status = "published"
    post.error_message = None
    post.published_at = published_at
    post.meta_post_id = meta_post_id
    post.next_retry_at = None
    post.locked_at = None
    post.locked_by = None
    try:
        db.commit()
    except SQLAlchemyError as exc:
        db.rollback()
        try:
            refreshed = db.scalar(select(ScheduledPost).where(ScheduledPost.id == post_id))
            if refreshed is not None:
                refreshed.status = "published"
                refreshed.error_message = None
                refreshed.published_at = published_at
                refreshed.meta_post_id = meta_post_id
                refreshed.next_retry_at = None
                refreshed.locked_at = None
                refreshed.locked_by = None
                db.commit()
                post = refreshed
            else:
                raise
        except SQLAlchemyError:
            db.rollback()
            logger.critical(
                "manual_publish_db_finalize_failed post=%s ws=%s meta_post_id=%s published_at=%s",
                post_id,
                ctx.workspace_id,
                meta_post_id,
                published_at.isoformat(),
            )
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="Post was sent to Facebook, but saving the status failed. Check Facebook before retrying.",
            ) from exc

    db.refresh(post)
    post.facebook_page = page

    out = _serialize_scheduled_post(post)
    out["meta_post_id"] = meta_post_id
    return out


@router.patch("/{post_id}")
def update_scheduled_post(
    post_id: uuid.UUID,
    payload: ScheduledPostUpdate,
    ctx: WorkspaceRoleContext = Depends(require_post_editor),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Edit an existing scheduled post (allowed even when at the monthly quota limit)."""
    post = db.scalar(
        select(ScheduledPost)
        .options(
            joinedload(ScheduledPost.facebook_page),
            joinedload(ScheduledPost.created_by),
        )
        .where(
            ScheduledPost.id == post_id,
            ScheduledPost.workspace_id == ctx.workspace_id,
        )
    )
    if post is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Scheduled post not found.",
        )
    if post.status == "publishing":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This post is currently being published and cannot be edited.",
        )

    fields = payload.model_fields_set
    previous_status = post.status
    previous_content = post.content
    previous_scheduled_for = ensure_utc(post.scheduled_for) if post.scheduled_for else None

    if "facebook_page_id" in fields:
        page = _verify_page_ownership(db, ctx.workspace_id, payload.facebook_page_id)
        post.facebook_page_id = page.id if page is not None else None
        post.facebook_page = page
    if "title" in fields:
        post.title = (payload.title or "").strip() or None
    if "content" in fields and payload.content is not None:
        cleaned_content = payload.content.strip()
        if not cleaned_content:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Post content cannot be empty.",
            )
        post.content = cleaned_content
    if "media_url" in fields:
        post.media_url = _validate_media_url(payload.media_url)
    if "scheduled_for" in fields and payload.scheduled_for is not None:
        post.scheduled_for = _validate_scheduled_for_future(payload.scheduled_for)
    if "status" in fields and payload.status is not None:
        next_status = payload.status.strip().lower()
        if next_status not in SCHEDULED_POST_STATUSES:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Invalid status. Use one of: {', '.join(SCHEDULED_POST_STATUSES)}.",
            )
        if next_status == "publishing":
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Status 'publishing' is reserved for active publish locks.",
            )
        if post.status == "needs_review" and next_status in ("scheduled", "draft"):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=(
                    "Posts in 'needs_review' cannot be moved directly back to 'scheduled' or 'draft'. "
                    "Verify on Facebook first and use POST /scheduled-posts/{post_id}/resolve-review."
                ),
            )
        post.status = next_status

    if previous_status == "draft" and post.status == "scheduled":
        if post.facebook_page_id is None:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Assign a connected Facebook Page before scheduling.",
            )
        _verify_page_ownership(db, ctx.workspace_id, post.facebook_page_id)
        if post.scheduled_for is None:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Scheduled time must be in the future (Asia/Dhaka timezone).",
            )
        post.scheduled_for = _validate_scheduled_for_future(post.scheduled_for)

    updated_on_facebook = False
    if post.meta_post_id and post.facebook_page_id:
        content_changed = post.content != previous_content
        next_scheduled_utc = ensure_utc(post.scheduled_for) if post.scheduled_for else None
        sched_changed = (
            post.status == "scheduled"
            and next_scheduled_utc is not None
            and next_scheduled_utc != previous_scheduled_for
        )
        if content_changed or sched_changed:
            page = _verify_page_ownership(db, ctx.workspace_id, post.facebook_page_id)
            if page is not None:
                page_token = _validate_page_for_publish(page)
                try:
                    update_facebook_page_post(
                        post.meta_post_id,
                        page_token,
                        message=post.content if content_changed else None,
                        scheduled_publish_time=(
                            int(next_scheduled_utc.timestamp()) if sched_changed else None
                        ),
                    )
                    updated_on_facebook = True
                except MetaGraphError as exc:
                    db.rollback()
                    raise HTTPException(
                        status_code=status.HTTP_502_BAD_GATEWAY,
                        detail=f"Unable to update post on Facebook: {exc}",
                    ) from exc

    db.commit()
    db.refresh(post)
    out = _serialize_scheduled_post(post)
    out["updated_on_facebook"] = updated_on_facebook
    return out


@router.post("/{post_id}/resolve-review")
def resolve_needs_review_post(
    post_id: uuid.UUID,
    payload: ResolveReviewRequest,
    ctx: WorkspaceRoleContext = Depends(require_post_editor),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Explicit operator resolution for an ambiguous `needs_review` post.

    Never triggers an automatic Meta API call. Caller must confirm they checked
    Facebook (`confirm_checked_facebook=True`) before resolving.
    """
    if not payload.confirm_checked_facebook:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Confirm that you checked Facebook before resolving a needs_review post.",
        )

    resolution = (payload.resolution or "").strip().lower()
    if resolution not in ("mark_published", "allow_retry", "cancel"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="resolution must be one of: mark_published, allow_retry, cancel.",
        )

    post = db.scalar(
        select(ScheduledPost)
        .options(joinedload(ScheduledPost.facebook_page))
        .where(
            ScheduledPost.id == post_id,
            ScheduledPost.workspace_id == ctx.workspace_id,
        )
    )
    if post is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Scheduled post not found.",
        )
    if post.status != "needs_review":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Only posts in 'needs_review' can be resolved through this endpoint.",
        )

    now_utc = datetime.now(timezone.utc)
    note = (payload.note or "").strip() or None
    if resolution == "mark_published":
        cleaned_meta_id = (payload.meta_post_id or "").strip() or None
        post.status = "published"
        post.published_at = post.published_at or now_utc
        if cleaned_meta_id:
            post.meta_post_id = cleaned_meta_id
        post.error_message = note
    elif resolution == "allow_retry":
        if post.meta_post_id:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="This post already has a Meta Post ID and cannot be scheduled for retry.",
            )
        post.status = "scheduled"
        post.error_message = note
    else:
        post.status = "cancelled"
        post.error_message = note

    post.next_retry_at = None
    post.locked_at = None
    post.locked_by = None
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="That Meta Post ID is already linked to another post record.",
        ) from exc

    db.refresh(post)
    return _serialize_scheduled_post(post)


@router.delete("/{post_id}")
def delete_scheduled_post(
    post_id: uuid.UUID,
    ctx: WorkspaceRoleContext = Depends(require_post_editor),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Delete an existing post record and delete it from Facebook when published/scheduled there."""
    post = db.scalar(
        select(ScheduledPost).where(
            ScheduledPost.id == post_id,
            ScheduledPost.workspace_id == ctx.workspace_id,
        )
    )
    if post is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Scheduled post not found.",
        )

    deleted_on_facebook = False
    facebook_warning: Optional[str] = None
    if post.meta_post_id and post.facebook_page_id:
        page = db.scalar(
            select(FacebookPage).where(
                FacebookPage.id == post.facebook_page_id,
                FacebookPage.workspace_id == ctx.workspace_id,
            )
        )
        if page is not None and page.is_connected and page.encrypted_page_access_token:
            try:
                page_token = decrypt_token(page.encrypted_page_access_token)
                delete_facebook_page_post(post.meta_post_id, page_token)
                deleted_on_facebook = True
            except MetaGraphError as exc:
                # Code 100 means the post was already deleted directly on Facebook.
                if exc.code == 100:
                    facebook_warning = "Post was already removed on Facebook."
                else:
                    raise HTTPException(
                        status_code=status.HTTP_502_BAD_GATEWAY,
                        detail=f"Unable to delete post from Facebook: {exc}",
                    ) from exc
            except Exception as exc:
                raise HTTPException(
                    status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                    detail="Unable to decrypt stored Facebook Page token to delete post.",
                ) from exc
        else:
            facebook_warning = "Facebook Page is disconnected; removed locally only."

    db.delete(post)
    db.commit()
    return {
        "deleted": True,
        "id": str(post_id),
        "deleted_on_facebook": deleted_on_facebook,
        "facebook_warning": facebook_warning,
    }
