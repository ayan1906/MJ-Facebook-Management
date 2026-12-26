import { useMemo, useState } from 'react'
import { Grid, Image, List, Trash2, Upload, Video } from 'lucide-react'
import ConfirmDialog from '../components/ConfirmDialog'
import DataTable from '../components/DataTable'
import DemoDataBadge from '../components/DemoDataBadge'
import EmptyState from '../components/EmptyState'
import FilterDropdown from '../components/FilterDropdown'
import Modal from '../components/Modal'
import PageHeader from '../components/PageHeader'
import SearchInput from '../components/SearchInput'
import { DEMO_MEDIA_ITEMS } from '../data/saasDemoData'

export default function MediaLibraryPage() {
  const [items, setItems] = useState(DEMO_MEDIA_ITEMS)
  const [viewMode, setViewMode] = useState('grid')
  const [search, setSearch] = useState('')
  const [typeFilter, setTypeFilter] = useState('all')
  const [previewItem, setPreviewItem] = useState(null)
  const [deleteTarget, setDeleteTarget] = useState(null)

  const filtered = useMemo(
    () =>
      items.filter((item) => {
        if (typeFilter !== 'all' && item.type !== typeFilter) return false
        const q = search.trim().toLowerCase()
        if (!q) return true
        return item.name.toLowerCase().includes(q) || item.pageName.toLowerCase().includes(q)
      }),
    [items, search, typeFilter],
  )

  function handleUpload(e) {
    const file = e.target.files?.[0]
    if (!file) return
    const newItem = {
      id: `med-${Date.now()}`,
      name: file.name,
      type: file.type.startsWith('video/') ? 'video' : 'image',
      size: `${(file.size / 1024 / 1024).toFixed(2)} MB`,
      dimensions: 'Local preview',
      uploadedAt: 'Just now',
      pageName: 'Local Demo Upload',
      usedIn: 0,
      tone: '#27272a',
      previewUrl: URL.createObjectURL(file),
    }
    setItems((prev) => [newItem, ...prev])
    e.target.value = ''
  }

  return (
    <div className="space-y-5">
      <PageHeader
        title="Media Library"
        subtitle="Manage reusable images and videos for your Facebook posts."
        action={
          <div className="flex items-center gap-2">
            <DemoDataBadge />
            <label className="mj-btn-primary inline-flex items-center gap-1.5 rounded-lg px-3.5 py-2 text-xs font-medium cursor-pointer">
              <Upload className="h-3.5 w-3.5" />
              <span>Upload Media</span>
              <input type="file" accept="image/*,video/*" onChange={handleUpload} className="hidden" />
            </label>
          </div>
        }
      />

      <div className="mj-surface flex flex-wrap items-center gap-2.5 rounded-xl p-3">
        <SearchInput value={search} onChange={setSearch} placeholder="Search media files..." className="min-w-[200px] flex-1" />
        <FilterDropdown
          value={typeFilter}
          onChange={setTypeFilter}
          ariaLabel="Filter by file type"
          options={[
            { value: 'all', label: 'All Types' },
            { value: 'image', label: 'Images' },
            { value: 'video', label: 'Videos' },
          ]}
        />
        <div className="flex rounded-lg border p-0.5" style={{ borderColor: 'var(--border-subtle)' }}>
          <button
            type="button"
            onClick={() => setViewMode('grid')}
            aria-label="Grid view"
            className="rounded p-1.5 cursor-pointer"
            style={
              viewMode === 'grid'
                ? { backgroundColor: 'var(--bg-inverse)', color: 'var(--text-inverse)' }
                : { color: 'var(--text-secondary)' }
            }
          >
            <Grid className="h-3.5 w-3.5" />
          </button>
          <button
            type="button"
            onClick={() => setViewMode('list')}
            aria-label="List view"
            className="rounded p-1.5 cursor-pointer"
            style={
              viewMode === 'list'
                ? { backgroundColor: 'var(--bg-inverse)', color: 'var(--text-inverse)' }
                : { color: 'var(--text-secondary)' }
            }
          >
            <List className="h-3.5 w-3.5" />
          </button>
        </div>
      </div>

      {filtered.length === 0 ? (
        <EmptyState icon={Image} title="No matching media" description="Upload a file locally or clear filters." />
      ) : viewMode === 'grid' ? (
        <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-3">
          {filtered.map((item) => {
            const Icon = item.type === 'video' ? Video : Image
            return (
              <div key={item.id} className="mj-surface overflow-hidden rounded-xl">
                <button
                  type="button"
                  onClick={() => setPreviewItem(item)}
                  className="flex h-40 w-full items-center justify-center overflow-hidden border-b cursor-pointer"
                  style={{ backgroundColor: item.tone, borderColor: 'var(--border-subtle)' }}
                >
                  {item.previewUrl && item.type === 'image' ? (
                    <img src={item.previewUrl} alt={item.name} className="h-full w-full object-cover" />
                  ) : (
                    <Icon className="h-8 w-8 text-zinc-300" />
                  )}
                </button>
                <div className="p-3 space-y-2">
                  <div className="flex items-start justify-between gap-2">
                    <div className="min-w-0">
                      <p className="truncate text-xs font-semibold" style={{ color: 'var(--text-primary)' }}>
                        {item.name}
                      </p>
                      <p className="text-[11px]" style={{ color: 'var(--text-muted)' }}>
                        {item.size} · {item.dimensions}
                      </p>
                    </div>
                    <button
                      type="button"
                      onClick={() => setDeleteTarget(item)}
                      aria-label={`Delete ${item.name}`}
                      className="rounded p-1 cursor-pointer hover:opacity-75"
                      style={{ color: 'var(--text-muted)' }}
                    >
                      <Trash2 className="h-3.5 w-3.5" />
                    </button>
                  </div>
                </div>
              </div>
            )
          })}
        </div>
      ) : (
        <DataTable
          rows={filtered}
          onRowClick={setPreviewItem}
          columns={[
            { key: 'name', label: 'File Name', className: 'font-medium' },
            { key: 'type', label: 'Type', className: 'capitalize' },
            { key: 'size', label: 'Size' },
            { key: 'dimensions', label: 'Dimensions' },
            { key: 'uploadedAt', label: 'Uploaded' },
            {
              key: 'actions',
              label: '',
              render: (row) => (
                <button
                  type="button"
                  onClick={(e) => {
                    e.stopPropagation()
                    setDeleteTarget(row)
                  }}
                  className="mj-btn-secondary rounded-md p-1 cursor-pointer"
                >
                  <Trash2 className="h-3.5 w-3.5" />
                </button>
              ),
            },
          ]}
        />
      )}

      <Modal
        open={Boolean(previewItem)}
        onClose={() => setPreviewItem(null)}
        title={previewItem?.name || 'Media Preview'}
        subtitle={previewItem ? `${previewItem.size} · ${previewItem.dimensions}` : ''}
      >
        {previewItem && (
          <div className="space-y-3">
            <div
              className="flex h-56 items-center justify-center overflow-hidden rounded-xl border"
              style={{ backgroundColor: previewItem.tone, borderColor: 'var(--border-subtle)' }}
            >
              {previewItem.previewUrl && previewItem.type === 'image' ? (
                <img src={previewItem.previewUrl} alt={previewItem.name} className="h-full w-full object-contain" />
              ) : previewItem.previewUrl && previewItem.type === 'video' ? (
                <video src={previewItem.previewUrl} controls className="h-full w-full" />
              ) : previewItem.type === 'video' ? (
                <Video className="h-10 w-10 text-zinc-300" />
              ) : (
                <Image className="h-10 w-10 text-zinc-300" />
              )}
            </div>
            <p className="text-xs" style={{ color: 'var(--text-secondary)' }}>
              Page: {previewItem.pageName} · Used in {previewItem.usedIn} post(s) · Uploaded {previewItem.uploadedAt}
            </p>
          </div>
        )}
      </Modal>

      <ConfirmDialog
        open={Boolean(deleteTarget)}
        onClose={() => setDeleteTarget(null)}
        title="Delete Media File?"
        description={`Remove "${deleteTarget?.name}" from this local demo library?`}
        confirmLabel="Delete"
        onConfirm={() => {
          setItems((prev) => prev.filter((i) => i.id !== deleteTarget.id))
        }}
      />
    </div>
  )
}
