import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import {
  Area,
  AreaChart,
  Bar,
  BarChart,
  CartesianGrid,
  Line,
  ResponsiveContainer,
  Tooltip as RechartsTooltip,
  XAxis,
  YAxis,
  ComposedChart,
} from 'recharts'
import {
  Activity,
  AlertTriangle,
  ArrowDown,
  ArrowUp,
  ArrowUpDown,
  BarChart3,
  ChevronDown,
  ChevronUp,
  ExternalLink,
  Eye,
  Heart,
  Info,
  Layers,
  MessageSquare,
  RefreshCw,
  Share2,
  TrendingUp,
  Trophy,
  UserCheck,
  UserPlus,
} from 'lucide-react'
import EmptyState from './EmptyState'
import FilterDropdown from './FilterDropdown'
import Modal from './Modal'
import Pagination from './Pagination'
import SearchInput from './SearchInput'
import StatusBadge from './StatusBadge'
import { CardGridSkeleton, TableSkeleton } from './TableSkeleton'
import { STALE_TIME } from '../lib/queryClient'
import { analyticsApi } from '../services/analyticsApi'

const TOP_METRICS = [
  { id: 'reach', label: 'Reach' },
  { id: 'reactions', label: 'Reactions' },
  { id: 'comments', label: 'Comments' },
  { id: 'shares', label: 'Shares' },
  { id: 'engagement_rate', label: 'Engagement Rate' },
]

const SORT_OPTIONS = [
  { value: 'published_at', label: 'Published Date' },
  { value: 'reach', label: 'Reach' },
  { value: 'reactions', label: 'Reactions' },
  { value: 'comments', label: 'Comments' },
  { value: 'shares', label: 'Shares' },
  { value: 'engagement_rate', label: 'Engagement Rate' },
]

const PAGE_KPI_DEFINITIONS = {
  views: {
    label: 'Page Views / Visits',
    definition: 'Total Page profile views across the selected window (Meta: page_views_total).',
  },
  reach: {
    label: 'Daily Accumulated Unique Viewers',
    definition:
      'Sum of daily unique viewers of Page media across the selected window (Meta: page_total_media_view_unique). A user viewing on multiple days is counted once per day — not deduplicated across the entire date range.',
  },
  impressions: {
    label: 'Page Impressions',
    definition: 'Total Page media views across the selected window (Meta: page_media_view).',
  },
  engagement: {
    label: 'Page Engagement',
    definition:
      'Total engagements with Page posts across the selected window (Meta: page_post_engagements).',
  },
  follower_count: {
    label: 'Current Followers',
    definition:
      'Current lifetime total followers on your Page (Meta: followers_count). Distinct from period Follower Growth.',
  },
  follower_growth: {
    label: 'Follower Growth',
    definition:
      'Net change in followers during the selected date range (derived from daily page_follows snapshots). Requires at least 2 daily snapshots.',
  },
}

const POST_KPI_LABELS = {
  reach: 'Reach',
  impressions: 'Impressions / Views',
  reactions: 'Reactions',
  comments: 'Comments',
  shares: 'Shares',
  total_engagement: 'Total Engagement',
  engagement_rate: 'Engagement Rate',
}

function isAvailable(value) {
  return value !== null && value !== undefined && value !== '' && !Number.isNaN(Number(value))
}

function formatNumber(value) {
  if (!isAvailable(value)) return 'N/A'
  return Number(value).toLocaleString()
}

function formatPercent(value) {
  if (!isAvailable(value)) return 'N/A'
  return `${Number(value).toFixed(2)}%`
}

function formatSignedNumber(value) {
  if (!isAvailable(value)) return 'N/A'
  const num = Number(value)
  const sign = num > 0 ? '+' : ''
  return `${sign}${num.toLocaleString()}`
}

function formatDateTime(value) {
  if (!value) return 'N/A'
  const dt = new Date(value)
  if (Number.isNaN(dt.getTime())) return String(value)
  return dt.toLocaleString('en-GB', {
    day: '2-digit',
    month: 'short',
    year: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
  })
}

function formatShortDate(value) {
  if (!value) return ''
  const dt = new Date(`${value}T00:00:00`)
  if (Number.isNaN(dt.getTime())) return value
  return dt.toLocaleDateString('en-GB', { day: '2-digit', month: 'short' })
}

function formatApiError(err, fallback) {
  const detail = err?.response?.data?.detail
  if (typeof detail === 'string') return detail
  return fallback
}

function postCaption(post) {
  return post?.message || post?.title || post?.story || 'No caption'
}

function postTypeLabel(postType) {
  if (!postType) return 'Post'
  const cleaned = String(postType).replace(/_/g, ' ').trim()
  return cleaned ? cleaned.charAt(0).toUpperCase() + cleaned.slice(1) : 'Post'
}

function safeHref(url) {
  if (!url || typeof url !== 'string') return null
  try {
    const parsed = new URL(url)
    return parsed.protocol === 'https:' || parsed.protocol === 'http:' ? url : null
  } catch {
    return null
  }
}

function statusDisplay(status) {
  const s = String(status || '').toLowerCase()
  if (s === 'needs_reauth') return { badge: 'expired', label: 'Token expired' }
  if (s === 'permission_missing') return { badge: 'permission_missing', label: 'Permission missing' }
  if (s === 'app_access_blocked') return { badge: 'failed', label: 'App access blocked' }
  if (s === 'rate_limited_or_temporary') return { badge: 'failed', label: 'Rate limited' }
  if (s === 'disconnected') return { badge: 'disconnected', label: 'Disconnected' }
  if (s === 'invalid_request') return { badge: 'failed', label: 'Metric rejected' }
  if (s === 'ok') return { badge: 'connected', label: 'Active' }
  return { badge: 'disconnected', label: s || 'Unknown' }
}

function MonoChartTooltip({ active, payload, label, percentKeys = [] }) {
  if (!active || !payload?.length) return null
  return (
    <div
      className="rounded-lg border px-3 py-2 text-xs"
      style={{
        backgroundColor: 'var(--bg-offwhite)',
        borderColor: 'var(--border-strong)',
        color: 'var(--text-on-offwhite)',
        boxShadow: 'var(--shadow-elevated)',
      }}
    >
      <p className="font-semibold">{label}</p>
      {payload.map((entry) => {
        const val = entry.value
        const isPct = percentKeys.includes(entry.dataKey)
        return (
          <p key={entry.dataKey} className="mt-0.5 tabular-nums opacity-90">
            {entry.name}: {isAvailable(val) ? (isPct ? formatPercent(val) : formatNumber(val)) : 'N/A'}
          </p>
        )
      })}
    </div>
  )
}

function InlineInfoTooltip({ text, label }) {
  const [open, setOpen] = useState(false)
  if (!text) return null
  return (
    <span
      className="relative inline-flex shrink-0 items-center"
      onMouseEnter={() => setOpen(true)}
      onMouseLeave={() => setOpen(false)}
      onFocus={() => setOpen(true)}
      onBlur={() => setOpen(false)}
    >
      <button
        type="button"
        aria-label={label || text}
        className="inline-flex h-4 w-4 items-center justify-center rounded-full cursor-pointer hover:opacity-80"
        style={{ color: 'var(--text-muted)' }}
      >
        <Info className="h-3.5 w-3.5" aria-hidden="true" />
      </button>
      {open && (
        <span
          role="tooltip"
          className="pointer-events-none absolute bottom-full left-1/2 z-50 mb-2 w-56 -translate-x-1/2 rounded-lg border px-2.5 py-2 text-[11px] font-normal leading-relaxed"
          style={{
            backgroundColor: 'var(--bg-offwhite)',
            borderColor: 'var(--border-strong)',
            color: 'var(--text-on-offwhite)',
            boxShadow: 'var(--shadow-elevated)',
          }}
        >
          {text}
        </span>
      )}
    </span>
  )
}

function DeltaBadge({ comparison, label = 'vs prev period' }) {
  const delta = comparison?.delta
  const deltaPct = comparison?.delta_pct
  const hasDelta = isAvailable(delta)
  const hasPct = isAvailable(deltaPct)

  if (!hasDelta && !hasPct) {
    return (
      <span
        className="inline-flex items-center rounded-md border px-1.5 py-0.5 text-[10px] font-medium tabular-nums"
        style={{
          backgroundColor: 'var(--bg-subtle)',
          borderColor: 'var(--border-subtle)',
          color: 'var(--text-muted)',
        }}
        title={`Previous period comparison unavailable (${label})`}
      >
        {label}: N/A
      </span>
    )
  }

  const num = hasPct ? Number(deltaPct) : Number(delta)
  const isPositive = num > 0
  const isNegative = num < 0
  const display = hasPct
    ? `${isPositive ? '+' : ''}${Number(deltaPct).toFixed(1)}%`
    : formatSignedNumber(delta)

  return (
    <span
      className="inline-flex items-center gap-0.5 rounded-md border px-1.5 py-0.5 text-[10px] font-semibold tabular-nums"
      style={
        isPositive
          ? {
              backgroundColor: 'var(--bg-inverse)',
              borderColor: 'var(--bg-inverse)',
              color: 'var(--text-inverse)',
            }
          : isNegative
            ? {
                backgroundColor: 'var(--bg-offwhite)',
                borderColor: 'var(--border-strong)',
                color: 'var(--text-on-offwhite)',
              }
            : {
                backgroundColor: 'var(--bg-subtle)',
                borderColor: 'var(--border-subtle)',
                color: 'var(--text-secondary)',
              }
      }
      title={`${formatSignedNumber(delta)} ${label}`}
    >
      {isPositive && <ArrowUp className="h-2.5 w-2.5" aria-hidden="true" />}
      {isNegative && <ArrowDown className="h-2.5 w-2.5" aria-hidden="true" />}
      {display} {label}
    </span>
  )
}

function MetricCell({ value, isPercent = false, reason }) {
  if (!isAvailable(value)) {
    return (
      <span
        className="inline-flex items-center gap-1 text-[11px]"
        style={{ color: 'var(--text-muted)' }}
        title={reason || 'Metric unavailable from Meta'}
      >
        N/A
      </span>
    )
  }
  return <span className="tabular-nums">{isPercent ? formatPercent(value) : formatNumber(value)}</span>
}

function PageKpiCard({ metricKey, value, comparison, icon: Icon, unavailableReason, badgeText }) {
  const def = PAGE_KPI_DEFINITIONS[metricKey] || { label: metricKey, definition: '' }
  const available = isAvailable(value)

  return (
    <div className="mj-surface flex flex-col justify-between rounded-xl p-4 space-y-2.5">
      <div className="flex items-start justify-between gap-2">
        <div className="flex min-w-0 items-center gap-1.5">
          <span className="text-xs font-medium leading-tight" style={{ color: 'var(--text-secondary)' }}>
            {def.label}
          </span>
          <InlineInfoTooltip text={def.definition} label={`About ${def.label}`} />
        </div>
        {Icon && (
          <span
            className="flex h-7 w-7 shrink-0 items-center justify-center rounded-lg border"
            style={{
              backgroundColor: 'var(--bg-subtle)',
              borderColor: 'var(--border-subtle)',
              color: 'var(--text-primary)',
            }}
          >
            <Icon className="h-3.5 w-3.5" aria-hidden="true" />
          </span>
        )}
      </div>

      <div className="flex items-baseline justify-between gap-2">
        <span
          className="text-2xl font-semibold tracking-tight tabular-nums"
          style={{ color: available ? 'var(--text-primary)' : 'var(--text-muted)' }}
          title={!available ? unavailableReason || 'Unavailable from Meta' : undefined}
        >
          {available ? formatNumber(value) : 'N/A'}
        </span>
        {badgeText && (
          <span
            className="rounded border px-1.5 py-0.5 text-[10px] font-medium"
            style={{
              backgroundColor: 'var(--bg-subtle)',
              borderColor: 'var(--border-subtle)',
              color: 'var(--text-secondary)',
            }}
          >
            {badgeText}
          </span>
        )}
      </div>

      <div className="flex flex-wrap items-center gap-1.5">
        {comparison !== undefined ? (
          <DeltaBadge comparison={comparison} />
        ) : (
          <span className="text-[11px]" style={{ color: 'var(--text-muted)' }}>
            Lifetime snapshot
          </span>
        )}
        {!available && unavailableReason && (
          <span className="text-[10px] leading-snug" style={{ color: 'var(--text-muted)' }}>
            {unavailableReason}
          </span>
        )}
      </div>
    </div>
  )
}

function CacheMetaBar({ cache, fetchedAt, apiVersion, isRefreshing, onForceRefresh, disabled }) {
  return (
    <div className="flex flex-wrap items-center justify-between gap-2 text-[11px]" style={{ color: 'var(--text-muted)' }}>
      <div className="flex flex-wrap items-center gap-2">
        {apiVersion && (
          <span
            className="rounded border px-2 py-0.5 font-mono"
            style={{
              backgroundColor: 'var(--bg-subtle)',
              borderColor: 'var(--border-subtle)',
              color: 'var(--text-secondary)',
            }}
          >
            Meta Graph {apiVersion}
          </span>
        )}
        {cache && (
          <span
            className="rounded border px-2 py-0.5 font-medium"
            style={{
              backgroundColor: 'var(--bg-subtle)',
              borderColor: 'var(--border-subtle)',
              color: 'var(--text-secondary)',
            }}
          >
            {cache.hit ? 'Cached' : 'Live'}
            {cache.ttl_seconds ? ` · ${Math.round(cache.ttl_seconds / 60)}m TTL` : ''}
          </span>
        )}
        {fetchedAt && <span>Updated {formatDateTime(fetchedAt)}</span>}
      </div>
      <button
        type="button"
        disabled={disabled || isRefreshing}
        onClick={onForceRefresh}
        className="mj-btn-secondary inline-flex items-center gap-1.5 rounded-lg px-2.5 py-1 text-xs font-medium cursor-pointer disabled:opacity-50"
      >
        <RefreshCw className={`h-3 w-3 ${isRefreshing ? 'animate-spin' : ''}`} aria-hidden="true" />
        <span>{isRefreshing ? 'Syncing...' : 'Refresh Insights'}</span>
      </button>
    </div>
  )
}

function UnavailableReasonsPanel({ reasons, deprecatedMetrics = [] }) {
  const [showDeprecated, setShowDeprecated] = useState(false)
  const entries = reasons && typeof reasons === 'object' ? Object.entries(reasons).filter(([, v]) => Boolean(v)) : []

  if (entries.length === 0 && deprecatedMetrics.length === 0) return null

  return (
    <section className="mj-surface-subtle rounded-xl p-4 space-y-3 text-xs">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2 font-semibold" style={{ color: 'var(--text-primary)' }}>
          <Info className="h-4 w-4 shrink-0" aria-hidden="true" />
          <span>Metric Availability &amp; Meta Notices</span>
        </div>
        {deprecatedMetrics.length > 0 && (
          <button
            type="button"
            onClick={() => setShowDeprecated((prev) => !prev)}
            className="mj-btn-secondary inline-flex items-center gap-1 rounded-md px-2.5 py-1 text-[11px] font-medium cursor-pointer"
          >
            <span>{showDeprecated ? 'Hide' : 'View'} deprecated Meta metrics ({deprecatedMetrics.length})</span>
            {showDeprecated ? (
              <ChevronUp className="h-3 w-3" aria-hidden="true" />
            ) : (
              <ChevronDown className="h-3 w-3" aria-hidden="true" />
            )}
          </button>
        )}
      </div>

      {entries.length > 0 && (
        <div className="grid grid-cols-1 gap-2 md:grid-cols-2">
          {entries.map(([metric, reason]) => (
            <div
              key={metric}
              className="rounded-lg border px-3 py-2"
              style={{
                backgroundColor: 'var(--bg-surface)',
                borderColor: 'var(--border-subtle)',
              }}
            >
              <p className="font-medium capitalize" style={{ color: 'var(--text-primary)' }}>
                {metric.replace(/_/g, ' ')}
              </p>
              <p className="mt-0.5 text-[11px]" style={{ color: 'var(--text-muted)' }}>
                {reason}
              </p>
            </div>
          ))}
        </div>
      )}

      {showDeprecated && deprecatedMetrics.length > 0 && (
        <div className="overflow-x-auto rounded-lg border" style={{ borderColor: 'var(--border-subtle)', backgroundColor: 'var(--bg-surface)' }}>
          <table className="w-full text-left text-[11px]">
            <thead>
              <tr className="border-b uppercase" style={{ borderColor: 'var(--border-subtle)', color: 'var(--text-muted)' }}>
                <th className="py-2 px-3 font-semibold">Deprecated Metric</th>
                <th className="py-2 px-3 font-semibold">Active Replacement</th>
                <th className="py-2 px-3 font-semibold">Reason</th>
              </tr>
            </thead>
            <tbody className="divide-y" style={{ borderColor: 'var(--border-subtle)' }}>
              {deprecatedMetrics.map((d) => (
                <tr key={d.metric}>
                  <td className="py-2 px-3 font-mono" style={{ color: 'var(--text-primary)' }}>
                    {d.metric}
                  </td>
                  <td className="py-2 px-3 font-mono" style={{ color: 'var(--text-secondary)' }}>
                    {d.replacement}
                  </td>
                  <td className="py-2 px-3" style={{ color: 'var(--text-muted)' }}>
                    {d.reason}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  )
}

function ErrorCard({ title, message, onRetry, showPagesLink = false }) {
  return (
    <div className="mj-surface rounded-xl p-6 text-center space-y-3">
      <div
        className="mx-auto flex h-10 w-10 items-center justify-center rounded-full border"
        style={{ borderColor: 'var(--border-strong)', color: 'var(--text-primary)' }}
      >
        <AlertTriangle className="h-5 w-5" aria-hidden="true" />
      </div>
      <p className="text-sm font-semibold" style={{ color: 'var(--text-primary)' }}>
        {title}
      </p>
      <p className="mx-auto max-w-md text-xs" style={{ color: 'var(--text-secondary)' }}>
        {message}
      </p>
      <div className="flex flex-wrap items-center justify-center gap-2 pt-1">
        {onRetry && (
          <button
            type="button"
            onClick={onRetry}
            className="mj-btn-secondary rounded-lg px-3.5 py-1.5 text-xs font-medium cursor-pointer"
          >
            Retry
          </button>
        )}
        {showPagesLink && (
          <Link
            to="/facebook-pages"
            className="mj-btn-primary inline-flex items-center gap-1.5 rounded-lg px-3.5 py-1.5 text-xs font-medium"
          >
            Manage Facebook Pages
          </Link>
        )}
      </div>
    </div>
  )
}

function PostDetailModal({ selectedPost, range, customFrom, customTo, customReady, userId, onClose }) {
  const metaPostId = selectedPost?.meta_post_id || ''
  const detailParams = {
    range,
    ...(selectedPost?.page_id ? { page_id: selectedPost.page_id } : {}),
    ...(range === 'custom' && customFrom ? { date_from: customFrom } : {}),
    ...(range === 'custom' && customTo ? { date_to: customTo } : {}),
  }

  const detailQuery = useQuery({
    queryKey: ['customer', userId, 'analytics-post-detail', metaPostId, selectedPost?.page_id, range, customFrom, customTo],
    queryFn: ({ signal }) => analyticsApi.getPostDetail(metaPostId, detailParams, { signal }),
    enabled: Boolean(selectedPost) && customReady,
    staleTime: STALE_TIME.DEFAULT,
  })

  const post = detailQuery.data?.post || selectedPost
  const breakdown = detailQuery.data?.engagement_breakdown || null
  const permalink = safeHref(post?.permalink_url)
  const thumb = safeHref(post?.thumbnail_url)
  const unavailableEntries =
    post?.unavailable_reasons && typeof post.unavailable_reasons === 'object'
      ? Object.entries(post.unavailable_reasons).filter(([, reason]) => Boolean(reason))
      : []

  return (
    <Modal
      open={Boolean(selectedPost)}
      onClose={onClose}
      title="Post Performance Details"
      subtitle={post ? `${post.page_name || 'Facebook Page'} · ${formatDateTime(post.published_at)}` : undefined}
      maxWidthClass="max-w-2xl"
      footer={
        <>
          {permalink && (
            <a
              href={permalink}
              target="_blank"
              rel="noopener noreferrer"
              className="mj-btn-secondary inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-medium"
            >
              <ExternalLink className="h-3.5 w-3.5" aria-hidden="true" />
              <span>View on Facebook</span>
            </a>
          )}
          <button
            type="button"
            onClick={onClose}
            className="mj-btn-primary rounded-lg px-3.5 py-1.5 text-xs font-medium cursor-pointer"
          >
            Close
          </button>
        </>
      }
    >
      {post && (
        <div className="space-y-4 text-xs">
          {/* Header Preview */}
          <div className="flex flex-col gap-3 sm:flex-row">
            {thumb && (
              <img
                src={thumb}
                alt="Post thumbnail"
                className="h-28 w-full shrink-0 rounded-xl border object-cover sm:w-36"
                style={{ borderColor: 'var(--border-subtle)', backgroundColor: 'var(--bg-subtle)' }}
              />
            )}
            <div className="min-w-0 flex-1 space-y-2">
              <div className="flex flex-wrap items-center gap-2">
                <StatusBadge status="neutral" label={postTypeLabel(post.post_type)} />
                {post.metric_status && post.metric_status !== 'ok' && (
                  <StatusBadge status={statusDisplay(post.metric_status).badge} label={statusDisplay(post.metric_status).label} />
                )}
              </div>
              <p className="whitespace-pre-wrap leading-relaxed" style={{ color: 'var(--text-primary)' }}>
                {postCaption(post)}
              </p>
              <p className="font-mono text-[10px]" style={{ color: 'var(--text-muted)' }}>
                ID: {post.meta_post_id}
              </p>
            </div>
          </div>

          {detailQuery.isLoading && (
            <div className="mj-surface-subtle rounded-lg px-3 py-2 text-[11px]" style={{ color: 'var(--text-secondary)' }}>
              Loading full post breakdown...
            </div>
          )}

          {detailQuery.isError && (
            <div
              className="flex flex-wrap items-center justify-between gap-2 rounded-lg border px-3 py-2 text-[11px]"
              style={{
                backgroundColor: 'var(--bg-offwhite)',
                borderColor: 'var(--border-strong)',
                color: 'var(--text-on-offwhite)',
              }}
            >
              <span>{formatApiError(detailQuery.error, 'Could not refresh detailed breakdown; showing list metrics.')}</span>
              <button
                type="button"
                onClick={() => detailQuery.refetch()}
                className="rounded border border-current px-2 py-0.5 font-medium cursor-pointer"
              >
                Retry
              </button>
            </div>
          )}

          {/* Metrics Grid */}
          <div className="grid grid-cols-2 gap-2.5 sm:grid-cols-4">
            {[
              ['reach', post.reach, false],
              ['impressions', post.impressions, false],
              ['reactions', post.reactions, false],
              ['comments', post.comments, false],
              ['shares', post.shares, false],
              ['total_engagement', post.total_engagement, false],
              ['engagement_rate', post.engagement_rate, true],
            ].map(([key, val, isPct]) => (
              <div key={key} className="mj-surface-subtle rounded-lg p-3">
                <p className="text-[10px] font-medium" style={{ color: 'var(--text-muted)' }}>
                  {POST_KPI_LABELS[key] || key}
                </p>
                <p
                  className="mt-1 text-base font-semibold tabular-nums"
                  style={{ color: isAvailable(val) ? 'var(--text-primary)' : 'var(--text-muted)' }}
                >
                  {isAvailable(val) ? (isPct ? formatPercent(val) : formatNumber(val)) : 'N/A'}
                </p>
              </div>
            ))}
          </div>

          {/* Engagement Formula Breakdown */}
          <div className="rounded-xl border p-3.5 space-y-2" style={{ borderColor: 'var(--border-subtle)', backgroundColor: 'var(--bg-subtle)' }}>
            <p className="font-semibold" style={{ color: 'var(--text-primary)' }}>
              Engagement Formula Breakdown
            </p>
            <div className="space-y-1.5 text-[11px]" style={{ color: 'var(--text-secondary)' }}>
              <p>
                <span className="font-medium" style={{ color: 'var(--text-primary)' }}>Total Engagement:</span>{' '}
                {breakdown?.formula_total || 'Reactions + Comments + Shares (requires all three values from Meta)'}
              </p>
              {breakdown?.total_unavailable_reason && (
                <p style={{ color: 'var(--text-muted)' }}>Note: {breakdown.total_unavailable_reason}</p>
              )}
              <p>
                <span className="font-medium" style={{ color: 'var(--text-primary)' }}>Engagement Rate:</span>{' '}
                {breakdown?.formula_rate || '(Total Engagement / Reach) × 100 (only when Reach > 0; never falls back to impressions)'}
              </p>
              {breakdown?.rate_unavailable_reason && (
                <p style={{ color: 'var(--text-muted)' }}>Note: {breakdown.rate_unavailable_reason}</p>
              )}
            </div>
          </div>

          {/* Unavailable Reasons */}
          {unavailableEntries.length > 0 && (
            <div className="rounded-xl border p-3.5 space-y-2" style={{ borderColor: 'var(--border-subtle)' }}>
              <p className="font-semibold" style={{ color: 'var(--text-primary)' }}>
                Unavailable Metrics
              </p>
              <ul className="space-y-1 text-[11px]">
                {unavailableEntries.map(([metric, reason]) => (
                  <li key={metric} className="flex flex-col gap-0.5 sm:flex-row sm:gap-2">
                    <span className="font-mono shrink-0" style={{ color: 'var(--text-primary)' }}>
                      {metric}:
                    </span>
                    <span style={{ color: 'var(--text-muted)' }}>{reason}</span>
                  </li>
                ))}
              </ul>
            </div>
          )}
        </div>
      )}
    </Modal>
  )
}

function PageOverviewSection({ userId, range, customFrom, customTo, customReady, pageId, baseParams }) {
  const queryClient = useQueryClient()
  const [forceSyncing, setForceSyncing] = useState(false)
  const [syncError, setSyncError] = useState('')

  const queryKey = ['customer', userId, 'analytics-pages', range, customFrom, customTo, pageId]
  const pageQuery = useQuery({
    queryKey,
    queryFn: ({ signal }) => analyticsApi.getPageAnalytics(baseParams, { signal }),
    enabled: customReady,
    staleTime: STALE_TIME.DEFAULT,
  })

  async function handleForceRefresh() {
    if (!customReady) return
    setForceSyncing(true)
    setSyncError('')
    try {
      const fresh = await analyticsApi.getPageAnalytics({ ...baseParams, refresh: true })
      queryClient.setQueryData(queryKey, fresh)
    } catch (err) {
      setSyncError(formatApiError(err, 'Unable to refresh Facebook Page insights right now.'))
    } finally {
      setForceSyncing(false)
    }
  }

  if (pageQuery.isLoading && !pageQuery.data) {
    return (
      <div className="space-y-4">
        <CardGridSkeleton count={6} />
        <TableSkeleton rows={5} columns={5} />
      </div>
    )
  }

  if (pageQuery.isError) {
    return (
      <ErrorCard
        title="Unable to load Facebook Page overview"
        message={formatApiError(pageQuery.error, 'Check your connected Facebook Pages and try again.')}
        onRetry={() => pageQuery.refetch()}
        showPagesLink
      />
    )
  }

  const data = pageQuery.data
  if (!data) return null

  const ov = data.overview || {}
  const metrics = ov.metrics || {}
  const comparison = ov.comparison || {}
  const ovReasons = ov.unavailable_reasons || {}
  const pages = data.pages || []
  const dailyTrends = (data.daily_trends || []).map((pt) => ({
    ...pt,
    label: formatShortDate(pt.date),
  }))
  const hasTrendPoints = dailyTrends.some(
    (pt) => isAvailable(pt.views) || isAvailable(pt.reach) || isAvailable(pt.impressions) || isAvailable(pt.engagement),
  )
  const problemPages = pages.filter((p) => p.status && p.status !== 'ok')
  const comparisonChartData = pages
    .filter(
      (p) =>
        isAvailable(p.metrics?.reach) ||
        isAvailable(p.metrics?.impressions) ||
        isAvailable(p.metrics?.views) ||
        isAvailable(p.metrics?.engagement),
    )
    .map((p) => ({
      name: p.page_name.length > 18 ? `${p.page_name.slice(0, 16)}…` : p.page_name,
      reach: p.metrics?.reach ?? null,
      impressions: p.metrics?.impressions ?? null,
      engagement: p.metrics?.engagement ?? null,
    }))

  return (
    <div className="space-y-5">
      <CacheMetaBar
        cache={data.cache}
        fetchedAt={data.fetched_at}
        apiVersion={data.metric_availability?.graph_api_version}
        isRefreshing={forceSyncing || pageQuery.isFetching}
        onForceRefresh={handleForceRefresh}
        disabled={!customReady}
      />

      {syncError && (
        <div
          role="alert"
          className="flex flex-wrap items-center justify-between gap-2 rounded-xl px-4 py-2.5 text-xs font-medium"
          style={{ backgroundColor: 'var(--bg-offwhite)', color: 'var(--text-on-offwhite)' }}
        >
          <span>{syncError}</span>
          <button
            type="button"
            onClick={() => setSyncError('')}
            className="rounded border border-current px-2 py-0.5 text-[11px] cursor-pointer"
          >
            Dismiss
          </button>
        </div>
      )}

      {/* Token / Permission / Connection Alerts */}
      {problemPages.length > 0 && (
        <div
          role="alert"
          className="rounded-xl border p-4 space-y-2.5"
          style={{
            backgroundColor: 'var(--bg-offwhite)',
            borderColor: 'var(--border-strong)',
            color: 'var(--text-on-offwhite)',
          }}
        >
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex items-center gap-2 text-xs font-semibold">
              <AlertTriangle className="h-4 w-4 shrink-0" aria-hidden="true" />
              <span>
                {problemPages.length} Facebook Page{problemPages.length > 1 ? 's require' : ' requires'} attention for complete insights
              </span>
            </div>
            <Link
              to="/facebook-pages"
              className="rounded-lg border border-current px-3 py-1 text-[11px] font-semibold hover:opacity-80"
            >
              Reconnect / Manage Pages
            </Link>
          </div>
          <ul className="space-y-1 text-[11px]">
            {problemPages.map((p) => (
              <li key={p.page_id}>
                <span className="font-semibold">{p.page_name}</span> ({statusDisplay(p.status).label}):{' '}
                {p.error_message || 'Unable to read insights for this Page.'}
              </li>
            ))}
          </ul>
        </div>
      )}

      {pages.length === 0 ? (
        <EmptyState
          icon={Layers}
          title="No connected Facebook Pages"
          description="Connect a Facebook Page in Facebook Pages to view Page reach, impressions, views, and follower trends."
        />
      ) : (
        <>
          {ov.partial_coverage && (
            <div
              className="flex items-center gap-2 rounded-xl border px-3.5 py-2.5 text-xs"
              style={{
                backgroundColor: 'var(--bg-subtle)',
                borderColor: 'var(--border-strong)',
                color: 'var(--text-secondary)',
              }}
            >
              <Info className="h-4 w-4 shrink-0" aria-hidden="true" />
              <span>
                Showing partial coverage across {ov.connected_pages_count ?? 0} of {ov.total_pages_count ?? pages.length} Pages. Metrics are never estimated or replaced with 0.
              </span>
            </div>
          )}

          {/* KPI Cards */}
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-3">
            <PageKpiCard
              metricKey="views"
              value={metrics.views}
              comparison={comparison.views}
              icon={Eye}
              unavailableReason={ovReasons.views}
            />
            <PageKpiCard
              metricKey="reach"
              value={metrics.reach}
              comparison={comparison.reach}
              icon={Activity}
              unavailableReason={ovReasons.reach}
            />
            <PageKpiCard
              metricKey="impressions"
              value={metrics.impressions}
              comparison={comparison.impressions}
              icon={BarChart3}
              unavailableReason={ovReasons.impressions}
            />
            <PageKpiCard
              metricKey="engagement"
              value={metrics.engagement}
              comparison={comparison.engagement}
              icon={Heart}
              unavailableReason={ovReasons.engagement}
            />
            <PageKpiCard
              metricKey="follower_count"
              value={metrics.follower_count}
              icon={UserCheck}
              unavailableReason={ovReasons.follower_count}
              badgeText="Current Total"
            />
            <PageKpiCard
              metricKey="follower_growth"
              value={metrics.follower_growth}
              comparison={comparison.follower_growth}
              icon={UserPlus}
              unavailableReason={ovReasons.follower_growth}
              badgeText="Period Change"
            />
          </div>

          {/* Daily Trend Chart */}
          <section className="mj-surface rounded-xl p-5 space-y-4">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div>
                <h2 className="text-sm font-semibold" style={{ color: 'var(--text-primary)' }}>
                  Daily Page Performance Trend
                </h2>
                <p className="text-xs" style={{ color: 'var(--text-muted)' }}>
                  {data.period?.start_date} to {data.period?.end_date} ({data.timezone || 'Asia/Dhaka'})
                </p>
              </div>
              <div className="flex flex-wrap items-center gap-3 text-[11px]" style={{ color: 'var(--text-secondary)' }}>
                <span className="inline-flex items-center gap-1.5">
                  <span className="inline-block h-2 w-2 rounded-full" style={{ backgroundColor: 'var(--chart-series-1)' }} />
                  Impressions
                </span>
                <span className="inline-flex items-center gap-1.5">
                  <span className="inline-block h-2 w-2 rounded-full" style={{ backgroundColor: 'var(--chart-series-2)' }} />
                  Reach
                </span>
                <span className="inline-flex items-center gap-1.5">
                  <span className="inline-block h-2 w-2 rounded-full" style={{ backgroundColor: 'var(--chart-series-3)' }} />
                  Views
                </span>
                <span className="inline-flex items-center gap-1.5">
                  <span className="inline-block h-0.5 w-3 border-t border-dashed" style={{ borderColor: 'var(--chart-series-1)' }} />
                  Engagement
                </span>
              </div>
            </div>
            {!hasTrendPoints ? (
              <div className="mj-surface-subtle rounded-lg px-4 py-10 text-center text-xs" style={{ color: 'var(--text-muted)' }}>
                No daily Page insight values were returned by Meta for this period.
              </div>
            ) : (
              <div className="h-72 w-full">
                <ResponsiveContainer width="100%" height="100%">
                  <AreaChart data={dailyTrends}>
                    <CartesianGrid strokeDasharray="3 3" stroke="var(--chart-grid)" />
                    <XAxis dataKey="label" tick={{ fill: 'var(--text-muted)', fontSize: 11 }} />
                    <YAxis allowDecimals={false} tick={{ fill: 'var(--text-muted)', fontSize: 11 }} />
                    <RechartsTooltip content={<MonoChartTooltip />} />
                    <Area
                      type="monotone"
                      dataKey="impressions"
                      name="Impressions"
                      stroke="var(--chart-series-1)"
                      fill="var(--chart-series-1)"
                      fillOpacity={0.1}
                      strokeWidth={2}
                      connectNulls={false}
                    />
                    <Area
                      type="monotone"
                      dataKey="reach"
                      name="Daily Accumulated Unique Viewers"
                      stroke="var(--chart-series-2)"
                      fill="var(--chart-series-2)"
                      fillOpacity={0.08}
                      strokeWidth={1.75}
                      connectNulls={false}
                    />
                    <Area
                      type="monotone"
                      dataKey="views"
                      name="Views"
                      stroke="var(--chart-series-3)"
                      fill="transparent"
                      strokeWidth={1.5}
                      connectNulls={false}
                    />
                    <Line
                      type="monotone"
                      dataKey="engagement"
                      name="Engagement"
                      stroke="var(--chart-series-1)"
                      strokeDasharray="4 4"
                      strokeWidth={1.5}
                      dot={false}
                      connectNulls={false}
                    />
                  </AreaChart>
                </ResponsiveContainer>
              </div>
            )}
          </section>

          {/* Page-wise Comparison Chart (when multiple Pages connected) */}
          {pages.length > 1 && comparisonChartData.length > 0 && (
            <section className="mj-surface rounded-xl p-5 space-y-4">
              <div>
                <h2 className="text-sm font-semibold" style={{ color: 'var(--text-primary)' }}>
                  Page-by-Page Comparison
                </h2>
                <p className="text-xs" style={{ color: 'var(--text-muted)' }}>
                  Comparing impressions, reach, and engagement across connected Pages
                </p>
              </div>
              <div className="h-64 w-full">
                <ResponsiveContainer width="100%" height="100%">
                  <BarChart data={comparisonChartData}>
                    <CartesianGrid strokeDasharray="3 3" stroke="var(--chart-grid)" />
                    <XAxis dataKey="name" tick={{ fill: 'var(--text-muted)', fontSize: 11 }} />
                    <YAxis allowDecimals={false} tick={{ fill: 'var(--text-muted)', fontSize: 11 }} />
                    <RechartsTooltip content={<MonoChartTooltip />} />
                    <Bar dataKey="impressions" name="Impressions" fill="var(--chart-series-1)" radius={[4, 4, 0, 0]} />
                    <Bar dataKey="reach" name="Daily Accumulated Unique Viewers" fill="var(--chart-series-2)" radius={[4, 4, 0, 0]} />
                    <Bar dataKey="engagement" name="Engagement" fill="var(--chart-series-3)" radius={[4, 4, 0, 0]} />
                  </BarChart>
                </ResponsiveContainer>
              </div>
            </section>
          )}

          {/* Page-wise Breakdown Table */}
          <section className="mj-surface rounded-xl p-5 space-y-3">
            <div>
              <h2 className="text-sm font-semibold" style={{ color: 'var(--text-primary)' }}>
                Connected Page Breakdown
              </h2>
              <p className="text-xs" style={{ color: 'var(--text-muted)' }}>
                Current Followers reflects lifetime totals; Follower Growth reflects net change in the selected period.
              </p>
            </div>
            <div className="overflow-x-auto">
              <table className="w-full text-left text-xs">
                <thead>
                  <tr
                    className="border-b text-[11px] uppercase"
                    style={{ borderColor: 'var(--border-subtle)', color: 'var(--text-muted)' }}
                  >
                    <th className="whitespace-nowrap py-2 pr-3 font-semibold">Page</th>
                    <th className="whitespace-nowrap py-2 pr-3 font-semibold">Status</th>
                    <th className="whitespace-nowrap py-2 pr-3 text-right font-semibold">Views</th>
                    <th className="whitespace-nowrap py-2 pr-3 text-right font-semibold" title="Sum of daily unique viewers (not deduplicated across multiple days)">Daily Viewers</th>
                    <th className="whitespace-nowrap py-2 pr-3 text-right font-semibold">Impressions</th>
                    <th className="whitespace-nowrap py-2 pr-3 text-right font-semibold">Engagement</th>
                    <th className="whitespace-nowrap py-2 pr-3 text-right font-semibold">Followers</th>
                    <th className="whitespace-nowrap py-2 text-right font-semibold">Growth</th>
                  </tr>
                </thead>
                <tbody className="divide-y" style={{ borderColor: 'var(--border-subtle)' }}>
                  {pages.map((p) => {
                    const st = statusDisplay(p.status)
                    const pm = p.metrics || {}
                    const pr = p.unavailable_reasons || {}
                    return (
                      <tr key={p.page_id}>
                        <td className="py-2.5 pr-3">
                          <div className="flex items-center gap-2">
                            {safeHref(p.picture_url) && (
                              <img
                                src={p.picture_url}
                                alt=""
                                className="h-6 w-6 rounded-full border object-cover"
                                style={{ borderColor: 'var(--border-subtle)' }}
                              />
                            )}
                            <span className="font-medium" style={{ color: 'var(--text-primary)' }}>
                              {p.page_name}
                            </span>
                          </div>
                        </td>
                        <td className="py-2.5 pr-3">
                          <StatusBadge status={st.badge} label={st.label} />
                        </td>
                        <td className="py-2.5 pr-3 text-right">
                          <MetricCell value={pm.views} reason={pr.views} />
                        </td>
                        <td className="py-2.5 pr-3 text-right">
                          <MetricCell value={pm.reach} reason={pr.reach} />
                        </td>
                        <td className="py-2.5 pr-3 text-right">
                          <MetricCell value={pm.impressions} reason={pr.impressions} />
                        </td>
                        <td className="py-2.5 pr-3 text-right">
                          <MetricCell value={pm.engagement} reason={pr.engagement} />
                        </td>
                        <td className="py-2.5 pr-3 text-right">
                          <MetricCell value={pm.follower_count} reason={pr.follower_count} />
                        </td>
                        <td className="py-2.5 text-right">
                          {isAvailable(pm.follower_growth) ? (
                            <span className="tabular-nums">{formatSignedNumber(pm.follower_growth)}</span>
                          ) : (
                            <MetricCell value={null} reason={pr.follower_growth} />
                          )}
                        </td>
                      </tr>
                    )
                  })}
                </tbody>
              </table>
            </div>
          </section>

          <UnavailableReasonsPanel
            reasons={data.unavailable_reasons}
            deprecatedMetrics={data.metric_availability?.deprecated_metrics || []}
          />
        </>
      )}
    </div>
  )
}

function PostPerformanceSection({ userId, range, customFrom, customTo, customReady, pageId, baseParams }) {
  const queryClient = useQueryClient()
  const [searchInput, setSearchInput] = useState('')
  const [debouncedSearch, setDebouncedSearch] = useState('')
  const [sortBy, setSortBy] = useState('published_at')
  const [order, setOrder] = useState('desc')
  const [page, setPage] = useState(1)
  const [selectedPost, setSelectedPost] = useState(null)
  const [forceSyncing, setForceSyncing] = useState(false)
  const [syncError, setSyncError] = useState('')

  const filterKey = `${range}|${customFrom}|${customTo}|${pageId}`
  const [prevFilterKey, setPrevFilterKey] = useState(filterKey)
  if (prevFilterKey !== filterKey) {
    setPrevFilterKey(filterKey)
    if (page !== 1) setPage(1)
  }

  useEffect(() => {
    const timer = window.setTimeout(() => {
      setDebouncedSearch(searchInput.trim())
    }, 280)
    return () => window.clearTimeout(timer)
  }, [searchInput])

  const pageSize = 20
  const postParams = {
    ...baseParams,
    ...(debouncedSearch ? { search: debouncedSearch } : {}),
    sort: sortBy,
    order,
    page,
    page_size: pageSize,
  }

  const postsQueryKey = [
    'customer',
    userId,
    'analytics-posts',
    range,
    customFrom,
    customTo,
    pageId,
    debouncedSearch,
    sortBy,
    order,
    page,
  ]
  const engQueryKey = ['customer', userId, 'analytics-engagement', range, customFrom, customTo, pageId]

  const postsQuery = useQuery({
    queryKey: postsQueryKey,
    queryFn: ({ signal }) => analyticsApi.getPostAnalytics(postParams, { signal }),
    enabled: customReady,
    staleTime: STALE_TIME.DEFAULT,
  })

  const engagementQuery = useQuery({
    queryKey: engQueryKey,
    queryFn: ({ signal }) => analyticsApi.getEngagementAnalytics(baseParams, { signal }),
    enabled: customReady,
    staleTime: STALE_TIME.DEFAULT,
  })

  async function handleForceRefresh() {
    if (!customReady) return
    setForceSyncing(true)
    setSyncError('')
    try {
      const [freshPosts, freshEng] = await Promise.all([
        analyticsApi.getPostAnalytics({ ...postParams, refresh: true }),
        analyticsApi.getEngagementAnalytics({ ...baseParams, refresh: true }),
      ])
      queryClient.setQueryData(postsQueryKey, freshPosts)
      queryClient.setQueryData(engQueryKey, freshEng)
    } catch (err) {
      setSyncError(formatApiError(err, 'Unable to refresh post analytics right now.'))
    } finally {
      setForceSyncing(false)
    }
  }

  function handleSearchChange(val) {
    setSearchInput(val)
    setPage(1)
  }

  function handleSortChange(val) {
    setSortBy(val)
    setPage(1)
  }

  function handleToggleOrder() {
    setOrder((prev) => (prev === 'desc' ? 'asc' : 'desc'))
    setPage(1)
  }

  const postsData = postsQuery.data
  const engData = engagementQuery.data
  const items = postsData?.items || []
  const pagination = postsData?.pagination || { page: 1, total_pages: 1, total: items.length }
  const engSummary = engData?.summary || {}
  const dailyEng = (engData?.daily_engagement || []).map((pt) => ({
    ...pt,
    label: formatShortDate(pt.date),
  }))
  const hasEngPoints = dailyEng.some(
    (pt) => isAvailable(pt.reactions) || isAvailable(pt.comments) || isAvailable(pt.shares) || isAvailable(pt.reach),
  )

  return (
    <div className="space-y-5">
      <CacheMetaBar
        cache={postsData?.cache || engData?.cache}
        fetchedAt={postsData?.fetched_at || engData?.fetched_at}
        apiVersion={postsData?.metric_availability?.graph_api_version || engData?.metric_availability?.graph_api_version}
        isRefreshing={forceSyncing || postsQuery.isFetching}
        onForceRefresh={handleForceRefresh}
        disabled={!customReady}
      />

      {syncError && (
        <div
          role="alert"
          className="flex flex-wrap items-center justify-between gap-2 rounded-xl px-4 py-2.5 text-xs font-medium"
          style={{ backgroundColor: 'var(--bg-offwhite)', color: 'var(--text-on-offwhite)' }}
        >
          <span>{syncError}</span>
          <button
            type="button"
            onClick={() => setSyncError('')}
            className="rounded border border-current px-2 py-0.5 text-[11px] cursor-pointer"
          >
            Dismiss
          </button>
        </div>
      )}

      {/* Daily Engagement Trends Chart */}
      <section className="mj-surface rounded-xl p-5 space-y-4">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div>
            <h2 className="text-sm font-semibold" style={{ color: 'var(--text-primary)' }}>
              Daily Engagement Trends
            </h2>
            <p className="text-xs" style={{ color: 'var(--text-muted)' }}>
              Reactions, comments, shares, and reach per published post date. Rate = (Total Engagement / Reach) × 100.
            </p>
          </div>
          <div className="flex flex-wrap items-center gap-3 text-[11px]" style={{ color: 'var(--text-secondary)' }}>
            <span className="inline-flex items-center gap-1.5">
              <span className="inline-block h-2 w-2 rounded-sm" style={{ backgroundColor: 'var(--chart-series-1)' }} />
              Reactions
            </span>
            <span className="inline-flex items-center gap-1.5">
              <span className="inline-block h-2 w-2 rounded-sm" style={{ backgroundColor: 'var(--chart-series-2)' }} />
              Comments
            </span>
            <span className="inline-flex items-center gap-1.5">
              <span className="inline-block h-2 w-2 rounded-sm" style={{ backgroundColor: 'var(--chart-series-3)' }} />
              Shares
            </span>
            <span className="inline-flex items-center gap-1.5">
              <span className="inline-block h-0.5 w-3 border-t-2" style={{ borderColor: 'var(--chart-series-1)' }} />
              Reach
            </span>
          </div>
        </div>

        {/* Summary Strip */}
        <div className="grid grid-cols-2 gap-2.5 sm:grid-cols-3 lg:grid-cols-6">
          {[
            ['Posts', engSummary.posts_count, false],
            ['Reactions', engSummary.reactions, false],
            ['Comments', engSummary.comments, false],
            ['Shares', engSummary.shares, false],
            ['Reach', engSummary.reach, false],
            ['Eng. Rate', engSummary.engagement_rate, true],
          ].map(([label, val, isPct]) => (
            <div key={label} className="mj-surface-subtle rounded-lg p-2.5">
              <p className="text-[10px]" style={{ color: 'var(--text-muted)' }}>
                {label}
              </p>
              <p
                className="mt-0.5 text-sm font-semibold tabular-nums"
                style={{ color: isAvailable(val) ? 'var(--text-primary)' : 'var(--text-muted)' }}
              >
                {isAvailable(val) ? (isPct ? formatPercent(val) : formatNumber(val)) : 'N/A'}
              </p>
            </div>
          ))}
        </div>

        {engagementQuery.isLoading && !engData ? (
          <div className="h-64 animate-pulse rounded-lg" style={{ backgroundColor: 'var(--bg-subtle)' }} />
        ) : engagementQuery.isError ? (
          <div className="mj-surface-subtle flex flex-wrap items-center justify-between gap-2 rounded-lg p-3 text-xs">
            <span style={{ color: 'var(--text-secondary)' }}>
              {formatApiError(engagementQuery.error, 'Unable to load daily engagement trends.')}
            </span>
            <button
              type="button"
              onClick={() => engagementQuery.refetch()}
              className="mj-btn-secondary rounded-md px-2.5 py-1 text-[11px] font-medium cursor-pointer"
            >
              Retry
            </button>
          </div>
        ) : !hasEngPoints ? (
          <div className="mj-surface-subtle rounded-lg px-4 py-10 text-center text-xs" style={{ color: 'var(--text-muted)' }}>
            No post engagement points recorded for this period.
          </div>
        ) : (
          <div className="h-64 w-full">
            <ResponsiveContainer width="100%" height="100%">
              <ComposedChart data={dailyEng}>
                <CartesianGrid strokeDasharray="3 3" stroke="var(--chart-grid)" />
                <XAxis dataKey="label" tick={{ fill: 'var(--text-muted)', fontSize: 11 }} />
                <YAxis yAxisId="left" allowDecimals={false} tick={{ fill: 'var(--text-muted)', fontSize: 11 }} />
                <YAxis yAxisId="right" orientation="right" allowDecimals={false} tick={{ fill: 'var(--text-muted)', fontSize: 11 }} />
                <RechartsTooltip content={<MonoChartTooltip />} />
                <Bar yAxisId="left" dataKey="reactions" name="Reactions" stackId="eng" fill="var(--chart-series-1)" />
                <Bar yAxisId="left" dataKey="comments" name="Comments" stackId="eng" fill="var(--chart-series-2)" />
                <Bar yAxisId="left" dataKey="shares" name="Shares" stackId="eng" fill="var(--chart-series-3)" radius={[3, 3, 0, 0]} />
                <Line
                  yAxisId="right"
                  type="monotone"
                  dataKey="reach"
                  name="Reach"
                  stroke="var(--chart-series-1)"
                  strokeWidth={2}
                  dot={{ r: 2, fill: 'var(--chart-series-1)' }}
                  connectNulls={false}
                />
              </ComposedChart>
            </ResponsiveContainer>
          </div>
        )}
      </section>

      {/* Post Filter Toolbar */}
      <div className="mj-surface flex flex-col gap-3 rounded-xl p-3.5 sm:flex-row sm:items-center sm:justify-between">
        <SearchInput
          value={searchInput}
          onChange={handleSearchChange}
          placeholder="Search captions, page name, or post ID..."
          ariaLabel="Search posts"
          className="w-full sm:max-w-xs"
        />
        <div className="flex flex-wrap items-center gap-2">
          <FilterDropdown
            value={sortBy}
            onChange={handleSortChange}
            options={SORT_OPTIONS}
            ariaLabel="Sort posts by"
            className="text-xs"
          />
          <button
            type="button"
            onClick={handleToggleOrder}
            className="mj-btn-secondary inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-medium cursor-pointer"
            aria-label={`Sort direction: ${order === 'desc' ? 'descending' : 'ascending'}`}
          >
            <ArrowUpDown className="h-3.5 w-3.5" aria-hidden="true" />
            <span>{order === 'desc' ? 'High to Low' : 'Low to High'}</span>
          </button>
        </div>
      </div>

      {/* Posts List */}
      {postsQuery.isLoading && !postsData ? (
        <TableSkeleton rows={6} columns={8} />
      ) : postsQuery.isError ? (
        <ErrorCard
          title="Unable to load post performance"
          message={formatApiError(postsQuery.error, 'Check your Facebook Page connection and try again.')}
          onRetry={() => postsQuery.refetch()}
          showPagesLink
        />
      ) : items.length === 0 ? (
        <EmptyState
          icon={MessageSquare}
          title={debouncedSearch ? 'No posts match your search' : 'No published posts in this range'}
          description={
            debouncedSearch
              ? `Try clearing "${debouncedSearch}" or expanding the date range.`
              : 'Try selecting a wider date range or verifying that your Facebook Page is connected with pages_read_engagement permission.'
          }
        />
      ) : (
        <section className="mj-surface rounded-xl p-4 sm:p-5 space-y-4">
          {/* Desktop / Tablet Table */}
          <div className="hidden overflow-x-auto md:block">
            <table className="w-full text-left text-xs">
              <thead>
                <tr
                  className="border-b text-[11px] uppercase"
                  style={{ borderColor: 'var(--border-subtle)', color: 'var(--text-muted)' }}
                >
                  <th className="whitespace-nowrap py-2 pr-3 font-semibold">Published</th>
                  <th className="whitespace-nowrap py-2 pr-3 font-semibold">Type</th>
                  <th className="py-2 pr-3 font-semibold">Caption</th>
                  <th className="whitespace-nowrap py-2 pr-3 text-right font-semibold">Reach</th>
                  <th className="whitespace-nowrap py-2 pr-3 text-right font-semibold">Impr. / Views</th>
                  <th className="whitespace-nowrap py-2 pr-3 text-right font-semibold">Reactions</th>
                  <th className="whitespace-nowrap py-2 pr-3 text-right font-semibold">Comments</th>
                  <th className="whitespace-nowrap py-2 pr-3 text-right font-semibold">Shares</th>
                  <th className="whitespace-nowrap py-2 pr-3 text-right font-semibold">Engagement</th>
                  <th className="whitespace-nowrap py-2 text-right font-semibold">Eng. Rate</th>
                </tr>
              </thead>
              <tbody className="divide-y" style={{ borderColor: 'var(--border-subtle)' }}>
                {items.map((post) => {
                  const reasons = post.unavailable_reasons || {}
                  return (
                    <tr
                      key={`${post.page_id}-${post.meta_post_id}`}
                      onClick={() => setSelectedPost(post)}
                      tabIndex={0}
                      onKeyDown={(e) => {
                        if (e.key === 'Enter' || e.key === ' ') {
                          e.preventDefault()
                          setSelectedPost(post)
                        }
                      }}
                      className="cursor-pointer transition-colors hover:bg-[var(--bg-surface-hover)] focus:outline-none focus-visible:ring-1 focus-visible:ring-[var(--focus-ring)]"
                    >
                      <td className="whitespace-nowrap py-2.5 pr-3 tabular-nums" style={{ color: 'var(--text-secondary)' }}>
                        <div>{post.published_date || 'N/A'}</div>
                        <div className="text-[10px]" style={{ color: 'var(--text-muted)' }}>
                          {post.page_name}
                        </div>
                      </td>
                      <td className="whitespace-nowrap py-2.5 pr-3">
                        <StatusBadge status="neutral" label={postTypeLabel(post.post_type)} />
                      </td>
                      <td className="max-w-[260px] py-2.5 pr-3">
                        <div className="flex items-center gap-2">
                          {safeHref(post.thumbnail_url) && (
                            <img
                              src={post.thumbnail_url}
                              alt=""
                              className="h-8 w-8 shrink-0 rounded border object-cover"
                              style={{ borderColor: 'var(--border-subtle)' }}
                            />
                          )}
                          <span className="truncate font-medium" style={{ color: 'var(--text-primary)' }}>
                            {postCaption(post)}
                          </span>
                        </div>
                      </td>
                      <td className="whitespace-nowrap py-2.5 pr-3 text-right">
                        <MetricCell value={post.reach} reason={reasons.reach} />
                      </td>
                      <td className="whitespace-nowrap py-2.5 pr-3 text-right">
                        <MetricCell value={post.impressions} reason={reasons.impressions} />
                      </td>
                      <td className="whitespace-nowrap py-2.5 pr-3 text-right">
                        <MetricCell value={post.reactions} reason={reasons.reactions} />
                      </td>
                      <td className="whitespace-nowrap py-2.5 pr-3 text-right">
                        <MetricCell value={post.comments} reason={reasons.comments} />
                      </td>
                      <td className="whitespace-nowrap py-2.5 pr-3 text-right">
                        <MetricCell value={post.shares} reason={reasons.shares} />
                      </td>
                      <td className="whitespace-nowrap py-2.5 pr-3 text-right font-medium">
                        <MetricCell value={post.total_engagement} reason={reasons.total_engagement} />
                      </td>
                      <td className="whitespace-nowrap py-2.5 text-right font-medium">
                        <MetricCell value={post.engagement_rate} isPercent reason={reasons.engagement_rate} />
                      </td>
                    </tr>
                  )
                })}
              </tbody>
            </table>
          </div>

          {/* Mobile Card List */}
          <div className="space-y-3 md:hidden">
            {items.map((post) => {
              const reasons = post.unavailable_reasons || {}
              return (
                <button
                  key={`${post.page_id}-${post.meta_post_id}`}
                  type="button"
                  onClick={() => setSelectedPost(post)}
                  className="mj-surface-subtle w-full rounded-xl p-3.5 text-left space-y-2.5 cursor-pointer"
                >
                  <div className="flex items-start justify-between gap-2">
                    <div className="min-w-0">
                      <p className="text-[11px] font-medium" style={{ color: 'var(--text-muted)' }}>
                        {post.page_name} · {post.published_date || 'N/A'}
                      </p>
                      <p className="mt-0.5 line-clamp-2 text-xs font-medium" style={{ color: 'var(--text-primary)' }}>
                        {postCaption(post)}
                      </p>
                    </div>
                    <StatusBadge status="neutral" label={postTypeLabel(post.post_type)} />
                  </div>
                  <div className="grid grid-cols-3 gap-2 text-[11px]">
                    <div>
                      <span style={{ color: 'var(--text-muted)' }}>Reach </span>
                      <MetricCell value={post.reach} reason={reasons.reach} />
                    </div>
                    <div>
                      <span style={{ color: 'var(--text-muted)' }}>Eng. </span>
                      <MetricCell value={post.total_engagement} reason={reasons.total_engagement} />
                    </div>
                    <div>
                      <span style={{ color: 'var(--text-muted)' }}>Rate </span>
                      <MetricCell value={post.engagement_rate} isPercent reason={reasons.engagement_rate} />
                    </div>
                    <div>
                      <span style={{ color: 'var(--text-muted)' }}>React </span>
                      <MetricCell value={post.reactions} reason={reasons.reactions} />
                    </div>
                    <div>
                      <span style={{ color: 'var(--text-muted)' }}>Cmt </span>
                      <MetricCell value={post.comments} reason={reasons.comments} />
                    </div>
                    <div>
                      <span style={{ color: 'var(--text-muted)' }}>Share </span>
                      <MetricCell value={post.shares} reason={reasons.shares} />
                    </div>
                  </div>
                </button>
              )
            })}
          </div>

          <div className="pt-1">
            <Pagination
              page={pagination.page || page}
              totalPages={pagination.total_pages || 1}
              total={pagination.total ?? items.length}
              onPageChange={setPage}
            />
          </div>
        </section>
      )}

      <UnavailableReasonsPanel
        reasons={postsData?.unavailable_reasons}
        deprecatedMetrics={postsData?.metric_availability?.deprecated_metrics || []}
      />

      <PostDetailModal
        selectedPost={selectedPost}
        range={range}
        customFrom={customFrom}
        customTo={customTo}
        customReady={customReady}
        userId={userId}
        onClose={() => setSelectedPost(null)}
      />
    </div>
  )
}

function TopPostsSection({ userId, range, customFrom, customTo, customReady, pageId, baseParams }) {
  const queryClient = useQueryClient()
  const [metric, setMetric] = useState('reach')
  const [selectedPost, setSelectedPost] = useState(null)
  const [forceSyncing, setForceSyncing] = useState(false)
  const [syncError, setSyncError] = useState('')

  const topParams = { ...baseParams, metric, limit: 10 }
  const queryKey = ['customer', userId, 'analytics-top-posts', range, customFrom, customTo, pageId, metric]

  const topQuery = useQuery({
    queryKey,
    queryFn: ({ signal }) => analyticsApi.getTopPosts(topParams, { signal }),
    enabled: customReady,
    staleTime: STALE_TIME.DEFAULT,
  })

  async function handleForceRefresh() {
    if (!customReady) return
    setForceSyncing(true)
    setSyncError('')
    try {
      const fresh = await analyticsApi.getTopPosts({ ...topParams, refresh: true })
      queryClient.setQueryData(queryKey, fresh)
    } catch (err) {
      setSyncError(formatApiError(err, 'Unable to refresh top posts right now.'))
    } finally {
      setForceSyncing(false)
    }
  }

  const data = topQuery.data
  const items = data?.items || []
  const excludedCount = data?.excluded_counts?.[metric] ?? 0
  const evaluatedCount = data?.total_posts_evaluated ?? 0
  const activeMetricLabel = TOP_METRICS.find((m) => m.id === metric)?.label || metric

  return (
    <div className="space-y-5">
      <CacheMetaBar
        cache={data?.cache}
        fetchedAt={data?.fetched_at}
        apiVersion={data?.metric_availability?.graph_api_version}
        isRefreshing={forceSyncing || topQuery.isFetching}
        onForceRefresh={handleForceRefresh}
        disabled={!customReady}
      />

      {syncError && (
        <div
          role="alert"
          className="flex flex-wrap items-center justify-between gap-2 rounded-xl px-4 py-2.5 text-xs font-medium"
          style={{ backgroundColor: 'var(--bg-offwhite)', color: 'var(--text-on-offwhite)' }}
        >
          <span>{syncError}</span>
          <button
            type="button"
            onClick={() => setSyncError('')}
            className="rounded border border-current px-2 py-0.5 text-[11px] cursor-pointer"
          >
            Dismiss
          </button>
        </div>
      )}

      {/* Metric Selector */}
      <div className="mj-surface flex flex-col gap-3 rounded-xl p-3.5 sm:flex-row sm:items-center sm:justify-between">
        <div className="flex flex-wrap items-center gap-1.5" role="group" aria-label="Rank posts by metric">
          {TOP_METRICS.map((opt) => (
            <button
              key={opt.id}
              type="button"
              aria-pressed={metric === opt.id}
              onClick={() => setMetric(opt.id)}
              className={`rounded-lg px-3 py-1.5 text-xs font-medium cursor-pointer ${
                metric === opt.id ? 'mj-btn-primary' : 'mj-btn-secondary'
              }`}
            >
              {opt.label}
            </button>
          ))}
        </div>
        {data && (
          <p className="text-[11px] tabular-nums" style={{ color: 'var(--text-muted)' }}>
            {evaluatedCount} posts evaluated
            {excludedCount > 0 ? ` · ${excludedCount} excluded (unavailable ${activeMetricLabel})` : ''}
          </p>
        )}
      </div>

      {topQuery.isLoading && !data ? (
        <TableSkeleton rows={5} columns={5} />
      ) : topQuery.isError ? (
        <ErrorCard
          title="Unable to load top performing posts"
          message={formatApiError(topQuery.error, 'Check your Facebook Page connection and try again.')}
          onRetry={() => topQuery.refetch()}
          showPagesLink
        />
      ) : items.length === 0 ? (
        <EmptyState
          icon={Trophy}
          title={`No posts have ${activeMetricLabel} data in this range`}
          description={
            excludedCount > 0
              ? `${excludedCount} post(s) were evaluated, but Meta did not return ${activeMetricLabel} for them. Unavailable metrics are never ranked as 0.`
              : 'Try expanding the date range or selecting a different metric.'
          }
        />
      ) : (
        <div className="space-y-3">
          {items.map((post, idx) => {
            const metricVal = post[metric]
            const isPct = metric === 'engagement_rate'
            const thumb = safeHref(post.thumbnail_url)
            return (
              <button
                key={`${post.page_id}-${post.meta_post_id}`}
                type="button"
                onClick={() => setSelectedPost(post)}
                className="mj-surface flex w-full flex-col gap-3 rounded-xl p-4 text-left transition-colors hover:bg-[var(--bg-surface-hover)] sm:flex-row sm:items-center sm:justify-between cursor-pointer"
              >
                <div className="flex min-w-0 flex-1 items-start gap-3">
                  <span
                    className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg border text-xs font-bold tabular-nums"
                    style={
                      idx === 0
                        ? {
                            backgroundColor: 'var(--bg-inverse)',
                            borderColor: 'var(--bg-inverse)',
                            color: 'var(--text-inverse)',
                          }
                        : {
                            backgroundColor: 'var(--bg-subtle)',
                            borderColor: 'var(--border-subtle)',
                            color: 'var(--text-primary)',
                          }
                    }
                  >
                    #{idx + 1}
                  </span>
                  {thumb && (
                    <img
                      src={thumb}
                      alt=""
                      className="h-12 w-12 shrink-0 rounded-lg border object-cover"
                      style={{ borderColor: 'var(--border-subtle)' }}
                    />
                  )}
                  <div className="min-w-0 flex-1 space-y-1">
                    <div className="flex flex-wrap items-center gap-1.5">
                      <span className="text-[11px] font-medium" style={{ color: 'var(--text-secondary)' }}>
                        {post.page_name}
                      </span>
                      <span className="text-[10px]" style={{ color: 'var(--text-muted)' }}>
                        · {post.published_date || 'N/A'}
                      </span>
                      <StatusBadge status="neutral" label={postTypeLabel(post.post_type)} />
                    </div>
                    <p className="line-clamp-2 text-xs font-medium" style={{ color: 'var(--text-primary)' }}>
                      {postCaption(post)}
                    </p>
                    <div className="flex flex-wrap items-center gap-3 text-[11px]" style={{ color: 'var(--text-muted)' }}>
                      <span className="inline-flex items-center gap-1">
                        <Activity className="h-3 w-3" aria-hidden="true" />
                        <MetricCell value={post.reach} reason={post.unavailable_reasons?.reach} />
                      </span>
                      <span className="inline-flex items-center gap-1">
                        <Heart className="h-3 w-3" aria-hidden="true" />
                        <MetricCell value={post.reactions} reason={post.unavailable_reasons?.reactions} />
                      </span>
                      <span className="inline-flex items-center gap-1">
                        <MessageSquare className="h-3 w-3" aria-hidden="true" />
                        <MetricCell value={post.comments} reason={post.unavailable_reasons?.comments} />
                      </span>
                      <span className="inline-flex items-center gap-1">
                        <Share2 className="h-3 w-3" aria-hidden="true" />
                        <MetricCell value={post.shares} reason={post.unavailable_reasons?.shares} />
                      </span>
                    </div>
                  </div>
                </div>

                <div className="flex shrink-0 flex-row items-baseline justify-between gap-2 border-t pt-2 sm:flex-col sm:items-end sm:border-t-0 sm:pt-0" style={{ borderColor: 'var(--border-subtle)' }}>
                  <span className="text-[10px] font-medium uppercase" style={{ color: 'var(--text-muted)' }}>
                    {activeMetricLabel}
                  </span>
                  <span className="inline-flex items-center gap-1 text-xl font-semibold tabular-nums" style={{ color: 'var(--text-primary)' }}>
                    {idx === 0 && <TrendingUp className="h-4 w-4" aria-hidden="true" />}
                    {isAvailable(metricVal) ? (isPct ? formatPercent(metricVal) : formatNumber(metricVal)) : 'N/A'}
                  </span>
                </div>
              </button>
            )
          })}
        </div>
      )}

      <PostDetailModal
        selectedPost={selectedPost}
        range={range}
        customFrom={customFrom}
        customTo={customTo}
        customReady={customReady}
        userId={userId}
        onClose={() => setSelectedPost(null)}
      />
    </div>
  )
}

export default function PagePostAnalyticsPanel({
  section,
  userId,
  range,
  customFrom,
  customTo,
  customReady,
  pageId,
}) {
  if (!customReady) {
    return (
      <div
        role={customFrom && customTo && customFrom > customTo ? 'alert' : 'status'}
        className="rounded-xl border px-4 py-3 text-xs"
        style={
          customFrom && customTo && customFrom > customTo
            ? {
                backgroundColor: 'var(--bg-offwhite)',
                borderColor: 'var(--border-strong)',
                color: 'var(--text-on-offwhite)',
              }
            : {
                backgroundColor: 'var(--bg-subtle)',
                borderColor: 'var(--border-subtle)',
                color: 'var(--text-secondary)',
              }
        }
      >
        {customFrom && customTo && customFrom > customTo
          ? 'Start date must be on or before the end date.'
          : 'Choose both a start date and an end date to load Facebook Page & post analytics.'}
      </div>
    )
  }

  const baseParams = {
    range,
    ...(range === 'custom' && customFrom ? { date_from: customFrom } : {}),
    ...(range === 'custom' && customTo ? { date_to: customTo } : {}),
    ...(pageId !== 'all' ? { page_id: pageId } : {}),
  }

  if (section === 'pages') {
    return (
      <PageOverviewSection
        userId={userId}
        range={range}
        customFrom={customFrom}
        customTo={customTo}
        customReady={customReady}
        pageId={pageId}
        baseParams={baseParams}
      />
    )
  }

  if (section === 'posts') {
    return (
      <PostPerformanceSection
        userId={userId}
        range={range}
        customFrom={customFrom}
        customTo={customTo}
        customReady={customReady}
        pageId={pageId}
        baseParams={baseParams}
      />
    )
  }

  if (section === 'top') {
    return (
      <TopPostsSection
        userId={userId}
        range={range}
        customFrom={customFrom}
        customTo={customTo}
        customReady={customReady}
        pageId={pageId}
        baseParams={baseParams}
      />
    )
  }

  return null
}
