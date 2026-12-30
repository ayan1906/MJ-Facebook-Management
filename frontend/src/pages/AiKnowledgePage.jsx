import { useRef, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import {
  AlertTriangle,
  BookOpen,
  Check,
  FileText,
  Pencil,
  Plus,
  RefreshCw,
  Search,
  Trash2,
  Upload,
} from 'lucide-react'
import ConfirmDialog from '../components/ConfirmDialog'
import EmptyState from '../components/EmptyState'
import FilterDropdown from '../components/FilterDropdown'
import PageHeader from '../components/PageHeader'
import SearchInput from '../components/SearchInput'
import StatCard from '../components/StatCard'
import StatusBadge from '../components/StatusBadge'
import { TableSkeleton } from '../components/TableSkeleton'
import { useAuth } from '../hooks/useAuth'
import { knowledgeApi } from '../services/knowledgeApi'
import { teamApi } from '../services/teamApi'

const CATEGORY_OPTIONS = [
  { value: 'shop_info', label: 'Shop Info' },
  { value: 'address_contact', label: 'Address & Contact' },
  { value: 'products', label: 'Products & Services' },
  { value: 'delivery', label: 'Delivery Charges' },
  { value: 'returns', label: 'Return & Refund' },
  { value: 'faqs', label: 'FAQs' },
  { value: 'custom', label: 'Custom Knowledge' },
]

const CATEGORY_LABEL = Object.fromEntries(CATEGORY_OPTIONS.map((c) => [c.value, c.label]))
const MAX_PDF_BYTES = 10 * 1024 * 1024

function fileToBase64(file) {
  return new Promise((resolve, reject) => {
    const reader = new FileReader()
    reader.onload = () => {
      const result = String(reader.result || '')
      resolve(result.includes(',') ? result.split(',', 2)[1] : result)
    }
    reader.onerror = () => reject(new Error('Could not read PDF file.'))
    reader.readAsDataURL(file)
  })
}

function formatBytes(bytes) {
  if (!bytes) return '0 KB'
  if (bytes < 1024 * 1024) return `${Math.max(1, Math.round(bytes / 1024))} KB`
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`
}

function formatApiError(err, fallback) {
  const detail = err?.response?.data?.detail
  return typeof detail === 'string' ? detail : fallback
}

function docBadgeType(status) {
  if (status === 'completed') return 'connected'
  if (status === 'failed') return 'failed'
  return 'pending'
}

export default function AiKnowledgePage() {
  const { user } = useAuth()
  const queryClient = useQueryClient()
  const fileInputRef = useRef(null)

  const [activeTab, setActiveTab] = useState('manual')
  const [search, setSearch] = useState('')
  const [categoryFilter, setCategoryFilter] = useState('all')
  const [editingItem, setEditingItem] = useState(null)
  const [form, setForm] = useState({
    category: 'shop_info',
    title: '',
    price_label: '',
    content: '',
  })
  const [pdfTitle, setPdfTitle] = useState('')
  const [ragQuery, setRagQuery] = useState('')
  const [ragTopK, setRagTopK] = useState(4)
  const [ragThreshold, setRagThreshold] = useState(0.35)
  const [ragResults, setRagResults] = useState(null)
  const [notice, setNotice] = useState('')
  const [errorMsg, setErrorMsg] = useState('')
  const [deleteTarget, setDeleteTarget] = useState(null)

  const teamQuery = useQuery({
    queryKey: ['customer', user?.id, 'team-overview'],
    queryFn: ({ signal }) => teamApi.getOverview({ signal }),
    staleTime: 30_000,
  })
  const isViewer = (teamQuery.data?.role || 'OWNER') === 'VIEWER'

  const overviewQuery = useQuery({
    queryKey: ['customer', user?.id, 'knowledge-overview'],
    queryFn: ({ signal }) => knowledgeApi.overview({ signal }),
    staleTime: 10_000,
  })

  const itemsQuery = useQuery({
    queryKey: ['customer', user?.id, 'knowledge-items', categoryFilter, search],
    queryFn: ({ signal }) =>
      knowledgeApi.listItems(
        {
          ...(categoryFilter !== 'all' ? { category: categoryFilter } : {}),
          ...(search.trim() ? { search: search.trim() } : {}),
        },
        { signal },
      ),
    staleTime: 5_000,
  })

  const docsQuery = useQuery({
    queryKey: ['customer', user?.id, 'knowledge-documents', search],
    queryFn: ({ signal }) =>
      knowledgeApi.listDocuments(
        { ...(search.trim() ? { search: search.trim() } : {}) },
        { signal },
      ),
    staleTime: 5_000,
  })

  function invalidateAll() {
    queryClient.invalidateQueries({ queryKey: ['customer', user?.id, 'knowledge-overview'] })
    queryClient.invalidateQueries({ queryKey: ['customer', user?.id, 'knowledge-items'] })
    queryClient.invalidateQueries({ queryKey: ['customer', user?.id, 'knowledge-documents'] })
  }

  function resetForm() {
    setEditingItem(null)
    setForm({ category: 'shop_info', title: '', price_label: '', content: '' })
  }

  const saveItemMutation = useMutation({
    mutationFn: (payload) =>
      editingItem
        ? knowledgeApi.updateItem(editingItem.id, payload)
        : knowledgeApi.createItem(payload),
    onSuccess: (res) => {
      setErrorMsg('')
      setNotice(
        res?.index_warning
          ? `Saved! Embedding skipped: ${res.index_warning}`
          : editingItem
            ? 'Knowledge entry updated and re-indexed.'
            : 'Knowledge entry saved and indexed.',
      )
      resetForm()
      invalidateAll()
    },
    onError: (err) => setErrorMsg(formatApiError(err, 'Unable to save knowledge entry.')),
  })

  const uploadDocMutation = useMutation({
    mutationFn: async (file) => {
      const file_base64 = await fileToBase64(file)
      return knowledgeApi.uploadDocument({
        title: pdfTitle.trim() || file.name,
        filename: file.name,
        content_type: file.type || 'application/pdf',
        file_base64,
      })
    },
    onSuccess: (doc) => {
      setPdfTitle('')
      if (fileInputRef.current) fileInputRef.current.value = ''
      invalidateAll()
      if (doc.status === 'completed') {
        setErrorMsg('')
        const modeNote = doc.embedding_provider === 'lexical' ? ' · keyword search' : ''
        setNotice(`Indexed "${doc.title}" (${doc.chunk_count} chunks${modeNote}).`)
      } else {
        setNotice('')
        setErrorMsg(doc.error_message || 'PDF uploaded, but indexing failed.')
      }
    },
    onError: (err) => setErrorMsg(formatApiError(err, 'Unable to upload PDF document.')),
  })

  const reindexDocMutation = useMutation({
    mutationFn: (id) => knowledgeApi.reindexDocument(id),
    onSuccess: (doc) => {
      invalidateAll()
      if (doc.status === 'completed') {
        setErrorMsg('')
        const modeNote = doc.embedding_provider === 'lexical' ? ' · keyword search' : ''
        setNotice(`Re-indexed "${doc.title}" (${doc.chunk_count} chunks${modeNote}).`)
      } else {
        setNotice('')
        setErrorMsg(doc.error_message || 'Re-indexing failed.')
      }
    },
    onError: (err) => setErrorMsg(formatApiError(err, 'Unable to re-index PDF document.')),
  })

  const deleteMutation = useMutation({
    mutationFn: (target) =>
      target.kind === 'doc'
        ? knowledgeApi.deleteDocument(target.id)
        : knowledgeApi.deleteItem(target.id),
    onSuccess: () => {
      setDeleteTarget(null)
      setNotice('Deleted successfully.')
      setErrorMsg('')
      invalidateAll()
    },
    onError: (err) => setErrorMsg(formatApiError(err, 'Unable to delete item.')),
  })

  const retrieveMutation = useMutation({
    mutationFn: (payload) => knowledgeApi.retrieve(payload),
    onSuccess: (res) => {
      setErrorMsg('')
      setRagResults(res)
    },
    onError: (err) => setErrorMsg(formatApiError(err, 'RAG search failed.')),
  })

  function handlePdfSelect(e) {
    const file = e.target.files?.[0]
    if (!file) return
    if (!file.name.toLowerCase().endsWith('.pdf')) {
      setErrorMsg('Only .pdf files are supported.')
      e.target.value = ''
      return
    }
    if (file.size > MAX_PDF_BYTES) {
      setErrorMsg('PDF file exceeds the 10 MB limit.')
      e.target.value = ''
      return
    }
    setErrorMsg('')
    setNotice('')
    uploadDocMutation.mutate(file)
  }

  function handleSaveManual(e) {
    e.preventDefault()
    if (!form.title.trim() || !form.content.trim()) {
      setErrorMsg('Title and content are required.')
      return
    }
    saveItemMutation.mutate({
      category: form.category,
      title: form.title.trim(),
      content: form.content.trim(),
      price_label: form.price_label.trim() || null,
    })
  }

  const overview = overviewQuery.data
  const embedding = overview?.embedding
  const items = itemsQuery.data?.items || []
  const docs = docsQuery.data?.items || []

  return (
    <div className="space-y-5">
      <PageHeader
        title="AI Knowledge Base"
        subtitle="Workspace-isolated manual facts and private PDF RAG used to ground AI replies."
        action={
          <button
            type="button"
            onClick={invalidateAll}
            className="mj-btn-secondary inline-flex items-center gap-1.5 rounded-lg px-3 py-2 text-xs font-medium cursor-pointer"
          >
            <RefreshCw className="h-3.5 w-3.5" aria-hidden="true" />
            Refresh
          </button>
        }
      />

      <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
        <StatCard label="Manual Entries" value={overview?.manual_count ?? 0} />
        <StatCard label="PDF Documents" value={overview?.document_count ?? 0} />
        <StatCard label="Indexed PDFs" value={overview?.document_completed_count ?? 0} />
        <StatCard
          label={overview?.retrieval_mode === 'keyword' ? 'Keyword Chunks' : 'Indexed Chunks'}
          value={overview?.total_chunk_count ?? overview?.embedded_chunk_count ?? 0}
        />
      </div>

      {embedding && !embedding.ready && (
        <div
          role="status"
          className="flex items-start gap-2 rounded-xl border px-4 py-3 text-xs"
          style={{
            backgroundColor: 'var(--bg-subtle)',
            borderColor: 'var(--border-strong)',
            color: 'var(--text-primary)',
          }}
        >
          <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" />
          <span>
            <strong>Keyword search mode active.</strong> PDFs and manual entries are indexed and searchable for AI replies without an embedding key (XKIRO supports chat only). Add a Gemini, OpenAI, or OpenRouter key in AI Settings to upgrade to semantic vector search.
          </span>
        </div>
      )}

      {errorMsg && errorMsg !== embedding?.message && (
        <div
          role="alert"
          className="flex items-center justify-between gap-2 rounded-xl border px-4 py-3 text-xs font-medium"
          style={{
            backgroundColor: 'var(--bg-offwhite)',
            borderColor: 'var(--border-strong)',
            color: 'var(--text-on-offwhite)',
          }}
        >
          <span>{errorMsg}</span>
          <button type="button" onClick={() => setErrorMsg('')} className="text-[11px] underline cursor-pointer">
            Dismiss
          </button>
        </div>
      )}

      {notice && (
        <div
          role="status"
          className="flex items-center justify-between gap-2 rounded-xl border px-4 py-3 text-xs font-medium"
          style={{
            backgroundColor: 'var(--bg-subtle)',
            borderColor: 'var(--border-strong)',
            color: 'var(--text-primary)',
          }}
        >
          <span className="flex items-center gap-2">
            <Check className="h-4 w-4 shrink-0" aria-hidden="true" />
            {notice}
          </span>
          <button type="button" onClick={() => setNotice('')} className="text-[11px] underline cursor-pointer">
            Dismiss
          </button>
        </div>
      )}

      <div className="flex flex-wrap gap-2 border-b" style={{ borderColor: 'var(--border-subtle)' }}>
        {[
          { id: 'manual', label: 'Manual Knowledge' },
          { id: 'pdfs', label: 'PDF Documents' },
          { id: 'search', label: 'Test RAG Search' },
        ].map((tab) => {
          const active = activeTab === tab.id
          return (
            <button
              key={tab.id}
              type="button"
              onClick={() => setActiveTab(tab.id)}
              className="border-b-2 px-3 py-2.5 text-xs font-semibold cursor-pointer"
              style={{
                borderColor: active ? 'var(--bg-inverse)' : 'transparent',
                color: active ? 'var(--text-primary)' : 'var(--text-muted)',
              }}
            >
              {tab.label}
            </button>
          )
        })}
      </div>

      {activeTab === 'manual' && (
        <div className="grid grid-cols-1 gap-5 lg:grid-cols-12">
          <form onSubmit={handleSaveManual} className="mj-surface space-y-3 self-start rounded-xl p-4 lg:col-span-4">
            <h2 className="text-sm font-semibold" style={{ color: 'var(--text-primary)' }}>
              {editingItem ? 'Edit Entry' : 'Add Manual Entry'}
            </h2>
            <div>
              <label className="mb-1 block text-xs font-medium" style={{ color: 'var(--text-secondary)' }}>
                Category
              </label>
              <FilterDropdown
                value={form.category}
                onChange={(val) => setForm((f) => ({ ...f, category: val }))}
                ariaLabel="Knowledge category"
                className="w-full"
                options={CATEGORY_OPTIONS}
              />
            </div>
            <div>
              <label htmlFor="kb-title" className="mb-1 block text-xs font-medium" style={{ color: 'var(--text-secondary)' }}>
                Title
              </label>
              <input
                id="kb-title"
                type="text"
                required
                disabled={isViewer}
                value={form.title}
                onChange={(e) => setForm((f) => ({ ...f, title: e.target.value }))}
                placeholder="e.g. Dhaka Delivery Charge"
                className="mj-input w-full rounded-lg px-3 py-2 text-xs"
              />
            </div>
            <div>
              <label htmlFor="kb-price" className="mb-1 block text-xs font-medium" style={{ color: 'var(--text-secondary)' }}>
                Price Label (optional)
              </label>
              <input
                id="kb-price"
                type="text"
                disabled={isViewer}
                value={form.price_label}
                onChange={(e) => setForm((f) => ({ ...f, price_label: e.target.value }))}
                placeholder="e.g. ৳80 inside Dhaka"
                className="mj-input w-full rounded-lg px-3 py-2 text-xs"
              />
            </div>
            <div>
              <label htmlFor="kb-content" className="mb-1 block text-xs font-medium" style={{ color: 'var(--text-secondary)' }}>
                Details
              </label>
              <textarea
                id="kb-content"
                rows={5}
                required
                disabled={isViewer}
                value={form.content}
                onChange={(e) => setForm((f) => ({ ...f, content: e.target.value }))}
                placeholder="Write verified facts only..."
                className="mj-input w-full rounded-lg px-3 py-2 text-xs"
              />
            </div>
            {!isViewer && (
              <div className="flex gap-2">
                <button
                  type="submit"
                  disabled={saveItemMutation.isPending}
                  className="mj-btn-primary inline-flex items-center gap-1.5 rounded-lg px-3.5 py-2 text-xs font-medium cursor-pointer disabled:opacity-50"
                >
                  <Plus className="h-3.5 w-3.5" aria-hidden="true" />
                  {saveItemMutation.isPending ? 'Saving...' : editingItem ? 'Update' : 'Save Entry'}
                </button>
                {editingItem && (
                  <button type="button" onClick={resetForm} className="mj-btn-secondary rounded-lg px-3 py-2 text-xs cursor-pointer">
                    Cancel
                  </button>
                )}
              </div>
            )}
          </form>

          <div className="space-y-3 lg:col-span-8">
            <div className="mj-surface flex flex-wrap gap-2.5 rounded-xl p-3">
              <SearchInput value={search} onChange={setSearch} placeholder="Search knowledge entries..." className="min-w-[180px] flex-1" />
              <FilterDropdown
                value={categoryFilter}
                onChange={setCategoryFilter}
                ariaLabel="Filter knowledge category"
                options={[{ value: 'all', label: 'All Categories' }, ...CATEGORY_OPTIONS]}
              />
            </div>
            {itemsQuery.isLoading ? (
              <TableSkeleton rows={4} columns={2} />
            ) : items.length === 0 ? (
              <EmptyState icon={BookOpen} title="No manual entries yet" description="Add shop info, product prices, delivery policies, or FAQs to ground AI replies." />
            ) : (
              items.map((item) => (
                <div key={item.id} className="mj-surface flex items-start justify-between gap-4 rounded-xl p-4">
                  <div className="min-w-0 space-y-1">
                    <div className="flex flex-wrap items-center gap-2">
                      <p className="text-xs font-semibold" style={{ color: 'var(--text-primary)' }}>
                        {item.title}
                      </p>
                      <StatusBadge status="neutral" label={CATEGORY_LABEL[item.category] || item.category} />
                      {item.price_label && (
                        <span className="rounded border px-1.5 py-0.5 text-[11px]" style={{ borderColor: 'var(--border-subtle)', color: 'var(--text-secondary)' }}>
                          {item.price_label}
                        </span>
                      )}
                    </div>
                    <p className="whitespace-pre-wrap text-xs leading-relaxed" style={{ color: 'var(--text-secondary)' }}>
                      {item.content}
                    </p>
                  </div>
                  {!isViewer && (
                    <div className="flex shrink-0 gap-1">
                      <button
                        type="button"
                        onClick={() => {
                          setEditingItem(item)
                          setForm({
                            category: item.category,
                            title: item.title,
                            price_label: item.price_label || '',
                            content: item.content,
                          })
                        }}
                        aria-label="Edit entry"
                        className="mj-btn-secondary rounded-lg p-1.5 cursor-pointer"
                      >
                        <Pencil className="h-3.5 w-3.5" aria-hidden="true" />
                      </button>
                      <button
                        type="button"
                        onClick={() => setDeleteTarget({ kind: 'item', id: item.id, title: item.title })}
                        aria-label="Delete entry"
                        className="mj-btn-secondary rounded-lg p-1.5 cursor-pointer"
                      >
                        <Trash2 className="h-3.5 w-3.5" aria-hidden="true" />
                      </button>
                    </div>
                  )}
                </div>
              ))
            )}
          </div>
        </div>
      )}

      {activeTab === 'pdfs' && (
        <div className="space-y-4">
          <div className="mj-surface flex flex-col gap-3 rounded-xl p-4 sm:flex-row sm:items-end">
            <div className="flex-1">
              <label htmlFor="pdf-title" className="mb-1 block text-xs font-medium" style={{ color: 'var(--text-secondary)' }}>
                Document Title (optional)
              </label>
              <input
                id="pdf-title"
                type="text"
                disabled={isViewer}
                value={pdfTitle}
                onChange={(e) => setPdfTitle(e.target.value)}
                placeholder="e.g. Product Catalog 2027"
                className="mj-input w-full rounded-lg px-3 py-2 text-xs"
              />
            </div>
            <input ref={fileInputRef} type="file" accept="application/pdf,.pdf" onChange={handlePdfSelect} className="hidden" />
            <button
              type="button"
              disabled={isViewer || uploadDocMutation.isPending}
              onClick={() => fileInputRef.current?.click()}
              className="mj-btn-primary inline-flex items-center justify-center gap-1.5 rounded-lg px-4 py-2 text-xs font-medium cursor-pointer disabled:opacity-50"
            >
              <Upload className="h-3.5 w-3.5" aria-hidden="true" />
              {uploadDocMutation.isPending ? 'Uploading & Indexing...' : 'Upload PDF (max 10 MB)'}
            </button>
          </div>

          {docsQuery.isLoading ? (
            <TableSkeleton rows={3} columns={4} />
          ) : docs.length === 0 ? (
            <EmptyState icon={FileText} title="No PDF documents uploaded" description="PDFs are stored privately (never public URLs), extracted, chunked, and embedded using your workspace's Gemini, OpenAI, or OpenRouter API key." />
          ) : (
            <div className="space-y-3">
              {docs.map((doc) => (
                <div key={doc.id} className="mj-surface flex flex-wrap items-start justify-between gap-3 rounded-xl p-4">
                  <div className="min-w-0 space-y-1">
                    <div className="flex flex-wrap items-center gap-2">
                      <p className="text-xs font-semibold" style={{ color: 'var(--text-primary)' }}>
                        {doc.title}
                      </p>
                      <StatusBadge status={docBadgeType(doc.status)} label={doc.status} />
                    </div>
                    <p className="text-[11px]" style={{ color: 'var(--text-muted)' }}>
                      {doc.filename} · {formatBytes(doc.file_size_bytes)} · {doc.chunk_count} chunks
                      {doc.embedding_provider === 'lexical'
                        ? ' · keyword search'
                        : doc.embedding_provider
                          ? ` · ${doc.embedding_provider} / ${doc.embedding_model}`
                          : ''}
                    </p>
                    {doc.error_message && (
                      <p className="text-[11px]" style={{ color: 'var(--text-secondary)' }}>
                        Error: {doc.error_message}
                      </p>
                    )}
                  </div>
                  {!isViewer && (
                    <div className="flex items-center gap-1.5">
                      <button
                        type="button"
                        disabled={reindexDocMutation.isPending}
                        onClick={() => reindexDocMutation.mutate(doc.id)}
                        className="mj-btn-secondary inline-flex items-center gap-1 rounded-lg px-2.5 py-1.5 text-[11px] cursor-pointer disabled:opacity-50"
                      >
                        <RefreshCw className="h-3 w-3" aria-hidden="true" />
                        Re-index
                      </button>
                      <button
                        type="button"
                        onClick={() => setDeleteTarget({ kind: 'doc', id: doc.id, title: doc.title })}
                        aria-label="Delete document"
                        className="mj-btn-secondary rounded-lg p-1.5 cursor-pointer"
                      >
                        <Trash2 className="h-3.5 w-3.5" aria-hidden="true" />
                      </button>
                    </div>
                  )}
                </div>
              ))}
            </div>
          )}
        </div>
      )}

      {activeTab === 'search' && (
        <div className="space-y-4">
          <form
            onSubmit={(e) => {
              e.preventDefault()
              if (!ragQuery.trim()) return
              retrieveMutation.mutate({
                query: ragQuery.trim(),
                top_k: Number(ragTopK) || 4,
                threshold: Number(ragThreshold) || 0.35,
              })
            }}
            className="mj-surface space-y-3 rounded-xl p-4"
          >
            <div className="flex flex-col gap-2 sm:flex-row">
              <input
                type="text"
                value={ragQuery}
                onChange={(e) => setRagQuery(e.target.value)}
                placeholder="Ask a customer question to test semantic RAG retrieval..."
                className="mj-input flex-1 rounded-lg px-3 py-2 text-xs"
              />
              <button
                type="submit"
                disabled={retrieveMutation.isPending}
                className="mj-btn-primary inline-flex items-center justify-center gap-1.5 rounded-lg px-4 py-2 text-xs font-medium cursor-pointer disabled:opacity-50"
              >
                <Search className="h-3.5 w-3.5" aria-hidden="true" />
                {retrieveMutation.isPending ? 'Searching...' : 'Test Retrieval'}
              </button>
            </div>
            <div className="flex flex-wrap gap-4 text-[11px]" style={{ color: 'var(--text-secondary)' }}>
              <label className="flex items-center gap-2">
                <span>Top K</span>
                <input type="number" min={1} max={12} value={ragTopK} onChange={(e) => setRagTopK(e.target.value)} className="mj-input w-16 rounded px-2 py-1 text-xs" />
              </label>
              <label className="flex items-center gap-2">
                <span>Threshold</span>
                <input type="number" min={0} max={1} step={0.05} value={ragThreshold} onChange={(e) => setRagThreshold(e.target.value)} className="mj-input w-20 rounded px-2 py-1 text-xs" />
              </label>
            </div>
          </form>

          {ragResults && (
            <div className="space-y-2.5">
              {!ragResults.embedding_ready && (
                <p className="text-xs" style={{ color: 'var(--text-muted)' }}>
                  Showing results using keyword search mode (no embedding API key configured).
                </p>
              )}
              {ragResults.results.length === 0 ? (
                <EmptyState icon={Search} title="No matching knowledge above threshold" description="No fabricated answer will be used — AI falls back cleanly." />
              ) : (
                ragResults.results.map((ch) => (
                  <div key={ch.id} className="mj-surface space-y-1.5 rounded-xl p-4">
                    <div className="flex items-center justify-between gap-2 text-xs">
                      <span className="font-semibold" style={{ color: 'var(--text-primary)' }}>
                        [{ch.source_type.toUpperCase()}] {ch.title}
                      </span>
                      <span className="font-mono text-[11px]" style={{ color: 'var(--text-muted)' }}>
                        {ch.match_mode ? `${ch.match_mode} · ` : ''}score: {ch.score}
                      </span>
                    </div>
                    <p className="whitespace-pre-wrap text-xs" style={{ color: 'var(--text-secondary)' }}>
                      {ch.content}
                    </p>
                  </div>
                ))
              )}
            </div>
          )}
        </div>
      )}

      <ConfirmDialog
        open={Boolean(deleteTarget)}
        onClose={() => setDeleteTarget(null)}
        title="Delete Knowledge Item?"
        description={`Delete "${deleteTarget?.title || 'this item'}" and all of its indexed chunks?`}
        confirmLabel={deleteMutation.isPending ? 'Deleting...' : 'Delete'}
        onConfirm={() => deleteTarget && deleteMutation.mutate(deleteTarget)}
      />
    </div>
  )
}
