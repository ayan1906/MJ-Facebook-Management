import { useState } from 'react'
import { useQuery } from '@tanstack/react-query'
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
  AlertTriangle,
  Bot,
  Building2,
  MessageSquare,
  MessagesSquare,
  RefreshCw,
  Share2,
  UserPlus,
  Users,
} from 'lucide-react'
import EmptyState from '../../components/EmptyState'
import PageHeader from '../../components/PageHeader'
import StatCard from '../../components/StatCard'
import { CardGridSkeleton } from '../../components/TableSkeleton'
import { useAuth } from '../../hooks/useAuth'
import { STALE_TIME } from '../../lib/queryClient'
import { adminApi } from '../../services/adminApi'
import { scrollRevealProps, staggerContainer } from '../../utils/motion'

const RANGES = [
  { id: 'today', label: 'Today' },
  { id: '7d', label: 'Last 7 days' },
  { id: '30d', label: 'Last 30 days' },
  { id: '90d', label: 'Last 90 days' },
  { id: 'custom', label: 'Custom' },
]

function MonoTooltip({ active, payload, label }) {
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
        <p key={entry.name} className="mt-0.5 opacity-85">
          {entry.name}: {entry.value}
        </p>
      ))}
    </div>
  )
}

export default function AdminDashboardPage() {
  const { user } = useAuth()
  const [range, setRange] = useState('7d')
  const [startDate, setStartDate] = useState('')
  const [endDate, setEndDate] = useState('')

  const canFetch = range !== 'custom' || Boolean(startDate && endDate)

  const { data, isLoading, isFetching, isError, error, refetch } = useQuery({
    queryKey: ['admin', user?.id, 'dashboard', range, startDate, endDate],
    queryFn: ({ signal }) =>
      adminApi.getDashboard(
        {
          range,
          ...(range === 'custom' ? { start_date: startDate, end_date: endDate } : {}),
        },
        { signal },
      ),
    enabled: canFetch,
    staleTime: STALE_TIME.DASHBOARD,
  })

  const stats = data?.stats || {}
  const charts = data?.charts || {}

  return (
    <div className="space-y-6">
      <PageHeader
        title="Admin Dashboard"
        subtitle="Real-time platform overview across users, workspaces, and automations."
        action={
          <div className="flex flex-wrap items-center gap-2">
            {RANGES.map((item) => (
              <button
                key={item.id}
                type="button"
                onClick={() => setRange(item.id)}
                className={`rounded-lg px-2.5 py-1.5 text-xs font-medium cursor-pointer ${
                  range === item.id ? 'mj-btn-primary' : 'mj-btn-secondary'
                }`}
              >
                {item.label}
              </button>
            ))}
            <button
              type="button"
              onClick={() => refetch()}
              aria-label="Refresh dashboard"
              title="Refresh"
              className="mj-btn-secondary rounded-lg p-1.5 cursor-pointer"
            >
              <RefreshCw className={`h-3.5 w-3.5 ${isFetching ? 'animate-spin' : ''}`} />
            </button>
          </div>
        }
      />

      {range === 'custom' && (
        <div className="mj-surface flex flex-wrap items-center gap-3 rounded-xl p-3 text-xs">
          <label className="flex items-center gap-2" style={{ color: 'var(--text-secondary)' }}>
            From
            <input
              type="date"
              value={startDate}
              onChange={(e) => setStartDate(e.target.value)}
              className="mj-input rounded-lg px-2.5 py-1 text-xs"
            />
          </label>
          <label className="flex items-center gap-2" style={{ color: 'var(--text-secondary)' }}>
            To
            <input
              type="date"
              value={endDate}
              onChange={(e) => setEndDate(e.target.value)}
              className="mj-input rounded-lg px-2.5 py-1 text-xs"
            />
          </label>
        </div>
      )}

      {isError && (
        <div
          className="flex items-center justify-between rounded-xl px-4 py-3 text-xs font-medium"
          style={{
            backgroundColor: 'var(--bg-offwhite)',
            color: 'var(--text-on-offwhite)',
          }}
        >
          <span>{error?.response?.data?.detail || 'Unable to load platform analytics.'}</span>
          <button
            type="button"
            onClick={() => refetch()}
            className="rounded-md border border-current px-2.5 py-1 text-xs cursor-pointer"
          >
            Retry
          </button>
        </div>
      )}

      {isLoading && !data ? (
        <CardGridSkeleton count={10} />
      ) : (
        <>
          <motion.div
            variants={staggerContainer}
            initial="initial"
            animate="animate"
            className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-5"
          >
            <StatCard label="Total Users" value={stats.total_users ?? 0} icon={Users} />
            <StatCard label="Active Users" value={stats.active_users ?? 0} icon={Users} />
            <StatCard label="New Users Today" value={stats.new_users_today ?? 0} icon={UserPlus} />
            <StatCard label="New This Month" value={stats.new_users_this_month ?? 0} icon={UserPlus} />
            <StatCard label="Workspaces" value={stats.total_workspaces ?? 0} icon={Building2} />
            <StatCard label="Connected Pages" value={stats.total_pages ?? 0} icon={Share2} />
            <StatCard label="Active Automations" value={stats.active_automations ?? 0} icon={Bot} />
            <StatCard label="Messages Processed" value={stats.total_messages_processed ?? 0} icon={MessagesSquare} />
            <StatCard label="Comments Processed" value={stats.total_comments_processed ?? 0} icon={MessageSquare} />
            <StatCard label="Failed Automations" value={stats.failed_automations ?? 0} icon={AlertTriangle} />
          </motion.div>

          <motion.div {...scrollRevealProps} className="grid grid-cols-1 gap-4 lg:grid-cols-2">
            <section className="mj-surface rounded-xl p-4">
              <h2 className="text-sm font-semibold" style={{ color: 'var(--text-primary)' }}>
                Daily User Registrations
              </h2>
              <p className="mb-3 text-xs" style={{ color: 'var(--text-muted)' }}>
                New accounts created in selected period
              </p>
              {charts.daily_registrations?.length ? (
                <div className="h-56 w-full">
                  <ResponsiveContainer width="100%" height="100%">
                    <AreaChart data={charts.daily_registrations} margin={{ top: 8, right: 8, left: -24, bottom: 0 }}>
                      <CartesianGrid strokeDasharray="3 3" stroke="rgba(161, 161, 170, 0.16)" vertical={false} />
                      <XAxis dataKey="date" tick={{ fill: '#71717a', fontSize: 11 }} axisLine={false} tickLine={false} />
                      <YAxis allowDecimals={false} tick={{ fill: '#71717a', fontSize: 11 }} axisLine={false} tickLine={false} />
                      <RechartsTooltip content={<MonoTooltip />} />
                      <Area type="monotone" dataKey="count" name="Users" stroke="#d4d4d8" fill="rgba(161, 161, 170, 0.2)" />
                    </AreaChart>
                  </ResponsiveContainer>
                </div>
              ) : (
                <EmptyState icon={Users} title="No registration data" description="No user registrations recorded in this date range." />
              )}
            </section>

            <section className="mj-surface rounded-xl p-4">
              <h2 className="text-sm font-semibold" style={{ color: 'var(--text-primary)' }}>
                Automation Status Breakdown
              </h2>
              <p className="mb-3 text-xs" style={{ color: 'var(--text-muted)' }}>
                Active, paused, and failed automation logs
              </p>
              {(charts.automation_breakdown || []).some((item) => item.value > 0) ? (
                <div className="h-56 w-full">
                  <ResponsiveContainer width="100%" height="100%">
                    <BarChart data={charts.automation_breakdown || []} margin={{ top: 8, right: 8, left: -24, bottom: 0 }}>
                      <CartesianGrid strokeDasharray="3 3" stroke="rgba(161, 161, 170, 0.16)" vertical={false} />
                      <XAxis dataKey="name" tick={{ fill: '#71717a', fontSize: 11 }} axisLine={false} tickLine={false} />
                      <YAxis allowDecimals={false} tick={{ fill: '#71717a', fontSize: 11 }} axisLine={false} tickLine={false} />
                      <RechartsTooltip content={<MonoTooltip />} />
                      <Bar dataKey="value" name="Count" fill="#a1a1aa" radius={[4, 4, 0, 0]} />
                    </BarChart>
                  </ResponsiveContainer>
                </div>
              ) : (
                <EmptyState
                  icon={Bot}
                  title="No automation activity yet"
                  description="All counts are currently 0. Activity will appear here once pages and automations are running."
                />
              )}
            </section>
          </motion.div>
        </>
      )}
    </div>
  )
}
