import { useMemo, useState } from 'react'
import { Link } from 'react-router-dom'
import { Copy, Edit2, FileEdit, Plus, Trash2 } from 'lucide-react'
import ConfirmDialog from '../components/ConfirmDialog'
import DemoDataBadge from '../components/DemoDataBadge'
import EmptyState from '../components/EmptyState'
import FilterDropdown from '../components/FilterDropdown'
import Modal from '../components/Modal'
import PageHeader from '../components/PageHeader'
import StatusBadge from '../components/StatusBadge'
import { DEMO_CALENDAR_POSTS, DEMO_PAGES } from '../data/saasDemoData'

export default function DraftsPage() {
  const [drafts, setDrafts] = useState(() =>
    DEMO_CALENDAR_POSTS.filter((p) => p.status === 'draft'),
  )
  const [pageFilter, setPageFilter] = useState('all')
  const [editing, setEditing] = useState(null)
  const [deleteTarget, setDeleteTarget] = useState(null)

  const filtered = useMemo(
    () => drafts.filter((d) => pageFilter === 'all' || d.pageId === pageFilter),
    [drafts, pageFilter],
  )

  function handleDuplicate(draft) {
    setDrafts((prev) => [
      { ...draft, id: `draft-${Date.now()}`, title: `${draft.title} (Copy)` },
      ...prev,
    ])
  }

  return (
    <div className="space-y-5">
      <PageHeader
        title="Drafts"
        subtitle="Work-in-progress Facebook post drafts saved locally for preview."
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

      <div className="mj-surface flex flex-wrap items-center justify-between gap-2 rounded-xl p-3">
        <span className="text-xs" style={{ color: 'var(--text-secondary)' }}>
          {filtered.length} draft{filtered.length === 1 ? '' : 's'}
        </span>
        <FilterDropdown
          value={pageFilter}
          onChange={setPageFilter}
          ariaLabel="Filter drafts by page"
          options={[
            { value: 'all', label: 'All Demo Pages' },
            ...DEMO_PAGES.map((p) => ({ value: p.id, label: p.name })),
          ]}
        />
      </div>

      {filtered.length === 0 ? (
        <EmptyState icon={FileEdit} title="No drafts available" description="Create a post and save it as a draft." />
      ) : (
        <div className="grid grid-cols-1 gap-4 md:grid-cols-2 lg:grid-cols-3">
          {filtered.map((draft) => (
            <div key={draft.id} className="mj-surface flex flex-col justify-between gap-4 rounded-xl p-4">
              <div className="space-y-2">
                <div className="flex items-start justify-between gap-2">
                  <h3 className="text-sm font-semibold" style={{ color: 'var(--text-primary)' }}>
                    {draft.title}
                  </h3>
                  <StatusBadge status="pending" label="Draft" />
                </div>
                <p className="text-xs leading-relaxed" style={{ color: 'var(--text-secondary)' }}>
                  {draft.caption}
                </p>
                <p className="text-[11px]" style={{ color: 'var(--text-muted)' }}>
                  {draft.pageName} · {draft.type}
                </p>
              </div>
              <div className="flex flex-wrap gap-1.5 border-t pt-3" style={{ borderColor: 'var(--border-subtle)' }}>
                <button
                  type="button"
                  onClick={() => setEditing({ ...draft })}
                  className="mj-btn-secondary inline-flex items-center gap-1 rounded-md px-2.5 py-1 text-[11px] cursor-pointer"
                >
                  <Edit2 className="h-3 w-3" />
                  Edit
                </button>
                <button
                  type="button"
                  onClick={() => handleDuplicate(draft)}
                  className="mj-btn-secondary inline-flex items-center gap-1 rounded-md px-2.5 py-1 text-[11px] cursor-pointer"
                >
                  <Copy className="h-3 w-3" />
                  Duplicate
                </button>
                <button
                  type="button"
                  onClick={() => setDeleteTarget(draft)}
                  className="mj-btn-secondary inline-flex items-center gap-1 rounded-md px-2.5 py-1 text-[11px] cursor-pointer"
                >
                  <Trash2 className="h-3 w-3" />
                  Delete
                </button>
              </div>
            </div>
          ))}
        </div>
      )}

      <Modal
        open={Boolean(editing)}
        onClose={() => setEditing(null)}
        title="Edit Draft (Demo)"
        footer={
          <>
            <button type="button" onClick={() => setEditing(null)} className="mj-btn-secondary rounded-lg px-3 py-1.5 text-xs cursor-pointer">
              Cancel
            </button>
            <button
              type="button"
              onClick={() => {
                setDrafts((prev) => prev.map((d) => (d.id === editing.id ? editing : d)))
                setEditing(null)
              }}
              className="mj-btn-primary rounded-lg px-3 py-1.5 text-xs cursor-pointer"
            >
              Save Draft
            </button>
          </>
        }
      >
        {editing && (
          <div className="space-y-3">
            <input
              type="text"
              value={editing.title}
              onChange={(e) => setEditing((d) => ({ ...d, title: e.target.value }))}
              className="mj-input w-full rounded-lg px-3 py-2 text-sm"
            />
            <textarea
              rows={4}
              value={editing.caption}
              onChange={(e) => setEditing((d) => ({ ...d, caption: e.target.value }))}
              className="mj-input w-full rounded-lg px-3 py-2 text-sm"
            />
          </div>
        )}
      </Modal>

      <ConfirmDialog
        open={Boolean(deleteTarget)}
        onClose={() => setDeleteTarget(null)}
        title="Delete Draft?"
        description={`Delete "${deleteTarget?.title}" from this local demo view?`}
        confirmLabel="Delete"
        onConfirm={() => setDrafts((prev) => prev.filter((d) => d.id !== deleteTarget.id))}
      />
    </div>
  )
}
