import asyncio
from datetime import datetime, timedelta, timezone
import json
import logging

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.encryption import TokenEncryptionError, decrypt_token
from app.database.session import SessionLocal
from app.integrations.meta_graph import (
    REQUIRED_META_PERMISSIONS,
    MetaGraphError,
    debug_access_token,
    fetch_page_metadata,
)
from app.models.facebook_page import FacebookPage

logger = logging.getLogger(__name__)


def compute_missing_permissions(granted_permissions: list[str]) -> list[dict[str, str]]:
    granted_set = set(granted_permissions or [])
    return [
        {"permission": perm, "feature": feature}
        for perm, feature in REQUIRED_META_PERMISSIONS.items()
        if perm not in granted_set
    ]


def apply_token_debug_metadata(page: FacebookPage, debug_info: dict, now: datetime) -> None:
    """Persist safe token metadata returned from Meta /debug_token."""
    page.token_type = debug_info.get("type")
    page.token_is_valid = bool(debug_info.get("is_valid"))
    page.token_expires_at = debug_info.get("expires_at")
    page.data_access_expires_at = debug_info.get("data_access_expires_at")
    page.token_issued_at = debug_info.get("issued_at")
    page.token_last_checked_at = now
    scopes = debug_info.get("scopes")
    if isinstance(scopes, list) and scopes:
        page.granted_permissions = json.dumps(scopes)


def _friendly_reauth_message(error_code: int | None, error_subcode: int | None) -> str:
    if error_subcode == 460:
        return "Your Facebook password changed. Please reconnect this Page."
    if error_subcode == 458:
        return "The MJ app was removed from your Facebook account. Please reconnect this Page."
    if error_subcode == 463:
        return "Your Facebook authorization expired. Please reconnect this Page."
    if error_subcode in {459, 490}:
        return "Facebook requires you to verify your account before reconnecting this Page."
    if error_code in {190, 102}:
        return "Facebook authorization expired or was revoked. Please reconnect this Page."
    return "Facebook requires reauthorization for this Page. Please reconnect."


def inspect_and_sync_page(
    db: Session,
    page: FacebookPage,
    *,
    include_metadata: bool = True,
) -> tuple[FacebookPage, MetaGraphError | None]:
    """Validate a connected Page's stored token via /debug_token and optionally sync metadata.

    Only marks the Page for reauthorization when Meta genuinely reports an invalid/revoked token.
    Temporary network errors and rate limits leave the connection intact as temporarily_unavailable.
    """
    now = datetime.now(timezone.utc)
    if not page.encrypted_page_access_token:
        page.connection_status = "needs_reauthorization"
        page.token_is_valid = False
        page.is_connected = False
        page.automation_enabled = False
        page.token_last_checked_at = now
        page.last_health_check_status = "needs_reauth"
        page.last_error = "Stored Page authorization is missing. Please reconnect Facebook."
        db.commit()
        return page, MetaGraphError(page.last_error, category="needs_reauth", is_auth_error=True)

    try:
        token = decrypt_token(page.encrypted_page_access_token)
    except TokenEncryptionError:
        page.connection_status = "needs_reauthorization"
        page.token_is_valid = False
        page.automation_enabled = False
        page.token_last_checked_at = now
        page.last_health_check_status = "needs_reauth"
        page.last_error = "Stored authorization could not be verified. Please reconnect Facebook."
        db.commit()
        return page, MetaGraphError(page.last_error, category="needs_reauth", is_auth_error=True)

    settings = get_settings()
    try:
        debug_info = debug_access_token(token)
    except MetaGraphError as exc:
        page.token_last_checked_at = now
        if exc.category == "temporary_error":
            page.connection_status = "temporarily_unavailable"
            page.last_health_check_status = "temporary_error"
            page.last_error = "Meta is temporarily unavailable. Will retry automatically."
        elif exc.category == "needs_reauth":
            page.connection_status = "needs_reauthorization"
            page.token_is_valid = False
            page.automation_enabled = False
            page.last_health_check_status = "needs_reauth"
            page.last_error = _friendly_reauth_message(exc.code, exc.subcode)
        elif exc.category == "app_access_blocked":
            # /debug_token uses the App Access Token, which Meta can restrict (5258005)
            # even when the Page token itself still works for Posts, Comments & Messenger.
            try:
                meta = fetch_page_metadata(page.fb_page_id, token)
            except MetaGraphError as meta_exc:
                if meta_exc.category == "needs_reauth":
                    page.connection_status = "needs_reauthorization"
                    page.token_is_valid = False
                    page.automation_enabled = False
                    page.last_health_check_status = "needs_reauth"
                    page.last_error = _friendly_reauth_message(meta_exc.code, meta_exc.subcode)
                else:
                    page.connection_status = "temporarily_unavailable"
                    page.last_health_check_status = "app_access_blocked"
                    page.last_error = (
                        "Meta blocked API access for this app or developer account "
                        "(code 200 / subcode 5258005). Complete Account Confirmation or "
                        "check App Dashboard alerts in Meta for Developers."
                    )
                db.commit()
                return page, meta_exc

            page.name = meta.get("name") or page.name
            page.category = meta.get("category") or page.category
            page.profile_picture_url = meta.get("picture_url") or page.profile_picture_url
            page.last_synced_at = now
            page.token_is_valid = True
            page.connection_status = "connected"
            page.is_connected = True
            page.last_health_check_status = "ok"
            page.last_error = None
            db.commit()
            return page, None
        elif exc.category == "permission_missing":
            page.connection_status = "permission_missing"
            page.last_health_check_status = "permission_missing"
            page.last_error = "Required Facebook permissions are missing. Please reconnect to grant access."
        else:
            page.last_health_check_status = "temporary_error"
            page.last_error = str(exc)
        db.commit()
        return page, exc

    apply_token_debug_metadata(page, debug_info, now)

    expected_app_id = settings.meta_app_id.strip()
    if debug_info.get("app_id") and expected_app_id and debug_info["app_id"] != expected_app_id:
        page.connection_status = "needs_reauthorization"
        page.token_is_valid = False
        page.automation_enabled = False
        page.last_health_check_status = "needs_reauth"
        page.last_error = "Page connection belongs to a different Meta app. Please reconnect."
        db.commit()
        return page, MetaGraphError(page.last_error, category="needs_reauth", is_auth_error=True)

    if debug_info.get("profile_id") and debug_info["profile_id"] != page.fb_page_id:
        page.connection_status = "needs_reauthorization"
        page.token_is_valid = False
        page.automation_enabled = False
        page.last_health_check_status = "needs_reauth"
        page.last_error = "Stored token does not match this Facebook Page. Please reconnect."
        db.commit()
        return page, MetaGraphError(page.last_error, category="needs_reauth", is_auth_error=True)

    if not debug_info.get("is_valid"):
        page.connection_status = "needs_reauthorization"
        page.automation_enabled = False
        page.last_health_check_status = "needs_reauth"
        page.last_error = _friendly_reauth_message(
            debug_info.get("error_code"),
            debug_info.get("error_subcode"),
        )
        db.commit()
        return page, MetaGraphError(page.last_error, category="needs_reauth", is_auth_error=True)

    data_exp = debug_info.get("data_access_expires_at")
    if data_exp is not None and data_exp <= now:
        page.connection_status = "needs_reauthorization"
        page.automation_enabled = False
        page.last_health_check_status = "needs_reauth"
        page.last_error = "Facebook data access window expired (90 days). Please reconnect this Page."
        db.commit()
        return page, MetaGraphError(page.last_error, category="needs_reauth", is_auth_error=True)

    # Check if required permissions were revoked
    scopes = debug_info.get("scopes") or []
    missing = compute_missing_permissions(scopes)
    if missing:
        missing_names = ", ".join(m["permission"] for m in missing)
        page.connection_status = "permission_missing"
        page.is_connected = True
        page.last_health_check_status = "permission_missing"
        page.last_error = f"Missing required permissions: {missing_names}. Please reconnect to restore full access."
    else:
        page.connection_status = "connected"
        page.is_connected = True
        page.last_health_check_status = "ok"
        page.last_error = None

    if include_metadata:
        try:
            meta = fetch_page_metadata(page.fb_page_id, token)
            page.name = meta.get("name") or page.name
            page.category = meta.get("category") or page.category
            page.profile_picture_url = meta.get("picture_url") or page.profile_picture_url
            page.last_synced_at = now
        except MetaGraphError as exc:
            if exc.category == "needs_reauth":
                page.connection_status = "needs_reauthorization"
                page.token_is_valid = False
                page.automation_enabled = False
                page.last_health_check_status = "needs_reauth"
                page.last_error = _friendly_reauth_message(exc.code, exc.subcode)
                db.commit()
                return page, exc
            if exc.category == "permission_missing":
                page.connection_status = "permission_missing"
                page.last_health_check_status = "permission_missing"
                page.last_error = "Required Facebook permissions are missing. Please reconnect."
                db.commit()
                return page, exc
            if exc.category == "temporary_error":
                page.connection_status = "temporarily_unavailable"
                page.last_health_check_status = "temporary_error"
                page.last_error = "Meta is temporarily unavailable. Will retry automatically."
                db.commit()
                return page, exc
            # For invalid_request (e.g. schema/field bug), NEVER mark token expired!
            logger.warning("Non-auth Meta metadata error for page %s: code=%s", page.fb_page_id, exc.code)
            page.last_error = None

    db.commit()
    return page, None


def run_periodic_token_health_check() -> int:
    """Validate stale connected Page tokens without unnecessary Meta API calls."""
    settings = get_settings()
    if not settings.is_meta_oauth_configured or SessionLocal is None:
        return 0

    interval = max(15, settings.meta_health_check_interval_minutes)
    cutoff = datetime.now(timezone.utc) - timedelta(minutes=interval)

    checked = 0
    with SessionLocal() as db:
        pages = db.scalars(
            select(FacebookPage)
            .where(
                FacebookPage.is_connected.is_(True),
                FacebookPage.encrypted_page_access_token.is_not(None),
                FacebookPage.connection_status.in_(
                    ["connected", "temporarily_unavailable", "permission_missing"]
                ),
                or_(
                    FacebookPage.token_last_checked_at.is_(None),
                    FacebookPage.token_last_checked_at < cutoff,
                ),
            )
            .limit(25)
        ).all()

        for page in pages:
            try:
                inspect_and_sync_page(db, page, include_metadata=False)
                checked += 1
            except Exception:
                logger.exception("Unexpected error during token health check for page %s", page.id)

    return checked


async def token_health_monitor_loop(stop_event: asyncio.Event) -> None:
    """Lightweight asyncio background loop for periodic Page token health monitoring."""
    while not stop_event.is_set():
        try:
            await asyncio.to_thread(run_periodic_token_health_check)
        except Exception:
            logger.exception("Token health monitor iteration failed.")
        try:
            await asyncio.wait_for(stop_event.wait(), timeout=15 * 60)
        except asyncio.TimeoutError:
            continue
