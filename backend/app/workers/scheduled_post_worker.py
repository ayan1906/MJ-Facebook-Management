"""PostgreSQL-backed scheduled Facebook Page publishing worker.

Run as a separate Render Background Worker process (NOT inside FastAPI web workers):
    python -m app.workers.scheduled_post_worker

Safety guarantees:
- Atomic job claiming using `FOR UPDATE SKIP LOCKED` on PostgreSQL (and conditional
  atomic UPDATE on SQLite/other dialects) so concurrent workers cannot double-claim.
- Ambiguous post-dispatch errors (timeouts/dropped responses) move posts to
  `needs_review` instead of blindly retrying and risking duplicate Facebook posts.
- Stale `publishing` leases also move to `needs_review` after worker crash recovery.
- Bounded exponential backoff retry ONLY for definite transient failures.
- Never logs access tokens, app secrets, or full post message bodies.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import logging
import os
import signal
import socket
import threading
import time
import uuid

from sqlalchemy import and_, or_, select, update
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session, sessionmaker

from app.api.v1.scheduled_posts import _classify_media_url, _parse_granted_permissions
from app.core.encryption import TokenEncryptionError, decrypt_token
from app.database.session import SessionLocal as DefaultSessionLocal
from app.integrations.meta_graph import MetaGraphError, publish_facebook_page_post
from app.models.facebook_page import FacebookPage
from app.models.scheduled_post import ScheduledPost
from app.models.workspace import Workspace
from app.services.subscription_service import ensure_utc, get_current_subscription
from app.services.usage_service import check_usage_limit

logger = logging.getLogger("mj.scheduled_post_worker")

DEFAULT_POLL_SECONDS = 20
DEFAULT_BATCH_SIZE = 10
DEFAULT_MAX_ATTEMPTS = 3
DEFAULT_LEASE_SECONDS = 300
BASE_RETRY_SECONDS = 30
MAX_RETRY_SECONDS = 3600


def _read_int_env(name: str, default: int, *, minimum: int, maximum: int) -> int:
    raw = (os.getenv(name) or "").strip()
    if not raw:
        return default
    try:
        value = int(raw)
    except ValueError:
        return default
    return max(minimum, min(maximum, value))


def make_worker_id() -> str:
    host = socket.gethostname()[:48]
    return f"post-worker-{host}-{os.getpid()}-{uuid.uuid4().hex[:8]}"


def compute_backoff_seconds(attempt_count: int) -> int:
    exponent = max(0, attempt_count - 1)
    return min(MAX_RETRY_SECONDS, BASE_RETRY_SECONDS * (2**exponent))


def _is_postgresql(db: Session) -> bool:
    bind = db.get_bind()
    return bind is not None and bind.dialect.name == "postgresql"


def recover_stale_leases(
    db: Session,
    *,
    lease_seconds: int = DEFAULT_LEASE_SECONDS,
    now: datetime | None = None,
) -> int:
    """Move abandoned `publishing` rows to `needs_review` after lease expiry.

    Because the crashed worker may have already sent the HTTP POST to Meta,
    stale rows are NEVER automatically reset to `scheduled`.
    """
    ref_now = ensure_utc(now) if now is not None else datetime.now(timezone.utc)
    cutoff = ref_now - timedelta(seconds=lease_seconds)

    stmt = (
        update(ScheduledPost)
        .where(
            ScheduledPost.status == "publishing",
            or_(
                and_(
                    ScheduledPost.locked_at.is_not(None),
                    ScheduledPost.locked_at <= cutoff,
                ),
                and_(
                    ScheduledPost.locked_at.is_(None),
                    ScheduledPost.updated_at <= cutoff,
                ),
            ),
        )
        .values(
            status="needs_review",
            next_retry_at=None,
            locked_at=None,
            locked_by=None,
            error_message=(
                "Publishing lease expired before completion. "
                "Verify on Facebook before retrying to avoid duplicate posts."
            ),
        )
        .execution_options(synchronize_session=False)
    )
    res = db.execute(stmt)
    db.commit()
    recovered = int(res.rowcount or 0)
    if recovered:
        logger.warning("scheduled_post_stale_leases_recovered count=%d", recovered)
    return recovered


def claim_due_posts(
    db: Session,
    *,
    worker_id: str,
    batch_size: int = DEFAULT_BATCH_SIZE,
    now: datetime | None = None,
) -> list[uuid.UUID]:
    """Atomically claim due scheduled posts for publishing.

    Uses `FOR UPDATE SKIP LOCKED` on PostgreSQL so parallel workers skip already
    locked rows cleanly. On SQLite/other dialects, falls back to conditional atomic
    UPDATE with rowcount check so two concurrent threads cannot claim the same row.
    """
    ref_now = ensure_utc(now) if now is not None else datetime.now(timezone.utc)
    due_filter = and_(
        ScheduledPost.status == "scheduled",
        # Skip posts already natively scheduled on Facebook so we never duplicate-publish them.
        ScheduledPost.meta_post_id.is_(None),
        ScheduledPost.scheduled_for <= ref_now,
        or_(
            ScheduledPost.next_retry_at.is_(None),
            ScheduledPost.next_retry_at <= ref_now,
        ),
    )

    if _is_postgresql(db):
        rows = list(
            db.scalars(
                select(ScheduledPost)
                .where(due_filter)
                .order_by(ScheduledPost.scheduled_for.asc(), ScheduledPost.created_at.asc())
                .limit(batch_size)
                .with_for_update(skip_locked=True)
            ).all()
        )
        claimed_ids: list[uuid.UUID] = []
        for post in rows:
            # Handle legacy naive timestamps conservatively in UTC before dispatch.
            if ensure_utc(post.scheduled_for) > ref_now:
                continue
            post.status = "publishing"
            post.locked_at = ref_now
            post.locked_by = worker_id
            post.attempt_count = int(post.attempt_count or 0) + 1
            claimed_ids.append(post.id)
        db.commit()
        return claimed_ids

    # Non-PostgreSQL fallback (SQLite tests): select candidates, then atomically claim one-by-one.
    candidate_ids = list(
        db.scalars(
            select(ScheduledPost.id)
            .where(due_filter)
            .order_by(ScheduledPost.scheduled_for.asc(), ScheduledPost.created_at.asc())
            .limit(batch_size)
        ).all()
    )
    claimed_ids = []
    for post_id in candidate_ids:
        res = db.execute(
            update(ScheduledPost)
            .where(
                ScheduledPost.id == post_id,
                ScheduledPost.status == "scheduled",
                ScheduledPost.meta_post_id.is_(None),
                ScheduledPost.scheduled_for <= ref_now,
                or_(
                    ScheduledPost.next_retry_at.is_(None),
                    ScheduledPost.next_retry_at <= ref_now,
                ),
            )
            .values(
                status="publishing",
                locked_at=ref_now,
                locked_by=worker_id,
                attempt_count=ScheduledPost.attempt_count + 1,
            )
            .execution_options(synchronize_session=False)
        )
        db.commit()
        if int(res.rowcount or 0) == 1:
            claimed_ids.append(post_id)
    return claimed_ids


def _finalize_post(
    db: Session,
    post: ScheduledPost,
    *,
    status: str,
    error_message: str | None = None,
    meta_post_id: str | None = None,
    published_at: datetime | None = None,
    next_retry_at: datetime | None = None,
) -> str:
    post.status = status
    post.error_message = error_message
    post.next_retry_at = next_retry_at
    post.locked_at = None
    post.locked_by = None
    if meta_post_id is not None:
        post.meta_post_id = meta_post_id
    if published_at is not None:
        post.published_at = published_at
    db.commit()
    return status


def _finalize_post_after_meta_success(
    db: Session,
    post: ScheduledPost,
    *,
    meta_post_id: str | None,
    published_at: datetime,
) -> str:
    """Persist published state after Meta accepted the post.

    Retries the local DB commit once on transient SQLAlchemy errors so we do not
    lose `meta_post_id`. If persistence still fails, logs a critical reconciliation
    record and lets the stale-lease guard move the row to `needs_review` (never retry).
    """
    post_id = post.id
    workspace_id = post.workspace_id
    try:
        return _finalize_post(
            db,
            post,
            status="published",
            error_message=None,
            meta_post_id=meta_post_id,
            published_at=published_at,
        )
    except SQLAlchemyError:
        db.rollback()
        try:
            refreshed = db.scalar(select(ScheduledPost).where(ScheduledPost.id == post_id))
            if refreshed is None:
                logger.critical(
                    "scheduled_post_db_finalize_failed post=%s ws=%s meta_post_id=%s published_at=%s reason=row_missing",
                    post_id,
                    workspace_id,
                    meta_post_id,
                    published_at.isoformat(),
                )
                raise
            return _finalize_post(
                db,
                refreshed,
                status="published",
                error_message=None,
                meta_post_id=meta_post_id,
                published_at=published_at,
            )
        except SQLAlchemyError:
            db.rollback()
            logger.critical(
                "scheduled_post_db_finalize_failed post=%s ws=%s meta_post_id=%s published_at=%s reason=commit_failed",
                post_id,
                workspace_id,
                meta_post_id,
                published_at.isoformat(),
            )
            raise


def process_claimed_post(
    db: Session,
    post_id: uuid.UUID,
    *,
    worker_id: str,
    max_attempts: int = DEFAULT_MAX_ATTEMPTS,
    now: datetime | None = None,
) -> str:
    """Validate and publish a single previously claimed scheduled post."""
    ref_now = ensure_utc(now) if now is not None else datetime.now(timezone.utc)
    post = db.scalar(select(ScheduledPost).where(ScheduledPost.id == post_id))
    if post is None:
        return "missing"
    if post.status != "publishing" or post.locked_by != worker_id:
        return "skipped"

    if post.meta_post_id:
        return _finalize_post(
            db,
            post,
            status="published",
            error_message=None,
            published_at=post.published_at or ref_now,
        )

    workspace = db.scalar(select(Workspace).where(Workspace.id == post.workspace_id))
    if workspace is None or workspace.status != "active":
        logger.info("scheduled_post_failed post=%s ws=%s reason=workspace_inactive", post.id, post.workspace_id)
        return _finalize_post(db, post, status="failed", error_message="Workspace is inactive or missing.")

    if post.facebook_page_id is None:
        return _finalize_post(
            db,
            post,
            status="failed",
            error_message="No Facebook Page is assigned to this scheduled post.",
        )

    # Strictly enforce workspace ownership of the target Facebook Page.
    page = db.scalar(
        select(FacebookPage).where(
            FacebookPage.id == post.facebook_page_id,
            FacebookPage.workspace_id == post.workspace_id,
        )
    )
    if page is None:
        logger.warning("scheduled_post_failed post=%s ws=%s reason=page_workspace_mismatch", post.id, post.workspace_id)
        return _finalize_post(
            db,
            post,
            status="failed",
            error_message="Assigned Facebook Page does not belong to this workspace.",
        )

    if not page.is_connected or page.connection_status == "disconnected":
        return _finalize_post(
            db,
            post,
            status="failed",
            error_message="Assigned Facebook Page is disconnected. Reconnect it to publish.",
        )

    if page.token_is_valid is False:
        return _finalize_post(
            db,
            post,
            status="failed",
            error_message="Facebook Page token is expired or invalid. Reconnect the Page.",
        )

    if not page.encrypted_page_access_token:
        return _finalize_post(
            db,
            post,
            status="failed",
            error_message="No Facebook Page access token is stored for this Page.",
        )

    perms = _parse_granted_permissions(page.granted_permissions)
    if "pages_manage_posts" not in perms:
        return _finalize_post(
            db,
            post,
            status="failed",
            error_message="Facebook Page is missing the 'pages_manage_posts' permission.",
        )

    # Validate subscription state and prevent publishing above a downgraded quota.
    # Creation already consumed 1 unit of 'scheduled_posts', so increment=0 avoids double-charging.
    get_current_subscription(db, post.workspace_id, expire_if_due=True)
    quota = check_usage_limit(db, post.workspace_id, "scheduled_posts", increment=0)
    if quota.limit is not None and quota.used > quota.limit:
        logger.info(
            "scheduled_post_failed post=%s ws=%s reason=quota_exceeded used=%s limit=%s",
            post.id,
            post.workspace_id,
            quota.used,
            quota.limit,
        )
        return _finalize_post(
            db,
            post,
            status="failed",
            error_message="Workspace has exceeded its monthly scheduled posts limit. Upgrade your plan to publish.",
        )

    try:
        page_token = decrypt_token(page.encrypted_page_access_token)
    except TokenEncryptionError:
        return _finalize_post(
            db,
            post,
            status="failed",
            error_message="Unable to decrypt stored Facebook Page access token. Reconnect the Page.",
        )

    image_url, link_url = _classify_media_url(post.media_url)
    if not (post.content or "").strip() and not image_url and not link_url:
        return _finalize_post(
            db,
            post,
            status="failed",
            error_message="Post content and media URL are empty.",
        )

    started = time.monotonic()

    try:
        result = publish_facebook_page_post(
            page.fb_page_id,
            page_token,
            message=post.content,
            link=link_url,
            image_url=image_url,
        )
    except MetaGraphError as exc:
        elapsed_ms = int((time.monotonic() - started) * 1000)
        attempts = int(post.attempt_count or 1)
        if exc.category == "ambiguous_timeout":
            logger.warning(
                "scheduled_post_needs_review post=%s ws=%s page=%s attempt=%d elapsed_ms=%d category=%s",
                post.id,
                post.workspace_id,
                page.fb_page_id,
                attempts,
                elapsed_ms,
                exc.category,
            )
            return _finalize_post(db, post, status="needs_review", error_message=str(exc))

        if exc.category == "temporary_error" and attempts < max_attempts:
            delay = compute_backoff_seconds(attempts)
            retry_at = ref_now + timedelta(seconds=delay)
            logger.info(
                "scheduled_post_retry_scheduled post=%s ws=%s page=%s attempt=%d retry_in=%ds code=%s",
                post.id,
                post.workspace_id,
                page.fb_page_id,
                attempts,
                delay,
                exc.code,
            )
            return _finalize_post(
                db,
                post,
                status="scheduled",
                error_message=str(exc),
                next_retry_at=retry_at,
            )

        logger.warning(
            "scheduled_post_failed post=%s ws=%s page=%s attempt=%d elapsed_ms=%d category=%s code=%s",
            post.id,
            post.workspace_id,
            page.fb_page_id,
            attempts,
            elapsed_ms,
            exc.category,
            exc.code,
        )
        return _finalize_post(db, post, status="failed", error_message=str(exc))
    except Exception:
        # Unexpected post-dispatch failure: fail safe to needs_review so we never duplicate-post.
        logger.exception("scheduled_post_unexpected_error post=%s ws=%s", post.id, post.workspace_id)
        return _finalize_post(
            db,
            post,
            status="needs_review",
            error_message="Unexpected error during publishing. Verify on Facebook before retrying.",
        )

    elapsed_ms = int((time.monotonic() - started) * 1000)
    meta_post_id = result.get("meta_post_id")
    logger.info(
        "scheduled_post_published post=%s ws=%s page=%s meta_post_id=%s attempt=%d elapsed_ms=%d",
        post.id,
        post.workspace_id,
        page.fb_page_id,
        meta_post_id,
        int(post.attempt_count or 1),
        elapsed_ms,
    )
    return _finalize_post_after_meta_success(
        db,
        post,
        meta_post_id=meta_post_id,
        published_at=ref_now,
    )


def run_worker_cycle(
    session_factory: sessionmaker | None = None,
    *,
    worker_id: str | None = None,
    batch_size: int = DEFAULT_BATCH_SIZE,
    max_attempts: int = DEFAULT_MAX_ATTEMPTS,
    lease_seconds: int = DEFAULT_LEASE_SECONDS,
    now: datetime | None = None,
) -> dict[str, int]:
    """Execute a single recovery + claim + publish pass."""
    factory = session_factory or DefaultSessionLocal
    if factory is None:
        logger.error("scheduled_post_worker_no_database_session_factory")
        return {"recovered": 0, "claimed": 0, "published": 0, "retried": 0, "failed": 0, "needs_review": 0}

    wid = worker_id or make_worker_id()
    stats = {"recovered": 0, "claimed": 0, "published": 0, "retried": 0, "failed": 0, "needs_review": 0}

    with factory() as db:
        stats["recovered"] = recover_stale_leases(db, lease_seconds=lease_seconds, now=now)
        claimed_ids = claim_due_posts(db, worker_id=wid, batch_size=batch_size, now=now)
        stats["claimed"] = len(claimed_ids)

    for post_id in claimed_ids:
        with factory() as db:
            outcome = process_claimed_post(
                db,
                post_id,
                worker_id=wid,
                max_attempts=max_attempts,
                now=now,
            )
            if outcome == "published":
                stats["published"] += 1
            elif outcome == "scheduled":
                stats["retried"] += 1
            elif outcome == "failed":
                stats["failed"] += 1
            elif outcome == "needs_review":
                stats["needs_review"] += 1

    return stats


def run_worker_forever(
    stop_event: threading.Event | None = None,
    *,
    session_factory: sessionmaker | None = None,
    poll_seconds: int | None = None,
    batch_size: int | None = None,
    max_attempts: int | None = None,
    lease_seconds: int | None = None,
    worker_id: str | None = None,
) -> None:
    """Continuously poll for due scheduled posts until stop_event is set."""
    stop = stop_event or threading.Event()
    interval = (
        poll_seconds
        if poll_seconds is not None
        else _read_int_env("SCHEDULED_POST_WORKER_POLL_SECONDS", DEFAULT_POLL_SECONDS, minimum=5, maximum=300)
    )
    batch = (
        batch_size
        if batch_size is not None
        else _read_int_env("SCHEDULED_POST_WORKER_BATCH_SIZE", DEFAULT_BATCH_SIZE, minimum=1, maximum=100)
    )
    attempts = (
        max_attempts
        if max_attempts is not None
        else _read_int_env("SCHEDULED_POST_WORKER_MAX_ATTEMPTS", DEFAULT_MAX_ATTEMPTS, minimum=1, maximum=10)
    )
    lease = (
        lease_seconds
        if lease_seconds is not None
        else _read_int_env("SCHEDULED_POST_WORKER_LEASE_SECONDS", DEFAULT_LEASE_SECONDS, minimum=60, maximum=3600)
    )
    wid = worker_id or make_worker_id()

    logger.info(
        "scheduled_post_worker_started worker_id=%s poll_seconds=%d batch_size=%d max_attempts=%d lease_seconds=%d",
        wid,
        interval,
        batch,
        attempts,
        lease,
    )

    while not stop.is_set():
        try:
            stats = run_worker_cycle(
                session_factory=session_factory,
                worker_id=wid,
                batch_size=batch,
                max_attempts=attempts,
                lease_seconds=lease,
            )
            if stats["claimed"] or stats["recovered"]:
                logger.info("scheduled_post_worker_cycle worker_id=%s %s", wid, stats)
        except Exception:
            logger.exception("scheduled_post_worker_cycle_error worker_id=%s", wid)

        stop.wait(timeout=interval)

    logger.info("scheduled_post_worker_stopped worker_id=%s", wid)


def main() -> None:
    logging.basicConfig(
        level=os.getenv("LOG_LEVEL", "INFO"),
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )
    stop_event = threading.Event()

    def _handle_signal(signum, _frame):
        logger.info("scheduled_post_worker_shutdown_signal signal=%s", signum)
        stop_event.set()

    signal.signal(signal.SIGTERM, _handle_signal)
    signal.signal(signal.SIGINT, _handle_signal)

    run_worker_forever(stop_event)


if __name__ == "__main__":
    main()
