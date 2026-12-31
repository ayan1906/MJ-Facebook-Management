"""Read-only Meta Facebook Page & Post Insights service.

Strictly workspace-scoped, reuses decrypt_token(), never exposes tokens/secrets,
uses a bounded thread-safe in-memory TTL cache (no Redis/Celery), and never
substitutes 0 for unavailable or deprecated Meta metrics.
"""

from collections import OrderedDict, defaultdict
import copy
from datetime import date, datetime, time, timedelta, timezone
import json
import threading
import time as monotonic_time
from typing import Any, Optional
import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.encryption import TokenEncryptionError, decrypt_token
from app.integrations.meta_graph import (
    MetaGraphError,
    fetch_page_insights,
    fetch_page_profile_metrics,
    fetch_page_published_posts,
    fetch_post_insights,
)
from app.models.facebook_page import FacebookPage
from app.services.usage_service import DHAKA_TZ

INSIGHTS_CACHE_TTL_SECONDS = 300
INSIGHTS_CACHE_MAX_ENTRIES = 256
MAX_POST_INSIGHTS_PER_PAGE = 50

PAGE_INSIGHT_METRICS: tuple[str, ...] = (
    "page_views_total",
    "page_total_media_view_unique",
    "page_media_view",
    "page_post_engagements",
    "page_follows",
)

POST_INSIGHT_METRICS: tuple[str, ...] = (
    "post_total_media_view_unique",
    "post_media_view",
)

# Maps canonical analytics fields -> Meta Graph API metric name on v25+/v27.0.
PAGE_METRIC_SOURCES: dict[str, str] = {
    "views": "page_views_total",
    "reach": "page_total_media_view_unique",
    "impressions": "page_media_view",
    "engagement": "page_post_engagements",
    "follower_growth": "page_follows",
}

POST_METRIC_SOURCES: dict[str, str] = {
    "reach": "post_total_media_view_unique",
    "impressions": "post_media_view",
}

DEPRECATED_META_METRICS: list[dict[str, str]] = [
    {
        "metric": "page_fans",
        "replacement": "page_follows",
        "reason": "Deprecated globally by Meta (Nov 2025); replaced by page_follows.",
    },
    {
        "metric": "page_impressions",
        "replacement": "page_media_view",
        "reason": "Deprecated globally by Meta (v22–v26 transition); replaced by page_media_view.",
    },
    {
        "metric": "page_impressions_unique",
        "replacement": "page_total_media_view_unique",
        "reason": "Deprecated globally by Meta (v22–v26 transition); replaced by page_total_media_view_unique.",
    },
    {
        "metric": "page_engaged_users",
        "replacement": "page_post_engagements",
        "reason": "Deprecated globally by Meta; use page_post_engagements or post-level actions.",
    },
    {
        "metric": "post_impressions",
        "replacement": "post_media_view",
        "reason": "Deprecated globally by Meta (v22–v26 transition); replaced by post_media_view.",
    },
    {
        "metric": "post_impressions_unique",
        "replacement": "post_total_media_view_unique",
        "reason": "Deprecated globally by Meta (v22–v26 transition); replaced by post_total_media_view_unique.",
    },
    {
        "metric": "post_engaged_users",
        "replacement": "reactions + comments + shares",
        "reason": "Deprecated globally by Meta; computed transparently from post reactions, comments, and shares.",
    },
]

_cache_lock = threading.Lock()
_insights_cache: "OrderedDict[tuple[str, str, str, str, str], tuple[float, str, str, dict[str, Any]]]" = (
    OrderedDict()
)


def clear_insights_cache() -> None:
    """Clear the bounded in-memory insights cache (useful in tests)."""
    with _cache_lock:
        _insights_cache.clear()


def _cache_get(key: tuple[str, str, str, str, str]) -> tuple[dict[str, Any], dict[str, Any]] | None:
    now_mono = monotonic_time.monotonic()
    with _cache_lock:
        entry = _insights_cache.get(key)
        if entry is None:
            return None
        expires_mono, cached_at_iso, expires_at_iso, payload = entry
        if now_mono >= expires_mono:
            _insights_cache.pop(key, None)
            return None
        _insights_cache.move_to_end(key)
        return copy.deepcopy(payload), {
            "hit": True,
            "ttl_seconds": INSIGHTS_CACHE_TTL_SECONDS,
            "cached_at": cached_at_iso,
            "expires_at": expires_at_iso,
        }


def _cache_set(key: tuple[str, str, str, str, str], payload: dict[str, Any]) -> dict[str, Any]:
    now_mono = monotonic_time.monotonic()
    now_utc = datetime.now(timezone.utc)
    expires_utc = now_utc + timedelta(seconds=INSIGHTS_CACHE_TTL_SECONDS)
    cached_at_iso = now_utc.isoformat()
    expires_at_iso = expires_utc.isoformat()
    with _cache_lock:
        _insights_cache[key] = (
            now_mono + INSIGHTS_CACHE_TTL_SECONDS,
            cached_at_iso,
            expires_at_iso,
            copy.deepcopy(payload),
        )
        _insights_cache.move_to_end(key)
        while len(_insights_cache) > INSIGHTS_CACHE_MAX_ENTRIES:
            _insights_cache.popitem(last=False)
    return {
        "hit": False,
        "ttl_seconds": INSIGHTS_CACHE_TTL_SECONDS,
        "cached_at": cached_at_iso,
        "expires_at": expires_at_iso,
    }


def parse_granted_permissions(raw: Optional[str]) -> set[str]:
    """Parse granted_permissions safely from a JSON array string or legacy CSV.

    Malformed or missing values fail closed as an empty set.
    """
    if not isinstance(raw, str):
        return set()
    cleaned = raw.strip()
    if not cleaned:
        return set()

    try:
        parsed = json.loads(cleaned)
    except ValueError:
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


def get_metric_availability_metadata() -> dict[str, Any]:
    """Honest Graph API metric compatibility metadata for the active API version."""
    version = get_settings().meta_graph_api_version.strip() or "v27.0"
    return {
        "graph_api_version": version,
        "required_permissions": {
            "page_and_post_insights": "read_insights",
            "profile_posts_and_engagement": "pages_read_engagement",
        },
        "supported_page_metrics": [
            {
                "field": "views",
                "meta_metric": "page_views_total",
                "permission": "read_insights",
                "note": "Total Page profile views per day.",
            },
            {
                "field": "reach",
                "meta_metric": "page_total_media_view_unique",
                "permission": "read_insights",
                "note": "Daily accumulated unique viewers of Page media across the selected window (Meta replacement for deprecated page_impressions_unique). Not deduplicated across multiple days.",
            },
            {
                "field": "impressions",
                "meta_metric": "page_media_view",
                "permission": "read_insights",
                "note": "Total Page media views (Meta replacement for deprecated page_impressions).",
            },
            {
                "field": "engagement",
                "meta_metric": "page_post_engagements",
                "permission": "read_insights",
                "note": "Total engagements with Page posts.",
            },
            {
                "field": "follower_count",
                "meta_metric": "followers_count",
                "permission": "pages_read_engagement",
                "note": "Current total Page followers (lifetime snapshot, distinct from follower_growth).",
            },
            {
                "field": "follower_growth",
                "meta_metric": "page_follows",
                "permission": "read_insights",
                "note": "Net change across the selected window derived from daily page_follows snapshots.",
            },
        ],
        "supported_post_metrics": [
            {
                "field": "reach",
                "meta_metric": "post_total_media_view_unique",
                "permission": "read_insights",
                "note": "Unique post viewers (Meta replacement for deprecated post_impressions_unique).",
            },
            {
                "field": "impressions",
                "meta_metric": "post_media_view",
                "permission": "read_insights",
                "note": "Total post media views (Meta replacement for deprecated post_impressions).",
            },
            {
                "field": "reactions",
                "meta_metric": "reactions.summary(total_count)",
                "permission": "pages_read_engagement",
                "note": "Total reactions on the post.",
            },
            {
                "field": "comments",
                "meta_metric": "comments.summary(total_count)",
                "permission": "pages_read_engagement",
                "note": "Total comments on the post.",
            },
            {
                "field": "shares",
                "meta_metric": "shares.count",
                "permission": "pages_read_engagement",
                "note": "Total shares returned by Meta (None when omitted by Meta).",
            },
        ],
        "deprecated_metrics": DEPRECATED_META_METRICS,
        "formulas": {
            "total_engagement": "reactions + comments + shares (None if any component is unavailable)",
            "engagement_rate": "round((total_engagement / reach) * 100, 2) when reach > 0 (None if reach is unavailable or 0; never falls back to impressions)",
        },
    }


def _classify_error_dict(err: dict[str, Any]) -> tuple[str, str]:
    """Preserve specific Meta error categories returned inside non-raising insight payloads."""
    cat = str(err.get("category") or "").strip().lower()
    raw_msg = str(err.get("message") or "").strip()
    if cat == "needs_reauth":
        return (
            "needs_reauth",
            raw_msg or "Facebook Page access token has expired or been revoked. Please reconnect this Page.",
        )
    if cat == "app_access_blocked":
        return (
            "app_access_blocked",
            raw_msg or "Meta blocked this app from accessing Page insights (code 200 / subcode 5258005). Review Meta App status and permissions.",
        )
    if cat == "permission_missing":
        return (
            "permission_missing",
            raw_msg or "Missing required Meta permission (read_insights). Reconnect this Page to grant insights access.",
        )
    if cat == "temporary_error":
        return (
            "rate_limited_or_temporary",
            raw_msg or "Meta API rate limit or temporary error. Please retry shortly.",
        )
    if cat == "invalid_request":
        return (
            "invalid_request",
            raw_msg or "Meta rejected a requested metric or field on the active Graph API version.",
        )
    return ("meta_error", raw_msg or "Unable to fetch Facebook insights from Meta right now.")


def _safe_error_message(exc: MetaGraphError) -> tuple[str, str]:
    """Map MetaGraphError to a safe (status, user_facing_message) pair without exposing secrets."""
    if exc.category == "needs_reauth":
        return (
            "needs_reauth",
            "Facebook Page access token has expired or been revoked. Please reconnect this Page.",
        )
    if exc.category == "app_access_blocked":
        return (
            "app_access_blocked",
            "Meta blocked this app from accessing Page insights (code 200 / subcode 5258005). Review Meta App status and permissions.",
        )
    if exc.category == "permission_missing":
        return (
            "permission_missing",
            "Missing required Meta permission (read_insights or pages_read_engagement). Reconnect this Page to grant insights access.",
        )
    if exc.category == "temporary_error":
        return (
            "rate_limited_or_temporary",
            "Meta API rate limit or temporary error. Please retry shortly.",
        )
    if exc.category == "invalid_request":
        return (
            "invalid_request",
            "Meta rejected a requested metric or field on the active Graph API version.",
        )
    return (
        "meta_error",
        "Unable to fetch Facebook insights from Meta right now.",
    )


def _dhaka_date_bounds_utc(start_date: date, end_date: date) -> tuple[int, int]:
    start_dt = datetime.combine(start_date, time.min, tzinfo=DHAKA_TZ).astimezone(timezone.utc)
    end_dt = datetime.combine(end_date + timedelta(days=1), time.min, tzinfo=DHAKA_TZ).astimezone(timezone.utc)
    return int(start_dt.timestamp()), int(end_dt.timestamp())


def _parse_iso_to_utc(raw: Optional[str]) -> Optional[datetime]:
    if not isinstance(raw, str) or not raw.strip():
        return None
    norm = raw.strip().replace("Z", "+00:00")
    if len(norm) >= 5 and norm[-5] in {"+", "-"} and norm[-3] != ":":
        norm = norm[:-2] + ":" + norm[-2:]
    try:
        dt = datetime.fromisoformat(norm)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)
    except ValueError:
        return None


def _extract_post_type(raw_post: dict[str, Any]) -> str:
    attachments = raw_post.get("attachments")
    if isinstance(attachments, dict):
        data = attachments.get("data") or []
        if isinstance(data, list) and data and isinstance(data[0], dict):
            first = data[0]
            media_type = str(first.get("media_type") or "").strip().lower()
            att_type = str(first.get("type") or "").strip().lower()
            if media_type in ("photo", "image") or "photo" in att_type:
                return "photo"
            if media_type == "video" or "video" in att_type:
                return "video"
            if media_type == "reel" or "reel" in att_type:
                return "reel"
            if media_type == "album" or "album" in att_type:
                return "album"
            if media_type == "link" or att_type in ("share", "link"):
                return "link"
            if media_type == "event" or "event" in att_type:
                return "event"
            if media_type:
                return media_type
    if raw_post.get("full_picture"):
        return "photo"
    if raw_post.get("message"):
        return "status"
    return "post"


def _compute_engagement(
    reactions: int | None,
    comments: int | None,
    shares: int | None,
    reach: int | float | None,
    reasons: dict[str, str],
) -> tuple[int | None, float | None]:
    """Compute total_engagement and engagement_rate strictly without fabricating 0 or using impressions."""
    missing_parts: list[str] = []
    if reactions is None:
        missing_parts.append("reactions")
    if comments is None:
        missing_parts.append("comments")
    if shares is None:
        missing_parts.append("shares")

    if missing_parts:
        total_engagement: int | None = None
        reasons["total_engagement"] = (
            f"Unavailable because Meta did not return: {', '.join(missing_parts)}."
        )
    else:
        total_engagement = int(reactions) + int(comments) + int(shares)

    if total_engagement is None:
        engagement_rate: float | None = None
        reasons["engagement_rate"] = (
            "Unavailable because total engagement is incomplete."
        )
    elif reach is None:
        engagement_rate = None
        reasons["engagement_rate"] = (
            "Unavailable because post reach (post_total_media_view_unique) was not returned by Meta."
        )
    elif reach <= 0:
        engagement_rate = None
        reasons["engagement_rate"] = (
            "Unavailable because post reach is 0 (cannot divide by zero; never falls back to impressions)."
        )
    else:
        engagement_rate = round((total_engagement / float(reach)) * 100.0, 2)

    return total_engagement, engagement_rate


def _metric_delta(
    current: int | float | None,
    previous: int | float | None,
) -> dict[str, Any]:
    if current is None or previous is None:
        return {"current": current, "previous": previous, "delta": None, "delta_pct": None}
    diff: int | float = current - previous
    if isinstance(diff, float):
        diff = round(diff, 2)
    pct = round((diff / float(previous)) * 100.0, 1) if previous > 0 else None
    return {"current": current, "previous": previous, "delta": diff, "delta_pct": pct}


def _series_to_daily_map(
    raw_series: Any,
    start_date: date,
    end_date: date,
) -> dict[str, int | float]:
    """Filter Meta daily points to [start_date, end_date] keyed by YYYY-MM-DD."""
    if not isinstance(raw_series, list):
        return {}
    s_iso = start_date.isoformat()
    e_iso = end_date.isoformat()
    out: dict[str, int | float] = {}
    for pt in raw_series:
        if not isinstance(pt, dict):
            continue
        d = pt.get("date")
        v = pt.get("value")
        if isinstance(d, str) and s_iso <= d <= e_iso and isinstance(v, (int, float)) and not isinstance(v, bool):
            out[d] = v
    return out


def _sum_daily(daily_map: dict[str, int | float]) -> int | float | None:
    if not daily_map:
        return None
    total = sum(daily_map.values())
    return int(total) if isinstance(total, float) and total.is_integer() else total


def _follower_growth_from_daily(
    daily_map: dict[str, int | float],
    reasons: dict[str, str],
    *,
    is_prev: bool = False,
) -> int | float | None:
    """Compute net follower change from daily cumulative page_follows snapshots."""
    if len(daily_map) < 2:
        if not is_prev and "follower_growth" not in reasons:
            reasons["follower_growth"] = (
                "Requires at least 2 daily page_follows snapshots from Meta to compute period growth."
            )
        return None
    ordered_dates = sorted(daily_map.keys())
    diff = daily_map[ordered_dates[-1]] - daily_map[ordered_dates[0]]
    return int(diff) if isinstance(diff, float) and diff.is_integer() else round(diff, 2)


def _sum_or_none(values: list[int | float | None]) -> int | float | None:
    present = [v for v in values if v is not None]
    if not present:
        return None
    total = sum(present)
    return int(total) if isinstance(total, float) and total.is_integer() else round(total, 2)


def _date_list(start_date: date, end_date: date) -> list[str]:
    out: list[str] = []
    cur = start_date
    while cur <= end_date:
        out.append(cur.isoformat())
        cur += timedelta(days=1)
    return out


def _empty_page_overview(
    page: FacebookPage,
    *,
    status: str,
    reason: str,
) -> dict[str, Any]:
    return {
        "page_id": str(page.id),
        "fb_page_id": page.fb_page_id,
        "page_name": page.name,
        "category": page.category,
        "picture_url": page.profile_picture_url,
        "link": None,
        "is_connected": bool(page.is_connected),
        "connection_status": page.connection_status,
        "status": status,
        "error_message": reason,
        "permissions": {
            "has_read_insights": None,
            "has_pages_read_engagement": None,
        },
        "metrics": {
            "views": None,
            "reach": None,
            "impressions": None,
            "engagement": None,
            "follower_count": None,
            "fan_count": None,
            "follower_growth": None,
        },
        "previous_metrics": {
            "views": None,
            "reach": None,
            "impressions": None,
            "engagement": None,
            "follower_growth": None,
        },
        "comparison": {
            k: {"current": None, "previous": None, "delta": None, "delta_pct": None}
            for k in ("views", "reach", "impressions", "engagement", "follower_growth")
        },
        "daily_trends": [],
        "unavailable_reasons": {
            "views": reason,
            "reach": reason,
            "impressions": reason,
            "engagement": reason,
            "follower_count": reason,
            "follower_growth": reason,
        },
    }


def _fetch_single_page_bundle(
    page: FacebookPage,
    *,
    start_date: date,
    end_date: date,
    prev_start_date: date,
    prev_end_date: date,
) -> tuple[dict[str, Any], list[dict[str, Any]], bool]:
    """Fetch normalized overview + published posts for one Facebook Page.

    Returns (page_overview, normalized_posts, is_transient_error).
    """
    if not page.is_connected or (page.connection_status or "").lower() == "disconnected":
        return (
            _empty_page_overview(
                page,
                status="disconnected",
                reason="Facebook Page is disconnected. Reconnect it to view insights.",
            ),
            [],
            False,
        )

    if page.token_is_valid is False:
        return (
            _empty_page_overview(
                page,
                status="needs_reauth",
                reason="Facebook Page access token is marked invalid. Please reconnect this Page.",
            ),
            [],
            False,
        )

    if not page.encrypted_page_access_token:
        return (
            _empty_page_overview(
                page,
                status="missing_token",
                reason="No stored Facebook Page access token found. Please reconnect this Page.",
            ),
            [],
            False,
        )

    try:
        page_token = decrypt_token(page.encrypted_page_access_token)
    except TokenEncryptionError:
        return (
            _empty_page_overview(
                page,
                status="token_error",
                reason="Stored Facebook Page token could not be decrypted. Please reconnect this Page.",
            ),
            [],
            False,
        )

    perms = parse_granted_permissions(page.granted_permissions)
    has_recorded_perms = len(perms) > 0
    has_read_insights = ("read_insights" in perms) if has_recorded_perms else None
    has_read_engagement = ("pages_read_engagement" in perms) if has_recorded_perms else None

    overview = _empty_page_overview(page, status="ok", reason="")
    overview["error_message"] = None
    overview["unavailable_reasons"] = {}
    overview["permissions"] = {
        "has_read_insights": has_read_insights,
        "has_pages_read_engagement": has_read_engagement,
    }

    reasons: dict[str, str] = overview["unavailable_reasons"]
    saw_transient_error = False
    page_status = "ok"
    page_error_msg: str | None = None

    # 1. Profile metrics (current followers_count, fan_count, name, link, picture)
    try:
        profile = fetch_page_profile_metrics(page.fb_page_id, page_token)
        overview["page_name"] = profile.get("name") or overview["page_name"]
        overview["picture_url"] = profile.get("picture_url") or overview["picture_url"]
        overview["link"] = profile.get("link")
        overview["metrics"]["follower_count"] = profile.get("followers_count")
        overview["metrics"]["fan_count"] = profile.get("fan_count")
        if profile.get("followers_count") is None:
            reasons["follower_count"] = "Meta did not return followers_count for this Page."
    except MetaGraphError as exc:
        err_status, err_msg = _safe_error_message(exc)
        if exc.category == "temporary_error":
            saw_transient_error = True
        reasons["follower_count"] = err_msg
        page_status = err_status
        page_error_msg = err_msg
        if exc.category in ("needs_reauth", "app_access_blocked"):
            overview["status"] = err_status
            overview["error_message"] = err_msg
            for f in ("views", "reach", "impressions", "engagement", "follower_growth"):
                reasons[f] = err_msg
            return overview, [], saw_transient_error

    # 2. Page insights (current + previous period)
    if has_read_insights is False:
        ins_reason = (
            "Missing Meta permission 'read_insights'. Reconnect this Facebook Page and grant insights access."
        )
        for f in ("views", "reach", "impressions", "engagement", "follower_growth"):
            reasons[f] = ins_reason
        if page_status == "ok":
            page_status = "permission_missing"
            page_error_msg = ins_reason
    else:
        cur_daily_maps: dict[str, dict[str, int | float]] = {}
        prev_daily_maps: dict[str, dict[str, int | float]] = {}
        try:
            cur_res = fetch_page_insights(
                page.fb_page_id,
                page_token,
                since_date=start_date,
                until_date=end_date + timedelta(days=1),
                metrics=PAGE_INSIGHT_METRICS,
            )
            cur_err = cur_res.get("error")
            if cur_err:
                err_status, err_msg = _classify_error_dict(cur_err)
                if cur_err.get("category") == "temporary_error":
                    saw_transient_error = True
                if cur_err.get("partial_failure"):
                    page_status = "partial"
                    page_error_msg = (
                        f"Some Meta insights windows failed ({err_msg}). Missing periods are omitted, not shown as 0."
                    )
                else:
                    page_status = err_status
                    page_error_msg = err_msg
            for field, meta_metric in PAGE_METRIC_SOURCES.items():
                raw_pts = (cur_res.get("metrics") or {}).get(meta_metric)
                dmap = _series_to_daily_map(raw_pts, start_date, end_date)
                cur_daily_maps[field] = dmap
                if field == "follower_growth":
                    overview["metrics"]["follower_growth"] = _follower_growth_from_daily(
                        dmap, reasons
                    )
                else:
                    val = _sum_daily(dmap)
                    overview["metrics"][field] = val
                    unavail_note = (cur_res.get("unavailable_reasons") or {}).get(meta_metric)
                    if val is None or unavail_note:
                        reasons[field] = unavail_note or (
                            f"Meta did not return '{meta_metric}' for this period."
                        )
        except MetaGraphError as exc:
            err_status, err_msg = _safe_error_message(exc)
            if exc.category == "temporary_error":
                saw_transient_error = True
            page_status = err_status
            page_error_msg = err_msg
            for field in PAGE_METRIC_SOURCES:
                reasons[field] = err_msg

        # Previous period insights (only when current did not hit fatal auth/block error)
        if page_status not in ("needs_reauth", "app_access_blocked", "permission_missing", "rate_limited_or_temporary"):
            try:
                prev_res = fetch_page_insights(
                    page.fb_page_id,
                    page_token,
                    since_date=prev_start_date,
                    until_date=prev_end_date + timedelta(days=1),
                    metrics=PAGE_INSIGHT_METRICS,
                )
                for field, meta_metric in PAGE_METRIC_SOURCES.items():
                    raw_pts = (prev_res.get("metrics") or {}).get(meta_metric)
                    pmap = _series_to_daily_map(raw_pts, prev_start_date, prev_end_date)
                    prev_daily_maps[field] = pmap
                    if field == "follower_growth":
                        overview["previous_metrics"]["follower_growth"] = _follower_growth_from_daily(
                            pmap, {}, is_prev=True
                        )
                    else:
                        overview["previous_metrics"][field] = _sum_daily(pmap)
            except MetaGraphError as exc:
                if exc.category == "temporary_error":
                    saw_transient_error = True
                # Keep current period intact; previous metrics remain None.

        # Daily trends across [start_date, end_date]
        overview["daily_trends"] = [
            {
                "date": d_str,
                "views": cur_daily_maps.get("views", {}).get(d_str),
                "reach": cur_daily_maps.get("reach", {}).get(d_str),
                "impressions": cur_daily_maps.get("impressions", {}).get(d_str),
                "engagement": cur_daily_maps.get("engagement", {}).get(d_str),
                "follower_count": cur_daily_maps.get("follower_growth", {}).get(d_str),
            }
            for d_str in _date_list(start_date, end_date)
        ]

    for field in ("views", "reach", "impressions", "engagement", "follower_growth"):
        overview["comparison"][field] = _metric_delta(
            overview["metrics"].get(field),
            overview["previous_metrics"].get(field),
        )

    # 3. Published posts + bounded per-post insights
    normalized_posts: list[dict[str, Any]] = []
    if page_status not in ("needs_reauth", "app_access_blocked"):
        since_ts, until_ts = _dhaka_date_bounds_utc(start_date, end_date)
        try:
            raw_posts = fetch_page_published_posts(
                page.fb_page_id,
                page_token,
                since_ts=since_ts,
                until_ts=until_ts,
                limit=50,
                max_pages=5,
            )
            for idx, rp in enumerate(raw_posts):
                meta_post_id = rp["id"]
                created_utc = _parse_iso_to_utc(rp.get("created_time"))
                published_date = (
                    created_utc.astimezone(DHAKA_TZ).date() if created_utc else None
                )
                if published_date is not None and not (start_date <= published_date <= end_date):
                    continue

                p_reasons: dict[str, str] = {}
                reach_val: int | float | None = None
                impr_val: int | float | None = None

                if has_read_insights is False:
                    ins_msg = "Missing Meta permission 'read_insights'. Reconnect this Page for post reach and views."
                    p_reasons["reach"] = ins_msg
                    p_reasons["impressions"] = ins_msg
                elif idx >= MAX_POST_INSIGHTS_PER_PAGE:
                    cap_msg = (
                        f"Post insights skipped beyond the {MAX_POST_INSIGHTS_PER_PAGE}-post limit per request."
                    )
                    p_reasons["reach"] = cap_msg
                    p_reasons["impressions"] = cap_msg
                else:
                    try:
                        p_ins = fetch_post_insights(
                            meta_post_id,
                            page_token,
                            POST_INSIGHT_METRICS,
                        )
                        p_metrics = p_ins.get("metrics") or {}
                        p_unavail = p_ins.get("unavailable_reasons") or {}
                        reach_val = p_metrics.get(POST_METRIC_SOURCES["reach"])
                        impr_val = p_metrics.get(POST_METRIC_SOURCES["impressions"])
                        if reach_val is None:
                            p_reasons["reach"] = p_unavail.get(
                                POST_METRIC_SOURCES["reach"],
                                "Meta did not return post reach for this post.",
                            )
                        if impr_val is None:
                            p_reasons["impressions"] = p_unavail.get(
                                POST_METRIC_SOURCES["impressions"],
                                "Meta did not return post media views for this post.",
                            )
                    except MetaGraphError as exc:
                        _, err_msg = _safe_error_message(exc)
                        if exc.category == "temporary_error":
                            saw_transient_error = True
                        p_reasons["reach"] = err_msg
                        p_reasons["impressions"] = err_msg

                reactions = rp.get("reactions_count")
                comments = rp.get("comments_count")
                shares = rp.get("shares_count")
                if reactions is None:
                    p_reasons["reactions"] = "Meta did not return reactions count for this post."
                if comments is None:
                    p_reasons["comments"] = "Meta did not return comments count for this post."
                if shares is None:
                    p_reasons["shares"] = "Meta did not return shares count for this post."

                total_engagement, engagement_rate = _compute_engagement(
                    reactions, comments, shares, reach_val, p_reasons
                )

                message_text = (rp.get("message") or "").strip() or None
                story_text = (rp.get("story") or "").strip() or None
                title_text = message_text or story_text or None

                normalized_posts.append(
                    {
                        "meta_post_id": meta_post_id,
                        "page_id": str(page.id),
                        "fb_page_id": page.fb_page_id,
                        "page_name": overview["page_name"],
                        "message": message_text,
                        "title": (title_text[:120] if title_text else None),
                        "story": story_text,
                        "post_type": _extract_post_type(rp),
                        "permalink_url": rp.get("permalink_url"),
                        "thumbnail_url": rp.get("full_picture"),
                        "published_at": created_utc.isoformat() if created_utc else rp.get("created_time"),
                        "published_date": published_date.isoformat() if published_date else None,
                        "reach": reach_val,
                        "impressions": impr_val,
                        "reactions": reactions,
                        "comments": comments,
                        "shares": shares,
                        "total_engagement": total_engagement,
                        "engagement_rate": engagement_rate,
                        "metric_status": "partial" if p_reasons else "complete",
                        "unavailable_reasons": p_reasons,
                    }
                )
        except MetaGraphError as exc:
            err_status, err_msg = _safe_error_message(exc)
            if exc.category == "temporary_error":
                saw_transient_error = True
            if page_status == "ok":
                page_status = err_status
                page_error_msg = err_msg
            reasons["posts"] = err_msg

    # Set partial status cleanly if page succeeded partially
    if page_status == "ok" and reasons:
        page_status = "partial"
    overview["status"] = page_status
    overview["error_message"] = page_error_msg
    return overview, normalized_posts, saw_transient_error


def get_workspace_page_and_post_analytics(
    db: Session,
    workspace_id: uuid.UUID,
    *,
    page_id: Optional[uuid.UUID] = None,
    start_date: date,
    end_date: date,
    prev_start_date: date,
    prev_end_date: date,
    force_refresh: bool = False,
) -> dict[str, Any]:
    """Fetch workspace-scoped Facebook Page overview & published post analytics from Meta.

    Uses a bounded thread-safe in-memory TTL cache keyed by workspace, page, scope, and dates.
    Raises LookupError if page_id does not belong to workspace_id.
    """
    all_pages = list(
        db.scalars(
            select(FacebookPage)
            .where(FacebookPage.workspace_id == workspace_id)
            .order_by(FacebookPage.created_at.desc())
        ).all()
    )
    pages_by_id = {p.id: p for p in all_pages}
    if page_id is not None and page_id not in pages_by_id:
        raise LookupError("Facebook Page not found in your workspace.")

    scoped_pages = [pages_by_id[page_id]] if page_id is not None else all_pages
    cache_key = (
        str(workspace_id),
        str(page_id) if page_id is not None else "__all__",
        f"page_and_post:{prev_start_date.isoformat()}:{prev_end_date.isoformat()}",
        start_date.isoformat(),
        end_date.isoformat(),
    )

    if not force_refresh:
        cached = _cache_get(cache_key)
        if cached is not None:
            payload, cache_meta = cached
            payload["cache"] = cache_meta
            return payload

    page_overviews: list[dict[str, Any]] = []
    all_posts: list[dict[str, Any]] = []
    any_transient_error = False

    for p in scoped_pages:
        ov, posts, is_transient = _fetch_single_page_bundle(
            p,
            start_date=start_date,
            end_date=end_date,
            prev_start_date=prev_start_date,
            prev_end_date=prev_end_date,
        )
        page_overviews.append(ov)
        all_posts.extend(posts)
        if is_transient:
            any_transient_error = True

    # Aggregate workspace overview (STRICTLY None when no page provided a value)
    agg_metrics: dict[str, int | float | None] = {}
    agg_prev: dict[str, int | float | None] = {}
    agg_comparison: dict[str, dict[str, Any]] = {}
    agg_unavail: dict[str, str] = {}
    partial_coverage: dict[str, bool] = {}

    for field in ("views", "reach", "impressions", "engagement", "follower_count", "follower_growth"):
        vals = [po["metrics"].get(field) for po in page_overviews]
        agg_metrics[field] = _sum_or_none(vals)
        present_count = sum(1 for v in vals if v is not None)
        partial_coverage[field] = 0 < present_count < len(page_overviews)
        if agg_metrics[field] is None:
            sample_reason = next(
                (po["unavailable_reasons"].get(field) for po in page_overviews if po["unavailable_reasons"].get(field)),
                "No connected Facebook Page returned this metric for the selected period."
                if page_overviews
                else "No Facebook Page is connected to this workspace.",
            )
            agg_unavail[field] = sample_reason

        if field != "follower_count":
            pvals = [po["previous_metrics"].get(field) for po in page_overviews]
            agg_prev[field] = _sum_or_none(pvals)
            agg_comparison[field] = _metric_delta(agg_metrics[field], agg_prev[field])

    # Merge daily Page trends across scoped Pages
    dates = _date_list(start_date, end_date)
    daily_trends: list[dict[str, Any]] = []
    daily_index: dict[str, dict[str, list[int | float]]] = {
        d: defaultdict(list) for d in dates
    }
    for po in page_overviews:
        for row in po.get("daily_trends") or []:
            d = row.get("date")
            if d not in daily_index:
                continue
            for field in ("views", "reach", "impressions", "engagement", "follower_count"):
                v = row.get(field)
                if v is not None:
                    daily_index[d][field].append(v)

    for d in dates:
        bucket = daily_index[d]
        daily_trends.append(
            {
                "date": d,
                "views": _sum_or_none(bucket.get("views", [])),
                "reach": _sum_or_none(bucket.get("reach", [])),
                "impressions": _sum_or_none(bucket.get("impressions", [])),
                "engagement": _sum_or_none(bucket.get("engagement", [])),
                "follower_count": _sum_or_none(bucket.get("follower_count", [])),
            }
        )

    # Sort posts newest first by published_at by default
    all_posts.sort(key=lambda x: x.get("published_at") or "", reverse=True)

    # Daily engagement trends strictly from published posts (avoids double counting Page reach vs Post reach)
    post_daily: dict[str, dict[str, list[int | float]]] = {
        d: defaultdict(list) for d in dates
    }
    post_daily_matched_eng: dict[str, list[int | float]] = {d: [] for d in dates}
    post_daily_matched_reach: dict[str, list[int | float]] = {d: [] for d in dates}
    post_counts: dict[str, int] = {d: 0 for d in dates}
    for post in all_posts:
        d = post.get("published_date")
        if d not in post_daily:
            continue
        post_counts[d] += 1
        for k in ("reactions", "comments", "shares", "reach", "total_engagement"):
            v = post.get(k)
            if v is not None:
                post_daily[d][k].append(v)
        p_eng = post.get("total_engagement")
        p_reach = post.get("reach")
        if p_eng is not None and p_reach is not None and p_reach > 0:
            post_daily_matched_eng[d].append(p_eng)
            post_daily_matched_reach[d].append(p_reach)

    daily_engagement: list[dict[str, Any]] = []
    for d in dates:
        b = post_daily[d]
        reactions_sum = _sum_or_none(b.get("reactions", []))
        comments_sum = _sum_or_none(b.get("comments", []))
        shares_sum = _sum_or_none(b.get("shares", []))
        reach_sum = _sum_or_none(b.get("reach", []))
        eng_sum = _sum_or_none(b.get("total_engagement", []))
        matched_eng_sum = _sum_or_none(post_daily_matched_eng[d])
        matched_reach_sum = _sum_or_none(post_daily_matched_reach[d])
        if matched_eng_sum is None or matched_reach_sum is None or matched_reach_sum <= 0:
            eng_rate = None
        else:
            eng_rate = round((float(matched_eng_sum) / float(matched_reach_sum)) * 100.0, 2)
        daily_engagement.append(
            {
                "date": d,
                "post_count": post_counts[d],
                "reactions": reactions_sum,
                "comments": comments_sum,
                "shares": shares_sum,
                "reach": reach_sum,
                "total_engagement": eng_sum,
                "engagement_rate": eng_rate,
            }
        )

    payload: dict[str, Any] = {
        "timezone": "Asia/Dhaka",
        "period": {
            "start_date": start_date.isoformat(),
            "end_date": end_date.isoformat(),
            "prev_start_date": prev_start_date.isoformat(),
            "prev_end_date": prev_end_date.isoformat(),
        },
        "available_pages": [
            {
                "id": str(p.id),
                "fb_page_id": p.fb_page_id,
                "name": p.name,
                "connection_status": p.connection_status,
                "is_connected": bool(p.is_connected),
            }
            for p in all_pages
        ],
        "overview": {
            "metrics": agg_metrics,
            "previous_metrics": agg_prev,
            "comparison": agg_comparison,
            "partial_coverage": partial_coverage,
            "unavailable_reasons": agg_unavail,
            "connected_pages_count": sum(1 for p in scoped_pages if p.is_connected),
            "total_pages_count": len(scoped_pages),
            "posts_count": len(all_posts),
        },
        "pages": page_overviews,
        "daily_trends": daily_trends,
        "posts": all_posts,
        "daily_engagement": daily_engagement,
        "unavailable_reasons": agg_unavail,
        "metric_availability": get_metric_availability_metadata(),
        "fetched_at": datetime.now(timezone.utc).isoformat(),
    }

    if not any_transient_error:
        payload["cache"] = _cache_set(cache_key, payload)
    else:
        payload["cache"] = {
            "hit": False,
            "ttl_seconds": INSIGHTS_CACHE_TTL_SECONDS,
            "cached_at": None,
            "expires_at": None,
        }

    return payload
