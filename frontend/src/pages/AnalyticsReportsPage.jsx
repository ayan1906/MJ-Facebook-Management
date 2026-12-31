import { useEffect, useRef, useState } from 'react'
import { useQuery } from '@tanstack/react-query'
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
  AlertTriangle,
  Bot,
  CheckCircle2,
  ChevronDown,
  Clock,
  Download,
  Inbox,
  Info,
  MessageSquare,
  RefreshCw,
  Sparkles,
  UserPlus,
  Users,
  XCircle,
} from 'lucide-react'
import EmptyState from '../components/EmptyState'
import PageHeader from '../components/PageHeader'
import PagePostAnalyticsPanel from '../components/PagePostAnalyticsPanel'
import StatCard from '../components/StatCard'
import StatusBadge from '../components/StatusBadge'
import Tabs from '../components/Tabs'
import { TableSkeleton } from '../components/TableSkeleton'
import { useAuth } from '../hooks/useAuth'
import { STALE_TIME } from '../lib/queryClient'
import { analyticsApi } from '../services/analyticsApi'

const ANALYTICS_TABS = [
  { id: 'workspace', label: 'Workspace Activity' },
  { id: 'pages', label: 'Facebook Page Overview' },
  { id: 'posts', label: 'Post Performance' },
  { id: 'top', label: 'Top Performing Posts' },
]

const EXPORT_SCOPES = [
  { id: 'workspace', label: 'Workspace Activity CSV', desc: 'Comments, Messenger, automation & leads' },
  { id: 'pages', label: 'Page Summary CSV', desc: 'Page insights, deltas & daily trends' },
  { id: 'posts', label: 'Post Performance CSV', desc: 'Post metrics, best & worst rankings' },
  { id: 'full', label: 'Full Report CSV', desc: 'Combined workspace, pages & posts report' },
]

function formatDuration(seconds) {
  if (seconds === null || seconds === undefined || Number.isNaN(Number(seconds))) return '—'
  const sec = Number(seconds)
  if (sec < 60) return `${sec.toFixed(sec < 10 ? 1 : 0)}s`
  const mins = Math.floor(sec / 60)
  const rem = Math.round(sec % 60)
  return rem > 0 ? `${mins}m ${rem}s` : `${mins}m`
}

async function formatBlobOrApiError(err, fallback) {
  const data = err?.response?.data
  if (typeof data?.detail === 'string') return data.detail
  if (typeof Blob !== 'undefined' && data instanceof Blob) {
    try {
      const text = await data.text()
      const parsed = JSON.parse(text)
      if (typeof parsed?.detail === 'string') return parsed.detail
    } catch {
      // ignore non-JSON blob body
    }
  }
  return fallback
}

function MonoChartTooltip({ active, payload, label }) {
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
      {payload.map((entry) => (
        <p key={entry.dataKey} className="mt-0.5 tabular-nums opacity-90">
          {entry.name}: {Number(entry.value ?? 0).toLocaleString()}
        </p>
      ))}
    </div>
  )
}

function formatApiError(err, fallback) {
  const detail = err?.response?.data?.detail
  if (typeof detail === 'string') return detail
  return fallback
}

export default function AnalyticsReportsPage() {
  const { user } = useAuth()
  const [activeTab, setActiveTab] = useState('workspace')
  const [range, setRange] = useState('7d')
  const [customFrom, setCustomFrom] = useState('')
  const [customTo, setCustomTo] = useState('')
  const [groupBy, setGroupBy] = useState('daily')
  const [pageId, setPageId] = useState('all')
  const [exportingScope, setExportingScope] = useState('')
  const [exportMenuOpen, setExportMenuOpen] = useState(false)
  const [exportNotice, setExportNotice] = useState('')
  const [exportError, setExportError] = useState('')
  const exportMenuRef = useRef(null)

  useEffect(() => {
    if (!exportMenuOpen) return undefined
    function handlePointerDown(e) {
      if (exportMenuRef.current && !exportMenuRef.current.contains(e.target)) {
        setExportMenuOpen(false)
      }
    }
    function handleKeyDown(e) {
      if (e.key === 'Escape') setExportMenuOpen(false)
    }
    document.addEventListener('mousedown', handlePointerDown)
    document.addEventListener('keydown', handleKeyDown)
    return () => {
      document.removeEventListener('mousedown', handlePointerDown)
      document.removeEventListener('keydown', handleKeyDown)
    }
  }, [exportMenuOpen])

  const customReady = range !== 'custom' || (Boolean(customFrom) && Boolean(customTo) && customFrom <= customTo)

  const queryParams = {
    range,
    group_by: groupBy,
    ...(range === 'custom' && customFrom ? { date_from: customFrom } : {}),
    ...(range === 'custom' && customTo ? { date_to: customTo } : {}),
    ...(pageId !== 'all' ? { page_id: pageId } : {}),
  }

  const analyticsQuery = useQuery({
    queryKey: ['customer', user?.id, 'analytics', range, customFrom, customTo, groupBy, pageId],
    queryFn: ({ signal }) => analyticsApi.getAnalytics(queryParams, { signal }),
    enabled: customReady,
    staleTime: STALE_TIME.REALTIME,
    refetchOnWindowFocus: true,
  })

  async function handleExportCsv(scope = 'workspace') {
    setExportMenuOpen(false)
    if (!customReady) {
      setExportError('Select a valid start and end date before exporting.')
      return
    }
    setExportingScope(scope)
    setExportError('')
    setExportNotice('')
    try {
      const exportParams = {
        range,
        scope,
        ...(scope === 'workspace' || scope === 'full' ? { group_by: groupBy } : {}),
        ...(range === 'custom' && customFrom ? { date_from: customFrom } : {}),
        ...(range === 'custom' && customTo ? { date_to: customTo } : {}),
        ...(pageId !== 'all' ? { page_id: pageId } : {}),
      }
      const { blob, filename } = await analyticsApi.exportCsv(exportParams)
      const url = URL.createObjectURL(blob)
      const link = document.createElement('a')
      link.href = url
      link.download = filename
      link.click()
      URL.revokeObjectURL(url)
      setExportNotice(`Exported CSV report: ${filename}`)
      window.setTimeout(() => setExportNotice(''), 4000)
    } catch (err) {
      setExportError(await formatBlobOrApiError(err, 'Unable to export CSV report right now.'))
    } finally {
      setExportingScope('')
    }
  }

  function handleRangeChange(nextRange) {
    setRange(nextRange)
    if (nextRange === '90d' && groupBy === 'daily') {
      setGroupBy('weekly')
    } else if (nextRange === '7d' && groupBy !== 'daily') {
      setGroupBy('daily')
    }
  }

  const data = analyticsQuery.data
  const ov = data?.overview || {}
  const comments = data?.comments || {}
  const messenger = data?.messenger || {}
  const automation = data?.automation || {}
  const engagement = data?.engagement || {}
  const pages = data?.pages || []
  const timeseries = data?.timeseries || []
  const replyModes = data?.reply_modes || []
  const outcomes = data?.outcomes || []
  const pagePerf = data?.page_performance || []
  const rulePerf = automation?.rule_performance || []
  const aiProviders = automation?.ai_providers || []
  const unavailable = data?.unavailable_metrics || []

  const hasAnyActivity =
    Number(ov.total_interactions ?? 0) > 0 ||
    Number(ov.successful_replies ?? 0) > 0 ||
    Number(ov.failed_replies ?? 0) > 0 ||
    Number(ov.leads_captured ?? 0) > 0

  const exporting = Boolean(exportingScope)

  return (
    <div className="space-y-6">
      <PageHeader
        title="Analytics & Reports"
        subtitle="Workspace engagement, automation outcomes, Facebook Page insights, and post performance (Asia/Dhaka timezone)."
        action={
          <div className="flex flex-wrap items-center gap-2">
            <span
              className="rounded-md border px-2 py-1 text-[11px] font-medium"
              style={{
                backgroundColor: 'var(--bg-subtle)',
                borderColor: 'var(--border-subtle)',
                color: 'var(--text-secondary)',
              }}
            >
              Asia/Dhaka
            </span>
            {activeTab === 'workspace' && (
              <button
                type="button"
                onClick={() => analyticsQuery.refetch()}
                disabled={!customReady || analyticsQuery.isFetching}
                className="mj-btn-secondary inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-medium cursor-pointer disabled:opacity-50"
              >
                <RefreshCw className={`h-3.5 w-3.5 ${analyticsQuery.isFetching ? 'animate-spin' : ''}`} aria-hidden="true" />
                <span>Refresh</span>
              </button>
            )}
            <div ref={exportMenuRef} className="relative">
              <button
                type="button"
                disabled={exporting || !customReady}
                aria-haspopup="menu"
                aria-expanded={exportMenuOpen}
                onClick={() => setExportMenuOpen((prev) => !prev)}
                className="mj-btn-primary inline-flex items-center gap-1.5 rounded-lg px-3.5 py-1.5 text-xs font-medium cursor-pointer disabled:opacity-50"
              >
                <Download className="h-3.5 w-3.5" aria-hidden="true" />
                <span>{exporting ? 'Exporting...' : 'Export CSV'}</span>
                <ChevronDown className="h-3.5 w-3.5 opacity-80" aria-hidden="true" />
              </button>
              {exportMenuOpen && (
                <div
                  role="menu"
                  aria-label="CSV export options"
                  className="mj-surface absolute right-0 z-40 mt-1.5 w-64 rounded-xl p-1.5"
                  style={{ boxShadow: 'var(--shadow-elevated)', borderColor: 'var(--border-strong)' }}
                >
                  {EXPORT_SCOPES.map((item) => (
                    <button
                      key={item.id}
                      type="button"
                      role="menuitem"
                      onClick={() => handleExportCsv(item.id)}
                      className="w-full rounded-lg px-3 py-2 text-left transition-colors hover:bg-[var(--bg-surface-hover)] cursor-pointer"
                    >
                      <p className="text-xs font-medium" style={{ color: 'var(--text-primary)' }}>
                        {item.label}
                      </p>
                      <p className="text-[11px]" style={{ color: 'var(--text-muted)' }}>
                        {item.desc}
                      </p>
                    </button>
                  ))}
                </div>
              )}
            </div>
          </div>
        }
      />

      {/* Top-level Section Tabs */}
      <Tabs tabs={ANALYTICS_TABS} activeTab={activeTab} onChange={setActiveTab} />

      {exportNotice && (
        <div
          role="status"
          aria-live="polite"
          className="rounded-xl border px-4 py-2.5 text-xs font-medium"
          style={{
            backgroundColor: 'var(--bg-subtle)',
            borderColor: 'var(--border-strong)',
            color: 'var(--text-primary)',
          }}
        >
          {exportNotice}
        </div>
      )}

      {exportError && (
        <div
          role="alert"
          className="flex items-center justify-between gap-3 rounded-xl px-4 py-2.5 text-xs font-medium"
          style={{ backgroundColor: 'var(--bg-offwhite)', color: 'var(--text-on-offwhite)' }}
        >
          <span>{exportError}</span>
          <button
            type="button"
            onClick={() => setExportError('')}
            className="rounded border border-current px-2 py-0.5 text-[11px] cursor-pointer"
          >
            Dismiss
          </button>
        </div>
      )}

      {/* Filters Toolbar */}
      <div className="mj-surface flex flex-col gap-3 rounded-xl p-3.5 lg:flex-row lg:items-center lg:justify-between">
        <div className="flex flex-wrap items-center gap-1.5">
          {[
            { id: '7d', label: 'Last 7 Days' },
            { id: '30d', label: 'Last 30 Days' },
            { id: '90d', label: 'Last 90 Days' },
            { id: 'custom', label: 'Custom Range' },
          ].map((opt) => (
            <button
              key={opt.id}
              type="button"
              aria-pressed={range === opt.id}
              onClick={() => handleRangeChange(opt.id)}
              className={`rounded-lg px-3 py-1.5 text-xs font-medium cursor-pointer ${
                range === opt.id ? 'mj-btn-primary' : 'mj-btn-secondary'
              }`}
            >
              {opt.label}
            </button>
          ))}
        </div>

        <div className="flex flex-wrap items-center gap-2">
          {range === 'custom' && (
            <>
              <input
                type="date"
                aria-label="Start date"
                value={customFrom}
                max={customTo || undefined}
                onChange={(e) => setCustomFrom(e.target.value)}
                className="mj-input rounded-lg px-2.5 py-1.5 text-xs"
              />
              <span className="text-xs" style={{ color: 'var(--text-muted)' }}>
                to
              </span>
              <input
                type="date"
                aria-label="End date"
                value={customTo}
                min={customFrom || undefined}
                onChange={(e) => setCustomTo(e.target.value)}
                className="mj-input rounded-lg px-2.5 py-1.5 text-xs"
              />
            </>
          )}
          {activeTab === 'workspace' && (
            <select
              value={groupBy}
              onChange={(e) => setGroupBy(e.target.value)}
              aria-label="Chart granularity"
              className="mj-input rounded-lg px-2.5 py-1.5 text-xs"
            >
              <option value="daily">Daily</option>
              <option value="weekly">Weekly</option>
              <option value="monthly">Monthly</option>
            </select>
          )}
          <select
            value={pageId}
            onChange={(e) => setPageId(e.target.value)}
            aria-label="Filter by Facebook Page"
            className="mj-input rounded-lg px-2.5 py-1.5 text-xs"
          >
            <option value="all">All Facebook Pages</option>
            {pages.map((p) => (
              <option key={p.id} value={p.id}>
                {p.name}
              </option>
            ))}
          </select>
        </div>
      </div>

      {activeTab !== 'workspace' ? (
        <PagePostAnalyticsPanel
          section={activeTab}
          userId={user?.id}
          range={range}
          customFrom={customFrom}
          customTo={customTo}
          customReady={customReady}
          pageId={pageId}
        />
      ) : (
        <>
          {range === 'custom' && !customReady && (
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
            : 'Choose both a start date and an end date to load custom analytics.'}
        </div>
      )}

      {analyticsQuery.isLoading && !analyticsQuery.data ? (
        <TableSkeleton rows={6} columns={4} />
      ) : analyticsQuery.isError ? (
        <div className="mj-surface rounded-xl p-6 text-center space-y-3">
          <div className="mx-auto flex h-10 w-10 items-center justify-center rounded-full border" style={{ borderColor: 'var(--border-strong)' }}>
            <AlertTriangle className="h-5 w-5" aria-hidden="true" />
          </div>
          <p className="text-sm font-semibold" style={{ color: 'var(--text-primary)' }}>
            Unable to load workspace analytics
          </p>
          <p className="text-xs" style={{ color: 'var(--text-secondary)' }}>
            {formatApiError(analyticsQuery.error, 'Please try refreshing the page.')}
          </p>
          <button
            type="button"
            onClick={() => analyticsQuery.refetch()}
            className="mj-btn-secondary rounded-lg px-3.5 py-1.5 text-xs font-medium cursor-pointer"
          >
            Retry
          </button>
        </div>
      ) : !data ? null : (
        <>
          {/* Overview KPIs */}
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-4">
            <StatCard
              label="Total Interactions"
              value={Number(ov.total_interactions ?? 0).toLocaleString()}
              helper={`${Number(ov.total_comments ?? 0)} comments · ${Number(ov.total_messages_incoming ?? 0)} incoming msgs`}
              icon={Inbox}
            />
            <StatCard
              label="Successful Replies"
              value={Number(ov.successful_replies ?? 0).toLocaleString()}
              helper={`${Number(ov.reply_success_rate ?? 0).toFixed(1)}% success rate`}
              icon={CheckCircle2}
            />
            <StatCard
              label="AI Replies"
              value={Number(ov.ai_replies ?? 0).toLocaleString()}
              helper={`Auto: ${Number(ov.auto_replies ?? 0)} · Manual: ${Number(ov.manual_replies ?? 0)}`}
              icon={Sparkles}
            />
            <StatCard
              label="Failed Replies"
              value={Number(ov.failed_replies ?? 0).toLocaleString()}
              helper={`${Number(ov.skipped_replies ?? 0)} skipped`}
              icon={XCircle}
            />
            <StatCard
              label="Comments Received"
              value={Number(comments.total ?? 0).toLocaleString()}
              helper={`${Number(comments.replied ?? 0)} replied · ${Number(comments.pending ?? 0)} pending`}
              icon={MessageSquare}
            />
            <StatCard
              label="Messenger Incoming"
              value={Number(messenger.incoming ?? 0).toLocaleString()}
              helper={`${Number(messenger.outgoing ?? 0)} outgoing · ${Number(messenger.active_conversations ?? 0)} threads`}
              icon={Bot}
            />
            <StatCard
              label="Leads Captured"
              value={Number(engagement.leads_captured ?? 0).toLocaleString()}
              helper={`${Number(engagement.leads_with_phone ?? 0)} phone · ${Number(engagement.leads_with_email ?? 0)} email`}
              icon={UserPlus}
            />
            <StatCard
              label="Avg Comment Resp."
              value={formatDuration(ov.avg_comment_response_seconds)}
              helper={
                ov.comment_response_samples > 0
                  ? `From ${ov.comment_response_samples} replied comment(s)`
                  : 'No replied comments in range'
              }
              icon={Clock}
            />
          </div>

          {!hasAnyActivity && (
            <EmptyState
              icon={MessageSquare}
              title="No activity recorded for this period"
              description={`No comments, Messenger messages, or leads were recorded between ${data.filters.date_from} and ${data.filters.date_to} (Asia/Dhaka).`}
            />
          )}

          {/* Engagement Trend Chart */}
          <section className="mj-surface rounded-xl p-5 space-y-4">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div>
                <h2 className="text-sm font-semibold" style={{ color: 'var(--text-primary)' }}>
                  Engagement &amp; Reply Trend
                </h2>
                <p className="text-xs" style={{ color: 'var(--text-muted)' }}>
                  {data.filters.date_from} to {data.filters.date_to} · Grouped {data.filters.group_by} (Asia/Dhaka)
                </p>
              </div>
              <div className="flex flex-wrap items-center gap-3 text-[11px]" style={{ color: 'var(--text-secondary)' }}>
                <span className="inline-flex items-center gap-1.5">
                  <span className="inline-block h-2 w-2 rounded-full" style={{ backgroundColor: 'var(--chart-series-1)' }} />
                  Incoming Msgs
                </span>
                <span className="inline-flex items-center gap-1.5">
                  <span className="inline-block h-2 w-2 rounded-full" style={{ backgroundColor: 'var(--chart-series-2)' }} />
                  Comments
                </span>
                <span className="inline-flex items-center gap-1.5">
                  <span className="inline-block h-2 w-2 rounded-full" style={{ backgroundColor: 'var(--chart-series-3)' }} />
                  AI Replies
                </span>
              </div>
            </div>
            <div className="h-72 w-full">
              <ResponsiveContainer width="100%" height="100%">
                <AreaChart data={timeseries}>
                  <CartesianGrid strokeDasharray="3 3" stroke="var(--chart-grid)" />
                  <XAxis dataKey="label" tick={{ fill: 'var(--text-muted)', fontSize: 11 }} />
                  <YAxis allowDecimals={false} tick={{ fill: 'var(--text-muted)', fontSize: 11 }} />
                  <RechartsTooltip content={<MonoChartTooltip />} />
                  <Area
                    type="monotone"
                    dataKey="messages_incoming"
                    name="Incoming Messages"
                    stroke="var(--chart-series-1)"
                    fill="var(--chart-series-1)"
                    fillOpacity={0.12}
                    strokeWidth={2}
                  />
                  <Area
                    type="monotone"
                    dataKey="comments"
                    name="Comments"
                    stroke="var(--chart-series-2)"
                    fill="var(--chart-series-2)"
                    fillOpacity={0.1}
                    strokeWidth={1.75}
                  />
                  <Area
                    type="monotone"
                    dataKey="ai_replies"
                    name="AI Replies"
                    stroke="var(--chart-series-3)"
                    fill="transparent"
                    strokeDasharray="4 4"
                    strokeWidth={1.75}
                  />
                </AreaChart>
              </ResponsiveContainer>
            </div>
          </section>

          {/* AI vs Auto Replies + Reply Outcomes */}
          <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
            <section className="mj-surface min-w-0 rounded-xl p-5 space-y-4">
              <div>
                <h2 className="text-sm font-semibold" style={{ color: 'var(--text-primary)' }}>
                  AI vs Auto vs Manual Replies
                </h2>
                <p className="text-xs" style={{ color: 'var(--text-muted)' }}>
                  Successful reply executions across Comments &amp; Messenger
                </p>
              </div>
              <div className="h-56 w-full">
                <ResponsiveContainer width="100%" height="100%">
                  <BarChart data={replyModes}>
                    <CartesianGrid strokeDasharray="3 3" stroke="var(--chart-grid)" />
                    <XAxis dataKey="label" tick={{ fill: 'var(--text-muted)', fontSize: 11 }} />
                    <YAxis allowDecimals={false} tick={{ fill: 'var(--text-muted)', fontSize: 11 }} />
                    <RechartsTooltip content={<MonoChartTooltip />} />
                    <Bar dataKey="count" name="Replies" fill="var(--chart-series-1)" radius={[4, 4, 0, 0]} />
                  </BarChart>
                </ResponsiveContainer>
              </div>
            </section>

            <section className="mj-surface min-w-0 rounded-xl p-5 space-y-4">
              <div>
                <h2 className="text-sm font-semibold" style={{ color: 'var(--text-primary)' }}>
                  Reply Outcomes
                </h2>
                <p className="text-xs" style={{ color: 'var(--text-muted)' }}>
                  Successful, failed, and skipped reply log entries
                </p>
              </div>
              <div className="h-56 w-full">
                <ResponsiveContainer width="100%" height="100%">
                  <BarChart data={outcomes}>
                    <CartesianGrid strokeDasharray="3 3" stroke="var(--chart-grid)" />
                    <XAxis dataKey="label" tick={{ fill: 'var(--text-muted)', fontSize: 11 }} />
                    <YAxis allowDecimals={false} tick={{ fill: 'var(--text-muted)', fontSize: 11 }} />
                    <RechartsTooltip content={<MonoChartTooltip />} />
                    <Bar dataKey="count" name="Executions" fill="var(--chart-series-2)" radius={[4, 4, 0, 0]} />
                  </BarChart>
                </ResponsiveContainer>
              </div>
            </section>
          </div>

          {/* Comment Analytics + Messenger Analytics */}
          <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
            <section className="mj-surface rounded-xl p-5 space-y-3 text-xs">
              <div className="flex items-center justify-between">
                <h3 className="text-sm font-semibold" style={{ color: 'var(--text-primary)' }}>
                  Comment Analytics
                </h3>
                <span className="tabular-nums" style={{ color: 'var(--text-muted)' }}>
                  {Number(comments.success_rate ?? 0).toFixed(1)}% success
                </span>
              </div>
              <div className="grid grid-cols-2 gap-2.5 sm:grid-cols-3">
                {[
                  ['Total', comments.total],
                  ['Replied', comments.replied],
                  ['Failed', comments.failed],
                  ['Pending', comments.pending],
                  ['Skipped', comments.skipped],
                  ['Deleted', comments.deleted],
                  ['Private Sent', comments.private_replies_sent],
                  ['Private Failed', comments.private_replies_failed],
                  ['Unique Commenters', comments.unique_commenters],
                ].map(([label, val]) => (
                  <div key={label} className="mj-surface-subtle rounded-lg p-2.5">
                    <p className="text-[11px]" style={{ color: 'var(--text-muted)' }}>
                      {label}
                    </p>
                    <p className="mt-0.5 text-base font-semibold tabular-nums" style={{ color: 'var(--text-primary)' }}>
                      {Number(val ?? 0).toLocaleString()}
                    </p>
                  </div>
                ))}
              </div>
            </section>

            <section className="mj-surface rounded-xl p-5 space-y-3 text-xs">
              <div className="flex items-center justify-between">
                <h3 className="text-sm font-semibold" style={{ color: 'var(--text-primary)' }}>
                  Messenger Analytics
                </h3>
                <span className="tabular-nums" style={{ color: 'var(--text-muted)' }}>
                  {Number(messenger.success_rate ?? 0).toFixed(1)}% delivery
                </span>
              </div>
              <div className="grid grid-cols-2 gap-2.5 sm:grid-cols-3">
                {[
                  ['Incoming', messenger.incoming],
                  ['Outgoing', messenger.outgoing],
                  ['Sent / Delivered', messenger.sent],
                  ['Failed', messenger.failed],
                  ['Pending', messenger.pending],
                  ['Conversations', messenger.active_conversations],
                  ['Unique Customers', messenger.unique_customers],
                  ['AI Outgoing', messenger.by_mode?.ai_reply],
                  ['Auto Outgoing', messenger.by_mode?.auto_reply],
                ].map(([label, val]) => (
                  <div key={label} className="mj-surface-subtle rounded-lg p-2.5">
                    <p className="text-[11px]" style={{ color: 'var(--text-muted)' }}>
                      {label}
                    </p>
                    <p className="mt-0.5 text-base font-semibold tabular-nums" style={{ color: 'var(--text-primary)' }}>
                      {Number(val ?? 0).toLocaleString()}
                    </p>
                  </div>
                ))}
              </div>
            </section>
          </div>

          {/* Facebook Page-wise Performance */}
          <section className="mj-surface rounded-xl p-5 space-y-3">
            <div>
              <h2 className="text-sm font-semibold" style={{ color: 'var(--text-primary)' }}>
                Facebook Page Performance
              </h2>
              <p className="text-xs" style={{ color: 'var(--text-muted)' }}>
                Per-page breakdown within your workspace (no cross-workspace data)
              </p>
            </div>
            {pagePerf.length === 0 ? (
              <p className="text-xs" style={{ color: 'var(--text-muted)' }}>
                No connected Facebook Pages found in this workspace yet.
              </p>
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full text-left text-xs">
                  <thead>
                    <tr className="border-b text-[11px] uppercase" style={{ borderColor: 'var(--border-subtle)', color: 'var(--text-muted)' }}>
                      <th className="whitespace-nowrap py-2 pr-3 font-semibold">Page</th>
                      <th className="whitespace-nowrap py-2 pr-3 font-semibold">Status</th>
                      <th className="whitespace-nowrap py-2 pr-3 text-right font-semibold">Comments</th>
                      <th className="whitespace-nowrap py-2 pr-3 text-right font-semibold">Msgs In</th>
                      <th className="whitespace-nowrap py-2 pr-3 text-right font-semibold">AI</th>
                      <th className="whitespace-nowrap py-2 pr-3 text-right font-semibold">Auto</th>
                      <th className="whitespace-nowrap py-2 pr-3 text-right font-semibold">Manual</th>
                      <th className="whitespace-nowrap py-2 pr-3 text-right font-semibold">Failed</th>
                      <th className="whitespace-nowrap py-2 pr-3 text-right font-semibold">Success</th>
                      <th className="whitespace-nowrap py-2 text-right font-semibold">Leads</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y" style={{ borderColor: 'var(--border-subtle)' }}>
                    {pagePerf.map((p) => (
                      <tr key={p.page_id}>
                        <td className="py-2.5 pr-3 font-medium" style={{ color: 'var(--text-primary)' }}>
                          {p.page_name}
                        </td>
                        <td className="py-2.5 pr-3">
                          <StatusBadge
                            status={p.connection_status === 'connected' ? 'connected' : 'disconnected'}
                            label={p.connection_status}
                          />
                        </td>
                        <td className="py-2.5 pr-3 text-right tabular-nums">{p.comments_received}</td>
                        <td className="py-2.5 pr-3 text-right tabular-nums">{p.messages_incoming}</td>
                        <td className="py-2.5 pr-3 text-right tabular-nums">{p.ai_replies}</td>
                        <td className="py-2.5 pr-3 text-right tabular-nums">{p.auto_replies}</td>
                        <td className="py-2.5 pr-3 text-right tabular-nums">{p.manual_replies}</td>
                        <td className="py-2.5 pr-3 text-right tabular-nums">{p.replies_failed}</td>
                        <td className="py-2.5 pr-3 text-right tabular-nums">{Number(p.success_rate).toFixed(1)}%</td>
                        <td className="py-2.5 text-right tabular-nums">{p.leads_captured}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </section>

          {/* Automation Performance + Customer Engagement */}
          <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
            <section className="mj-surface rounded-xl p-5 space-y-3 text-xs">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <h3 className="text-sm font-semibold" style={{ color: 'var(--text-primary)' }}>
                  Automation Performance
                </h3>
                <span style={{ color: 'var(--text-muted)' }}>
                  Rules: {automation.comment_rules_enabled}/{automation.comment_rules_total} comment ·{' '}
                  {automation.messenger_rules_enabled}/{automation.messenger_rules_total} messenger
                </span>
              </div>
              {rulePerf.length === 0 ? (
                <p style={{ color: 'var(--text-muted)' }}>
                  No automation rule matches recorded in this period.
                </p>
              ) : (
                <div className="overflow-x-auto">
                  <table className="w-full text-left">
                    <thead>
                      <tr className="border-b text-[11px] uppercase" style={{ borderColor: 'var(--border-subtle)', color: 'var(--text-muted)' }}>
                        <th className="py-1.5 pr-2 font-semibold">Rule</th>
                        <th className="py-1.5 pr-2 font-semibold">Channel</th>
                        <th className="py-1.5 pr-2 text-right font-semibold">Matches</th>
                        <th className="py-1.5 text-right font-semibold">Success</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y" style={{ borderColor: 'var(--border-subtle)' }}>
                      {rulePerf.map((r) => (
                        <tr key={`${r.platform}-${r.rule_name}`}>
                          <td className="py-2 pr-2 font-medium" style={{ color: 'var(--text-primary)' }}>
                            {r.rule_name}
                          </td>
                          <td className="py-2 pr-2 capitalize" style={{ color: 'var(--text-secondary)' }}>
                            {r.platform}
                          </td>
                          <td className="py-2 pr-2 text-right tabular-nums">{r.matches}</td>
                          <td className="py-2 text-right tabular-nums">{Number(r.success_rate).toFixed(1)}%</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}

              {aiProviders.length > 0 && (
                <div className="border-t pt-3 space-y-2" style={{ borderColor: 'var(--border-subtle)' }}>
                  <p className="font-semibold" style={{ color: 'var(--text-primary)' }}>
                    AI Provider Breakdown
                  </p>
                  <div className="space-y-1.5">
                    {aiProviders.map((ap) => (
                      <div
                        key={`${ap.provider}-${ap.model}`}
                        className="mj-surface-subtle flex items-center justify-between gap-2 rounded-lg px-3 py-2"
                      >
                        <div className="min-w-0">
                          <p className="font-medium capitalize" style={{ color: 'var(--text-primary)' }}>
                            {ap.provider}
                          </p>
                          <p className="truncate font-mono text-[10px]" style={{ color: 'var(--text-muted)' }}>
                            {ap.model}
                          </p>
                        </div>
                        <span className="shrink-0 tabular-nums" style={{ color: 'var(--text-secondary)' }}>
                          {ap.successful}/{ap.total} ({Number(ap.success_rate).toFixed(1)}%)
                        </span>
                      </div>
                    ))}
                  </div>
                </div>
              )}
            </section>

            <section className="mj-surface rounded-xl p-5 space-y-3 text-xs">
              <div className="flex items-center gap-2">
                <Users className="h-4 w-4" style={{ color: 'var(--text-primary)' }} aria-hidden="true" />
                <h3 className="text-sm font-semibold" style={{ color: 'var(--text-primary)' }}>
                  Customer Engagement &amp; Leads
                </h3>
              </div>
              <div className="grid grid-cols-2 gap-2.5">
                {[
                  ['Unique Commenters', engagement.unique_commenters],
                  ['Unique Messenger Users', engagement.unique_messenger_customers],
                  ['Active Conversations', engagement.active_conversations],
                  ['Leads Captured', engagement.leads_captured],
                  ['With Phone', engagement.leads_with_phone],
                  ['With Email', engagement.leads_with_email],
                ].map(([label, val]) => (
                  <div key={label} className="mj-surface-subtle rounded-lg p-2.5">
                    <p className="text-[11px]" style={{ color: 'var(--text-muted)' }}>
                      {label}
                    </p>
                    <p className="mt-0.5 text-base font-semibold tabular-nums" style={{ color: 'var(--text-primary)' }}>
                      {Number(val ?? 0).toLocaleString()}
                    </p>
                  </div>
                ))}
              </div>
              <div className="grid grid-cols-1 gap-2 pt-1 sm:grid-cols-2">
                <div className="rounded-lg border p-3" style={{ borderColor: 'var(--border-subtle)' }}>
                  <p className="mb-1.5 font-semibold" style={{ color: 'var(--text-primary)' }}>
                    Leads by Channel
                  </p>
                  {Object.keys(engagement.leads_by_channel || {}).length === 0 ? (
                    <p style={{ color: 'var(--text-muted)' }}>No leads captured</p>
                  ) : (
                    <ul className="space-y-1">
                      {Object.entries(engagement.leads_by_channel).map(([k, v]) => (
                        <li key={k} className="flex justify-between capitalize">
                          <span style={{ color: 'var(--text-secondary)' }}>{k}</span>
                          <span className="font-medium tabular-nums">{v}</span>
                        </li>
                      ))}
                    </ul>
                  )}
                </div>
                <div className="rounded-lg border p-3" style={{ borderColor: 'var(--border-subtle)' }}>
                  <p className="mb-1.5 font-semibold" style={{ color: 'var(--text-primary)' }}>
                    Leads by Status
                  </p>
                  {Object.keys(engagement.leads_by_status || {}).length === 0 ? (
                    <p style={{ color: 'var(--text-muted)' }}>No leads captured</p>
                  ) : (
                    <ul className="space-y-1">
                      {Object.entries(engagement.leads_by_status).map(([k, v]) => (
                        <li key={k} className="flex justify-between capitalize">
                          <span style={{ color: 'var(--text-secondary)' }}>{k}</span>
                          <span className="font-medium tabular-nums">{v}</span>
                        </li>
                      ))}
                    </ul>
                  )}
                </div>
              </div>
            </section>
          </div>

          {/* Transparent Unavailable Metrics Notice */}
          {unavailable.length > 0 && (
            <section className="mj-surface-subtle rounded-xl p-4 space-y-2 text-xs">
              <div className="flex items-center gap-2 font-semibold" style={{ color: 'var(--text-primary)' }}>
                <Info className="h-4 w-4 shrink-0" aria-hidden="true" />
                <span>Unavailable / Deferred Metrics</span>
              </div>
              <div className="grid grid-cols-1 gap-2 md:grid-cols-2">
                {unavailable.map((item) => (
                  <div
                    key={item.metric}
                    className="rounded-lg border px-3 py-2"
                    style={{
                      backgroundColor: 'var(--bg-surface)',
                      borderColor: 'var(--border-subtle)',
                    }}
                  >
                    <p className="font-medium" style={{ color: 'var(--text-primary)' }}>
                      {item.label}
                    </p>
                    <p className="mt-0.5 text-[11px]" style={{ color: 'var(--text-muted)' }}>
                      {item.reason}
                    </p>
                  </div>
                ))}
              </div>
            </section>
          )}
        </>
      )}
        </>
      )}
    </div>
  )
}
