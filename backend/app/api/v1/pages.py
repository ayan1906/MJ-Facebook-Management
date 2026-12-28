from datetime import datetime, timedelta, timezone
import json
import secrets
from typing import Any, Optional
from urllib.parse import urlencode
import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.responses import RedirectResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.encryption import TokenEncryptionError, decrypt_token, encrypt_token
from app.core.security import get_current_user
from app.database.session import get_db
from app.integrations.meta_graph import (
    REQUIRED_META_PERMISSIONS,
    MetaGraphError,
    build_meta_oauth_url,
    debug_access_token,
    exchange_code_for_token,
    exchange_for_long_lived_user_token,
    fetch_accessible_pages,
    fetch_page_posts,
    fetch_user_permissions,
)
from app.models.facebook_page import FacebookPage
from app.models.meta_oauth import MetaOAuthSession
from app.models.user import User
from app.schemas.pages import (
    AvailablePageOut,
    ConnectedPageOut,
    ConnectPagesRequest,
    MissingPermissionInfo,
    PageAutomationToggle,
    PageMessengerAutomationToggle,
)
from app.services.comment_automation_service import (
    check_page_automation_readiness,
)
from app.services.messenger_automation_service import (
    check_page_messenger_readiness,
    sync_page_all_webhook_subscriptions,
)
from app.services.token_health_service import (
    apply_token_debug_metadata,
    compute_missing_permissions,
    inspect_and_sync_page,
)
from app.services.usage_service import SubscriptionLimitExceededError, enforce_usage_limit

router = APIRouter(prefix="/pages", tags=["pages"])


def _serialize_page(page: FacebookPage) -> ConnectedPageOut:
    granted = json.loads(page.granted_permissions) if page.granted_permissions else []
    missing = [
        MissingPermissionInfo(**item)
        for item in compute_missing_permissions(granted)
    ] if page.is_connected else []
    sub_fields = (
        json.loads(page.webhook_subscribed_fields)
        if page.webhook_subscribed_fields
        else []
    )
    ready, blockers = check_page_automation_readiness(page)
    ms_ready, ms_blockers = check_page_messenger_readiness(page)
    return ConnectedPageOut(
        id=str(page.id),
        fb_page_id=page.fb_page_id,
        name=page.name,
        category=page.category,
        profile_picture_url=page.profile_picture_url,
        connection_status=page.connection_status,
        is_connected=page.is_connected,
        automation_enabled=page.automation_enabled,
        messenger_automation_enabled=page.messenger_automation_enabled,
        granted_permissions=granted,
        missing_permissions=missing,
        available_page_tasks=json.loads(page.available_page_tasks)
        if page.available_page_tasks
        else [],
        connected_at=page.connected_at.isoformat() if page.connected_at else None,
        last_synced_at=page.last_synced_at.isoformat() if page.last_synced_at else None,
        token_type=page.token_type,
        token_is_valid=page.token_is_valid,
        token_expires_at=page.token_expires_at.isoformat() if page.token_expires_at else None,
        data_access_expires_at=page.data_access_expires_at.isoformat()
        if page.data_access_expires_at
        else None,
        token_last_checked_at=page.token_last_checked_at.isoformat()
        if page.token_last_checked_at
        else None,
        last_health_check_status=page.last_health_check_status,
        webhook_subscribed=page.webhook_subscribed,
        webhook_subscribed_fields=sub_fields,
        webhook_subscribed_at=page.webhook_subscribed_at.isoformat()
        if page.webhook_subscribed_at
        else None,
        webhook_last_error=page.webhook_last_error,
        automation_ready=ready,
        automation_blockers=blockers,
        messenger_automation_ready=ms_ready,
        messenger_automation_blockers=ms_blockers,
        last_error=page.last_error,
    )


def _frontend_pages_redirect(params: dict[str, str]) -> RedirectResponse:
    base = get_settings().frontend_url.rstrip("/")
    return RedirectResponse(url=f"{base}/pages?{urlencode(params)}", status_code=302)


@router.get("/connect/meta")
def initiate_meta_oauth(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Generate a secure OAuth state and return the Meta authorization URL."""
    state_token = secrets.token_urlsafe(32)
    expires_at = datetime.now(timezone.utc) + timedelta(minutes=10)

    oauth_session = MetaOAuthSession(
        workspace_id=current_user.workspace_id,
        user_id=current_user.id,
        state_token=state_token,
        status="pending",
        expires_at=expires_at,
    )
    db.add(oauth_session)
    db.commit()

    try:
        authorization_url = build_meta_oauth_url(state_token)
    except MetaGraphError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc

    return {
        "authorization_url": authorization_url,
        "required_permissions": [
            {"permission": k, "feature": v} for k, v in REQUIRED_META_PERMISSIONS.items()
        ],
    }


@router.get("/oauth/meta/callback")
def meta_oauth_callback(
    code: Optional[str] = Query(default=None),
    state: Optional[str] = Query(default=None),
    error: Optional[str] = Query(default=None),
    error_description: Optional[str] = Query(default=None),
    db: Session = Depends(get_db),
) -> RedirectResponse:
    """Validate OAuth state, exchange authorization code, and discover accessible Pages."""
    if not state:
        return _frontend_pages_redirect({"oauth": "error", "reason": "Missing OAuth state."})

    oauth_session = db.scalar(
        select(MetaOAuthSession).where(MetaOAuthSession.state_token == state)
    )
    if oauth_session is None or oauth_session.status != "pending":
        return _frontend_pages_redirect(
            {"oauth": "error", "reason": "Invalid or already used OAuth state."}
        )

    expires_at = oauth_session.expires_at
    if expires_at.tzinfo is None:
        expires_at = expires_at.replace(tzinfo=timezone.utc)
    if datetime.now(timezone.utc) > expires_at:
        oauth_session.status = "failed"
        oauth_session.error_message = "OAuth session expired. Please try again."
        db.commit()
        return _frontend_pages_redirect(
            {"oauth": "error", "reason": "OAuth session expired. Please try again."}
        )

    if error or not code:
        reason = error_description or (
            "Facebook authorization was cancelled or permissions were denied."
        )
        oauth_session.status = "failed"
        oauth_session.error_message = reason
        db.commit()
        return _frontend_pages_redirect({"oauth": "error", "reason": reason})

    try:
        token_data = exchange_code_for_token(code)
        short_lived_token = token_data.get("access_token") or ""
        if not short_lived_token:
            raise MetaGraphError("Meta did not return an access token.")

        # Exchange short-lived user token for a long-lived user token (~60 days)
        # so /me/accounts issues long-lived Page access tokens.
        long_lived_data = exchange_for_long_lived_user_token(short_lived_token)
        user_access_token = long_lived_data.get("access_token") or short_lived_token

        perms = fetch_user_permissions(user_access_token)
        pages = fetch_accessible_pages(user_access_token)

        oauth_session.encrypted_user_access_token = encrypt_token(user_access_token)
        oauth_session.granted_permissions = json.dumps(perms["granted"])
        oauth_session.discovered_pages_json = encrypt_token(json.dumps(pages))
        oauth_session.status = "ready"
        db.commit()
    except (MetaGraphError, TokenEncryptionError) as exc:
        oauth_session.status = "failed"
        oauth_session.error_message = str(exc)
        db.commit()
        return _frontend_pages_redirect({"oauth": "error", "reason": str(exc)})

    return _frontend_pages_redirect({"oauth": "select"})


@router.get("/available")
def get_available_pages(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Return discovered Facebook Pages for the current user's active OAuth session."""
    now = datetime.now(timezone.utc)
    oauth_session = db.scalar(
        select(MetaOAuthSession)
        .where(
            MetaOAuthSession.workspace_id == current_user.workspace_id,
            MetaOAuthSession.user_id == current_user.id,
            MetaOAuthSession.status == "ready",
            MetaOAuthSession.expires_at >= now,
        )
        .order_by(MetaOAuthSession.created_at.desc())
    )
    if oauth_session is None or not oauth_session.discovered_pages_json:
        return {
            "has_pending_selection": False,
            "pages": [],
            "granted_permissions": [],
            "missing_permissions": [],
        }

    try:
        raw_pages = json.loads(decrypt_token(oauth_session.discovered_pages_json))
    except TokenEncryptionError as exc:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=str(exc),
        ) from exc

    granted = (
        json.loads(oauth_session.granted_permissions)
        if oauth_session.granted_permissions
        else []
    )
    missing = [
        {"permission": perm, "feature": feature}
        for perm, feature in REQUIRED_META_PERMISSIONS.items()
        if perm not in granted
    ]

    page_ids = [p["fb_page_id"] for p in raw_pages if p.get("fb_page_id")]
    existing_map: dict[str, FacebookPage] = {}
    if page_ids:
        existing_rows = db.scalars(
            select(FacebookPage).where(FacebookPage.fb_page_id.in_(page_ids))
        ).all()
        existing_map = {r.fb_page_id: r for r in existing_rows}

    available_pages = []
    for item in raw_pages:
        fb_id = item["fb_page_id"]
        existing = existing_map.get(fb_id)
        already_connected = bool(
            existing
            and existing.workspace_id == current_user.workspace_id
            and existing.is_connected
            and existing.connection_status == "connected"
        )
        can_reconnect = bool(
            existing
            and existing.workspace_id == current_user.workspace_id
            and not already_connected
        )
        available_pages.append(
            AvailablePageOut(
                fb_page_id=fb_id,
                name=item["name"],
                category=item.get("category"),
                picture_url=item.get("picture_url"),
                tasks=item.get("tasks") or [],
                already_connected=already_connected,
                can_reconnect=can_reconnect,
            ).model_dump()
        )

    return {
        "has_pending_selection": True,
        "pages": available_pages,
        "granted_permissions": granted,
        "missing_permissions": missing,
    }


@router.post("/available/cancel")
def cancel_available_pages(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, bool]:
    """Cancel pending Page selection and discard temporary encrypted tokens."""
    sessions = db.scalars(
        select(MetaOAuthSession).where(
            MetaOAuthSession.workspace_id == current_user.workspace_id,
            MetaOAuthSession.user_id == current_user.id,
            MetaOAuthSession.status == "ready",
        )
    ).all()
    for s in sessions:
        s.status = "cancelled"
        s.encrypted_user_access_token = None
        s.discovered_pages_json = None
    db.commit()
    return {"cancelled": True}


@router.post("/connect")
def connect_selected_pages(
    payload: ConnectPagesRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Connect customer-selected Facebook Pages to the current workspace."""
    now = datetime.now(timezone.utc)
    oauth_session = db.scalar(
        select(MetaOAuthSession)
        .where(
            MetaOAuthSession.workspace_id == current_user.workspace_id,
            MetaOAuthSession.user_id == current_user.id,
            MetaOAuthSession.status == "ready",
            MetaOAuthSession.expires_at >= now,
        )
        .order_by(MetaOAuthSession.created_at.desc())
    )
    if oauth_session is None or not oauth_session.discovered_pages_json:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="No active Meta OAuth Page discovery session found. Please reconnect Facebook.",
        )

    raw_pages = json.loads(decrypt_token(oauth_session.discovered_pages_json))
    discovered_by_id = {p["fb_page_id"]: p for p in raw_pages}
    selected_ids = list(dict.fromkeys(payload.page_ids))

    connected_results: list[ConnectedPageOut] = []
    for fb_page_id in selected_ids:
        page_data = discovered_by_id.get(fb_page_id)
        if page_data is None:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Page {fb_page_id} was not part of your authorized Meta session.",
            )
        if not page_data.get("access_token"):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Meta did not provide an access token for Page {page_data['name']}.",
            )

        page_token = page_data["access_token"]
        debug_info: dict[str, Any] | None = None
        try:
            debug_info = debug_access_token(page_token)
        except MetaGraphError:
            debug_info = None

        settings = get_settings()
        if debug_info is not None:
            if (
                debug_info.get("app_id")
                and settings.meta_app_id.strip()
                and debug_info["app_id"] != settings.meta_app_id.strip()
            ):
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="Returned Page token does not match this application.",
                )
            if debug_info.get("profile_id") and debug_info["profile_id"] != fb_page_id:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="Returned Page token does not match the selected Facebook Page.",
                )
            if not debug_info.get("is_valid"):
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=f"Authorization for Page '{page_data['name']}' is not valid. Please reconnect.",
                )

        effective_scopes = (
            debug_info.get("scopes")
            if debug_info and debug_info.get("scopes")
            else (json.loads(oauth_session.granted_permissions) if oauth_session.granted_permissions else [])
        )
        missing_perms = compute_missing_permissions(effective_scopes)
        initial_status = "permission_missing" if missing_perms else "connected"
        initial_error = (
            f"Missing required permissions: {', '.join(m['permission'] for m in missing_perms)}."
            if missing_perms
            else None
        )

        existing = db.scalar(select(FacebookPage).where(FacebookPage.fb_page_id == fb_page_id))
        if existing is not None:
            if existing.workspace_id != current_user.workspace_id:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail=f"Page '{page_data['name']}' is already connected to another workspace.",
                )
            if existing.is_connected and existing.connection_status == "connected":
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail=f"Page '{page_data['name']}' is already connected to your workspace.",
                )
            # Reconnect previously disconnected/expired/permission_missing page
            existing.connected_by_user_id = current_user.id
            existing.name = page_data["name"]
            existing.category = page_data.get("category")
            existing.profile_picture_url = page_data.get("picture_url")
            existing.encrypted_page_access_token = encrypt_token(page_token)
            existing.connection_status = initial_status
            existing.granted_permissions = json.dumps(effective_scopes)
            existing.available_page_tasks = json.dumps(page_data.get("tasks") or [])
            existing.is_connected = True
            existing.automation_enabled = False
            existing.connected_at = now
            existing.last_synced_at = now
            existing.token_last_checked_at = now
            existing.last_health_check_status = (
                "permission_missing" if missing_perms else "ok"
            )
            existing.last_error = initial_error
            if debug_info is not None:
                apply_token_debug_metadata(existing, debug_info, now)
            db.flush()
            sync_page_all_webhook_subscriptions(
                db,
                existing,
                include_messenger=("pages_messaging" in effective_scopes),
            )
            ready, _ = check_page_automation_readiness(existing)
            existing.automation_enabled = ready
            connected_results.append(_serialize_page(existing))
        else:
            # Enforce plan connected-pages limit only when adding a NEW connected page
            try:
                enforce_usage_limit(db, current_user.workspace_id, "pages", increment=1)
            except SubscriptionLimitExceededError as exc:
                raise HTTPException(
                    status_code=exc.http_status,
                    detail=exc.to_payload(),
                ) from exc

            new_page = FacebookPage(
                workspace_id=current_user.workspace_id,
                connected_by_user_id=current_user.id,
                fb_page_id=fb_page_id,
                name=page_data["name"],
                category=page_data.get("category"),
                profile_picture_url=page_data.get("picture_url"),
                encrypted_page_access_token=encrypt_token(page_token),
                connection_status=initial_status,
                granted_permissions=json.dumps(effective_scopes),
                available_page_tasks=json.dumps(page_data.get("tasks") or []),
                is_connected=True,
                automation_enabled=False,
                connected_at=now,
                last_synced_at=now,
                token_last_checked_at=now,
                last_health_check_status=(
                    "permission_missing" if missing_perms else "ok"
                ),
                last_error=initial_error,
            )
            if debug_info is not None:
                apply_token_debug_metadata(new_page, debug_info, now)
            db.add(new_page)
            db.flush()
            sync_page_all_webhook_subscriptions(
                db,
                new_page,
                include_messenger=("pages_messaging" in effective_scopes),
            )
            ready, _ = check_page_automation_readiness(new_page)
            new_page.automation_enabled = ready
            connected_results.append(_serialize_page(new_page))

    oauth_session.status = "completed"
    oauth_session.encrypted_user_access_token = None
    oauth_session.discovered_pages_json = None
    db.commit()

    return {"connected": [p.model_dump() for p in connected_results]}


@router.get("")
def list_connected_pages(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """List Facebook Pages belonging to the authenticated user's workspace."""
    rows = db.scalars(
        select(FacebookPage)
        .where(FacebookPage.workspace_id == current_user.workspace_id)
        .order_by(FacebookPage.created_at.desc())
    ).all()
    return {"items": [_serialize_page(p).model_dump() for p in rows]}


@router.patch("/{page_id}/automation")
def toggle_customer_page_automation(
    page_id: uuid.UUID,
    payload: PageAutomationToggle,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Enable or disable automation for a Page owned by the current workspace."""
    page = db.scalar(select(FacebookPage).where(FacebookPage.id == page_id))
    if page is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Facebook Page not found.")
    if page.workspace_id != current_user.workspace_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You do not have access to this Facebook Page.",
        )
    if not page.is_connected or page.connection_status != "connected":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Reconnect this Facebook Page before enabling automation.",
        )

    if payload.automation_enabled:
        ready, blockers = check_page_automation_readiness(page)
        if not ready:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=" ".join(blockers),
            )

    page.automation_enabled = payload.automation_enabled
    db.commit()
    return _serialize_page(page).model_dump()


@router.patch("/{page_id}/messenger-automation")
def toggle_customer_page_messenger_automation(
    page_id: uuid.UUID,
    payload: PageMessengerAutomationToggle,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Enable or disable Messenger auto-reply independently from comment automation."""
    page = db.scalar(select(FacebookPage).where(FacebookPage.id == page_id))
    if page is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Facebook Page not found.")
    if page.workspace_id != current_user.workspace_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You do not have access to this Facebook Page.",
        )
    if not page.is_connected or page.connection_status != "connected":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Reconnect this Facebook Page before enabling Messenger automation.",
        )

    if payload.messenger_automation_enabled:
        ready, blockers = check_page_messenger_readiness(page)
        if not ready:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=" ".join(blockers),
            )

    page.messenger_automation_enabled = payload.messenger_automation_enabled
    db.commit()
    return _serialize_page(page).model_dump()


@router.post("/{page_id}/webhook/subscribe")
def subscribe_page_webhook(
    page_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Subscribe or re-subscribe a connected Page to Meta 'feed' and Messenger webhook events."""
    page = db.scalar(select(FacebookPage).where(FacebookPage.id == page_id))
    if page is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Facebook Page not found.")
    if page.workspace_id != current_user.workspace_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You do not have access to this Facebook Page.",
        )

    page, err = sync_page_all_webhook_subscriptions(db, page, include_messenger=True)
    if err is not None:
        status_code = (
            status.HTTP_503_SERVICE_UNAVAILABLE
            if err.category == "temporary_error"
            else status.HTTP_400_BAD_REQUEST
        )
        raise HTTPException(status_code=status_code, detail=page.webhook_last_error or str(err))

    return _serialize_page(page).model_dump()


@router.post("/{page_id}/sync")
def sync_connected_page(
    page_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Validate stored Page token via /debug_token and refresh Page metadata from Meta."""
    page = db.scalar(select(FacebookPage).where(FacebookPage.id == page_id))
    if page is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Facebook Page not found.")
    if page.workspace_id != current_user.workspace_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You do not have access to this Facebook Page.",
        )

    page, err = inspect_and_sync_page(db, page, include_metadata=True)
    if err is not None:
        status_code = (
            status.HTTP_503_SERVICE_UNAVAILABLE
            if err.category == "temporary_error"
            else status.HTTP_400_BAD_REQUEST
        )
        raise HTTPException(status_code=status_code, detail=page.last_error or str(err))

    return _serialize_page(page).model_dump()


@router.delete("/{page_id}")
def disconnect_customer_page(
    page_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Disconnect a Facebook Page and securely remove its encrypted token."""
    page = db.scalar(select(FacebookPage).where(FacebookPage.id == page_id))
    if page is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Facebook Page not found.")
    if page.workspace_id != current_user.workspace_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You do not have access to this Facebook Page.",
        )

    page.is_connected = False
    page.automation_enabled = False
    page.messenger_automation_enabled = False
    page.connection_status = "disconnected"
    page.encrypted_page_access_token = None
    page.token_is_valid = False
    page.token_type = None
    page.token_expires_at = None
    page.data_access_expires_at = None
    page.token_issued_at = None
    page.webhook_subscribed = False
    page.webhook_subscribed_fields = None
    page.webhook_subscribed_at = None
    page.webhook_last_error = None
    page.last_health_check_status = "disconnected"
    page.last_error = None
    db.commit()

    return _serialize_page(page).model_dump()


@router.get("/{page_id}/posts")
def list_page_posts(
    page_id: uuid.UUID,
    limit: int = Query(default=25, ge=1, le=50),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """List recent published posts for a connected Page to target post-specific rules."""
    page = db.scalar(select(FacebookPage).where(FacebookPage.id == page_id))
    if page is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Facebook Page not found.")
    if page.workspace_id != current_user.workspace_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You do not have access to this Facebook Page.",
        )
    if not page.is_connected or not page.encrypted_page_access_token:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Facebook Page is not actively connected.",
        )

    try:
        token = decrypt_token(page.encrypted_page_access_token)
        posts = fetch_page_posts(page.fb_page_id, token, limit=limit)
    except TokenEncryptionError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Stored Page authorization could not be decrypted. Please reconnect Facebook.",
        ) from exc
    except MetaGraphError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=str(exc),
        ) from exc

    return {"items": posts}
