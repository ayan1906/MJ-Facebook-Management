from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from typing import Any, Optional
import uuid
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.orm import Session

from app.models.billing import (
    SubscriptionPlan,
    UsageRecord,
    WorkspaceSubscription,
)
from app.models.comment_reply_rule import CommentReplyRule
from app.models.facebook_page import FacebookPage
from app.models.messenger_reply_rule import MessengerReplyRule
from app.models.team import WorkspaceMembership
from app.models.user import User
from app.services.subscription_service import (
    BillingServiceError,
    ensure_utc,
    expire_due_subscriptions,
    get_active_subscription,
)

# Bangladesh business timezone (UTC+06:00, no DST).
try:
    DHAKA_TZ: timezone | ZoneInfo = ZoneInfo("Asia/Dhaka")
except ZoneInfoNotFoundError:
    DHAKA_TZ = timezone(timedelta(hours=6), name="Asia/Dhaka")

METRIC_CONFIG: dict[str, dict[str, str]] = {
    "comments": {
        "limit_key": "comments_per_day",
        "label": "Comments / Day",
        "period": "daily",
        "http_kind": "quota",  # 429
        "error_code": "DAILY_COMMENT_LIMIT_REACHED",
    },
    "messenger": {
        "limit_key": "messenger_per_day",
        "label": "Messenger Replies / Day",
        "period": "daily",
        "http_kind": "quota",  # 429
        "error_code": "DAILY_MESSENGER_LIMIT_REACHED",
    },
    "pages": {
        "limit_key": "pages",
        "label": "Connected Pages",
        "period": "resource",
        "http_kind": "capacity",  # 403
        "error_code": "PAGE_LIMIT_REACHED",
    },
    "team_members": {
        "limit_key": "team_members",
        "label": "Team Members",
        "period": "resource",
        "http_kind": "capacity",  # 403
        "error_code": "TEAM_MEMBER_LIMIT_REACHED",
    },
    "automation_rules": {
        "limit_key": "automation_rules",
        "label": "Automation Rules",
        "period": "resource",
        "http_kind": "capacity",  # 403
        "error_code": "AUTOMATION_LIMIT_REACHED",
    },
    "scheduled_posts": {
        "limit_key": "scheduled_posts_per_month",
        "label": "Scheduled Posts / Month",
        "period": "monthly",
        "http_kind": "quota",  # 429
        "error_code": "MONTHLY_POST_LIMIT_REACHED",
    },
}


def get_daily_reset_at(now: Optional[datetime] = None) -> str:
    """Return next midnight in Asia/Dhaka timezone as an ISO-8601 string."""
    ref = ensure_utc(now) if now is not None else datetime.now(timezone.utc)
    local_now = ref.astimezone(DHAKA_TZ)
    next_midnight = datetime(
        local_now.year,
        local_now.month,
        local_now.day,
        tzinfo=DHAKA_TZ,
    ) + timedelta(days=1)
    return next_midnight.isoformat()


def get_monthly_reset_at(
    active_sub: Optional[WorkspaceSubscription] = None,
    now: Optional[datetime] = None,
) -> str:
    """Return next monthly reset timestamp in Asia/Dhaka timezone as ISO-8601."""
    if active_sub is not None and active_sub.expires_at is not None:
        return ensure_utc(active_sub.expires_at).astimezone(DHAKA_TZ).isoformat()
    today = current_business_date(now)
    if today.month == 12:
        nxt = date(today.year + 1, 1, 1)
    else:
        nxt = date(today.year, today.month + 1, 1)
    return datetime(nxt.year, nxt.month, nxt.day, tzinfo=DHAKA_TZ).isoformat()


def get_metric_reset_at(
    metric: str,
    *,
    active_sub: Optional[WorkspaceSubscription] = None,
    now: Optional[datetime] = None,
) -> Optional[str]:
    """Return ISO Asia/Dhaka reset timestamp for periodic metrics, or None for resources."""
    cfg = METRIC_CONFIG.get(metric)
    if cfg is None:
        return None
    period = cfg.get("period")
    if period == "daily":
        return get_daily_reset_at(now)
    if period == "monthly":
        return get_monthly_reset_at(active_sub=active_sub, now=now)
    return None


class SubscriptionLimitExceededError(BillingServiceError):
    """Structured error raised when a workspace hits its plan quota or capacity limit."""

    def __init__(
        self,
        *,
        metric: str,
        used: int,
        limit: int,
        plan_name: str,
        reset_at: Optional[str] = None,
    ) -> None:
        self.metric = metric
        self.used = used
        self.limit = limit
        self.remaining = max(0, limit - used) if limit >= 0 else None
        self.plan_name = plan_name
        self.reset_at = reset_at
        cfg = METRIC_CONFIG.get(metric, {})
        label = cfg.get("label", metric)

        if limit == 0:
            self.error_code = "FEATURE_NOT_INCLUDED"
            self.http_status = 403
            msg = (
                f"{label} is not included in your {plan_name} plan. "
                "Please upgrade to unlock this feature."
            )
        else:
            self.error_code = cfg.get("error_code", "SUBSCRIPTION_LIMIT_REACHED")
            self.http_status = 429 if cfg.get("http_kind") == "quota" else 403
            msg = (
                f"{label} limit reached for your {plan_name} plan "
                f"({used}/{limit}). Please upgrade to continue."
            )
        super().__init__(msg, code=self.error_code)

    def to_payload(self) -> dict[str, Any]:
        return {
            "error": self.error_code,
            "metric": self.metric,
            "used": self.used,
            "limit": self.limit,
            "remaining": self.remaining if self.remaining is not None else 0,
            "plan": self.plan_name,
            "reset_at": self.reset_at,
            "upgrade_required": True,
            "detail": self.message,
        }


@dataclass(frozen=True)
class LimitCheckResult:
    allowed: bool
    metric: str
    used: int
    limit: int  # -1 means unlimited
    remaining: Optional[int]
    plan_name: str
    plan_slug: str
    reset_at: Optional[str] = None


def current_business_date(now: Optional[datetime] = None) -> date:
    """Return current date in Bangladesh business timezone (Asia/Dhaka)."""
    ref = ensure_utc(now) if now is not None else datetime.now(timezone.utc)
    return ref.astimezone(DHAKA_TZ).date()


def resolve_effective_plan(
    db: Session,
    workspace_id: uuid.UUID,
    *,
    now: Optional[datetime] = None,
    commit_expiry: bool = True,
) -> tuple[Optional[SubscriptionPlan], Optional[WorkspaceSubscription]]:
    """Resolve the workspace's active plan after lazily expiring due subscriptions.

    - Expired paid subscriptions NEVER retain paid limits.
    - Pending/rejected payments are ignored.
    - When no active subscription exists, falls back to the active 'free' plan row.
    - Pass commit_expiry=False when called inside a transaction holding a FOR UPDATE lock
      so lazy expiry does not commit early and release the row lock.
    """
    ref_now = ensure_utc(now) if now is not None else datetime.now(timezone.utc)
    expire_due_subscriptions(
        db,
        workspace_id=workspace_id,
        now=ref_now,
        commit=commit_expiry,
    )

    active = get_active_subscription(db, workspace_id, expire_if_due=False, now=ref_now)
    if active is not None and active.plan is not None:
        return active.plan, active

    free_plan = db.scalar(
        select(SubscriptionPlan).where(
            SubscriptionPlan.slug == "free",
            SubscriptionPlan.is_active.is_(True),
        )
    )
    return free_plan, None


def get_plan_limit(plan: SubscriptionPlan, metric: str) -> int:
    """Read integer limit for metric from plan.limits JSONB (-1 = unlimited)."""
    cfg = METRIC_CONFIG.get(metric)
    if cfg is None:
        raise ValueError(f"Unknown usage metric: {metric}")
    limits = plan.limits or {}
    raw = limits.get(cfg["limit_key"], 0)
    try:
        return int(raw)
    except (TypeError, ValueError):
        return 0


def _scheduled_posts_cycle_start(
    active_sub: Optional[WorkspaceSubscription],
    today: date,
) -> date:
    if active_sub is not None and active_sub.starts_at is not None:
        return ensure_utc(active_sub.starts_at).astimezone(DHAKA_TZ).date()
    return today.replace(day=1)


def get_current_usage(
    db: Session,
    workspace_id: uuid.UUID,
    metric: str,
    *,
    now: Optional[datetime] = None,
    active_sub: Optional[WorkspaceSubscription] = None,
) -> int:
    """Return accurate current usage for a workspace metric."""
    today = current_business_date(now)

    if metric in ("comments", "messenger"):
        qty = db.scalar(
            select(UsageRecord.quantity).where(
                UsageRecord.workspace_id == workspace_id,
                UsageRecord.metric == metric,
                UsageRecord.usage_date == today,
            )
        )
        return int(qty or 0)

    if metric == "pages":
        count = db.scalar(
            select(func.count(FacebookPage.id)).where(
                FacebookPage.workspace_id == workspace_id,
                FacebookPage.is_connected.is_(True),
            )
        )
        return int(count or 0)

    if metric == "team_members":
        explicit_active = set(
            db.scalars(
                select(WorkspaceMembership.user_id).where(
                    WorkspaceMembership.workspace_id == workspace_id,
                    WorkspaceMembership.status == "active",
                )
            ).all()
        )
        all_membership_users = set(
            db.scalars(
                select(WorkspaceMembership.user_id).where(
                    WorkspaceMembership.workspace_id == workspace_id,
                )
            ).all()
        )
        legacy_active = set(
            db.scalars(
                select(User.id).where(
                    User.workspace_id == workspace_id,
                    User.is_active.is_(True),
                )
            ).all()
        )
        return len(explicit_active | (legacy_active - all_membership_users))

    if metric == "automation_rules":
        comment_rules = db.scalar(
            select(func.count(CommentReplyRule.id)).where(
                CommentReplyRule.workspace_id == workspace_id
            )
        ) or 0
        messenger_rules = db.scalar(
            select(func.count(MessengerReplyRule.id)).where(
                MessengerReplyRule.workspace_id == workspace_id
            )
        ) or 0
        return int(comment_rules + messenger_rules)

    if metric == "scheduled_posts":
        cycle_start = _scheduled_posts_cycle_start(active_sub, today)
        total = db.scalar(
            select(func.coalesce(func.sum(UsageRecord.quantity), 0)).where(
                UsageRecord.workspace_id == workspace_id,
                UsageRecord.metric == "scheduled_posts",
                UsageRecord.usage_date >= cycle_start,
                UsageRecord.usage_date <= today,
            )
        )
        return int(total or 0)

    raise ValueError(f"Unknown usage metric: {metric}")


def check_usage_limit(
    db: Session,
    workspace_id: uuid.UUID,
    metric: str,
    *,
    increment: int = 1,
    now: Optional[datetime] = None,
    commit_expiry: bool = True,
) -> Optional[LimitCheckResult]:
    """Evaluate a workspace's limit without raising.

    Returns None only when no SubscriptionPlan catalog exists in the database
    (e.g., legacy unseeded unit-test SQLite databases).
    """
    plan, active_sub = resolve_effective_plan(
        db,
        workspace_id,
        now=now,
        commit_expiry=commit_expiry,
    )
    if plan is None:
        return None

    limit = get_plan_limit(plan, metric)
    used = get_current_usage(db, workspace_id, metric, now=now, active_sub=active_sub)
    reset_at = get_metric_reset_at(metric, active_sub=active_sub, now=now)

    if limit == -1:
        return LimitCheckResult(
            allowed=True,
            metric=metric,
            used=used,
            limit=-1,
            remaining=None,
            plan_name=plan.name,
            plan_slug=plan.slug,
            reset_at=reset_at,
        )

    allowed = limit > 0 and (used + increment) <= limit
    return LimitCheckResult(
        allowed=allowed,
        metric=metric,
        used=used,
        limit=limit,
        remaining=max(0, limit - used),
        plan_name=plan.name,
        plan_slug=plan.slug,
        reset_at=reset_at,
    )


def enforce_usage_limit(
    db: Session,
    workspace_id: uuid.UUID,
    metric: str,
    *,
    increment: int = 1,
    now: Optional[datetime] = None,
    commit_expiry: bool = True,
) -> Optional[LimitCheckResult]:
    """Check and enforce a workspace's subscription limit server-side."""
    result = check_usage_limit(
        db,
        workspace_id,
        metric,
        increment=increment,
        now=now,
        commit_expiry=commit_expiry,
    )
    if result is not None and not result.allowed:
        raise SubscriptionLimitExceededError(
            metric=result.metric,
            used=result.used,
            limit=result.limit,
            plan_name=result.plan_name,
            reset_at=result.reset_at,
        )
    return result


def increment_usage(
    db: Session,
    workspace_id: uuid.UUID,
    metric: str,
    *,
    amount: int = 1,
    now: Optional[datetime] = None,
    commit: bool = False,
) -> None:
    """Atomically increment daily UsageRecord using dialect-specific ON CONFLICT upsert."""
    if amount <= 0:
        return
    if metric not in METRIC_CONFIG:
        raise ValueError(f"Unknown usage metric: {metric}")

    usage_day = current_business_date(now)
    ts = ensure_utc(now) if now is not None else datetime.now(timezone.utc)
    bind = db.get_bind()
    dialect_name = bind.dialect.name if bind is not None else "postgresql"

    values = {
        "id": uuid.uuid4(),
        "workspace_id": workspace_id,
        "metric": metric,
        "usage_date": usage_day,
        "quantity": amount,
        "created_at": ts,
        "updated_at": ts,
    }

    if dialect_name == "sqlite":
        stmt = sqlite_insert(UsageRecord).values(**values)
        stmt = stmt.on_conflict_do_update(
            index_elements=["workspace_id", "metric", "usage_date"],
            set_={
                "quantity": UsageRecord.quantity + amount,
                "updated_at": ts,
            },
        )
    else:
        stmt = pg_insert(UsageRecord).values(**values)
        stmt = stmt.on_conflict_do_update(
            constraint="uq_usage_records_ws_metric_date",
            set_={
                "quantity": UsageRecord.quantity + amount,
                "updated_at": ts,
            },
        )

    db.execute(stmt)
    if commit:
        db.commit()


def get_workspace_usage_summary(
    db: Session,
    workspace_id: uuid.UUID,
    *,
    now: Optional[datetime] = None,
) -> dict[str, Any]:
    """Return real usage vs plan limits for all 6 billing metrics."""
    plan, active_sub = resolve_effective_plan(db, workspace_id, now=now)
    today = current_business_date(now)
    daily_reset_at = get_daily_reset_at(now)

    metrics_out: list[dict[str, Any]] = []
    for metric_key, cfg in METRIC_CONFIG.items():
        used = get_current_usage(db, workspace_id, metric_key, now=now, active_sub=active_sub)
        limit = get_plan_limit(plan, metric_key) if plan is not None else -1
        unlimited = limit == -1
        not_included = limit == 0
        remaining = None if unlimited else max(0, limit - used)
        reset_at = get_metric_reset_at(metric_key, active_sub=active_sub, now=now)
        metrics_out.append(
            {
                "metric": metric_key,
                "label": cfg["label"],
                "period": cfg["period"],
                "used": used,
                "limit": limit,
                "remaining": remaining,
                "unlimited": unlimited,
                "not_included": not_included,
                "reset_at": reset_at,
            }
        )

    return {
        "timezone": "Asia/Dhaka",
        "usage_date": today.isoformat(),
        "reset_at": daily_reset_at,
        "plan": (
            {
                "id": str(plan.id),
                "name": plan.name,
                "slug": plan.slug,
                "is_fallback_free": active_sub is None,
            }
            if plan is not None
            else None
        ),
        "metrics": metrics_out,
    }
