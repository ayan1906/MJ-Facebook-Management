import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Megaphone, Plus } from 'lucide-react'
import EmptyState from '../../components/EmptyState'
import PageHeader from '../../components/PageHeader'
import StatusBadge from '../../components/StatusBadge'
import { TableSkeleton } from '../../components/TableSkeleton'
import { useAuth } from '../../hooks/useAuth'
import { STALE_TIME } from '../../lib/queryClient'
import { adminApi } from '../../services/adminApi'

export default function AdminAnnouncementsPage() {
  const { user } = useAuth()
  const queryClient = useQueryClient()
  const [form, setForm] = useState({ title: '', body: '', is_published: true })

  const { data, isLoading } = useQuery({
    queryKey: ['admin', user?.id, 'announcements'],
    queryFn: ({ signal }) => adminApi.listAnnouncements({ signal }),
    staleTime: STALE_TIME.LIST,
  })

  const createMutation = useMutation({
    mutationFn: (payload) => adminApi.createAnnouncement(payload),
    onSuccess: () => {
      setForm({ title: '', body: '', is_published: true })
      queryClient.invalidateQueries({ queryKey: ['admin', user?.id, 'announcements'] })
    },
  })

  const toggleMutation = useMutation({
    mutationFn: ({ id, is_published }) => adminApi.updateAnnouncement(id, { is_published }),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['admin', user?.id, 'announcements'] })
    },
  })

  const items = data?.items || []

  function handleCreate(e) {
    e.preventDefault()
    if (!form.title.trim() || !form.body.trim()) return
    createMutation.mutate(form)
  }

  return (
    <div className="space-y-5">
      <PageHeader
        title="Announcements"
        subtitle="Create and publish platform announcements visible on customer dashboards."
      />

      <div className="grid grid-cols-1 gap-5 lg:grid-cols-12">
        <form onSubmit={handleCreate} className="mj-surface space-y-3 rounded-xl p-4 lg:col-span-4 self-start">
          <h2 className="text-sm font-semibold">New Announcement</h2>
          <input
            type="text"
            value={form.title}
            onChange={(e) => setForm((s) => ({ ...s, title: e.target.value }))}
            placeholder="Title"
            required
            className="mj-input w-full rounded-lg px-3 py-1.5 text-sm"
          />
          <textarea
            rows={3}
            value={form.body}
            onChange={(e) => setForm((s) => ({ ...s, body: e.target.value }))}
            placeholder="Announcement details..."
            required
            className="mj-input w-full rounded-lg px-3 py-1.5 text-sm"
          />
          <label className="flex items-center gap-2 text-xs cursor-pointer" style={{ color: 'var(--text-secondary)' }}>
            <input
              type="checkbox"
              checked={form.is_published}
              onChange={(e) => setForm((s) => ({ ...s, is_published: e.target.checked }))}
            />
            Publish immediately
          </label>
          <button
            type="submit"
            disabled={createMutation.isPending}
            className="mj-btn-primary inline-flex items-center gap-1.5 rounded-lg px-3.5 py-1.5 text-xs font-medium cursor-pointer"
          >
            <Plus className="h-3.5 w-3.5" />
            Save Announcement
          </button>
        </form>

        <div className="space-y-3 lg:col-span-8">
          {isLoading && !data ? (
            <TableSkeleton rows={3} columns={3} />
          ) : items.length === 0 ? (
            <EmptyState
              icon={Megaphone}
              title="No announcements yet"
              description="Create an announcement to notify customers."
            />
          ) : (
            items.map((ann) => (
              <div key={ann.id} className="mj-surface flex items-start justify-between gap-4 rounded-xl p-4">
                <div>
                  <div className="flex items-center gap-2">
                    <p className="text-sm font-semibold">{ann.title}</p>
                    <StatusBadge
                      status={ann.is_published ? 'success' : 'pending'}
                      label={ann.is_published ? 'Published' : 'Draft'}
                    />
                  </div>
                  <p className="mt-1 text-xs" style={{ color: 'var(--text-secondary)' }}>
                    {ann.body}
                  </p>
                </div>
                <button
                  type="button"
                  disabled={toggleMutation.isPending}
                  onClick={() => toggleMutation.mutate({ id: ann.id, is_published: !ann.is_published })}
                  className="mj-btn-secondary shrink-0 rounded-lg px-2.5 py-1 text-xs cursor-pointer"
                >
                  {ann.is_published ? 'Unpublish' : 'Publish'}
                </button>
              </div>
            ))
          )}
        </div>
      </div>
    </div>
  )
}
