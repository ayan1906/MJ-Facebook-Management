import { useState } from 'react'
import { keepPreviousData, useQuery } from '@tanstack/react-query'
import { FileText, RefreshCw } from 'lucide-react'
import EmptyState from '../../components/EmptyState'
import PageHeader from '../../components/PageHeader'
import StatusBadge from '../../components/StatusBadge'
import { TableSkeleton } from '../../components/TableSkeleton'
import { useAuth } from '../../hooks/useAuth'
import { STALE_TIME } from '../../lib/queryClient'
import { adminApi } from '../../services/adminApi'

export default function AdminActivityLogsPage() {
  const { user } = useAuth()
  const [actionType, setActionType] = useState('all')

  const { data, isLoading, isFetching, refetch } = useQuery({
    queryKey: ['admin', user?.id, 'activity-logs', { actionType }],
    queryFn: ({ signal }) => adminApi.listActivityLogs({ action_type: actionType }, { signal }),
    staleTime: STALE_TIME.LIST,
    placeholderData: keepPreviousData,
  })

  const items = data?.items || []

  return (
    <div className="space-y-4">
      <PageHeader
        title="Activity Logs"
        subtitle="Immutable audit trail of privileged Super Admin actions."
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

      <div className="mj-surface rounded-xl p-3">
        <select
          value={actionType}
          onChange={(e) => setActionType(e.target.value)}
          className="mj-input rounded-lg px-3 py-1.5 text-sm"
        >
          <option value="all">All Action Types</option>
          <option value="suspend_user">Suspend User</option>
          <option value="reactivate_user">Reactivate User</option>
          <option value="delete_user">Delete User</option>
          <option value="suspend_workspace">Suspend Workspace</option>
          <option value="pause_automation">Pause Automation</option>
          <option value="resume_automation">Resume Automation</option>
          <option value="update_global_settings">Update Global Settings</option>
        </select>
      </div>

      {isLoading && !data ? (
        <TableSkeleton rows={5} columns={5} />
      ) : items.length === 0 ? (
        <EmptyState
          icon={FileText}
          title="No activity logs yet"
          description="Administrative actions will be recorded here automatically."
        />
      ) : (
        <div className="mj-surface overflow-x-auto rounded-xl">
          <table className="min-w-full divide-y text-left text-sm" style={{ borderColor: 'var(--border-subtle)' }}>
            <thead className="text-[11px] uppercase" style={{ backgroundColor: 'var(--bg-subtle)', color: 'var(--text-muted)' }}>
              <tr>
                <th className="px-4 py-3">Admin</th>
                <th className="px-4 py-3">Action</th>
                <th className="px-4 py-3">Target</th>
                <th className="px-4 py-3">Result</th>
                <th className="px-4 py-3">Timestamp</th>
              </tr>
            </thead>
            <tbody className="divide-y" style={{ borderColor: 'var(--border-subtle)' }}>
              {items.map((log) => (
                <tr key={log.id} style={{ borderColor: 'var(--border-subtle)' }}>
                  <td className="px-4 py-3 text-xs font-medium">{log.admin_email || log.admin_user_id || 'System'}</td>
                  <td className="px-4 py-3 text-xs">{log.action_type}</td>
                  <td className="px-4 py-3 text-xs" style={{ color: 'var(--text-secondary)' }}>
                    {log.target_type} {log.target_id ? `(${log.target_id.slice(0, 8)}…)` : ''}
                  </td>
                  <td className="px-4 py-3">
                    <StatusBadge status={log.result === 'success' ? 'success' : 'failed'} label={log.result} />
                  </td>
                  <td className="px-4 py-3 text-xs" style={{ color: 'var(--text-muted)' }}>
                    {new Date(log.created_at).toLocaleString()}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  )
}
