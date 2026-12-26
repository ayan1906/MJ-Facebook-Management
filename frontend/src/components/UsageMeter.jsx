import { Link } from 'react-router-dom'
import { AlertTriangle } from 'lucide-react'

function formatResetAt(resetAt, period) {
  if (resetAt) {
    const dt = new Date(resetAt)
    if (!Number.isNaN(dt.getTime())) {
      const formatted = new Intl.DateTimeFormat('en-US', {
        timeZone: 'Asia/Dhaka',
        month: 'short',
        day: 'numeric',
        hour: '2-digit',
        minute: '2-digit',
      }).format(dt)
      return `Resets ${formatted} (Asia/Dhaka)`
    }
  }
  if (period === 'daily') return 'Resets daily at 12:00 AM Asia/Dhaka'
  if (period === 'monthly') return 'Resets on billing cycle start'
  return null
}

export default function UsageMeter({
  label,
  period,
  used = 0,
  limit = 0,
  unlimited = false,
  notIncluded = false,
  resetAt = null,
  compact = false,
  upgradeTo = '/billing#available-plans',
  showReset = true,
}) {
  const safeUsed = Math.max(0, Number(used || 0))
  const numericLimit = Number(limit ?? 0)
  const isUnlimited = Boolean(unlimited || numericLimit === -1)
  const isNotIncluded = Boolean(!isUnlimited && (notIncluded || numericLimit === 0))

  const pct =
    isUnlimited || isNotIncluded || numericLimit <= 0
      ? 0
      : Math.min(100, Math.round((safeUsed / numericLimit) * 100))

  const remaining = isUnlimited
    ? null
    : isNotIncluded
      ? 0
      : Math.max(0, numericLimit - safeUsed)

  const isWarning = !isUnlimited && !isNotIncluded && pct >= 80 && pct < 100
  const isReached = !isUnlimited && !isNotIncluded && safeUsed >= numericLimit
  const resetText = showReset ? formatResetAt(resetAt, period) : null

  const valueText = isUnlimited
    ? `${safeUsed.toLocaleString()} used, Unlimited allowed`
    : isNotIncluded
      ? 'Not included on current plan'
      : `${safeUsed.toLocaleString()} of ${numericLimit.toLocaleString()} used (${remaining.toLocaleString()} left)`

  return (
    <div className={compact ? 'space-y-1' : 'space-y-1.5'}>
      <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
        <span className="min-w-0 truncate" style={{ color: 'var(--text-secondary)' }}>
          {label}
          {period && period !== 'resource' ? (
            <span className="ml-1 text-[11px]" style={{ color: 'var(--text-muted)' }}>
              ({period})
            </span>
          ) : null}
        </span>

        <span
          className="flex items-center gap-1.5 whitespace-nowrap font-medium tabular-nums"
          style={{ color: 'var(--text-primary)' }}
        >
          {isUnlimited ? (
            <>
              <span>{safeUsed.toLocaleString()}</span>
              <span style={{ color: 'var(--text-muted)' }}>/ Unlimited</span>
            </>
          ) : isNotIncluded ? (
            <span
              className="rounded-md border px-1.5 py-0.5 text-[10px] font-medium"
              style={{
                backgroundColor: 'var(--bg-subtle)',
                borderColor: 'var(--border-subtle)',
                color: 'var(--text-secondary)',
              }}
            >
              Not included
            </span>
          ) : (
            <>
              <span>
                {safeUsed.toLocaleString()} / {numericLimit.toLocaleString()}
              </span>
              {isReached ? (
                <span
                  className="inline-flex items-center gap-1 rounded-md border px-1.5 py-0.5 text-[10px] font-medium"
                  style={{
                    backgroundColor: 'var(--bg-offwhite)',
                    borderColor: 'var(--border-strong)',
                    color: 'var(--text-on-offwhite)',
                  }}
                >
                  <AlertTriangle className="h-2.5 w-2.5" aria-hidden="true" />
                  Limit reached
                </span>
              ) : (
                <span className="text-[11px] font-normal" style={{ color: 'var(--text-muted)' }}>
                  ({remaining.toLocaleString()} left)
                </span>
              )}
            </>
          )}
        </span>
      </div>

      <div
        role="progressbar"
        aria-label={label}
        aria-valuemin={0}
        aria-valuemax={isUnlimited ? undefined : Math.max(0, numericLimit)}
        aria-valuenow={isUnlimited ? undefined : safeUsed}
        aria-valuetext={valueText}
        className="h-2 w-full overflow-hidden rounded-full"
        style={{ backgroundColor: 'var(--bg-subtle)' }}
      >
        {isUnlimited ? (
          <div
            className="h-full w-full rounded-full"
            style={{ backgroundColor: 'var(--bg-inverse)', opacity: 0.25 }}
          />
        ) : isNotIncluded ? (
          <div className="h-full w-0" />
        ) : (
          <div
            className={`h-full rounded-full transition-all duration-200 ${
              isWarning ? 'mj-meter-warning' : ''
            }`}
            style={{
              width: `${pct}%`,
              backgroundColor: isWarning ? undefined : 'var(--bg-inverse)',
            }}
          />
        )}
      </div>

      {!compact && (isNotIncluded || isWarning || isReached || resetText) && (
        <div
          className="flex flex-wrap items-center justify-between gap-2 text-[11px]"
          style={{ color: 'var(--text-muted)' }}
        >
          <span>
            {isNotIncluded
              ? '0 allowed on current plan'
              : isWarning
                ? `Approaching limit — ${remaining.toLocaleString()} left`
                : isReached
                  ? 'Quota reached for current plan'
                  : resetText}
          </span>
          {(isReached || isNotIncluded) && upgradeTo && (
            <Link
              to={upgradeTo}
              className="font-medium underline underline-offset-2 hover:opacity-80"
              style={{ color: 'var(--text-primary)' }}
            >
              Upgrade
            </Link>
          )}
          {isWarning && resetText && <span>{resetText}</span>}
        </div>
      )}
    </div>
  )
}
