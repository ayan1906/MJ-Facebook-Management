import { Link } from 'react-router-dom'
import { AlertTriangle, ArrowUpRight, Clock } from 'lucide-react'
import Modal from './Modal'

const ERROR_TITLES = {
  DAILY_COMMENT_LIMIT_REACHED: 'Daily Comment Limit Reached',
  DAILY_MESSENGER_LIMIT_REACHED: 'Daily Messenger Limit Reached',
  MONTHLY_POST_LIMIT_REACHED: 'Monthly Scheduled Post Limit Reached',
  PAGE_LIMIT_REACHED: 'Connected Page Limit Reached',
  TEAM_MEMBER_LIMIT_REACHED: 'Team Member Limit Reached',
  AUTOMATION_LIMIT_REACHED: 'Automation Rule Limit Reached',
  FEATURE_NOT_INCLUDED: 'Feature Not Included in Current Plan',
  subscription_limit_exceeded: 'Plan Limit Reached',
}

const METRIC_LABELS = {
  comments: 'Comments / Day',
  comments_per_day: 'Comments / Day',
  messenger: 'Messenger Replies / Day',
  messenger_per_day: 'Messenger Replies / Day',
  scheduled_posts: 'Scheduled Posts / Month',
  scheduled_posts_per_month: 'Scheduled Posts / Month',
  pages: 'Connected Pages',
  connected_pages: 'Connected Pages',
  team_members: 'Team Members',
  automation_rules: 'Automation Rules',
}

function formatDhakaReset(resetAt, errorCode) {
  if (resetAt) {
    const dt = new Date(resetAt)
    if (!Number.isNaN(dt.getTime())) {
      const formatted = new Intl.DateTimeFormat('en-US', {
        timeZone: 'Asia/Dhaka',
        year: 'numeric',
        month: 'short',
        day: 'numeric',
        hour: '2-digit',
        minute: '2-digit',
      }).format(dt)
      return `Resets ${formatted} (Asia/Dhaka)`
    }
  }
  if (errorCode === 'DAILY_COMMENT_LIMIT_REACHED' || errorCode === 'DAILY_MESSENGER_LIMIT_REACHED') {
    return 'Resets daily at 12:00 AM Asia/Dhaka'
  }
  if (errorCode === 'MONTHLY_POST_LIMIT_REACHED') {
    return 'Resets at the start of your next billing cycle (Asia/Dhaka)'
  }
  if (errorCode === 'FEATURE_NOT_INCLUDED') {
    return 'Upgrade your plan to unlock this feature'
  }
  return 'Free up capacity or upgrade your plan to add more'
}

export default function LimitReachedModal({ open, onClose, limitError }) {
  if (!limitError && !open) return null

  const code = limitError?.error || 'subscription_limit_exceeded'
  const title = ERROR_TITLES[code] || 'Plan Limit Reached'
  const metricLabel =
    METRIC_LABELS[limitError?.metric] || limitError?.metric?.replaceAll('_', ' ') || 'Usage Quota'
  const used = Number(limitError?.used ?? 0)
  const limit = Number(limitError?.limit ?? 0)
  const remaining = Number(limitError?.remaining ?? Math.max(0, limit - used))
  const planName = limitError?.plan || 'Free'
  const resetText = formatDhakaReset(limitError?.reset_at, code)
  const pct = limit > 0 ? Math.min(100, Math.round((used / limit) * 100)) : 0
  const isNotIncluded = code === 'FEATURE_NOT_INCLUDED' || limit === 0

  return (
    <Modal
      open={Boolean(open && limitError)}
      onClose={onClose}
      title={title}
      subtitle={`Current plan: ${planName}`}
      maxWidthClass="max-w-md"
      footer={
        <>
          <button
            type="button"
            onClick={onClose}
            className="mj-btn-secondary rounded-lg px-3 py-1.5 text-xs font-medium cursor-pointer"
          >
            Close
          </button>
          <Link
            to="/billing#available-plans"
            onClick={onClose}
            className="mj-btn-primary inline-flex items-center gap-1.5 rounded-lg px-3.5 py-1.5 text-xs font-medium"
          >
            <span>View Upgrade Plans</span>
            <ArrowUpRight className="h-3.5 w-3.5" aria-hidden="true" />
          </Link>
        </>
      }
    >
      {limitError && (
        <div className="space-y-4 text-xs">
          <div
            className="flex items-start gap-2.5 rounded-xl border p-3"
            style={{
              backgroundColor: 'var(--bg-offwhite)',
              borderColor: 'var(--border-strong)',
              color: 'var(--text-on-offwhite)',
            }}
            role="alert"
          >
            <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" />
            <p className="leading-relaxed">{limitError.detail}</p>
          </div>

          <div className="mj-surface-subtle space-y-2.5 rounded-xl p-3.5">
            <div className="flex items-center justify-between gap-2">
              <span className="font-medium" style={{ color: 'var(--text-secondary)' }}>
                {metricLabel}
              </span>
              <span className="font-semibold tabular-nums" style={{ color: 'var(--text-primary)' }}>
                {isNotIncluded
                  ? 'Not included (0 allowed)'
                  : `${used.toLocaleString()} / ${limit.toLocaleString()}`}
              </span>
            </div>

            {!isNotIncluded && (
              <>
                <div
                  role="progressbar"
                  aria-label={metricLabel}
                  aria-valuemin={0}
                  aria-valuemax={limit}
                  aria-valuenow={used}
                  className="h-2 w-full overflow-hidden rounded-full"
                  style={{ backgroundColor: 'var(--bg-surface)' }}
                >
                  <div
                    className="h-full rounded-full"
                    style={{ width: `${pct}%`, backgroundColor: 'var(--bg-inverse)' }}
                  />
                </div>
                <p className="tabular-nums" style={{ color: 'var(--text-muted)' }}>
                  {remaining.toLocaleString()} remaining on {planName}
                </p>
              </>
            )}
          </div>

          <div
            className="flex items-center gap-2 text-[11px]"
            style={{ color: 'var(--text-secondary)' }}
          >
            <Clock className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
            <span>{resetText}</span>
          </div>
        </div>
      )}
    </Modal>
  )
}
