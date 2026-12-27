import { useState } from 'react'
import { Link } from 'react-router-dom'
import { keepPreviousData, useQuery } from '@tanstack/react-query'
import { motion } from 'motion/react'
import {
  Area,
  AreaChart,
  Bar,
  BarChart,
  CartesianGrid,
  ResponsiveContainer,
  Tooltip as RechartsTooltip,
  XAxis,
  YAxis,
} from 'recharts'
import {
  Activity,
  AlertTriangle,
  ArrowUpRight,
  CheckCircle2,
  Clock,
  CreditCard,
  Inbox,
  Megaphone,
  MessageSquare,
  RefreshCw,
  Share2,
  Sliders,
  TrendingUp,
  WifiOff,
  Zap,
} from 'lucide-react'
import EmptyState from '../components/EmptyState'
import StatCard from '../components/StatCard'
import StatusBadge from '../components/StatusBadge'
import { TableSkeleton } from '../components/TableSkeleton'
import UsageMeter from '../components/UsageMeter'
import { useAuth } from '../hooks/useAuth'
import { STALE_TIME } from '../lib/queryClient'
import apiClient from '../services/api'
import { automationApi } from '../services/automationApi'
import { billingApi } from '../services/billingApi'
import { TRANSITION_FAST, fadeUpItem, staggerContainer } from '../utils/motion'

const RANGE_OPTIONS = [
  { key: 'today', label: 'Today' },
  { key: '7d', label: 'Last 7 days' },
  { key: '30d', label: 'Last 30 days' },
  { key: 'all', label: 'All time' },
]

function MonoTooltip({ active, payload, label }) {
  if (!active || !payload || payload.length === 0) return null
  return (
    <div
      className="rounded-lg px-3 py-2 text-xs"
      style={{
        backgroundColor: 'var(--bg-offwhite)',
        color: 'var(--text-on-offwhite)',
        boxShadow: 'var(--shadow-elevated)',
      }}
    >
      <p className="font-semibold">{label}</p>
      {payload.map((entry) => (
        <p key={entry.dataKey} className="mt-0.5 opacity-85">
          {entry.name}: {entry.value}
        </p>
      ))}
    </div>
  )
}

function formatTime(iso) {
  if (!iso) return '—'
  const dt = new Date(iso)
  if (Number.isNaN(dt.getTime())) return '—'
  return dt.toLocaleString(undefined, {
    month: 'short',
    day: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
  })
}

function formatDate(iso) {
  if (!iso) return '—'
  const dt = new Date(iso)
  if (Number.isNaN(dt.getTime())) return '—'
  return dt.toLocaleDateString(undefined, {
    year: 'numeric',
    month: 'short',
    day: 'numeric',
  })
}

function subBadgeType(status) {
  if (status === 'active' || status === 'approved') return 'connected'
  if (status === 'pending' || status === 'free_fallback') return 'pending'
  if (
    status === 'rejected' ||
    status === 'expired' ||
    status === 'cancelled' ||
    status === 'suspended'
  )
    return 'failed'
  return 'neutral'
}

export default function DashboardPage() {
  const { user, appUser, isAuthenticated } = useAuth()
  const [range, setRange] = useState('7d')
  const [selectedPageId, setSelectedPageId] = useState('all')

  const dashboardParams = {
    range,
    ...(selectedPageId !== 'all' ? { page_id: selectedPageId } : {}),
  }

  const dashboardQuery = useQuery({
    queryKey: ['customer', user?.id, 'dashboard', dashboardParams],
    queryFn: ({ signal }) => automationApi.getDashboard(dashboardParams, { signal }),
    enabled: isAuthenticated,
    staleTime: STALE_TIME.REALTIME,
    refetchInterval: 15_000,
    refetchIntervalInBackground: false,
    refetchOnReconnect: true,
    placeholderData: keepPreviousData,
  })

  const announcementsQuery = useQuery({
    queryKey: ['customer', user?.id, 'announcements'],
    queryFn: ({ signal }) =>
      apiClient.get('/api/v1/announcements', { signal }).then((r) => r.data?.items || []),
    enabled: isAuthenticated,
    staleTime: STALE_TIME.SETTINGS,
  })

  const subscriptionQuery = useQuery({
    queryKey: ['customer', user?.id, 'billing-subscription'],
    queryFn: ({ signal }) => billingApi.getSubscription({ signal }),
    enabled: isAuthenticated,
    staleTime: STALE_TIME.REALTIME,
    refetchInterval: 15_000,
    refetchOnWindowFocus: true,
  })

  const usageQuery = useQuery({
    queryKey: ['customer', user?.id, 'billing-usage'],
    queryFn: ({ signal }) => billingApi.getUsage({ signal }),
    enabled: isAuthenticated,
    staleTime: 5_000,
    refetchInterval: 10_000,
    refetchOnWindowFocus: true,
  })

  const displayName =
    appUser?.full_name ||
    user?.user_metadata?.full_name ||
    user?.email?.split('@')[0] ||
    'Workspace'

  const data = dashboardQuery.data
  const metrics = data?.metrics || {
    connected_pages: 0,
    total_comments: 0,
    successful_replies: 0,
    failed_replies: 0,
    pending_comments: 0,
    skipped_comments: 0,
    active_automations: 0,
    messenger_messages: 0,
    reply_success_rate: 0,
    reply_attempts: 0,
  }
  const pages = data?.pages || []
  const commentsOverTime = data?.charts?.comments_over_time || []
  const replyOutcomes = (data?.charts?.reply_outcomes || []).filter((item) => item.value > 0)
  const pageVolume = data?.charts?.page_volume || []
  const recentActivity = data?.recent_activity || []
  const announcements = announcementsQuery.data || []
  const subData = subscriptionQuery.data
  const activePlan = subData?.plan || usageQuery.data?.plan || null
  const usageMetrics = usageQuery.data?.metrics || []

  const isOffline = dashboardQuery.isError
  const metricsUnavailable = dashboardQuery.isError && !data
  const dashboardErrorDetail =
    typeof dashboardQuery.error?.response?.data?.detail === 'string'
      ? dashboardQuery.error.response.data.detail
      : null
  const isSyncing =
    dashboardQuery.isFetching || subscriptionQuery.isFetching || usageQuery.isFetching
  const lastUpdated = data?.updated_at
    ? new Date(data.updated_at).toLocaleTimeString(undefined, {
        hour: '2-digit',
        minute: '2-digit',
        second: '2-digit',
      })
    : null

  const hasAnyData =
    metrics.connected_pages > 0 || metrics.total_comments > 0 || recentActivity.length > 0

  return (
    <motion.div
      variants={staggerContainer}
      initial="initial"
      animate="animate"
      className="space-y-5"
    >
      {/* Header + Live Status + Filters */}
      <motion.div
        variants={fadeUpItem}
        className="flex flex-col gap-3 lg:flex-row lg:items-center lg:justify-between"
      >
        <div>
          <div className="flex flex-wrap items-center gap-2.5">
            <h1
              className="text-xl font-semibold tracking-tight"
              style={{ color: 'var(--text-primary)' }}
            >
              Overview
            </h1>
            <span
              className="inline-flex items-center gap-1.5 rounded-full border px-2.5 py-0.5 text-[11px] font-medium"
              style={{
                backgroundColor: isOffline ? 'var(--bg-offwhite)' : 'var(--bg-subtle)',
                borderColor: 'var(--border-subtle)',
                color: isOffline ? 'var(--text-on-offwhite)' : 'var(--text-secondary)',
              }}
            >
              {isOffline ? (
                <>
                  <WifiOff className="h-3 w-3" />
                  <span>Reconnecting</span>
                </>
              ) : (
                <>
                  <span
                    className={`h-1.5 w-1.5 rounded-full ${isSyncing ? 'animate-pulse' : ''}`}
                    style={{ backgroundColor: 'var(--text-primary)' }}
                  />
                  <span>{isSyncing ? 'Syncing...' : 'Live · Auto-sync'}</span>
                </>
              )}
            </span>
          </div>
          <p className="mt-1 text-xs" style={{ color: 'var(--text-secondary)' }}>
            Welcome back, {displayName}.
            {lastUpdated ? ` Last updated ${lastUpdated}` : ''}
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <div
            className="flex items-center rounded-lg border p-0.5"
            style={{
              backgroundColor: 'var(--bg-subtle)',
              borderColor: 'var(--border-subtle)',
            }}
          >
            {RANGE_OPTIONS.map((opt) => (
              <button
                key={opt.key}
                type="button"
                onClick={() => setRange(opt.key)}
                className="rounded-md px-2.5 py-1 text-xs font-medium transition-colors cursor-pointer"
                style={{
                  backgroundColor: range === opt.key ? 'var(--bg-inverse)' : 'transparent',
                  color: range === opt.key ? 'var(--text-inverse)' : 'var(--text-secondary)',
                }}
              >
                {opt.label}
              </button>
            ))}
          </div>

          <select
            value={selectedPageId}
            onChange={(e) => setSelectedPageId(e.target.value)}
            aria-label="Select Facebook Page"
            className="mj-input rounded-lg px-3 py-1.5 text-xs font-medium"
          >
            <option value="all">All Facebook Pages</option>
            {pages.map((page) => (
              <option key={page.id} value={page.id}>
                {page.name}
              </option>
            ))}
          </select>

          <button
            type="button"
            disabled={isSyncing}
            onClick={() => {
              dashboardQuery.refetch()
              subscriptionQuery.refetch()
              usageQuery.refetch()
            }}
            aria-label="Refresh dashboard"
            className="mj-btn-secondary inline-flex items-center gap-1.5 rounded-lg px-2.5 py-1.5 text-xs font-medium cursor-pointer disabled:opacity-60"
          >
            <RefreshCw className={`h-3.5 w-3.5 ${isSyncing ? 'animate-spin' : ''}`} />
            <span className="hidden sm:inline">Refresh</span>
          </button>
        </div>
      </motion.div>

      {/* Published Platform Announcements */}
      {announcements.length > 0 && (
        <motion.div variants={fadeUpItem} className="space-y-2">
          {announcements.map((ann) => (
            <div
              key={ann.id}
              className="mj-surface flex items-start gap-3 rounded-xl px-4 py-3 text-xs"
            >
              <Megaphone className="mt-0.5 h-4 w-4 shrink-0" style={{ color: 'var(--text-primary)' }} />
              <div>
                <p className="font-semibold" style={{ color: 'var(--text-primary)' }}>
                  {ann.title}
                </p>
                <p className="mt-0.5" style={{ color: 'var(--text-secondary)' }}>
                  {ann.body}
                </p>
              </div>
            </div>
          ))}
        </motion.div>
      )}

      {/* Error Banner */}
      {isOffline && (
        <div
          className="flex items-center justify-between gap-3 rounded-xl px-4 py-3 text-xs font-medium"
          style={{
            backgroundColor: 'var(--bg-offwhite)',
            color: 'var(--text-on-offwhite)',
          }}
        >
          <div className="flex items-center gap-2">
            <AlertTriangle className="h-4 w-4 shrink-0" />
            <span>
              {dashboardErrorDetail || 'Unable to refresh live dashboard metrics right now.'}
            </span>
          </div>
          <button
            type="button"
            onClick={() => dashboardQuery.refetch()}
            className="rounded border border-current px-2.5 py-0.5 text-[11px] cursor-pointer"
          >
            Retry
          </button>
        </div>
      )}

      {dashboardQuery.isLoading && !data ? (
        <TableSkeleton rows={5} columns={4} />
      ) : (
        <>
          {/* Current Subscription Snapshot & 6 Live Usage Meters */}
          <motion.section
            variants={fadeUpItem}
            aria-label="Current subscription snapshot"
            className="mj-surface rounded-xl p-4 sm:p-5"
          >
            <div className="grid grid-cols-1 gap-5 lg:grid-cols-12">
              <div className="flex flex-col justify-between gap-4 lg:col-span-4">
                <div className="space-y-2.5">
                  <div className="flex items-center justify-between gap-2">
                    <span
                      className="inline-flex items-center gap-1.5 text-xs font-medium"
                      style={{ color: 'var(--text-muted)' }}
                    >
                      <CreditCard className="h-3.5 w-3.5" aria-hidden="true" />
                      <span>Current Subscription</span>
                    </span>
                    <StatusBadge
                      status={
                        subscriptionQuery.isError && !subData
                          ? 'failed'
                          : subBadgeType(subData?.status)
                      }
                      label={
                        subscriptionQuery.isError && !subData
                          ? 'Unavailable'
                          : subData?.has_subscription
                            ? subData.status
                            : activePlan?.slug === 'free'
                              ? 'Free tier'
                              : 'Active'
                      }
                    />
                  </div>
                  {subscriptionQuery.isError && !subData ? (
                    <div className="flex items-center justify-between gap-2 rounded-lg border px-3 py-2 text-xs" style={{ borderColor: 'var(--border-strong)', color: 'var(--text-primary)' }} role="alert">
                      <span>Unable to load subscription details.</span>
                      <button
                        type="button"
                        onClick={() => subscriptionQuery.refetch()}
                        className="rounded border border-current px-2 py-0.5 text-[11px] cursor-pointer"
                      >
                        Retry
                      </button>
                    </div>
                  ) : (
                    <div>
                      <h2
                        className="text-xl font-semibold tracking-tight"
                        style={{ color: 'var(--text-primary)' }}
                      >
                        {activePlan?.name || (subscriptionQuery.isLoading ? 'Loading...' : '—')}
                      </h2>
                      <p
                        className="mt-0.5 text-xs tabular-nums"
                        style={{ color: 'var(--text-secondary)' }}
                      >
                        {activePlan
                          ? `৳${Number(activePlan.monthly_price ?? 0).toLocaleString('en-US')} / month`
                          : '—'}
                        {subData?.expires_at ? ` · Expires ${formatDate(subData.expires_at)}` : ''}
                        {subData?.remaining_days !== null && subData?.remaining_days !== undefined
                          ? ` (${subData.remaining_days}d left)`
                          : ''}
                      </p>
                    </div>
                  )}
                </div>

                <div className="flex flex-wrap items-center gap-2">
                  <Link
                    to="/billing#available-plans"
                    className="mj-btn-primary inline-flex items-center gap-1.5 rounded-lg px-3.5 py-2 text-xs font-medium"
                  >
                    <span>Upgrade Plan</span>
                    <ArrowUpRight className="h-3.5 w-3.5" aria-hidden="true" />
                  </Link>
                  <Link
                    to="/billing"
                    className="mj-btn-secondary inline-flex items-center gap-1.5 rounded-lg px-3 py-2 text-xs font-medium"
                  >
                    <span>Billing</span>
                  </Link>
                </div>
              </div>

              <div className="space-y-3 lg:col-span-8">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <h3 className="text-xs font-semibold" style={{ color: 'var(--text-primary)' }}>
                    Plan Usage &amp; Quotas
                  </h3>
                  <span className="text-[11px]" style={{ color: 'var(--text-muted)' }}>
                    {usageQuery.data?.timezone || 'Asia/Dhaka'}
                    {usageQuery.data?.usage_date ? ` · ${usageQuery.data.usage_date}` : ''}
                  </span>
                </div>

                {usageQuery.isLoading && !usageQuery.data ? (
                  <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                    {Array.from({ length: 6 }).map((_, i) => (
                      <div
                        key={i}
                        className="h-9 animate-pulse rounded-lg"
                        style={{ backgroundColor: 'var(--bg-subtle)' }}
                      />
                    ))}
                  </div>
                ) : usageQuery.isError ? (
                  <div
                    className="flex items-center justify-between gap-2 rounded-lg border px-3 py-2 text-xs"
                    style={{
                      backgroundColor: 'var(--bg-offwhite)',
                      borderColor: 'var(--border-strong)',
                      color: 'var(--text-on-offwhite)',
                    }}
                    role="alert"
                  >
                    <span>Unable to load subscription usage quotas.</span>
                    <button
                      type="button"
                      onClick={() => usageQuery.refetch()}
                      className="rounded border border-current px-2 py-0.5 text-[11px] cursor-pointer"
                    >
                      Retry
                    </button>
                  </div>
                ) : usageMetrics.length === 0 ? (
                  <p className="text-xs" style={{ color: 'var(--text-muted)' }}>
                    Usage meters will appear once your plan quotas are loaded.
                  </p>
                ) : (
                  <div className="grid grid-cols-1 gap-x-5 gap-y-3 sm:grid-cols-2">
                    {usageMetrics.slice(0, 6).map((m) => (
                      <UsageMeter
                        key={m.metric}
                        label={m.label}
                        period={m.period}
                        used={m.used}
                        limit={m.limit}
                        unlimited={m.unlimited}
                        notIncluded={m.not_included}
                        resetAt={m.reset_at || (m.period === 'daily' ? usageQuery.data?.reset_at : null)}
                      />
                    ))}
                  </div>
                )}
              </div>
            </div>
          </motion.section>

          {/* 8 Real Overview Metric Cards */}
          <motion.div
            variants={staggerContainer}
            className="grid grid-cols-2 gap-3 lg:grid-cols-4"
          >
            <StatCard
              label="Connected Pages"
              value={metricsUnavailable ? '—' : metrics.connected_pages}
              helper={metricsUnavailable ? 'Unavailable' : 'Active verified connections'}
              icon={Share2}
            />
            <StatCard
              label="Comments Received"
              value={metricsUnavailable ? '—' : metrics.total_comments}
              helper={metricsUnavailable ? 'Unavailable' : 'Unique Facebook comments'}
              icon={MessageSquare}
            />
            <StatCard
              label="Successful Replies"
              value={metricsUnavailable ? '—' : metrics.successful_replies}
              helper={metricsUnavailable ? 'Unavailable' : 'Confirmed by Meta'}
              icon={CheckCircle2}
            />
            <StatCard
              label="Failed Replies"
              value={metricsUnavailable ? '—' : metrics.failed_replies}
              helper={metricsUnavailable ? 'Unavailable' : 'Comments needing review'}
              icon={AlertTriangle}
            />
            <StatCard
              label="Pending Comments"
              value={metricsUnavailable ? '—' : metrics.pending_comments}
              helper={metricsUnavailable ? 'Unavailable' : 'Awaiting processing'}
              icon={Clock}
            />
            <StatCard
              label="Active Automations"
              value={metricsUnavailable ? '—' : metrics.active_automations}
              helper={metricsUnavailable ? 'Unavailable' : 'Ready & enabled Pages'}
              icon={Zap}
            />
            <StatCard
              label="Messenger Messages"
              value={metricsUnavailable ? '—' : metrics.messenger_messages}
              helper={
                metricsUnavailable
                  ? 'Unavailable'
                  : data?.messenger_connected
                    ? 'Incoming messages'
                    : 'Not yet connected'
              }
              icon={Inbox}
            />
            <StatCard
              label="Reply Success Rate"
              value={metricsUnavailable ? '—' : `${metrics.reply_success_rate}%`}
              helper={
                metricsUnavailable
                  ? 'Unavailable'
                  : metrics.reply_attempts > 0
                    ? `${metrics.successful_replies}/${metrics.reply_attempts} attempts`
                    : 'No reply attempts yet'
              }
              icon={TrendingUp}
            />
          </motion.div>

          {/* Onboarding Empty State Links for New Workspace */}
          {!metricsUnavailable && !hasAnyData && (
            <motion.section
              variants={fadeUpItem}
              className="mj-surface flex flex-col items-start justify-between gap-4 rounded-xl p-5 sm:flex-row sm:items-center"
            >
              <div>
                <h2 className="text-sm font-semibold" style={{ color: 'var(--text-primary)' }}>
                  No activity recorded yet
                </h2>
                <p className="mt-1 text-xs" style={{ color: 'var(--text-secondary)' }}>
                  Connect a Facebook Page and configure keyword reply rules to start seeing live
                  comment metrics here.
                </p>
              </div>
              <div className="flex flex-wrap gap-2 shrink-0">
                <Link
                  to="/pages"
                  className="mj-btn-primary inline-flex items-center gap-1.5 rounded-lg px-3.5 py-2 text-xs font-medium"
                >
                  <Share2 className="h-3.5 w-3.5" />
                  <span>Connect Facebook Page</span>
                </Link>
                <Link
                  to="/reply-settings"
                  className="mj-btn-secondary inline-flex items-center gap-1.5 rounded-lg px-3.5 py-2 text-xs font-medium"
                >
                  <Sliders className="h-3.5 w-3.5" />
                  <span>Configure Automation</span>
                </Link>
              </div>
            </motion.section>
          )}

          {/* Charts Grid */}
          <div className="grid grid-cols-1 gap-4 lg:grid-cols-12">
            {/* Comments & Replies Over Time */}
            <section className="mj-surface rounded-xl p-4 lg:col-span-7">
              <div className="mb-3">
                <h2 className="text-sm font-semibold" style={{ color: 'var(--text-primary)' }}>
                  Comments &amp; Daily Automation Activity
                </h2>
                <p className="text-xs" style={{ color: 'var(--text-muted)' }}>
                  Actual daily counts recorded in database
                </p>
              </div>

              {commentsOverTime.length === 0 ? (
                <EmptyState
                  icon={MessageSquare}
                  title="No comment data"
                  description="No Facebook comments were recorded in the selected date range."
                />
              ) : (
                <div className="h-56 w-full">
                  <ResponsiveContainer width="100%" height="100%">
                    <AreaChart
                      data={commentsOverTime}
                      margin={{ top: 8, right: 8, left: -24, bottom: 0 }}
                    >
                      <defs>
                        <linearGradient id="mjCommentsFill" x1="0" y1="0" x2="0" y2="1">
                          <stop offset="5%" stopColor="var(--chart-series-1)" stopOpacity={0.14} />
                          <stop offset="95%" stopColor="var(--chart-series-1)" stopOpacity={0.01} />
                        </linearGradient>
                      </defs>
                      <CartesianGrid strokeDasharray="3 3" stroke="var(--chart-grid)" vertical={false} />
                      <XAxis
                        dataKey="date"
                        tick={{ fill: 'var(--text-muted)', fontSize: 11 }}
                        axisLine={false}
                        tickLine={false}
                      />
                      <YAxis
                        allowDecimals={false}
                        tick={{ fill: 'var(--text-muted)', fontSize: 11 }}
                        axisLine={false}
                        tickLine={false}
                      />
                      <RechartsTooltip content={<MonoTooltip />} />
                      <Area
                        type="monotone"
                        dataKey="comments"
                        name="Comments"
                        stroke="var(--chart-series-1)"
                        strokeWidth={2}
                        fill="url(#mjCommentsFill)"
                      />
                      <Area
                        type="monotone"
                        dataKey="replied"
                        name="Replied"
                        stroke="var(--chart-series-2)"
                        strokeWidth={1.5}
                        strokeDasharray="4 4"
                        fill="none"
                      />
                    </AreaChart>
                  </ResponsiveContainer>
                </div>
              )}
            </section>

            {/* Reply Outcomes Breakdown */}
            <section className="mj-surface rounded-xl p-4 lg:col-span-5">
              <div className="mb-3">
                <h2 className="text-sm font-semibold" style={{ color: 'var(--text-primary)' }}>
                  Successful vs Failed Replies
                </h2>
                <p className="text-xs" style={{ color: 'var(--text-muted)' }}>
                  Breakdown by current processing status
                </p>
              </div>

              {replyOutcomes.length === 0 ? (
                <EmptyState
                  icon={Activity}
                  title="No reply outcomes"
                  description="Outcome totals will appear once comments are processed."
                />
              ) : (
                <div className="h-56 w-full">
                  <ResponsiveContainer width="100%" height="100%">
                    <BarChart
                      data={replyOutcomes}
                      margin={{ top: 8, right: 8, left: -24, bottom: 0 }}
                    >
                      <CartesianGrid strokeDasharray="3 3" stroke="var(--chart-grid)" vertical={false} />
                      <XAxis
                        dataKey="name"
                        tick={{ fill: 'var(--text-muted)', fontSize: 11 }}
                        axisLine={false}
                        tickLine={false}
                      />
                      <YAxis
                        allowDecimals={false}
                        tick={{ fill: 'var(--text-muted)', fontSize: 11 }}
                        axisLine={false}
                        tickLine={false}
                      />
                      <RechartsTooltip content={<MonoTooltip />} />
                      <Bar dataKey="value" name="Comments" fill="var(--chart-series-1)" radius={[6, 6, 0, 0]} />
                    </BarChart>
                  </ResponsiveContainer>
                </div>
              )}
            </section>
          </div>

          {/* Bottom Row: Page-Wise Volume + Recent Activity Feed */}
          <div className="grid grid-cols-1 gap-4 lg:grid-cols-12">
            {/* Page-wise Comment Volume */}
            <section className="mj-surface rounded-xl p-4 lg:col-span-5">
              <div className="mb-3 flex items-center justify-between">
                <div>
                  <h2 className="text-sm font-semibold" style={{ color: 'var(--text-primary)' }}>
                    Page-wise Comment Volume
                  </h2>
                  <p className="text-xs" style={{ color: 'var(--text-muted)' }}>
                    Comments handled per connected Page
                  </p>
                </div>
                <Link
                  to="/pages"
                  className="inline-flex items-center gap-1 text-[11px] font-medium hover:underline"
                  style={{ color: 'var(--text-secondary)' }}
                >
                  <span>Pages</span>
                  <ArrowUpRight className="h-3 w-3" />
                </Link>
              </div>

              {pageVolume.length === 0 ? (
                <EmptyState
                  icon={Share2}
                  title="No Page volume yet"
                  description="Comment volume per Page appears here once webhooks arrive."
                />
              ) : (
                <div className="space-y-2.5">
                  {pageVolume.map((row) => (
                    <div
                      key={row.page_id}
                      className="mj-surface-subtle rounded-lg px-3 py-2.5 text-xs"
                    >
                      <div className="flex items-center justify-between gap-2">
                        <span className="truncate font-medium" style={{ color: 'var(--text-primary)' }}>
                          {row.page_name}
                        </span>
                        <span className="shrink-0 font-semibold" style={{ color: 'var(--text-primary)' }}>
                          {row.comments}
                        </span>
                      </div>
                      <p className="mt-1 text-[11px]" style={{ color: 'var(--text-muted)' }}>
                        {row.replied} replied · {row.failed} failed
                      </p>
                    </div>
                  ))}
                </div>
              )}
            </section>

            {/* Real Recent Activity Feed */}
            <section className="mj-surface rounded-xl p-4 lg:col-span-7">
              <div className="mb-3 flex items-center justify-between">
                <div>
                  <h2 className="text-sm font-semibold" style={{ color: 'var(--text-primary)' }}>
                    Recent Activity
                  </h2>
                  <p className="text-xs" style={{ color: 'var(--text-muted)' }}>
                    Live feed of Page, comment, and reply events
                  </p>
                </div>
                <Link
                  to="/reply-logs"
                  className="inline-flex items-center gap-1 text-[11px] font-medium hover:underline"
                  style={{ color: 'var(--text-secondary)' }}
                >
                  <span>Full history</span>
                  <ArrowUpRight className="h-3 w-3" />
                </Link>
              </div>

              {recentActivity.length === 0 ? (
                <EmptyState
                  icon={Activity}
                  title="No recent activity"
                  description="Real Page connections, comments, and auto-replies will appear here."
                />
              ) : (
                <div className="divide-y" style={{ borderColor: 'var(--border-subtle)' }}>
                  {recentActivity.map((item) => (
                    <motion.div
                      key={item.id}
                      whileHover={{ x: 2, transition: TRANSITION_FAST }}
                      className="flex items-start justify-between gap-3 py-2.5 text-xs"
                    >
                      <div className="min-w-0">
                        <div className="flex flex-wrap items-center gap-2">
                          <span className="font-medium" style={{ color: 'var(--text-primary)' }}>
                            {item.title}
                          </span>
                          <StatusBadge status={item.status} />
                        </div>
                        {item.detail && (
                          <p
                            className="mt-0.5 truncate text-[11px]"
                            style={{ color: 'var(--text-secondary)' }}
                          >
                            {item.detail}
                          </p>
                        )}
                      </div>
                      <span className="shrink-0 text-[11px]" style={{ color: 'var(--text-muted)' }}>
                        {formatTime(item.timestamp)}
                      </span>
                    </motion.div>
                  ))}
                </div>
              )}
            </section>
          </div>
        </>
      )}
    </motion.div>
  )
}
