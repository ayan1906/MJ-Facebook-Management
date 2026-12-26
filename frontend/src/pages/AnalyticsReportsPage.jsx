import { useState } from 'react'
import {
  Area,
  AreaChart,
  CartesianGrid,
  ResponsiveContainer,
  Tooltip as RechartsTooltip,
  XAxis,
  YAxis,
} from 'recharts'
import { Clock, Download, Inbox, MessageSquare, Sparkles } from 'lucide-react'
import DataTable from '../components/DataTable'
import DemoDataBadge from '../components/DemoDataBadge'
import PageHeader from '../components/PageHeader'
import StatCard from '../components/StatCard'
import Tabs from '../components/Tabs'
import {
  DEMO_ANALYTICS_SERIES,
  DEMO_PAGE_COMPARISON,
  DEMO_TOP_POSTS,
} from '../data/saasDemoData'

function MonoChartTooltip({ active, payload, label }) {
  if (!active || !payload?.length) return null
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

export default function AnalyticsReportsPage() {
  const [range, setRange] = useState('7d')
  const [exportNotice, setExportNotice] = useState('')
  const series = DEMO_ANALYTICS_SERIES[range] || DEMO_ANALYTICS_SERIES['7d']

  const totals = series.reduce(
    (acc, row) => ({
      messages: acc.messages + row.messages,
      comments: acc.comments + row.comments,
      aiReplies: acc.aiReplies + row.aiReplies,
    }),
    { messages: 0, comments: 0, aiReplies: 0 },
  )

  function handleExport() {
    const csvRows = [
      'Period,Messages,Comments,AI Replies',
      ...series.map((r) => `${r.date},${r.messages},${r.comments},${r.aiReplies}`),
    ]
    const blob = new Blob([csvRows.join('\n')], { type: 'text/csv;charset=utf-8;' })
    const url = URL.createObjectURL(blob)
    const link = document.createElement('a')
    link.href = url
    link.download = `mj-demo-analytics-${range}.csv`
    link.click()
    URL.revokeObjectURL(url)
    setExportNotice(`Exported demo CSV report (${range}).`)
    setTimeout(() => setExportNotice(''), 3000)
  }

  return (
    <div className="space-y-5">
      <PageHeader
        title="Analytics & Reports"
        subtitle="Cross-page engagement, response speed, and AI usage preview."
        action={
          <div className="flex items-center gap-2">
            <DemoDataBadge label="DEMO ANALYTICS" />
            <button
              type="button"
              onClick={handleExport}
              className="mj-btn-secondary inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-medium cursor-pointer"
            >
              <Download className="h-3.5 w-3.5" />
              Export CSV
            </button>
          </div>
        }
      />

      {exportNotice && (
        <div
          className="rounded-xl border px-4 py-2.5 text-xs font-medium"
          style={{ backgroundColor: 'var(--bg-subtle)', borderColor: 'var(--border-strong)', color: 'var(--text-primary)' }}
        >
          {exportNotice}
        </div>
      )}

      <Tabs
        activeTab={range}
        onChange={setRange}
        tabs={[
          { id: '7d', label: 'Last 7 Days' },
          { id: '30d', label: 'Last 30 Days' },
          { id: '90d', label: 'Last 90 Days' },
        ]}
      />

      <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
        <StatCard label="Total Messages" value={totals.messages.toLocaleString()} helper="Demo data" icon={Inbox} />
        <StatCard label="Total Comments" value={totals.comments.toLocaleString()} helper="Demo data" icon={MessageSquare} />
        <StatCard label="AI Replies" value={totals.aiReplies.toLocaleString()} helper="Demo data" icon={Sparkles} />
        <StatCard label="Avg Response Time" value="24s" helper="Demo estimate" icon={Clock} />
      </div>

      <section className="mj-surface rounded-xl p-5">
        <div className="mb-4 flex items-center justify-between">
          <div>
            <h2 className="text-sm font-semibold" style={{ color: 'var(--text-primary)' }}>
              Engagement Trend
            </h2>
            <p className="text-xs" style={{ color: 'var(--text-muted)' }}>
              Messages, comments, and AI replies (demo dataset only)
            </p>
          </div>
        </div>
        <div className="h-64 w-full">
          <ResponsiveContainer width="100%" height="100%">
            <AreaChart data={series}>
              <CartesianGrid strokeDasharray="3 3" stroke="rgba(161,161,170,0.16)" />
              <XAxis dataKey="date" tick={{ fill: '#a1a1aa', fontSize: 11 }} />
              <YAxis tick={{ fill: '#a1a1aa', fontSize: 11 }} />
              <RechartsTooltip content={<MonoChartTooltip />} />
              <Area type="monotone" dataKey="messages" name="Messages" stroke="#fafafa" fill="rgba(250,250,250,0.12)" strokeWidth={2} />
              <Area type="monotone" dataKey="comments" name="Comments" stroke="#a1a1aa" fill="rgba(161,161,170,0.10)" strokeWidth={1.5} />
              <Area type="monotone" dataKey="aiReplies" name="AI Replies" stroke="#71717a" fill="transparent" strokeDasharray="4 4" strokeWidth={1.5} />
            </AreaChart>
          </ResponsiveContainer>
        </div>
      </section>

      <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
        <div className="space-y-2">
          <h3 className="text-xs font-semibold uppercase tracking-wider" style={{ color: 'var(--text-muted)' }}>
            Top Performing Posts (Demo)
          </h3>
          <DataTable
            rows={DEMO_TOP_POSTS}
            columns={[
              { key: 'title', label: 'Post', render: (r) => <div><p className="font-semibold" style={{ color: 'var(--text-primary)' }}>{r.title}</p><p className="text-[11px]" style={{ color: 'var(--text-muted)' }}>{r.page}</p></div> },
              { key: 'reach', label: 'Reach' },
              { key: 'engagement', label: 'Engagement' },
              { key: 'rate', label: 'Rate' },
            ]}
          />
        </div>

        <div className="space-y-2">
          <h3 className="text-xs font-semibold uppercase tracking-wider" style={{ color: 'var(--text-muted)' }}>
            Page Comparison (Demo)
          </h3>
          <DataTable
            rowKey={(r) => r.page}
            rows={DEMO_PAGE_COMPARISON}
            columns={[
              { key: 'page', label: 'Page', className: 'font-semibold' },
              { key: 'messages', label: 'Messages' },
              { key: 'comments', label: 'Comments' },
              { key: 'avgResp', label: 'Avg Resp.' },
            ]}
          />
        </div>
      </div>
    </div>
  )
}
