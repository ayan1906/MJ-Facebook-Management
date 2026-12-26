import { useMemo, useState } from 'react'
import { Link } from 'react-router-dom'
import { CalendarClock, Edit2, Plus, Trash2 } from 'lucide-react'
import ConfirmDialog from '../components/ConfirmDialog'
import DataTable from '../components/DataTable'
import DemoDataBadge from '../components/DemoDataBadge'
import FilterDropdown from '../components/FilterDropdown'
import Modal from '../components/Modal'
import PageHeader from '../components/PageHeader'
import SearchInput from '../components/SearchInput'
import StatusBadge from '../components/StatusBadge'
import { DEMO_CALENDAR_POSTS, DEMO_PAGES } from '../data/saasDemoData'

export default function ScheduledPostsPage() {
  const [posts, setPosts] = useState(() =>
    DEMO_CALENDAR_POSTS.filter((p) => p.status === 'scheduled'),
  )
  const [search, setSearch] = useState('')
  const [pageFilter, setPageFilter] = useState('all')
  const [editing, setEditing] = useState(null)
  const [cancelTarget, setCancelTarget] = useState(null)

  const filtered = useMemo(
    () =>
      posts.filter((p) => {
        if (pageFilter !== 'all' && p.pageId !== pageFilter) return false
        const q = search.trim().toLowerCase()
        if (!q) return true
        return p.title.toLowerCase().includes(q) || p.caption.toLowerCase().includes(q)
      }),
    [posts, search, pageFilter],
  )

  return (
    <div className="space-y-5">
      <PageHeader
        title="Scheduled Posts"
        subtitle="Manage upcoming demo posts queued for publication."
        action={
          <div className="flex items-center gap-2">
            <DemoDataBadge />
            <Link
              to="/create-post"
              className="mj-btn-primary inline-flex items-center gap-1.5 rounded-lg px-3.5 py-2 text-xs font-medium"
            >
              <Plus className="h-3.5 w-3.5" />
              <span>Create Post</span>
            </Link>
          </div>
        }
      />

      <div className="mj-surface flex flex-wrap gap-2.5 rounded-xl p-3">
        <SearchInput value={search} onChange={setSearch} placeholder="Search scheduled posts..." className="min-w-[200px] flex-1" />
        <FilterDropdown
          value={pageFilter}
          onChange={setPageFilter}
          ariaLabel="Filter by page"
          options={[
            { value: 'all', label: 'All Demo Pages' },
            ...DEMO_PAGES.map((p) => ({ value: p.id, label: p.name })),
          ]}
        />
      </div>

      <DataTable
        rows={filtered}
        emptyIcon={CalendarClock}
        emptyTitle="No scheduled posts"
        emptyDescription="Create a post and schedule it to see it here."
        columns={[
          {
            key: 'title',
            label: 'Post Preview',
            render: (row) => (
              <div className="max-w-md space-y-0.5">
                <p className="font-semibold" style={{ color: 'var(--text-primary)' }}>{row.title}</p>
                <p className="line-clamp-1" style={{ color: 'var(--text-secondary)' }}>{row.caption}</p>
              </div>
            ),
          },
          { key: 'pageName', label: 'Target Page', className: 'whitespace-nowrap' },
          {
            key: 'when',
            label: 'Scheduled For',
            render: (row) => (
              <span className="whitespace-nowrap" style={{ color: 'var(--text-secondary)' }}>
                {row.date} · {row.time}
              </span>
            ),
          },
          {
            key: 'status',
            label: 'Status',
            render: (row) => <StatusBadge status="pending" label={row.status} />,
          },
          {
            key: 'actions',
            label: 'Actions',
            render: (row) => (
              <div className="flex items-center gap-1.5">
                <button
                  type="button"
                  onClick={() => setEditing({ ...row })}
                  className="mj-btn-secondary inline-flex items-center gap-1 rounded-md px-2 py-1 text-[11px] cursor-pointer"
                >
                  <Edit2 className="h-3 w-3" />
                  Edit
                </button>
                <button
                  type="button"
                  onClick={() => setCancelTarget(row)}
                  className="mj-btn-secondary inline-flex items-center gap-1 rounded-md px-2 py-1 text-[11px] cursor-pointer"
                >
                  <Trash2 className="h-3 w-3" />
                  Cancel
                </button>
              </div>
            ),
          },
        ]}
      />

      <Modal
        open={Boolean(editing)}
        onClose={() => setEditing(null)}
        title="Edit Scheduled Post (Demo)"
        footer={
          <>
            <button type="button" onClick={() => setEditing(null)} className="mj-btn-secondary rounded-lg px-3 py-1.5 text-xs cursor-pointer">
              Cancel
            </button>
            <button
              type="button"
              onClick={() => {
                setPosts((prev) => prev.map((p) => (p.id === editing.id ? editing : p)))
                setEditing(null)
              }}
              className="mj-btn-primary rounded-lg px-3 py-1.5 text-xs cursor-pointer"
            >
              Save Changes
            </button>
          </>
        }
      >
        {editing && (
          <div className="space-y-3">
            <input
              type="text"
              value={editing.title}
              onChange={(e) => setEditing((p) => ({ ...p, title: e.target.value }))}
              className="mj-input w-full rounded-lg px-3 py-2 text-sm"
            />
            <textarea
              rows={3}
              value={editing.caption}
              onChange={(e) => setEditing((p) => ({ ...p, caption: e.target.value }))}
              className="mj-input w-full rounded-lg px-3 py-2 text-sm"
            />
            <div className="grid grid-cols-2 gap-3">
              <input
                type="date"
                value={editing.date}
                onChange={(e) => setEditing((p) => ({ ...p, date: e.target.value }))}
                className="mj-input rounded-lg px-3 py-2 text-sm"
              />
              <input
                type="time"
                value={editing.time}
                onChange={(e) => setEditing((p) => ({ ...p, time: e.target.value }))}
                className="mj-input rounded-lg px-3 py-2 text-sm"
              />
            </div>
          </div>
        )}
      </Modal>

      <ConfirmDialog
        open={Boolean(cancelTarget)}
        onClose={() => setCancelTarget(null)}
        title="Cancel Scheduled Post?"
        description={`Remove "${cancelTarget?.title}" from the local demo schedule?`}
        confirmLabel="Cancel Schedule"
        onConfirm={() => {
          setPosts((prev) => prev.filter((p) => p.id !== cancelTarget.id))
        }}
      />
    </div>
  )
}
