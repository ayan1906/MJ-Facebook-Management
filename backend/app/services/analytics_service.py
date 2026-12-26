from collections import defaultdict
import csv
from datetime import date, datetime, time, timedelta, timezone
import io
from typing import Any, Optional
import uuid

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.comment import Comment
from app.models.comment_reply_rule import CommentReplyRule
from app.models.customer_contact import CustomerContact
from app.models.facebook_page import FacebookPage
from app.models.messenger import MessengerConversation, MessengerMessage
from app.models.messenger_reply_rule import MessengerReplyRule
from app.models.reply_log import ReplyLog
from app.services.subscription_service import ensure_utc
from app.services.usage_service import DHAKA_TZ

ALLOWED_RANGES = ("7d", "30d", "90d", "custom")
ALLOWED_GROUP_BY = ("daily", "weekly", "monthly")
MAX_CUSTOM_RANGE_DAYS = 366


class AnalyticsValidationError(Exception):
    """Raised when analytics query parameters are invalid."""


def _csv_safe(value: Any) -> Any:
    """Neutralize spreadsheet formula injection in CSV cells."""
    if value is None:
        return ""
    if isinstance(value, (int, float)):
        return value
    s = str(value)
    if s and s[0] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + s
    return s


def _to_dhaka(dt: Optional[datetime]) -> Optional[datetime]:
    if dt is None:
        return None
    return ensure_utc(dt).astimezone(DHAKA_TZ)


def _dhaka_day_start_utc(d: date) -> datetime:
    return datetime.combine(d, time.min, tzinfo=DHAKA_TZ).astimezone(timezone.utc)


def _dhaka_day_end_exclusive_utc(d: date) -> datetime:
    return datetime.combine(d + timedelta(days=1), time.min, tzinfo=DHAKA_TZ).astimezone(timezone.utc)


def resolve_analytics_window(
    *,
    range_key: str = "7d",
    date_from: Optional[date] = None,
    date_to: Optional[date] = None,
    group_by: Optional[str] = None,
    now: Optional[datetime] = None,
) -> tuple[str, date, date, datetime, datetime, str]:
    """Resolve Asia/Dhaka date bounds and UTC SQL range bounds."""
    rk = (range_key or "7d").strip().lower()
    if rk not in ALLOWED_RANGES:
        raise AnalyticsValidationError(
            f"Unsupported range '{range_key}'. Use one of: {', '.join(ALLOWED_RANGES)}."
        )

    ref_now = _to_dhaka(now) if now is not None else datetime.now(DHAKA_TZ)
    today_dhaka = ref_now.date()

    if rk == "custom":
        if date_from is None or date_to is None:
            raise AnalyticsValidationError(
                "Both date_from and date_to are required for custom range."
            )
        if date_from > date_to:
            raise AnalyticsValidationError("date_from must be on or before date_to.")
        span_days = (date_to - date_from).days + 1
        if span_days > MAX_CUSTOM_RANGE_DAYS:
            raise AnalyticsValidationError(
                f"Custom date range cannot exceed {MAX_CUSTOM_RANGE_DAYS} days."
            )
        start_date = date_from
        end_date = date_to
    elif rk == "30d":
        start_date = today_dhaka - timedelta(days=29)
        end_date = today_dhaka
    elif rk == "90d":
        start_date = today_dhaka - timedelta(days=89)
        end_date = today_dhaka
    else:
        start_date = today_dhaka - timedelta(days=6)
        end_date = today_dhaka

    if group_by is None or not group_by.strip():
        gb = "weekly" if (end_date - start_date).days >= 60 else "daily"
    else:
        gb = group_by.strip().lower()
        if gb not in ALLOWED_GROUP_BY:
            raise AnalyticsValidationError(
                f"Unsupported group_by '{group_by}'. Use one of: {', '.join(ALLOWED_GROUP_BY)}."
            )

    start_utc = _dhaka_day_start_utc(start_date)
    end_utc = _dhaka_day_end_exclusive_utc(end_date)
    return rk, start_date, end_date, start_utc, end_utc, gb


def _bucket_key(d: date, group_by: str) -> str:
    if group_by == "monthly":
        return d.strftime("%Y-%m")
    if group_by == "weekly":
        iso_year, iso_week, _ = d.isocalendar()
        return f"{iso_year}-W{iso_week:02d}"
    return d.isoformat()


def _bucket_label(key: str, group_by: str) -> str:
    if group_by == "monthly":
        try:
            y, m = key.split("-")
            return date(int(y), int(m), 1).strftime("%b %Y")
        except Exception:
            return key
    if group_by == "weekly":
        return key
    try:
        return date.fromisoformat(key).strftime("%b %d")
    except Exception:
        return key


def _init_buckets(start_date: date, end_date: date, group_by: str) -> list[str]:
    keys: list[str] = []
    seen: set[str] = set()
    cur = start_date
    while cur <= end_date:
        k = _bucket_key(cur, group_by)
        if k not in seen:
            seen.add(k)
            keys.append(k)
        cur += timedelta(days=1)
    return keys


def _normalize_reply_mode(raw: Optional[str]) -> str:
    val = (raw or "").strip().lower()
    if val == "ai_reply":
        return "ai_reply"
    if val in ("auto", "auto_reply"):
        return "auto_reply"
    if val == "private_reply":
        return "private_reply"
    if val == "manual":
        return "manual"
    return "other"


def _is_log_success(status: Optional[str]) -> bool:
    return (status or "").strip().lower() in ("replied", "sent", "delivered", "success")


def _rate(num: int, den: int) -> float:
    return round((num / den) * 100.0, 1) if den > 0 else 0.0


def build_workspace_analytics(
    db: Session,
    *,
    workspace_id: uuid.UUID,
    range_key: str = "7d",
    date_from: Optional[date] = None,
    date_to: Optional[date] = None,
    group_by: Optional[str] = None,
    page_id: Optional[uuid.UUID] = None,
    now: Optional[datetime] = None,
) -> dict[str, Any]:
    """Compute strictly workspace-scoped analytics from live DB rows (Asia/Dhaka)."""
    rk, start_date, end_date, start_utc, end_utc, gb = resolve_analytics_window(
        range_key=range_key,
        date_from=date_from,
        date_to=date_to,
        group_by=group_by,
        now=now,
    )

    # 1. Workspace Pages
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

    scoped_page_ids = [page_id] if page_id is not None else list(pages_by_id.keys())

    # 2. Projected Comment Rows (minimal columns, workspace-scoped)
    comment_filters = [
        Comment.workspace_id == workspace_id,
        Comment.created_at >= start_utc,
        Comment.created_at < end_utc,
    ]
    if page_id is not None:
        comment_filters.append(Comment.facebook_page_id == page_id)

    comment_rows = db.execute(
        select(
            Comment.facebook_page_id,
            Comment.sender_id,
            Comment.reply_status,
            Comment.reply_mode,
            Comment.meta_reply_id,
            Comment.private_reply_status,
            Comment.matched_rule_name,
            Comment.received_at,
            Comment.comment_created_at,
            Comment.processed_at,
            Comment.created_at,
            Comment.is_deleted,
        ).where(*comment_filters)
    ).all()

    # 3. Projected Messenger Message Rows (join conversation for facebook_page_id fallback)
    msg_stmt = (
        select(
            MessengerConversation.facebook_page_id,
            MessengerConversation.psid,
            MessengerMessage.conversation_id,
            MessengerMessage.sender_type,
            MessengerMessage.message_type,
            MessengerMessage.reply_mode,
            MessengerMessage.delivery_status,
            MessengerMessage.matched_rule_name,
            MessengerMessage.ai_provider,
            MessengerMessage.ai_model,
            MessengerMessage.event_timestamp,
            MessengerMessage.created_at,
        )
        .join(
            MessengerConversation,
            MessengerConversation.id == MessengerMessage.conversation_id,
        )
        .where(
            MessengerMessage.workspace_id == workspace_id,
            MessengerMessage.created_at >= start_utc,
            MessengerMessage.created_at < end_utc,
        )
    )
    if page_id is not None:
        msg_stmt = msg_stmt.where(MessengerConversation.facebook_page_id == page_id)
    msg_rows = db.execute(msg_stmt).all()

    # 4. Projected ReplyLog Rows (authoritative mode/outcome/provider/rule tracking)
    log_filters = [
        ReplyLog.workspace_id == workspace_id,
        ReplyLog.created_at >= start_utc,
        ReplyLog.created_at < end_utc,
    ]
    if page_id is not None:
        log_filters.append(ReplyLog.facebook_page_id == page_id)
    log_rows = db.execute(
        select(
            ReplyLog.facebook_page_id,
            ReplyLog.platform,
            ReplyLog.reply_mode,
            ReplyLog.ai_provider,
            ReplyLog.ai_model,
            ReplyLog.rule_used,
            ReplyLog.status,
            ReplyLog.created_at,
        ).where(*log_filters)
    ).all()

    # 5. Customer Contacts / Leads captured in window
    lead_filters = [
        CustomerContact.workspace_id == workspace_id,
        CustomerContact.created_at >= start_utc,
        CustomerContact.created_at < end_utc,
    ]
    if page_id is not None:
        lead_filters.append(CustomerContact.facebook_page_id == page_id)
    lead_rows = db.execute(
        select(
            CustomerContact.facebook_page_id,
            CustomerContact.source_channel,
            CustomerContact.lead_status,
            CustomerContact.phone,
            CustomerContact.email,
        ).where(*lead_filters)
    ).all()

    # 6. Automation rules configured (counts only, workspace-scoped)
    c_rule_filters = [CommentReplyRule.workspace_id == workspace_id]
    m_rule_filters = [MessengerReplyRule.workspace_id == workspace_id]
    if page_id is not None:
        c_rule_filters.append(CommentReplyRule.facebook_page_id == page_id)
        m_rule_filters.append(MessengerReplyRule.facebook_page_id == page_id)

    comment_rules_total = int(db.scalar(select(func.count(CommentReplyRule.id)).where(*c_rule_filters)) or 0)
    comment_rules_enabled = int(
        db.scalar(
            select(func.count(CommentReplyRule.id)).where(
                *c_rule_filters, CommentReplyRule.is_enabled.is_(True)
            )
        )
        or 0
    )
    messenger_rules_total = int(db.scalar(select(func.count(MessengerReplyRule.id)).where(*m_rule_filters)) or 0)
    messenger_rules_enabled = int(
        db.scalar(
            select(func.count(MessengerReplyRule.id)).where(
                *m_rule_filters, MessengerReplyRule.is_enabled.is_(True)
            )
        )
        or 0
    )

    # ---- Initialize Aggregators ----
    bucket_keys = _init_buckets(start_date, end_date, gb)
    buckets: dict[str, dict[str, Any]] = {
        k: {
            "bucket": k,
            "label": _bucket_label(k, gb),
            "comments": 0,
            "messages_incoming": 0,
            "messages_outgoing": 0,
            "ai_replies": 0,
            "auto_replies": 0,
            "manual_replies": 0,
            "successful_replies": 0,
            "failed_replies": 0,
        }
        for k in bucket_keys
    }

    page_stats: dict[uuid.UUID, dict[str, Any]] = {
        pid: {
            "page_id": str(pid),
            "page_name": pages_by_id[pid].name,
            "connection_status": pages_by_id[pid].connection_status,
            "automation_enabled": bool(pages_by_id[pid].automation_enabled),
            "comments_received": 0,
            "comments_replied": 0,
            "comments_failed": 0,
            "messages_incoming": 0,
            "messages_outgoing": 0,
            "messages_failed": 0,
            "ai_replies": 0,
            "auto_replies": 0,
            "manual_replies": 0,
            "replies_successful": 0,
            "replies_failed": 0,
            "leads_captured": 0,
        }
        for pid in scoped_page_ids
    }

    # Comment metrics
    c_total = 0
    c_deleted = 0
    c_replied = 0
    c_failed = 0
    c_pending = 0
    c_skipped = 0
    c_private_sent = 0
    c_private_failed = 0
    c_by_mode: dict[str, int] = defaultdict(int)
    c_unique_senders: set[str] = set()
    c_latency_samples: list[float] = []

    for r in comment_rows:
        if r.is_deleted:
            c_deleted += 1
        c_total += 1
        ts_local = _to_dhaka(r.created_at)
        bk = _bucket_key(ts_local.date(), gb) if ts_local else None
        if bk and bk in buckets:
            buckets[bk]["comments"] += 1
        ps = page_stats.get(r.facebook_page_id)
        if ps is not None:
            ps["comments_received"] += 1

        if r.sender_id:
            c_unique_senders.add(str(r.sender_id))

        st = (r.reply_status or "").lower()
        if st == "replied":
            c_replied += 1
            if ps is not None:
                ps["comments_replied"] += 1
            norm_m = _normalize_reply_mode(r.reply_mode)
            c_by_mode[norm_m] += 1
            if r.processed_at is not None:
                ref_in = r.received_at or r.comment_created_at or r.created_at
                if ref_in is not None:
                    delta = (ensure_utc(r.processed_at) - ensure_utc(ref_in)).total_seconds()
                    if 0 <= delta <= 86400:
                        c_latency_samples.append(delta)
        elif st == "failed":
            c_failed += 1
            if ps is not None:
                ps["comments_failed"] += 1
        elif st in ("pending", "processing"):
            c_pending += 1
        elif st == "skipped":
            c_skipped += 1

        pr_st = (r.private_reply_status or "").lower()
        if pr_st == "sent":
            c_private_sent += 1
        elif pr_st == "failed":
            c_private_failed += 1

    # Messenger metrics
    m_incoming = 0
    m_outgoing = 0
    m_sent = 0
    m_failed = 0
    m_pending = 0
    m_by_mode: dict[str, int] = defaultdict(int)
    m_by_type: dict[str, int] = defaultdict(int)
    m_conversations: set[uuid.UUID] = set()
    m_unique_psids: set[str] = set()

    for r in msg_rows:
        m_conversations.add(r.conversation_id)
        if r.psid:
            m_unique_psids.add(str(r.psid))
        m_by_type[(r.message_type or "text").lower()] += 1

        ts_local = _to_dhaka(r.created_at)
        bk = _bucket_key(ts_local.date(), gb) if ts_local else None
        ps = page_stats.get(r.facebook_page_id) if r.facebook_page_id else None

        if (r.sender_type or "").lower() == "customer":
            m_incoming += 1
            if bk and bk in buckets:
                buckets[bk]["messages_incoming"] += 1
            if ps is not None:
                ps["messages_incoming"] += 1
        else:
            m_outgoing += 1
            if bk and bk in buckets:
                buckets[bk]["messages_outgoing"] += 1
            if ps is not None:
                ps["messages_outgoing"] += 1
            dst = (r.delivery_status or "").lower()
            if dst in ("sent", "delivered"):
                m_sent += 1
            elif dst == "failed":
                m_failed += 1
                if ps is not None:
                    ps["messages_failed"] += 1
            elif dst in ("pending", "processing"):
                m_pending += 1
            m_by_mode[_normalize_reply_mode(r.reply_mode)] += 1

    # ReplyLog metrics (mode/outcome/provider/rule cross-channel)
    mode_counts = {"ai_reply": 0, "auto_reply": 0, "manual": 0, "private_reply": 0, "other": 0}
    outcome_counts = {"successful": 0, "failed": 0, "skipped": 0}
    provider_stats: dict[str, dict[str, Any]] = {}
    rule_stats: dict[str, dict[str, Any]] = {}

    for r in log_rows:
        mode = _normalize_reply_mode(r.reply_mode)
        st = (r.status or "").strip().lower()
        ok = _is_log_success(st)
        failed = st == "failed"

        if ok:
            outcome_counts["successful"] += 1
            mode_counts[mode] = mode_counts.get(mode, 0) + 1
        elif failed:
            outcome_counts["failed"] += 1
        elif st == "skipped":
            outcome_counts["skipped"] += 1

        ts_local = _to_dhaka(r.created_at)
        bk = _bucket_key(ts_local.date(), gb) if ts_local else None
        if bk and bk in buckets:
            if ok:
                buckets[bk]["successful_replies"] += 1
                if mode == "ai_reply":
                    buckets[bk]["ai_replies"] += 1
                elif mode in ("auto_reply", "private_reply"):
                    buckets[bk]["auto_replies"] += 1
                elif mode == "manual":
                    buckets[bk]["manual_replies"] += 1
            elif failed:
                buckets[bk]["failed_replies"] += 1

        ps = page_stats.get(r.facebook_page_id) if r.facebook_page_id else None
        if ps is not None:
            if ok:
                ps["replies_successful"] += 1
                if mode == "ai_reply":
                    ps["ai_replies"] += 1
                elif mode in ("auto_reply", "private_reply"):
                    ps["auto_replies"] += 1
                elif mode == "manual":
                    ps["manual_replies"] += 1
            elif failed:
                ps["replies_failed"] += 1

        if mode == "ai_reply" and (r.ai_provider or r.ai_model):
            p_key = f"{r.ai_provider or 'unknown'}::{r.ai_model or 'default'}"
            entry = provider_stats.setdefault(
                p_key,
                {
                    "provider": r.ai_provider or "unknown",
                    "model": r.ai_model or "default",
                    "total": 0,
                    "successful": 0,
                    "failed": 0,
                },
            )
            entry["total"] += 1
            if ok:
                entry["successful"] += 1
            elif failed:
                entry["failed"] += 1

        if r.rule_used:
            rk_key = f"{(r.platform or 'unknown').lower()}::{r.rule_used}"
            rentry = rule_stats.setdefault(
                rk_key,
                {
                    "platform": (r.platform or "unknown").lower(),
                    "rule_name": r.rule_used,
                    "matches": 0,
                    "successful": 0,
                    "failed": 0,
                },
            )
            rentry["matches"] += 1
            if ok:
                rentry["successful"] += 1
            elif failed:
                rentry["failed"] += 1

    # Customer leads metrics
    leads_total = len(lead_rows)
    leads_by_channel: dict[str, int] = defaultdict(int)
    leads_by_status: dict[str, int] = defaultdict(int)
    leads_with_phone = 0
    leads_with_email = 0
    for r in lead_rows:
        leads_by_channel[(r.source_channel or "unknown").lower()] += 1
        leads_by_status[(r.lead_status or "new").lower()] += 1
        if r.phone:
            leads_with_phone += 1
        if r.email:
            leads_with_email += 1
        ps = page_stats.get(r.facebook_page_id) if r.facebook_page_id else None
        if ps is not None:
            ps["leads_captured"] += 1

    # Finalize KPI totals & page rows
    total_attempts = outcome_counts["successful"] + outcome_counts["failed"]
    success_rate = _rate(outcome_counts["successful"], total_attempts)
    avg_comment_response_sec = (
        round(sum(c_latency_samples) / len(c_latency_samples), 1)
        if c_latency_samples
        else None
    )

    page_rows_out = []
    for ps in page_stats.values():
        att = ps["replies_successful"] + ps["replies_failed"]
        page_rows_out.append(
            {
                **ps,
                "success_rate": _rate(ps["replies_successful"], att),
            }
        )
    page_rows_out.sort(
        key=lambda x: (x["comments_received"] + x["messages_incoming"] + x["replies_successful"]),
        reverse=True,
    )

    ai_provider_list = []
    for item in provider_stats.values():
        att = item["successful"] + item["failed"]
        ai_provider_list.append({**item, "success_rate": _rate(item["successful"], att)})
    ai_provider_list.sort(key=lambda x: x["total"], reverse=True)

    top_rules_list = []
    for item in rule_stats.values():
        att = item["successful"] + item["failed"]
        top_rules_list.append({**item, "success_rate": _rate(item["successful"], att)})
    top_rules_list.sort(key=lambda x: x["matches"], reverse=True)

    return {
        "timezone": "Asia/Dhaka",
        "filters": {
            "range": rk,
            "date_from": start_date.isoformat(),
            "date_to": end_date.isoformat(),
            "group_by": gb,
            "page_id": str(page_id) if page_id else None,
        },
        "pages": [
            {
                "id": str(p.id),
                "name": p.name,
                "connection_status": p.connection_status,
                "is_connected": bool(p.is_connected),
            }
            for p in all_pages
        ],
        "overview": {
            "total_interactions": c_total + m_incoming,
            "total_comments": c_total,
            "total_messages_incoming": m_incoming,
            "total_messages_outgoing": m_outgoing,
            "successful_replies": outcome_counts["successful"],
            "failed_replies": outcome_counts["failed"],
            "skipped_replies": outcome_counts["skipped"],
            "reply_attempts": total_attempts,
            "reply_success_rate": success_rate,
            "ai_replies": mode_counts["ai_reply"],
            "auto_replies": mode_counts["auto_reply"],
            "private_replies": mode_counts["private_reply"],
            "manual_replies": mode_counts["manual"],
            "leads_captured": leads_total,
            "avg_comment_response_seconds": avg_comment_response_sec,
            "comment_response_samples": len(c_latency_samples),
        },
        "comments": {
            "total": c_total,
            "deleted": c_deleted,
            "replied": c_replied,
            "failed": c_failed,
            "pending": c_pending,
            "skipped": c_skipped,
            "success_rate": _rate(c_replied, c_replied + c_failed),
            "private_replies_sent": c_private_sent,
            "private_replies_failed": c_private_failed,
            "by_mode": {
                "ai_reply": c_by_mode.get("ai_reply", 0),
                "auto_reply": c_by_mode.get("auto_reply", 0),
                "private_reply": c_by_mode.get("private_reply", 0),
                "manual": c_by_mode.get("manual", 0),
            },
            "unique_commenters": len(c_unique_senders),
            "avg_response_seconds": avg_comment_response_sec,
        },
        "messenger": {
            "incoming": m_incoming,
            "outgoing": m_outgoing,
            "sent": m_sent,
            "failed": m_failed,
            "pending": m_pending,
            "success_rate": _rate(m_sent, m_sent + m_failed),
            "active_conversations": len(m_conversations),
            "unique_customers": len(m_unique_psids),
            "by_mode": {
                "ai_reply": m_by_mode.get("ai_reply", 0),
                "auto_reply": m_by_mode.get("auto_reply", 0),
                "manual": m_by_mode.get("manual", 0),
            },
            "by_message_type": dict(m_by_type),
            "avg_response_seconds": None,
        },
        "reply_modes": [
            {"mode": "ai_reply", "label": "AI Reply", "count": mode_counts["ai_reply"]},
            {"mode": "auto_reply", "label": "Auto Reply", "count": mode_counts["auto_reply"]},
            {"mode": "private_reply", "label": "Private Reply", "count": mode_counts["private_reply"]},
            {"mode": "manual", "label": "Manual Reply", "count": mode_counts["manual"]},
        ],
        "outcomes": [
            {"status": "successful", "label": "Successful", "count": outcome_counts["successful"]},
            {"status": "failed", "label": "Failed", "count": outcome_counts["failed"]},
            {"status": "skipped", "label": "Skipped", "count": outcome_counts["skipped"]},
        ],
        "timeseries": [buckets[k] for k in bucket_keys],
        "page_performance": page_rows_out,
        "automation": {
            "comment_rules_total": comment_rules_total,
            "comment_rules_enabled": comment_rules_enabled,
            "messenger_rules_total": messenger_rules_total,
            "messenger_rules_enabled": messenger_rules_enabled,
            "rule_performance": top_rules_list[:20],
            "ai_providers": ai_provider_list,
        },
        "engagement": {
            "unique_commenters": len(c_unique_senders),
            "unique_messenger_customers": len(m_unique_psids),
            "active_conversations": len(m_conversations),
            "leads_captured": leads_total,
            "leads_with_phone": leads_with_phone,
            "leads_with_email": leads_with_email,
            "leads_by_channel": dict(leads_by_channel),
            "leads_by_status": dict(leads_by_status),
        },
        "unavailable_metrics": [
            {
                "metric": "post_performance",
                "label": "Post Performance Analytics (reach, impressions, likes, shares)",
                "reason": "Deferred — not yet collected or implemented.",
            },
            {
                "metric": "messenger_avg_response_time",
                "label": "Messenger Avg Response Time",
                "reason": "Per-reply inbound-to-outbound latency is not currently stored.",
            },
            {
                "metric": "sentiment_and_csat",
                "label": "Customer Sentiment / CSAT",
                "reason": "No sentiment scoring or survey records exist in the database.",
            },
            {
                "metric": "pdf_export",
                "label": "PDF Report Export",
                "reason": "Server-side PDF rendering library is not installed; CSV export is available.",
            },
        ],
        "pdf_supported": False,
        "updated_at": datetime.now(timezone.utc).isoformat(),
    }


def render_analytics_csv(report: dict[str, Any]) -> str:
    """Serialize a workspace analytics report into a formula-safe CSV string."""
    buf = io.StringIO()
    writer = csv.writer(buf)
    f = report["filters"]
    ov = report["overview"]

    writer.writerow(["MJ Management — Workspace Analytics Report"])
    writer.writerow(["Timezone", report["timezone"]])
    writer.writerow(["Range", f["range"], "From", f["date_from"], "To", f["date_to"], "Group By", f["group_by"]])
    writer.writerow([])

    writer.writerow(["OVERVIEW KPIs", "Value"])
    for label, val in [
        ("Total Interactions", ov["total_interactions"]),
        ("Comments Received", ov["total_comments"]),
        ("Messenger Incoming", ov["total_messages_incoming"]),
        ("Messenger Outgoing", ov["total_messages_outgoing"]),
        ("Successful Replies", ov["successful_replies"]),
        ("Failed Replies", ov["failed_replies"]),
        ("Skipped Replies", ov["skipped_replies"]),
        ("Reply Success Rate (%)", ov["reply_success_rate"]),
        ("AI Replies", ov["ai_replies"]),
        ("Auto Replies", ov["auto_replies"]),
        ("Private Replies", ov["private_replies"]),
        ("Manual Replies", ov["manual_replies"]),
        ("Leads Captured", ov["leads_captured"]),
        (
            "Avg Comment Response Time (s)",
            ov["avg_comment_response_seconds"] if ov["avg_comment_response_seconds"] is not None else "N/A",
        ),
    ]:
        writer.writerow([_csv_safe(label), _csv_safe(val)])
    writer.writerow([])

    writer.writerow([
        "PERIOD",
        "Comments",
        "Messages Incoming",
        "Messages Outgoing",
        "AI Replies",
        "Auto Replies",
        "Manual Replies",
        "Successful Replies",
        "Failed Replies",
    ])
    for row in report["timeseries"]:
        writer.writerow([
            _csv_safe(row["bucket"]),
            row["comments"],
            row["messages_incoming"],
            row["messages_outgoing"],
            row["ai_replies"],
            row["auto_replies"],
            row["manual_replies"],
            row["successful_replies"],
            row["failed_replies"],
        ])
    writer.writerow([])

    writer.writerow([
        "PAGE NAME",
        "Status",
        "Comments Received",
        "Comments Replied",
        "Comments Failed",
        "Messages Incoming",
        "Messages Outgoing",
        "AI Replies",
        "Auto Replies",
        "Manual Replies",
        "Success Rate (%)",
        "Leads Captured",
    ])
    for p in report["page_performance"]:
        writer.writerow([
            _csv_safe(p["page_name"]),
            _csv_safe(p["connection_status"]),
            p["comments_received"],
            p["comments_replied"],
            p["comments_failed"],
            p["messages_incoming"],
            p["messages_outgoing"],
            p["ai_replies"],
            p["auto_replies"],
            p["manual_replies"],
            p["success_rate"],
            p["leads_captured"],
        ])
    writer.writerow([])

    writer.writerow(["RULE PLATFORM", "Rule Name", "Matches", "Successful", "Failed", "Success Rate (%)"])
    for rule in report["automation"]["rule_performance"]:
        writer.writerow([
            _csv_safe(rule["platform"]),
            _csv_safe(rule["rule_name"]),
            rule["matches"],
            rule["successful"],
            rule["failed"],
            rule["success_rate"],
        ])

    return buf.getvalue()
