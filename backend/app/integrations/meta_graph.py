from datetime import date, datetime, timedelta, timezone
import time
from typing import Any
from urllib.parse import urlencode

import httpx

from app.core.config import get_settings

REQUIRED_META_PERMISSIONS: dict[str, str] = {
    "pages_show_list": "Discover Facebook Pages you manage",
    "pages_read_engagement": "Read Page engagement and post metadata",
    "pages_read_user_content": "Read customer comments on Page posts",
    "pages_manage_engagement": "Reply to customer comments",
    "pages_messaging": "Read and reply to Facebook Messenger conversations",
    "pages_manage_metadata": "Manage Page webhook subscriptions and metadata",
}

# Separate optional-for-legacy-readiness dict so existing Comment/Messenger
# pages stay connected without flipping to permission_missing until reconnected.
POST_PUBLISH_META_PERMISSIONS: dict[str, str] = {
    "pages_manage_posts": "Create, edit, and publish posts on your Facebook Page",
}

# Optional insights scope requested during OAuth without breaking legacy pages
# connected before Phase 3 analytics. Missing access surfaces as permission_missing.
INSIGHTS_META_PERMISSIONS: dict[str, str] = {
    "read_insights": "Read Facebook Page and post performance insights",
}

_TRANSIENT_ERROR_CODES = {1, 2, 4, 17, 32, 341, 613}
_AMBIGUOUS_PUBLISH_ERROR_CODES = {1, 2}
_REAUTH_ERROR_CODES = {190, 102}
_REAUTH_SUBCODES = {458, 459, 460, 463, 464, 467, 490}
_PERMISSION_ERROR_CODES = {10, 200, 294}
_APP_BLOCKED_SUBCODES = {5258005}
_MESSAGING_WINDOW_SUBCODES = {2018278, 2018276, 2018109}

_shared_http_client: httpx.Client | None = None


def _get_shared_http_client() -> httpx.Client:
    """Reuse a keep-alive HTTP client to avoid repeated TLS handshakes to graph.facebook.com."""
    global _shared_http_client
    if _shared_http_client is None or _shared_http_client.is_closed:
        _shared_http_client = httpx.Client(
            timeout=httpx.Timeout(12.0, connect=4.0),
            limits=httpx.Limits(max_keepalive_connections=10, max_connections=20),
        )
    return _shared_http_client


class MetaGraphError(RuntimeError):
    """Safe Meta Graph API error that never exposes access tokens or app secrets."""

    def __init__(
        self,
        message: str,
        *,
        code: int | None = None,
        subcode: int | None = None,
        http_status: int | None = None,
        category: str = "unknown",
        is_auth_error: bool = False,
    ):
        super().__init__(message)
        self.code = code
        self.subcode = subcode
        self.http_status = http_status
        self.category = category
        self.is_auth_error = is_auth_error


def _graph_base_url() -> str:
    version = get_settings().meta_graph_api_version.strip() or "v27.0"
    return f"https://graph.facebook.com/{version}"


def _classify_meta_error(
    status_code: int,
    code: int | None,
    subcode: int | None,
    *,
    is_publish_write: bool = False,
) -> tuple[str, bool]:
    """Classify Meta API errors accurately so transient/field/window bugs never expire tokens.

    For POST publishing writes (`is_publish_write=True`), Meta error codes 1 and 2
    (generic unknown/temporary internal errors) as well as codeless 500/502/503/504
    responses are ambiguous because Meta or an upstream proxy may fail after already
    accepting the post. They are classified as `ambiguous_timeout` so callers move them
    to `needs_review` instead of blindly retrying. HTTP 429 and explicit Meta rate-limit
    codes (4, 17, 32, 341, 613) remain retryable (`temporary_error`).
    """
    if code in _REAUTH_ERROR_CODES or subcode in _REAUTH_SUBCODES:
        return "needs_reauth", True
    if code == 10 and subcode in _MESSAGING_WINDOW_SUBCODES:
        return "outside_window", False
    if code == 200 and subcode in _APP_BLOCKED_SUBCODES:
        return "app_access_blocked", False
    if code in _PERMISSION_ERROR_CODES or (isinstance(code, int) and 200 <= code <= 299):
        return "permission_missing", False
    if is_publish_write and (
        code in _AMBIGUOUS_PUBLISH_ERROR_CODES
        or (status_code in {500, 502, 503, 504} and code is None)
    ):
        return "ambiguous_timeout", False
    if status_code == 429:
        return "temporary_error", False
    if code in _TRANSIENT_ERROR_CODES or status_code in {500, 502, 503, 504}:
        return "temporary_error", False
    if code == 100:
        # Meta returns type='OAuthException' even for invalid field errors (#100)
        return "invalid_request", False
    return "unknown", False


def _raise_for_meta_error(
    resp: httpx.Response,
    fallback: str,
    *,
    is_publish_write: bool = False,
) -> dict[str, Any]:
    try:
        data = resp.json()
    except ValueError:
        data = {}

    if resp.status_code >= 400 or "error" in data:
        err = data.get("error") or {}
        code = err.get("code")
        subcode = err.get("error_subcode")
        msg = err.get("message") or fallback
        category, is_auth = _classify_meta_error(
            resp.status_code,
            code,
            subcode,
            is_publish_write=is_publish_write,
        )
        raise MetaGraphError(
            msg,
            code=code,
            subcode=subcode,
            http_status=resp.status_code,
            category=category,
            is_auth_error=is_auth,
        )
    return data


def _get_json_with_retry(
    url: str,
    params: dict[str, Any] | None,
    fallback: str,
    *,
    retries: int = 2,
) -> dict[str, Any]:
    """Perform a GET request with safe exponential backoff for temporary Meta/network errors."""
    last_error: MetaGraphError | None = None
    for attempt in range(retries + 1):
        try:
            resp = _get_shared_http_client().get(url, params=params)
        except httpx.HTTPError as exc:
            last_error = MetaGraphError(
                "Meta service is temporarily unreachable.",
                category="temporary_error",
                is_auth_error=False,
            )
            if attempt < retries:
                time.sleep(0.4 * (2**attempt))
                continue
            raise last_error from exc

        try:
            return _raise_for_meta_error(resp, fallback)
        except MetaGraphError as exc:
            last_error = exc
            if exc.category == "temporary_error" and attempt < retries:
                time.sleep(0.4 * (2**attempt))
                continue
            raise

    raise last_error or MetaGraphError(fallback, category="temporary_error")


def _unix_to_utc(value: Any) -> datetime | None:
    if not isinstance(value, (int, float)) or value <= 0:
        return None
    return datetime.fromtimestamp(value, tz=timezone.utc)


def build_meta_oauth_url(state: str) -> str:
    """Build the official Facebook Login OAuth authorization URL."""
    settings = get_settings()
    if not settings.is_meta_oauth_configured:
        raise MetaGraphError(
            "Meta OAuth is not configured. Set META_APP_ID, META_APP_SECRET, and META_REDIRECT_URI."
        )
    version = settings.meta_graph_api_version.strip() or "v27.0"
    all_scopes = [
        *REQUIRED_META_PERMISSIONS.keys(),
        *POST_PUBLISH_META_PERMISSIONS.keys(),
        *INSIGHTS_META_PERMISSIONS.keys(),
    ]
    params = {
        "client_id": settings.meta_app_id.strip(),
        "redirect_uri": settings.meta_redirect_uri.strip(),
        "state": state,
        "scope": ",".join(all_scopes),
        "response_type": "code",
    }
    return f"https://www.facebook.com/{version}/dialog/oauth?{urlencode(params)}"


def exchange_code_for_token(code: str) -> dict[str, Any]:
    """Exchange OAuth authorization code for a short-lived user access token server-side."""
    settings = get_settings()
    if not settings.is_meta_oauth_configured:
        raise MetaGraphError("Meta OAuth is not configured on the server.")

    url = f"{_graph_base_url()}/oauth/access_token"
    params = {
        "client_id": settings.meta_app_id.strip(),
        "client_secret": settings.meta_app_secret.strip(),
        "redirect_uri": settings.meta_redirect_uri.strip(),
        "code": code,
    }
    return _get_json_with_retry(url, params, "Failed to exchange Meta authorization code.")


def exchange_for_long_lived_user_token(short_lived_token: str) -> dict[str, Any]:
    """Exchange a short-lived user access token for a long-lived user access token (~60 days)."""
    settings = get_settings()
    if not settings.is_meta_oauth_configured:
        raise MetaGraphError("Meta OAuth is not configured on the server.")

    url = f"{_graph_base_url()}/oauth/access_token"
    params = {
        "grant_type": "fb_exchange_token",
        "client_id": settings.meta_app_id.strip(),
        "client_secret": settings.meta_app_secret.strip(),
        "fb_exchange_token": short_lived_token,
    }
    return _get_json_with_retry(
        url,
        params,
        "Failed to exchange for a long-lived Meta user access token.",
    )


def debug_access_token(input_token: str) -> dict[str, Any]:
    """Inspect token validity, expiry, app ownership, profile ID, and scopes via /debug_token.

    Never returns the raw token or app secret.
    """
    settings = get_settings()
    if not settings.is_meta_oauth_configured:
        raise MetaGraphError("Meta OAuth is not configured on the server.")

    url = f"{_graph_base_url()}/debug_token"
    app_access_token = f"{settings.meta_app_id.strip()}|{settings.meta_app_secret.strip()}"
    data = _get_json_with_retry(
        url,
        {"input_token": input_token, "access_token": app_access_token},
        "Failed to validate Meta access token.",
    )
    info = data.get("data") or {}
    err = info.get("error") or {}
    raw_scopes = info.get("scopes") or []
    return {
        "app_id": str(info.get("app_id")) if info.get("app_id") is not None else None,
        "user_id": str(info.get("user_id")) if info.get("user_id") is not None else None,
        "profile_id": str(info.get("profile_id")) if info.get("profile_id") is not None else None,
        "type": info.get("type"),
        "is_valid": bool(info.get("is_valid")),
        "expires_at": _unix_to_utc(info.get("expires_at")),
        "data_access_expires_at": _unix_to_utc(info.get("data_access_expires_at")),
        "issued_at": _unix_to_utc(info.get("issued_at")),
        "scopes": [str(s) for s in raw_scopes],
        "error_code": err.get("code"),
        "error_subcode": err.get("subcode"),
        "error_message": err.get("message"),
    }


def fetch_user_permissions(user_access_token: str) -> dict[str, list[str]]:
    """Inspect granted and declined permissions for the authenticated Meta user."""
    url = f"{_graph_base_url()}/me/permissions"
    data = _get_json_with_retry(
        url,
        {"access_token": user_access_token},
        "Failed to inspect granted Meta permissions.",
    )
    granted: list[str] = []
    declined: list[str] = []
    for entry in data.get("data", []):
        perm = entry.get("permission")
        if not perm:
            continue
        if entry.get("status") == "granted":
            granted.append(perm)
        else:
            declined.append(perm)
    return {"granted": granted, "declined": declined}


def fetch_accessible_pages(user_access_token: str) -> list[dict[str, Any]]:
    """Retrieve all accessible Facebook Pages across Meta Graph API pagination."""
    url: str | None = f"{_graph_base_url()}/me/accounts"
    params: dict[str, Any] | None = {
        "fields": "id,name,category,access_token,tasks,picture{url}",
        "limit": 50,
        "access_token": user_access_token,
    }
    pages: list[dict[str, Any]] = []

    while url:
        data = _get_json_with_retry(url, params, "Failed to retrieve Facebook Pages from Meta.")
        for item in data.get("data", []):
            pic_url = (
                ((item.get("picture") or {}).get("data") or {}).get("url")
                if isinstance(item.get("picture"), dict)
                else None
            )
            pages.append(
                {
                    "fb_page_id": str(item.get("id", "")),
                    "name": item.get("name") or "Untitled Page",
                    "category": item.get("category"),
                    "picture_url": pic_url,
                    "tasks": item.get("tasks") or [],
                    "access_token": item.get("access_token") or "",
                }
            )
        url = (data.get("paging") or {}).get("next")
        params = None  # paging.next already includes query params

    return pages


def fetch_page_metadata(fb_page_id: str, page_access_token: str) -> dict[str, Any]:
    """Validate a Page access token and fetch fresh Page metadata from Meta.

    Note: `tasks` is only valid on the /me/accounts edge, NOT on /{page_id}.
    """
    url = f"{_graph_base_url()}/{fb_page_id}"
    params = {
        "fields": "id,name,category,picture{url}",
        "access_token": page_access_token,
    }
    data = _get_json_with_retry(url, params, "Failed to synchronize Facebook Page metadata.")
    pic_url = (
        ((data.get("picture") or {}).get("data") or {}).get("url")
        if isinstance(data.get("picture"), dict)
        else None
    )
    return {
        "fb_page_id": str(data.get("id", fb_page_id)),
        "name": data.get("name"),
        "category": data.get("category"),
        "picture_url": pic_url,
    }


def subscribe_page_webhooks(
    fb_page_id: str,
    page_access_token: str,
    fields: list[str] | None = None,
) -> dict[str, Any]:
    """Subscribe a Facebook Page to webhook fields (default: ['feed']) via Meta Graph API."""
    subscribed_fields = fields or ["feed"]
    url = f"{_graph_base_url()}/{fb_page_id}/subscribed_apps"
    params = {
        "subscribed_fields": ",".join(subscribed_fields),
        "access_token": page_access_token,
    }
    last_error: MetaGraphError | None = None
    for attempt in range(3):
        try:
            with httpx.Client(timeout=15.0) as client:
                resp = client.post(url, params=params)
        except httpx.HTTPError as exc:
            last_error = MetaGraphError(
                "Meta service is temporarily unreachable while subscribing webhooks.",
                category="temporary_error",
            )
            if attempt < 2:
                time.sleep(0.4 * (2**attempt))
                continue
            raise last_error from exc

        try:
            data = _raise_for_meta_error(resp, "Failed to subscribe Page webhooks.")
            return {
                "success": bool(data.get("success", False)),
                "subscribed_fields": subscribed_fields,
            }
        except MetaGraphError as exc:
            last_error = exc
            if exc.category == "temporary_error" and attempt < 2:
                time.sleep(0.4 * (2**attempt))
                continue
            raise

    raise last_error or MetaGraphError("Failed to subscribe Page webhooks.", category="temporary_error")


def get_page_webhook_subscriptions(fb_page_id: str, page_access_token: str) -> list[str]:
    """Fetch currently subscribed webhook fields for this Meta App on the given Page."""
    app_id = get_settings().meta_app_id.strip()
    url = f"{_graph_base_url()}/{fb_page_id}/subscribed_apps"
    data = _get_json_with_retry(
        url,
        {"access_token": page_access_token},
        "Failed to inspect Page webhook subscriptions.",
    )
    fields: set[str] = set()
    for entry in data.get("data", []):
        if app_id and str(entry.get("id", "")) != app_id:
            continue
        for f in entry.get("subscribed_fields") or []:
            fields.add(str(f))
    return sorted(fields)


def fetch_post_context(fb_post_id: str, page_access_token: str) -> dict[str, Any]:
    """Retrieve Facebook post caption/story text from Meta Graph API for AI comment grounding."""
    post_id = (fb_post_id or "").strip()
    if not post_id:
        return {"post_text": None}
    url = f"{_graph_base_url()}/{post_id}"
    params = {
        "fields": "id,message,story",
        "access_token": page_access_token,
    }
    data = _get_json_with_retry(
        url,
        params,
        "Failed to retrieve Facebook post context from Meta.",
        retries=1,
    )
    text = (data.get("message") or data.get("story") or "").strip()
    return {"post_text": text or None}


def fetch_page_posts(
    fb_page_id: str,
    page_access_token: str,
    *,
    limit: int = 25,
) -> list[dict[str, Any]]:
    """Fetch recent published posts for a Facebook Page so users can target specific posts."""
    url = f"{_graph_base_url()}/{fb_page_id}/published_posts"
    params = {
        "fields": "id,message,story,created_time,permalink_url",
        "limit": max(1, min(int(limit), 50)),
        "access_token": page_access_token,
    }
    data = _get_json_with_retry(
        url,
        params,
        "Failed to fetch published posts from Facebook.",
    )
    posts: list[dict[str, Any]] = []
    for item in data.get("data") or []:
        post_id = str(item.get("id") or "").strip()
        if not post_id:
            continue
        text = (item.get("message") or item.get("story") or "").strip()
        posts.append(
            {
                "id": post_id,
                "message": text,
                "created_time": item.get("created_time"),
                "permalink_url": item.get("permalink_url"),
            }
        )
    return posts


def fetch_comment_details(fb_comment_id: str, page_access_token: str) -> dict[str, Any]:
    """Retrieve comment text, author, created_time, and parent comment from Meta Graph API."""
    url = f"{_graph_base_url()}/{fb_comment_id}"
    params = {
        "fields": "id,message,from{id,name},created_time,parent{id,message}",
        "access_token": page_access_token,
    }
    data = _get_json_with_retry(url, params, "Failed to retrieve comment details from Meta.")
    sender = data.get("from") or {}
    parent = data.get("parent") or {}
    return {
        "fb_comment_id": str(data.get("id", fb_comment_id)),
        "message": data.get("message") or "",
        "sender_id": str(sender.get("id")) if sender.get("id") else None,
        "sender_name": sender.get("name"),
        "created_time": data.get("created_time"),
        "parent_comment_id": str(parent.get("id")) if parent.get("id") else None,
        "parent_comment_text": (parent.get("message") or "").strip() or None,
    }


def fetch_page_recent_comments(
    fb_page_id: str,
    page_access_token: str,
    *,
    post_limit: int = 10,
    comment_limit: int = 25,
) -> list[dict[str, Any]]:
    """Fetch recent comments from published Page posts via Meta Graph API.

    Serves as a real-data polling fallback when Meta suppresses webhooks
    (for example while an app is unpublished / pending Business Verification).
    """
    url = f"{_graph_base_url()}/{fb_page_id}/published_posts"
    params = {
        "fields": (
            f"id,message,story,created_time,"
            f"comments.order(reverse_chronological).limit({comment_limit})"
            "{id,message,created_time,from{id,name},parent{id,message}}"
        ),
        "limit": post_limit,
        "access_token": page_access_token,
    }
    data = _get_json_with_retry(
        url,
        params,
        "Failed to fetch recent Facebook Page comments from Meta.",
    )
    results: list[dict[str, Any]] = []
    for post in data.get("data") or []:
        post_id = str(post.get("id") or "").strip() or None
        post_text = (post.get("message") or post.get("story") or "").strip() or None
        comments_block = post.get("comments") or {}
        for cm in comments_block.get("data") or []:
            comment_id = str(cm.get("id") or "").strip()
            if not comment_id:
                continue
            sender = cm.get("from") if isinstance(cm.get("from"), dict) else {}
            parent = cm.get("parent") if isinstance(cm.get("parent"), dict) else {}
            created_dt = None
            raw_ct = cm.get("created_time")
            if isinstance(raw_ct, str) and raw_ct.strip():
                try:
                    # Meta returns ISO offsets like +0000
                    normalized_ct = raw_ct.strip().replace("Z", "+00:00")
                    if len(normalized_ct) >= 5 and normalized_ct[-5] in {"+", "-"} and normalized_ct[-3] != ":":
                        normalized_ct = normalized_ct[:-2] + ":" + normalized_ct[-2:]
                    created_dt = datetime.fromisoformat(normalized_ct)
                except ValueError:
                    created_dt = None

            results.append(
                {
                    "fb_page_id": fb_page_id,
                    "field": "feed",
                    "verb": "add",
                    "fb_comment_id": comment_id,
                    "fb_post_id": post_id,
                    "post_text": post_text,
                    "parent_comment_id": str(parent.get("id") or "").strip() or None,
                    "parent_comment_text": (parent.get("message") or "").strip() or None,
                    "sender_id": str(sender.get("id") or "").strip() or None,
                    "sender_name": str(sender.get("name") or "").strip() or None,
                    "message": str(cm.get("message") or ""),
                    "comment_created_at": created_dt,
                }
            )
    return results


def reply_to_comment(
    fb_comment_id: str,
    page_access_token: str,
    message: str,
) -> dict[str, Any]:
    """Reply to a Facebook comment via official Graph API POST /{comment-id}/comments.

    Does NOT blindly retry timeouts to avoid duplicate posted replies.
    """
    if not message or not message.strip():
        raise MetaGraphError("Reply message cannot be empty.", category="invalid_request")

    url = f"{_graph_base_url()}/{fb_comment_id}/comments"
    try:
        resp = _get_shared_http_client().post(
            url,
            params={"access_token": page_access_token},
            json={"message": message.strip()},
        )
    except httpx.HTTPError as exc:
        raise MetaGraphError(
            "Temporary network error while sending reply to Meta.",
            category="temporary_error",
        ) from exc

    data = _raise_for_meta_error(resp, "Failed to send comment reply to Facebook.")
    return {"id": str(data["id"])} if data.get("id") else {"id": None}


def send_private_reply_for_comment(
    fb_page_id: str,
    page_access_token: str,
    fb_comment_id: str,
    message_text: str,
) -> dict[str, Any]:
    """Send a one-time Messenger private reply (inbox DM) to a Facebook comment author.

    Uses official Graph API POST /{page-id}/messages with recipient.comment_id.
    Does NOT blindly retry timeouts to avoid duplicate inbox DMs.
    """
    cleaned = (message_text or "").strip()
    if not cleaned:
        raise MetaGraphError("Private reply message cannot be empty.", category="invalid_request")
    if not fb_comment_id or not fb_comment_id.strip():
        raise MetaGraphError("Comment ID is missing.", category="invalid_request")

    url = f"{_graph_base_url()}/{fb_page_id}/messages"
    payload = {
        "recipient": {"comment_id": fb_comment_id.strip()},
        "message": {"text": cleaned},
    }
    try:
        resp = _get_shared_http_client().post(
            url,
            params={"access_token": page_access_token},
            json=payload,
        )
    except httpx.HTTPError as exc:
        raise MetaGraphError(
            "Temporary network error while sending private inbox reply to Meta.",
            category="temporary_error",
        ) from exc

    data = _raise_for_meta_error(resp, "Failed to send private inbox reply via Meta.")
    return {
        "message_id": str(data["message_id"]) if data.get("message_id") else None,
        "recipient_id": str(data["recipient_id"]) if data.get("recipient_id") else None,
    }


def send_messenger_message(
    fb_page_id: str,
    page_access_token: str,
    recipient_psid: str,
    message_text: str,
) -> dict[str, Any]:
    """Send a Messenger text reply via official Graph API POST /{page-id}/messages.

    Uses messaging_type='RESPONSE' (strictly for replies within the 24-hour standard window).
    Does NOT blindly retry timeouts to avoid duplicate sent messages.
    """
    cleaned = (message_text or "").strip()
    if not cleaned:
        raise MetaGraphError("Message text cannot be empty.", category="invalid_request")
    if not recipient_psid or not recipient_psid.strip():
        raise MetaGraphError("Recipient PSID is missing.", category="invalid_request")

    url = f"{_graph_base_url()}/{fb_page_id}/messages"
    payload = {
        "recipient": {"id": recipient_psid.strip()},
        "messaging_type": "RESPONSE",
        "message": {"text": cleaned},
    }
    try:
        resp = _get_shared_http_client().post(
            url,
            params={"access_token": page_access_token},
            json=payload,
        )
    except httpx.HTTPError as exc:
        raise MetaGraphError(
            "Temporary network error while sending Messenger reply to Meta.",
            category="temporary_error",
        ) from exc

    data = _raise_for_meta_error(resp, "Failed to send Messenger reply via Meta.")
    return {
        "message_id": str(data["message_id"]) if data.get("message_id") else None,
        "recipient_id": str(data["recipient_id"]) if data.get("recipient_id") else None,
    }


def fetch_messenger_user_profile(psid: str, page_access_token: str) -> dict[str, Any]:
    """Best-effort lookup of Messenger user display name via Graph API."""
    url = f"{_graph_base_url()}/{psid}"
    data = _get_json_with_retry(
        url,
        {"fields": "first_name,last_name,name", "access_token": page_access_token},
        "Failed to fetch Messenger user profile.",
        retries=1,
    )
    full_name = (
        data.get("name")
        or " ".join(
            part for part in [data.get("first_name"), data.get("last_name")] if part
        ).strip()
    )
    return {"name": full_name or None}


def fetch_page_recent_messenger_conversations(
    fb_page_id: str,
    page_access_token: str,
    *,
    conv_limit: int = 15,
    message_limit: int = 10,
) -> list[dict[str, Any]]:
    """Fetch recent Messenger conversations & messages from Meta Graph API.

    Serves as a real-data polling fallback when Meta suppresses webhooks
    (e.g. while an app is unpublished / pending Business Verification).
    """
    url = f"{_graph_base_url()}/{fb_page_id}/conversations"
    params = {
        "platform": "messenger",
        "fields": (
            f"id,updated_time,participants,"
            f"messages.limit({message_limit}){{id,created_time,from,to,message,attachments}}"
        ),
        "limit": conv_limit,
        "access_token": page_access_token,
    }
    data = _get_json_with_retry(
        url,
        params,
        "Failed to fetch recent Messenger conversations from Meta.",
    )
    results: list[dict[str, Any]] = []
    for conv in data.get("data") or []:
        thread_id = str(conv.get("id") or "").strip()
        if not thread_id:
            continue
        participants = (conv.get("participants") or {}).get("data") or []
        customer_psid = None
        customer_name = None
        for part in participants:
            pid = str(part.get("id") or "").strip()
            if pid and pid != str(fb_page_id):
                customer_psid = pid
                customer_name = str(part.get("name") or "").strip() or None
                break

        raw_msgs = (conv.get("messages") or {}).get("data") or []
        parsed_msgs: list[dict[str, Any]] = []
        for m in raw_msgs:
            mid = str(m.get("id") or "").strip()
            if not mid:
                continue
            sender = m.get("from") if isinstance(m.get("from"), dict) else {}
            sender_id = str(sender.get("id") or "").strip()
            is_from_page = bool(sender_id and sender_id == str(fb_page_id))
            if not is_from_page and sender_id:
                customer_psid = customer_psid or sender_id
                customer_name = customer_name or (str(sender.get("name") or "").strip() or None)

            raw_att = (
                (m.get("attachments") or {}).get("data")
                if isinstance(m.get("attachments"), dict)
                else []
            )
            atts: list[dict[str, Any]] = []
            for a in (raw_att or [])[:10]:
                if not isinstance(a, dict):
                    continue
                item: dict[str, Any] = {"type": str(a.get("mime_type") or a.get("type") or "file")}
                if isinstance(a.get("name"), str):
                    item["title"] = a["name"][:160]
                if isinstance(a.get("file_url"), str):
                    item["url"] = a["file_url"]
                atts.append(item)

            created_dt = None
            raw_ct = m.get("created_time")
            if isinstance(raw_ct, str) and raw_ct.strip():
                try:
                    norm = raw_ct.strip().replace("Z", "+00:00")
                    if len(norm) >= 5 and norm[-5] in {"+", "-"} and norm[-3] != ":":
                        norm = norm[:-2] + ":" + norm[-2:]
                    created_dt = datetime.fromisoformat(norm)
                except ValueError:
                    created_dt = None

            parsed_msgs.append(
                {
                    "meta_message_id": mid,
                    "is_from_page": is_from_page,
                    "sender_id": sender_id or None,
                    "text": str(m.get("message") or ""),
                    "attachments": atts,
                    "event_timestamp": created_dt,
                }
            )

        if not customer_psid:
            continue

        # Sort oldest -> newest so thread state & latest-message check stay exact
        parsed_msgs.sort(
            key=lambda x: x["event_timestamp"].timestamp() if x["event_timestamp"] else 0.0
        )
        results.append(
            {
                "thread_id": thread_id,
                "psid": customer_psid,
                "customer_name": customer_name or "Messenger User",
                "messages": parsed_msgs,
            }
        )
    return results


def publish_facebook_page_post(
    fb_page_id: str,
    page_access_token: str,
    *,
    message: str,
    link: str | None = None,
    image_url: str | None = None,
) -> dict[str, Any]:
    """Publish a post (text/link or photo URL) to a Facebook Page via Graph API.

    Requires the Page access token to carry `pages_manage_posts`.
    Never logs or exposes access tokens in errors.
    """
    cleaned_page_id = (fb_page_id or "").strip()
    if not cleaned_page_id:
        raise MetaGraphError("Facebook Page ID is missing.", category="invalid_request")
    if not page_access_token:
        raise MetaGraphError("Facebook Page access token is missing.", category="needs_reauth", is_auth_error=True)

    cleaned_msg = (message or "").strip()
    cleaned_image = (image_url or "").strip() or None
    cleaned_link = (link or "").strip() or None

    if not cleaned_msg and not cleaned_image and not cleaned_link:
        raise MetaGraphError(
            "Post message, link, or image URL is required.",
            category="invalid_request",
        )

    if cleaned_image:
        url = f"{_graph_base_url()}/{cleaned_page_id}/photos"
        form_data: dict[str, str] = {
            "url": cleaned_image,
            "access_token": page_access_token,
        }
        if cleaned_msg:
            form_data["caption"] = cleaned_msg
    else:
        url = f"{_graph_base_url()}/{cleaned_page_id}/feed"
        form_data = {
            "access_token": page_access_token,
        }
        if cleaned_msg:
            form_data["message"] = cleaned_msg
        if cleaned_link:
            form_data["link"] = cleaned_link

    try:
        resp = _get_shared_http_client().post(url, data=form_data)
    except (httpx.ConnectError, httpx.ConnectTimeout) as exc:
        # Connection failed before the request body reached Meta; safe for bounded retry.
        raise MetaGraphError(
            "Unable to reach Meta before submitting the post.",
            category="temporary_error",
        ) from exc
    except httpx.HTTPError as exc:
        # Timeout/disconnect after request dispatch may have been accepted by Meta;
        # callers MUST NOT blindly retry without manual review.
        raise MetaGraphError(
            "Publishing timed out before Meta confirmed the result. Verify on Facebook before retrying.",
            category="ambiguous_timeout",
        ) from exc

    data = _raise_for_meta_error(
        resp,
        "Failed to publish post to Facebook Page.",
        is_publish_write=True,
    )
    post_id = str(data.get("post_id") or data.get("id") or "").strip()
    return {"meta_post_id": post_id or None, "raw_id": str(data.get("id") or "").strip() or None}


def delete_facebook_page_post(fb_post_id: str, page_access_token: str) -> bool:
    """Delete a published Facebook Page post via Graph API."""
    cleaned_post_id = (fb_post_id or "").strip()
    if not cleaned_post_id or not page_access_token:
        raise MetaGraphError("Post ID and Page access token are required.", category="invalid_request")

    url = f"{_graph_base_url()}/{cleaned_post_id}"
    try:
        resp = _get_shared_http_client().delete(url, params={"access_token": page_access_token})
    except httpx.HTTPError as exc:
        raise MetaGraphError(
            "Meta service is temporarily unreachable.",
            category="temporary_error",
        ) from exc

    data = _raise_for_meta_error(resp, "Failed to delete Facebook Page post.")
    return bool(data.get("success", True))


def update_facebook_page_post(
    fb_post_id: str,
    page_access_token: str,
    *,
    message: str | None = None,
    scheduled_publish_time: int | None = None,
) -> dict[str, Any]:
    """Update a Facebook Page post caption (or scheduled_publish_time) via Graph API."""
    cleaned_post_id = (fb_post_id or "").strip()
    if not cleaned_post_id or not page_access_token:
        raise MetaGraphError("Post ID and Page access token are required.", category="invalid_request")

    form_data: dict[str, str] = {"access_token": page_access_token}
    if message is not None:
        form_data["message"] = message.strip()
    if scheduled_publish_time is not None:
        form_data["scheduled_publish_time"] = str(int(scheduled_publish_time))

    if len(form_data) == 1:
        return {"success": True}

    url = f"{_graph_base_url()}/{cleaned_post_id}"
    try:
        resp = _get_shared_http_client().post(url, data=form_data)
    except (httpx.ConnectError, httpx.ConnectTimeout) as exc:
        raise MetaGraphError(
            "Unable to reach Meta while updating the Facebook post.",
            category="temporary_error",
        ) from exc
    except httpx.HTTPError as exc:
        raise MetaGraphError(
            "Meta update request timed out. Please verify the post on Facebook.",
            category="ambiguous_timeout",
        ) from exc

    data = _raise_for_meta_error(resp, "Failed to update Facebook Page post.")
    return {"success": bool(data.get("success", True))}


def publish_facebook_page_media_upload(
    fb_page_id: str,
    page_access_token: str,
    *,
    media_bytes: bytes,
    filename: str,
    content_type: str,
    media_kind: str,
    message: str = "",
    title: str | None = None,
    scheduled_publish_time: int | None = None,
) -> dict[str, Any]:
    """Publish or natively schedule an uploaded image/video file on a Facebook Page.

    Uses `/{page_id}/photos` for images and `graph-video.facebook.com/.../{page_id}/videos`
    for videos. When `scheduled_publish_time` (Unix seconds) is supplied, Meta stores
    and publishes the media natively at that time (`published=false`).
    Never logs tokens or binary media bytes.
    """
    cleaned_page_id = (fb_page_id or "").strip()
    if not cleaned_page_id:
        raise MetaGraphError("Facebook Page ID is missing.", category="invalid_request")
    if not page_access_token:
        raise MetaGraphError(
            "Facebook Page access token is missing.",
            category="needs_reauth",
            is_auth_error=True,
        )
    if not media_bytes:
        raise MetaGraphError("Uploaded media file is empty.", category="invalid_request")

    settings = get_settings()
    version = settings.meta_graph_api_version.strip() or "v27.0"
    cleaned_msg = (message or "").strip()
    cleaned_title = (title or "").strip()
    safe_name = (filename or ("upload.mp4" if media_kind == "video" else "upload.jpg")).strip()

    if media_kind == "video":
        url = f"https://graph-video.facebook.com/{version}/{cleaned_page_id}/videos"
        form_data: dict[str, str] = {"access_token": page_access_token}
        if cleaned_msg:
            form_data["description"] = cleaned_msg
        if cleaned_title:
            form_data["title"] = cleaned_title
        timeout_sec = 120.0
    elif media_kind == "image":
        url = f"{_graph_base_url()}/{cleaned_page_id}/photos"
        form_data = {"access_token": page_access_token}
        if cleaned_msg:
            form_data["caption"] = cleaned_msg
        timeout_sec = 45.0
    else:
        raise MetaGraphError("Unsupported media type. Use image or video.", category="invalid_request")

    if scheduled_publish_time is not None:
        form_data["published"] = "false"
        form_data["scheduled_publish_time"] = str(int(scheduled_publish_time))

    files = {"source": (safe_name, media_bytes, content_type)}
    try:
        with httpx.Client(timeout=httpx.Timeout(timeout_sec, connect=8.0)) as client:
            resp = client.post(url, data=form_data, files=files)
    except (httpx.ConnectError, httpx.ConnectTimeout) as exc:
        raise MetaGraphError(
            "Unable to reach Meta before uploading the media post.",
            category="temporary_error",
        ) from exc
    except httpx.HTTPError as exc:
        raise MetaGraphError(
            "Media upload timed out before Meta confirmed publishing. Verify on Facebook before retrying.",
            category="ambiguous_timeout",
        ) from exc

    data = _raise_for_meta_error(
        resp,
        f"Failed to publish {media_kind} to Facebook Page.",
        is_publish_write=True,
    )
    raw_id = str(data.get("id") or "").strip() or None
    post_id = str(data.get("post_id") or raw_id or "").strip() or None

    # Best-effort lookup of Meta's hosted media URL so Media Library can preview real uploads.
    hosted_url: str | None = None
    if raw_id:
        try:
            if media_kind == "image":
                meta = _get_json_with_retry(
                    f"{_graph_base_url()}/{raw_id}",
                    {"fields": "images,picture", "access_token": page_access_token},
                    "Failed to read uploaded photo metadata.",
                    retries=0,
                )
                imgs = meta.get("images") if isinstance(meta.get("images"), list) else []
                if imgs and isinstance(imgs[0], dict) and imgs[0].get("source"):
                    hosted_url = str(imgs[0]["source"]).strip()
                elif meta.get("picture"):
                    hosted_url = str(meta["picture"]).strip()
            elif media_kind == "video":
                meta = _get_json_with_retry(
                    f"{_graph_base_url()}/{raw_id}",
                    {"fields": "source,picture", "access_token": page_access_token},
                    "Failed to read uploaded video metadata.",
                    retries=0,
                )
                if meta.get("source"):
                    hosted_url = str(meta["source"]).strip()
                elif meta.get("picture"):
                    hosted_url = str(meta["picture"]).strip()
        except MetaGraphError:
            hosted_url = None

    return {"meta_post_id": post_id, "raw_id": raw_id, "media_url": hosted_url}


def list_facebook_page_scheduled_post_ids(
    fb_page_id: str,
    page_access_token: str,
) -> set[str]:
    """Return IDs (both full and post-suffix forms) of posts still scheduled on Meta."""
    cleaned_page_id = (fb_page_id or "").strip()
    if not cleaned_page_id or not page_access_token:
        raise MetaGraphError("Facebook Page ID and token are required.", category="invalid_request")

    data = _get_json_with_retry(
        f"{_graph_base_url()}/{cleaned_page_id}/scheduled_posts",
        {"fields": "id", "limit": 100, "access_token": page_access_token},
        "Failed to list scheduled Facebook Page posts.",
        retries=0,
    )
    ids: set[str] = set()
    for row in data.get("data") or []:
        raw_id = str(row.get("id") or "").strip()
        if not raw_id:
            continue
        ids.add(raw_id)
        if "_" in raw_id:
            ids.add(raw_id.split("_", 1)[1])
    return ids


def _coerce_nonneg_int(value: Any) -> int | None:
    """Return a non-negative integer or None (never coerces booleans or missing values to 0)."""
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, int):
        return value if value >= 0 else None
    if isinstance(value, float) and value.is_integer() and value >= 0:
        return int(value)
    return None


def _coerce_numeric(value: Any) -> int | float | None:
    """Return an int/float scalar or None (rejects booleans, dicts, and strings)."""
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, (int, float)):
        return value
    return None


def _parse_insights_end_date(raw_end_time: Any) -> str | None:
    """Convert Meta Insights end_time (07:00/08:00 UTC) to the YYYY-MM-DD reporting date."""
    if not isinstance(raw_end_time, str) or not raw_end_time.strip():
        return None
    norm = raw_end_time.strip().replace("Z", "+00:00")
    if len(norm) >= 5 and norm[-5] in {"+", "-"} and norm[-3] != ":":
        norm = norm[:-2] + ":" + norm[-2:]
    try:
        dt = datetime.fromisoformat(norm).astimezone(timezone.utc)
        return (dt - timedelta(hours=8, seconds=1)).date().isoformat()
    except ValueError:
        return None


def _parse_insights_payload(
    data: dict[str, Any],
    requested_metrics: list[str],
    *,
    is_post_lifetime: bool = False,
) -> tuple[dict[str, Any], dict[str, str]]:
    """Extract numeric insights metrics from a Meta /insights response without inventing zeros."""
    parsed: dict[str, Any] = {m: None for m in requested_metrics}
    reasons: dict[str, str] = {}
    returned_names: set[str] = set()

    for entry in data.get("data") or []:
        if not isinstance(entry, dict):
            continue
        name = str(entry.get("name") or "").strip()
        if not name:
            continue
        returned_names.add(name)
        raw_values = entry.get("values") or []
        if not isinstance(raw_values, list) or not raw_values:
            reasons[name] = "Meta returned no data for this metric in the requested period."
            continue

        if is_post_lifetime:
            scalar = _coerce_numeric(
                raw_values[0].get("value") if isinstance(raw_values[0], dict) else None
            )
            if scalar is None:
                reasons[name] = "Meta returned an unavailable or non-numeric value for this metric."
            else:
                parsed[name] = scalar
        else:
            points: list[dict[str, Any]] = []
            for pt in raw_values:
                if not isinstance(pt, dict):
                    continue
                val = _coerce_numeric(pt.get("value"))
                end_time = pt.get("end_time") if isinstance(pt.get("end_time"), str) else None
                if val is None:
                    continue
                points.append(
                    {
                        "date": _parse_insights_end_date(end_time),
                        "end_time": end_time,
                        "value": val,
                    }
                )
            if points:
                parsed[name] = points
            else:
                reasons[name] = "Meta returned no numeric daily values for this metric."

    for m in requested_metrics:
        if m not in returned_names and m not in reasons:
            reasons[m] = (
                "Meta did not return this metric (it may be unavailable, below audience threshold, or unsupported on this Page)."
            )
    return parsed, reasons


def fetch_page_profile_metrics(
    fb_page_id: str,
    page_access_token: str,
) -> dict[str, Any]:
    """Read-only fetch of Page followers_count, fan_count, name, link, and picture URL.

    Missing fields are returned strictly as None (never substituted with 0).
    """
    cleaned_page_id = (fb_page_id or "").strip()
    if not cleaned_page_id:
        raise MetaGraphError("Facebook Page ID is missing.", category="invalid_request")
    if not page_access_token:
        raise MetaGraphError(
            "Facebook Page access token is missing.",
            category="needs_reauth",
            is_auth_error=True,
        )

    url = f"{_graph_base_url()}/{cleaned_page_id}"
    params = {
        "fields": "id,name,followers_count,fan_count,link,picture{url}",
        "access_token": page_access_token,
    }
    data = _get_json_with_retry(
        url,
        params,
        "Failed to fetch Facebook Page profile metrics.",
        retries=1,
    )
    pic_url = (
        ((data.get("picture") or {}).get("data") or {}).get("url")
        if isinstance(data.get("picture"), dict)
        else None
    )
    return {
        "fb_page_id": str(data.get("id") or cleaned_page_id),
        "name": data.get("name") or None,
        "followers_count": _coerce_nonneg_int(data.get("followers_count")),
        "fan_count": _coerce_nonneg_int(data.get("fan_count")),
        "link": data.get("link") or None,
        "picture_url": pic_url or None,
    }


def _fetch_insights_with_probe(
    object_id: str,
    page_access_token: str,
    metrics: list[str],
    extra_params: dict[str, Any],
    *,
    is_post_lifetime: bool,
    fallback_msg: str,
) -> dict[str, Any]:
    """Fetch /insights in batch; probe per metric if Meta rejects one with code 100.

    Returns unavailable_reasons on code 100 or permission_missing (10/200/294)
    instead of substituting 0. Re-raises auth, app_access_blocked, and transient errors.
    """
    cleaned_metrics = [str(m).strip() for m in metrics if str(m).strip()]
    if not cleaned_metrics:
        return {"metrics": {}, "unavailable_reasons": {}, "error": None}

    url = f"{_graph_base_url()}/{object_id}/insights"
    base_params = {**extra_params, "access_token": page_access_token}

    try:
        data = _get_json_with_retry(
            url,
            {**base_params, "metric": ",".join(cleaned_metrics)},
            fallback_msg,
            retries=1,
        )
        parsed, reasons = _parse_insights_payload(
            data, cleaned_metrics, is_post_lifetime=is_post_lifetime
        )
        return {"metrics": parsed, "unavailable_reasons": reasons, "error": None}
    except MetaGraphError as exc:
        if exc.category == "permission_missing":
            reason = str(exc) or "Missing required Meta permission (e.g. read_insights)."
            return {
                "metrics": {m: None for m in cleaned_metrics},
                "unavailable_reasons": {m: reason for m in cleaned_metrics},
                "error": {
                    "category": exc.category,
                    "code": exc.code,
                    "subcode": exc.subcode,
                    "message": reason,
                },
            }
        if exc.category != "invalid_request":
            raise
        if len(cleaned_metrics) == 1:
            m = cleaned_metrics[0]
            return {
                "metrics": {m: None},
                "unavailable_reasons": {
                    m: f"Unsupported or deprecated Meta metric '{m}': {exc}"
                },
                "error": None,
            }

    # Batch contained at least one invalid/deprecated metric; probe individually.
    merged_metrics: dict[str, Any] = {}
    merged_reasons: dict[str, str] = {}
    for m in cleaned_metrics:
        try:
            data = _get_json_with_retry(
                url,
                {**base_params, "metric": m},
                fallback_msg,
                retries=1,
            )
            parsed, reasons = _parse_insights_payload(
                data, [m], is_post_lifetime=is_post_lifetime
            )
            merged_metrics.update(parsed)
            merged_reasons.update(reasons)
        except MetaGraphError as exc:
            if exc.category == "permission_missing":
                reason = str(exc) or "Missing required Meta permission (e.g. read_insights)."
                merged_metrics[m] = None
                merged_reasons[m] = reason
            elif exc.category == "invalid_request":
                merged_metrics[m] = None
                merged_reasons[m] = f"Unsupported or deprecated Meta metric '{m}': {exc}"
            else:
                raise
    return {"metrics": merged_metrics, "unavailable_reasons": merged_reasons, "error": None}


MAX_PAGE_INSIGHTS_WINDOW_DAYS = 90


def _split_insights_date_windows(
    since_dt: date,
    until_dt: date,
    *,
    max_days: int = MAX_PAGE_INSIGHTS_WINDOW_DAYS,
) -> list[tuple[date, date]]:
    """Split [since_dt, until_dt) into contiguous windows <= max_days each."""
    if until_dt <= since_dt:
        return [(since_dt, until_dt)]
    step = max(1, int(max_days))
    windows: list[tuple[date, date]] = []
    cur = since_dt
    while cur < until_dt:
        chunk_end = min(until_dt, cur + timedelta(days=step))
        windows.append((cur, chunk_end))
        cur = chunk_end
    return windows


def _parse_iso_date(raw: date | str) -> date | None:
    if isinstance(raw, date):
        return raw
    try:
        return date.fromisoformat(str(raw).strip()[:10])
    except ValueError:
        return None


def fetch_page_insights(
    fb_page_id: str,
    page_access_token: str,
    *,
    since_date: date | str,
    until_date: date | str,
    metrics: list[str] | tuple[str, ...],
) -> dict[str, Any]:
    """Read-only GET /{fb_page_id}/insights with period=day, <=90-day chunking, and per-metric fallback."""
    cleaned_page_id = (fb_page_id or "").strip()
    if not cleaned_page_id:
        raise MetaGraphError("Facebook Page ID is missing.", category="invalid_request")
    if not page_access_token:
        raise MetaGraphError(
            "Facebook Page access token is missing.",
            category="needs_reauth",
            is_auth_error=True,
        )

    metric_list = list(metrics)
    since_dt = _parse_iso_date(since_date)
    until_dt = _parse_iso_date(until_date)
    if since_dt is None or until_dt is None:
        since_str = since_date.isoformat() if isinstance(since_date, date) else str(since_date).strip()
        until_str = until_date.isoformat() if isinstance(until_date, date) else str(until_date).strip()
        return _fetch_insights_with_probe(
            cleaned_page_id,
            page_access_token,
            metric_list,
            {"period": "day", "since": since_str, "until": until_str},
            is_post_lifetime=False,
            fallback_msg="Failed to fetch Facebook Page insights.",
        )

    windows = _split_insights_date_windows(since_dt, until_dt)
    if len(windows) == 1:
        return _fetch_insights_with_probe(
            cleaned_page_id,
            page_access_token,
            metric_list,
            {"period": "day", "since": since_dt.isoformat(), "until": until_dt.isoformat()},
            is_post_lifetime=False,
            fallback_msg="Failed to fetch Facebook Page insights.",
        )

    merged_by_date: dict[str, dict[str, dict[str, Any]]] = {m: {} for m in metric_list}
    merged_reasons: dict[str, str] = {}
    first_error: dict[str, Any] | None = None
    succeeded_windows = 0
    failed_windows: list[str] = []

    for w_start, w_end in windows:
        try:
            chunk = _fetch_insights_with_probe(
                cleaned_page_id,
                page_access_token,
                metric_list,
                {"period": "day", "since": w_start.isoformat(), "until": w_end.isoformat()},
                is_post_lifetime=False,
                fallback_msg="Failed to fetch Facebook Page insights.",
            )
        except MetaGraphError as exc:
            # Propagate fatal errors immediately when no earlier window succeeded.
            if succeeded_windows == 0 and exc.category in ("needs_reauth", "app_access_blocked", "permission_missing"):
                raise
            failed_windows.append(f"{w_start.isoformat()}..{w_end.isoformat()}")
            if first_error is None:
                first_error = {
                    "category": exc.category,
                    "code": exc.code,
                    "subcode": exc.subcode,
                    "message": str(exc),
                }
            continue

        chunk_err = chunk.get("error")
        if chunk_err:
            failed_windows.append(f"{w_start.isoformat()}..{w_end.isoformat()}")
            if first_error is None:
                first_error = chunk_err
            if succeeded_windows == 0 and chunk_err.get("category") in ("permission_missing", "needs_reauth", "app_access_blocked"):
                # Return early when the very first window hits a non-retryable access/auth failure.
                return {
                    "metrics": {m: None for m in metric_list},
                    "unavailable_reasons": chunk.get("unavailable_reasons") or {m: str(chunk_err.get("message") or "Meta insights unavailable.") for m in metric_list},
                    "error": chunk_err,
                }
            continue

        succeeded_windows += 1
        chunk_metrics = chunk.get("metrics") or {}
        chunk_reasons = chunk.get("unavailable_reasons") or {}
        for m in metric_list:
            pts = chunk_metrics.get(m)
            if isinstance(pts, list):
                for pt in pts:
                    if not isinstance(pt, dict):
                        continue
                    d = pt.get("date")
                    if isinstance(d, str) and d and d not in merged_by_date[m]:
                        merged_by_date[m][d] = pt
            elif m in chunk_reasons and m not in merged_reasons:
                merged_reasons[m] = chunk_reasons[m]

    if succeeded_windows == 0 and first_error is not None:
        return {
            "metrics": {m: None for m in metric_list},
            "unavailable_reasons": {
                m: merged_reasons.get(m) or str(first_error.get("message") or "Failed to fetch Facebook Page insights.")
                for m in metric_list
            },
            "error": first_error,
        }

    final_metrics: dict[str, Any] = {}
    final_reasons: dict[str, str] = {}
    partial_note = (
        f"Partial insights data: failed for window(s) {', '.join(failed_windows)}. Missing days are omitted, not treated as 0."
        if failed_windows
        else None
    )
    for m in metric_list:
        by_date = merged_by_date[m]
        if by_date:
            final_metrics[m] = [by_date[d] for d in sorted(by_date.keys())]
            if partial_note:
                final_reasons[m] = partial_note
        else:
            final_metrics[m] = None
            final_reasons[m] = (
                merged_reasons.get(m)
                or partial_note
                or "Meta did not return this metric in the requested period."
            )

    out_error = None
    if failed_windows and first_error is not None:
        out_error = {**first_error, "partial_failure": True, "failed_windows": failed_windows}

    return {"metrics": final_metrics, "unavailable_reasons": final_reasons, "error": out_error}


def fetch_page_published_posts(
    fb_page_id: str,
    page_access_token: str,
    *,
    since_ts: int | None = None,
    until_ts: int | None = None,
    limit: int = 50,
    max_pages: int = 5,
) -> list[dict[str, Any]]:
    """Read-only GET /{fb_page_id}/published_posts with bounded pagination.

    Returns reactions/comments/shares strictly as None when omitted by Meta (never 0).
    """
    cleaned_page_id = (fb_page_id or "").strip()
    if not cleaned_page_id:
        raise MetaGraphError("Facebook Page ID is missing.", category="invalid_request")
    if not page_access_token:
        raise MetaGraphError(
            "Facebook Page access token is missing.",
            category="needs_reauth",
            is_auth_error=True,
        )

    url: str | None = f"{_graph_base_url()}/{cleaned_page_id}/published_posts"
    params: dict[str, Any] | None = {
        "fields": (
            "id,message,story,created_time,permalink_url,full_picture,"
            "attachments{media_type,type,url},shares,"
            "reactions.summary(total_count).limit(0),"
            "comments.summary(total_count).limit(0)"
        ),
        "limit": max(1, min(int(limit), 100)),
        "access_token": page_access_token,
    }
    if since_ts is not None:
        params["since"] = int(since_ts)
    if until_ts is not None:
        params["until"] = int(until_ts)

    page_cap = max(1, min(int(max_pages), 10))
    posts: list[dict[str, Any]] = []
    seen_urls: set[str] = set()
    page_num = 0

    while url and page_num < page_cap:
        if url in seen_urls or not url.startswith("https://graph.facebook.com/"):
            break
        seen_urls.add(url)
        page_num += 1

        data = _get_json_with_retry(
            url,
            params,
            "Failed to fetch published posts from Facebook.",
            retries=1,
        )
        for item in data.get("data") or []:
            if not isinstance(item, dict):
                continue
            post_id = str(item.get("id") or "").strip()
            if not post_id:
                continue
            shares_obj = item.get("shares")
            reactions_obj = item.get("reactions")
            comments_obj = item.get("comments")
            posts.append(
                {
                    "id": post_id,
                    "message": item.get("message") or None,
                    "story": item.get("story") or None,
                    "created_time": item.get("created_time") or None,
                    "permalink_url": item.get("permalink_url") or None,
                    "full_picture": item.get("full_picture") or None,
                    "attachments": item.get("attachments") if isinstance(item.get("attachments"), dict) else None,
                    "shares_count": (
                        _coerce_nonneg_int(shares_obj.get("count"))
                        if isinstance(shares_obj, dict)
                        else None
                    ),
                    "reactions_count": (
                        _coerce_nonneg_int((reactions_obj.get("summary") or {}).get("total_count"))
                        if isinstance(reactions_obj, dict) and isinstance(reactions_obj.get("summary"), dict)
                        else None
                    ),
                    "comments_count": (
                        _coerce_nonneg_int((comments_obj.get("summary") or {}).get("total_count"))
                        if isinstance(comments_obj, dict) and isinstance(comments_obj.get("summary"), dict)
                        else None
                    ),
                }
            )
        next_url = (data.get("paging") or {}).get("next") if isinstance(data.get("paging"), dict) else None
        url = str(next_url).strip() if next_url else None
        params = None  # paging.next already includes query params

    return posts


def fetch_post_insights(
    meta_post_id: str,
    page_access_token: str,
    metrics: list[str] | tuple[str, ...],
) -> dict[str, Any]:
    """Read-only GET /{meta_post_id}/insights with graceful per-metric fallback (never returns 0 for missing)."""
    cleaned_post_id = (meta_post_id or "").strip()
    if not cleaned_post_id:
        raise MetaGraphError("Meta post ID is missing.", category="invalid_request")
    if not page_access_token:
        raise MetaGraphError(
            "Facebook Page access token is missing.",
            category="needs_reauth",
            is_auth_error=True,
        )

    res = _fetch_insights_with_probe(
        cleaned_post_id,
        page_access_token,
        list(metrics),
        {},
        is_post_lifetime=True,
        fallback_msg="Failed to fetch Facebook post insights.",
    )
    return {
        "meta_post_id": cleaned_post_id,
        **res,
    }



