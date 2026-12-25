import { useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { BarChart3 } from 'lucide-react'
import EmptyState from '../../components/EmptyState'
import PageHeader from '../../components/PageHeader'
import StatCard from '../../components/StatCard'
import { CardGridSkeleton } from '../../components/TableSkeleton'
import { useAuth } from '../../hooks/useAuth'
import { STALE_TIME } from '../../lib/queryClient'
import { adminApi } from '../../services/adminApi'

export default function AdminAnalyticsPage({ initialTab = 'platform', title = 'Platform Analytics' }) {
  const { user } = useAuth()
  const [tab, setTab] = useState(initialTab)

  const { data, isLoading } = useQuery({
    queryKey: ['admin', user?.id, 'analytics'],
    queryFn: async ({ signal }) => {
      const [messages, comments, usage] = await Promise.all([
        adminApi.getMessageAnalytics({ signal }),
        adminApi.getCommentAnalytics({ signal }),
        adminApi.getUsageReports({ signal }),
      ])
      return { messages, comments, usage }
    },
    staleTime: STALE_TIME.DASHBOARD,
  })

  const messages = data?.messages
  const comments = data?.comments
  const usage = data?.usage

  return (
    <div className="space-y-5">
      <PageHeader
        title={title}
        subtitle="Real database-backed analytics across messages, comments, and workspace usage."
      />

      <div className="flex flex-wrap gap-2 border-b pb-3" style={{ borderColor: 'var(--border-subtle)' }}>
        {[
          { id: 'platform', label: 'Platform Overview' },
          { id: 'messages', label: 'Message Analytics' },
          { id: 'comments', label: 'Comment Analytics' },
          { id: 'usage', label: 'Usage Reports' },
        ].map((item) => (
          <button
            key={item.id}
            type="button"
            onClick={() => setTab(item.id)}
            className={`rounded-lg px-3 py-1.5 text-xs font-medium cursor-pointer ${
              tab === item.id ? 'mj-btn-primary' : 'mj-btn-secondary'
            }`}
          >
            {item.label}
          </button>
        ))}
      </div>

      {isLoading && !data ? (
        <CardGridSkeleton count={6} />
      ) : (
        <>
          {(tab === 'platform' || tab === 'messages') && messages && (
            <section className="space-y-3">
              <h2 className="text-sm font-semibold">Messenger Processing</h2>
              <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
                <StatCard label="Total Messages" value={messages.total} />
                <StatCard label="Successful" value={messages.success} />
                <StatCard label="Failed" value={messages.failed} />
              </div>
              {messages.by_workspace.length === 0 && (
                <EmptyState icon={BarChart3} title="No message analytics yet" description="Message metrics will populate as reply logs are recorded." />
              )}
            </section>
          )}

          {(tab === 'platform' || tab === 'comments') && comments && (
            <section className="space-y-3">
              <h2 className="text-sm font-semibold">Comment Processing</h2>
              <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
                <StatCard label="Total Comments" value={comments.total} />
                <StatCard label="Successful" value={comments.success} />
                <StatCard label="Failed" value={comments.failed} />
              </div>
            </section>
          )}

          {(tab === 'platform' || tab === 'usage') && usage && (
            <section className="mj-surface rounded-xl p-4 space-y-3">
              <h2 className="text-sm font-semibold">Usage by Workspace</h2>
              {usage.by_workspace.length === 0 ? (
                <p className="text-xs" style={{ color: 'var(--text-muted)' }}>No workspace usage recorded yet.</p>
              ) : (
                <ul className="divide-y text-xs" style={{ borderColor: 'var(--border-subtle)' }}>
                  {usage.by_workspace.map((row) => (
                    <li key={row.workspace_id} className="flex items-center justify-between py-2">
                      <span>{row.workspace}</span>
                      <span className="font-semibold">{row.total_replies} replies</span>
                    </li>
                  ))}
                </ul>
              )}
            </section>
          )}
        </>
      )}
    </div>
  )
}
