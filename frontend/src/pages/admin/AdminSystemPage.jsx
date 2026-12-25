import { useQuery } from '@tanstack/react-query'
import { Activity, Database, RefreshCw, Server } from 'lucide-react'
import PageHeader from '../../components/PageHeader'
import StatCard from '../../components/StatCard'
import StatusBadge from '../../components/StatusBadge'
import { CardGridSkeleton } from '../../components/TableSkeleton'
import { useAuth } from '../../hooks/useAuth'
import { STALE_TIME } from '../../lib/queryClient'
import { adminApi } from '../../services/adminApi'

export default function AdminSystemPage({ title = 'System Health' }) {
  const { user } = useAuth()

  const { data: health, isLoading, isFetching, refetch } = useQuery({
    queryKey: ['admin', user?.id, 'system-health'],
    queryFn: ({ signal }) => adminApi.getSystemHealth({ signal }),
    staleTime: STALE_TIME.REALTIME,
  })

  return (
    <div className="space-y-5">
      <PageHeader
        title={title}
        subtitle="Live API server and primary database health diagnostics."
        action={
          <button
            type="button"
            onClick={() => refetch()}
            className="mj-btn-secondary inline-flex items-center gap-1.5 rounded-lg px-2.5 py-1.5 text-xs font-medium cursor-pointer"
          >
            <RefreshCw className={`h-3.5 w-3.5 ${isFetching ? 'animate-spin' : ''}`} />
            <span>Refresh</span>
          </button>
        }
      />

      {isLoading && !health ? (
        <CardGridSkeleton count={3} />
      ) : health ? (
        <>
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
            <StatCard
              label="API Server"
              value={health.backend.status.toUpperCase()}
              helper={`Uptime: ${health.backend.uptime_seconds}s · ${health.backend.environment}`}
              icon={Server}
            />
            <StatCard
              label="Primary Database"
              value={health.database.connected ? 'CONNECTED' : 'ERROR'}
              helper={health.database.detail}
              icon={Database}
            />
            <StatCard
              label="DB Latency"
              value={health.database.latency_ms !== null ? `${health.database.latency_ms} ms` : '—'}
              helper="SELECT 1 round-trip"
              icon={Activity}
            />
          </div>

          <section className="mj-surface rounded-xl p-4">
            <div className="mb-3 flex items-center justify-between">
              <h2 className="text-sm font-semibold">Recent Failed Jobs</h2>
              <StatusBadge status={health.recent_failed_jobs.length ? 'failed' : 'success'} label={`${health.recent_failed_jobs.length} recent`} />
            </div>
            {health.recent_failed_jobs.length === 0 ? (
              <p className="text-xs" style={{ color: 'var(--text-muted)' }}>
                No recent failed jobs recorded.
              </p>
            ) : (
              <ul className="divide-y text-xs" style={{ borderColor: 'var(--border-subtle)' }}>
                {health.recent_failed_jobs.map((job) => (
                  <li key={job.id} className="flex items-center justify-between py-2.5">
                    <span>{job.platform}: {job.error_message}</span>
                    <span style={{ color: 'var(--text-muted)' }}>
                      {new Date(job.created_at).toLocaleString()}
                    </span>
                  </li>
                ))}
              </ul>
            )}
          </section>
        </>
      ) : null}
    </div>
  )
}
