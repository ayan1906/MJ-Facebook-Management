import { useEffect, useRef, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import {
  AlertTriangle,
  Calendar,
  Check,
  FileEdit,
  Film,
  Hash,
  Image,
  Link2,
  Send,
  Upload,
  X,
} from 'lucide-react'
import { Link } from 'react-router-dom'
import DatePicker from './DatePicker'
import EmptyState from './EmptyState'
import FilterDropdown from './FilterDropdown'
import TimePicker from './TimePicker'
import { useAuth } from '../hooks/useAuth'
import { STALE_TIME } from '../lib/queryClient'
import { extractLimitError } from '../services/billingApi'
import { pagesApi } from '../services/pagesApi'
import { scheduledPostsApi } from '../services/scheduledPostsApi'
import { teamApi } from '../services/teamApi'

const IMAGE_MIME_TYPES = ['image/jpeg', 'image/png', 'image/gif', 'image/webp', 'image/bmp']
const VIDEO_MIME_TYPES = ['video/mp4', 'video/quicktime', 'video/webm', 'video/x-msvideo', 'video/mpeg']
const MAX_IMAGE_BYTES = 8 * 1024 * 1024
const MAX_VIDEO_BYTES = 20 * 1024 * 1024

function formatApiError(err, fallback) {
  const detail = err?.response?.data?.detail
  if (typeof detail === 'string') return detail
  if (detail && typeof detail === 'object' && typeof detail.detail === 'string') {
    return detail.detail
  }
  return fallback
}

function parseHashtags(raw) {
  const parts = String(raw || '').split(/[\s,]+/)
  const seen = new Set()
  const tags = []
  for (const part of parts) {
    const cleaned = part.replace(/^#+/, '').replace(/[^\p{L}\p{M}\p{N}_]/gu, '').trim()
    if (!cleaned) continue
    const key = cleaned.toLowerCase()
    if (seen.has(key)) continue
    seen.add(key)
    tags.push(`#${cleaned}`)
  }
  return tags
}

function mergeHashtags(existing, incoming) {
  const seen = new Set(existing.map((t) => t.toLowerCase()))
  const next = [...existing]
  for (const tag of incoming) {
    const key = tag.toLowerCase()
    if (seen.has(key)) continue
    seen.add(key)
    next.push(tag)
  }
  return next
}

function buildFinalCaption(caption, tags) {
  const base = String(caption || '').trim()
  if (!tags || tags.length === 0) return base
  const lowerBase = base.toLowerCase()
  const extra = tags.filter((tag) => !lowerBase.includes(tag.toLowerCase()))
  if (extra.length === 0) return base
  return base ? `${base}\n\n${extra.join(' ')}` : extra.join(' ')
}

function formatFileSize(bytes) {
  if (!bytes) return '0 KB'
  if (bytes < 1024 * 1024) return `${Math.max(1, Math.round(bytes / 1024))} KB`
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`
}

function fileToBase64(file) {
  return new Promise((resolve, reject) => {
    const reader = new FileReader()
    reader.onload = () => {
      const result = String(reader.result || '')
      const base64 = result.includes(',') ? result.split(',', 2)[1] : result
      resolve(base64)
    }
    reader.onerror = () => reject(new Error('Could not read the selected file.'))
    reader.readAsDataURL(file)
  })
}

function todayLocalISO() {
  const dt = new Date()
  const y = dt.getFullYear()
  const m = String(dt.getMonth() + 1).padStart(2, '0')
  const d = String(dt.getDate()).padStart(2, '0')
  return `${y}-${m}-${d}`
}

function defaultScheduleDate() {
  const dt = new Date()
  dt.setDate(dt.getDate() + 1)
  const y = dt.getFullYear()
  const m = String(dt.getMonth() + 1).padStart(2, '0')
  const d = String(dt.getDate()).padStart(2, '0')
  return `${y}-${m}-${d}`
}

function pageHasPostPermission(page) {
  if (!page?.granted_permissions) return true
  const raw = Array.isArray(page.granted_permissions)
    ? page.granted_permissions
    : String(page.granted_permissions)
        .split(',')
        .map((s) => s.trim())
        .filter(Boolean)
  if (raw.length === 0) return true
  return raw.includes('pages_manage_posts')
}

function toLocalDateAndTime(isoValue) {
  if (!isoValue) return null
  const dt = new Date(isoValue)
  if (Number.isNaN(dt.getTime())) return null
  const y = dt.getFullYear()
  const m = String(dt.getMonth() + 1).padStart(2, '0')
  const d = String(dt.getDate()).padStart(2, '0')
  const hh = String(dt.getHours()).padStart(2, '0')
  const mm = String(dt.getMinutes()).padStart(2, '0')
  return { date: `${y}-${m}-${d}`, time: `${hh}:${mm}` }
}

function isImageMediaUrl(url) {
  if (!url) return false
  try {
    const parsed = new URL(url)
    const path = (parsed.pathname || '').toLowerCase()
    if (['.jpg', '.jpeg', '.png', '.gif', '.webp', '.bmp'].some((ext) => path.endsWith(ext))) {
      return true
    }
    for (const key of ['format', 'fm', 'ext']) {
      const val = (parsed.searchParams.get(key) || '').toLowerCase().replace(/^\./, '')
      if (['jpg', 'jpeg', 'png', 'gif', 'webp', 'bmp'].includes(val)) return true
    }
    return false
  } catch {
    return false
  }
}

export default function PostComposer({ draftId = '', onClearDraft, onLimitError, onRoleChange, onSuccess }) {
  const { user } = useAuth()
  const queryClient = useQueryClient()
  const fileInputRef = useRef(null)
  const idempotencyKeyRef = useRef('')
  const [hydratedDraftId, setHydratedDraftId] = useState('')

  function getOrCreateIdempotencyKey() {
    if (!idempotencyKeyRef.current) {
      idempotencyKeyRef.current =
        typeof crypto !== 'undefined' && typeof crypto.randomUUID === 'function'
          ? crypto.randomUUID()
          : `post-${Date.now()}-${Math.random().toString(36).slice(2, 10)}`
    }
    return idempotencyKeyRef.current
  }

  function clearIdempotencyKey() {
    idempotencyKeyRef.current = ''
  }

  const [pageId, setPageId] = useState('')
  const [title, setTitle] = useState('')
  const [caption, setCaption] = useState('')
  const [hashtags, setHashtags] = useState([])
  const [hashtagInput, setHashtagInput] = useState('')
  const [linkUrl, setLinkUrl] = useState('')
  const [imageUrl, setImageUrl] = useState('')
  const [mediaFile, setMediaFile] = useState(null)
  const [mediaKind, setMediaKind] = useState('')
  const [mediaPreviewUrl, setMediaPreviewUrl] = useState('')
  const [scheduleDate, setScheduleDate] = useState(() => defaultScheduleDate())
  const [scheduleTime, setScheduleTime] = useState('18:00')
  const [notice, setNotice] = useState('')
  const [error, setError] = useState('')

  useEffect(() => {
    return () => {
      if (mediaPreviewUrl) URL.revokeObjectURL(mediaPreviewUrl)
    }
  }, [mediaPreviewUrl])

  const pagesQuery = useQuery({
    queryKey: ['customer', user?.id, 'connected-pages'],
    queryFn: ({ signal }) => pagesApi.listConnected({ signal }),
    staleTime: STALE_TIME.SETTINGS,
  })

  const teamQuery = useQuery({
    queryKey: ['customer', user?.id, 'team-overview'],
    queryFn: ({ signal }) => teamApi.getOverview({ signal }),
    staleTime: STALE_TIME.LIST,
  })

  const draftQuery = useQuery({
    queryKey: ['customer', user?.id, 'scheduled-post-draft', draftId],
    queryFn: ({ signal }) => scheduledPostsApi.get(draftId, { signal }),
    enabled: Boolean(draftId),
    retry: 1,
    staleTime: 0,
  })

  const loadedDraft = draftId ? draftQuery.data : null
  if (draftId && loadedDraft && hydratedDraftId !== draftId) {
    setHydratedDraftId(draftId)
    setPageId(loadedDraft.facebook_page_id || '')
    setTitle(loadedDraft.title || '')
    setCaption(loadedDraft.content || '')
    setHashtags([])
    setHashtagInput('')
    if (loadedDraft.media_url) {
      if (loadedDraft.post_type === 'image' || isImageMediaUrl(loadedDraft.media_url)) {
        setImageUrl(loadedDraft.media_url)
        setLinkUrl('')
      } else {
        setLinkUrl(loadedDraft.media_url)
        setImageUrl('')
      }
    } else {
      setImageUrl('')
      setLinkUrl('')
    }
    const localDt = toLocalDateAndTime(loadedDraft.scheduled_for)
    if (localDt) {
      setScheduleDate(localDt.date)
      setScheduleTime(localDt.time)
    }
    setNotice('')
    setError('')
  } else if (!draftId && hydratedDraftId) {
    setHydratedDraftId('')
  }

  const editingDraft = Boolean(draftId && loadedDraft && loadedDraft.status === 'draft')

  const callerRole = teamQuery.data?.role || 'OWNER'
  const isViewer = callerRole === 'VIEWER'

  useEffect(() => {
    if (onRoleChange) onRoleChange(callerRole)
  }, [callerRole, onRoleChange])

  const connectedPages = (pagesQuery.data?.items || []).filter(
    (p) => p.is_connected && p.connection_status !== 'disconnected',
  )
  const effectivePageId = pageId || connectedPages[0]?.id || ''
  const selectedPage = connectedPages.find((p) => p.id === effectivePageId) || null
  const missingPostPermission = Boolean(selectedPage && !pageHasPostPermission(selectedPage))

  function invalidatePostQueries() {
    queryClient.invalidateQueries({ queryKey: ['customer', user?.id, 'scheduled-posts'] })
    queryClient.invalidateQueries({ queryKey: ['customer', user?.id, 'scheduled-post-draft'] })
    queryClient.invalidateQueries({ queryKey: ['customer', user?.id, 'billing-usage'] })
  }

  function clearSelectedFile() {
    if (mediaPreviewUrl) URL.revokeObjectURL(mediaPreviewUrl)
    setMediaFile(null)
    setMediaKind('')
    setMediaPreviewUrl('')
    if (fileInputRef.current) fileInputRef.current.value = ''
  }

  function resetComposer() {
    setTitle('')
    setCaption('')
    setHashtags([])
    setHashtagInput('')
    setLinkUrl('')
    setImageUrl('')
    clearSelectedFile()
    clearIdempotencyKey()
  }

  function commitHashtagInput(rawValue) {
    const parsed = parseHashtags(rawValue)
    if (parsed.length > 0) {
      setHashtags((prev) => mergeHashtags(prev, parsed))
    }
    setHashtagInput('')
  }

  function removeHashtag(tagToRemove) {
    setHashtags((prev) => prev.filter((t) => t !== tagToRemove))
  }

  function handleHashtagKeyDown(e) {
    if (e.key === 'Enter' || e.key === ',' || e.key === ' ') {
      if (!hashtagInput.trim()) {
        if (e.key === ',') e.preventDefault()
        return
      }
      e.preventDefault()
      commitHashtagInput(hashtagInput)
    } else if (e.key === 'Backspace' && !hashtagInput && hashtags.length > 0) {
      setHashtags((prev) => prev.slice(0, -1))
    }
  }

  const effectiveHashtags = mergeHashtags(hashtags, parseHashtags(hashtagInput))
  const finalCaption = buildFinalCaption(caption, effectiveHashtags)

  function handleFileChange(e) {
    const file = e.target.files?.[0]
    if (!file) return
    setError('')
    setNotice('')

    const mime = (file.type || '').toLowerCase()
    const isImage = IMAGE_MIME_TYPES.includes(mime)
    const isVideo = VIDEO_MIME_TYPES.includes(mime)

    if (!isImage && !isVideo) {
      setError('Unsupported file format. Choose a JPG, PNG, GIF, WEBP image or MP4, MOV, WEBM video.')
      e.target.value = ''
      return
    }
    if (isImage && file.size > MAX_IMAGE_BYTES) {
      setError('Image must be 8 MB or smaller.')
      e.target.value = ''
      return
    }
    if (isVideo && file.size > MAX_VIDEO_BYTES) {
      setError('Video must be 20 MB or smaller.')
      e.target.value = ''
      return
    }

    if (mediaPreviewUrl) URL.revokeObjectURL(mediaPreviewUrl)
    setMediaFile(file)
    setMediaKind(isVideo ? 'video' : 'image')
    setMediaPreviewUrl(URL.createObjectURL(file))
    clearIdempotencyKey()
  }

  const publishMutation = useMutation({
    mutationFn: async (payload) => {
      if (payload.file) {
        const media_base64 = await fileToBase64(payload.file)
        return scheduledPostsApi.publishMediaNow({
          facebook_page_id: payload.facebook_page_id,
          ...(payload.draft_id ? { draft_id: payload.draft_id } : {}),
          title: payload.title,
          content: payload.content,
          filename: payload.file.name,
          content_type: payload.file.type,
          media_base64,
          idempotency_key: payload.idempotency_key,
        })
      }
      if (payload.draft_id) {
        await scheduledPostsApi.update(payload.draft_id, {
          facebook_page_id: payload.facebook_page_id,
          title: payload.title,
          content: payload.content,
          media_url: payload.media_url || payload.link_url || null,
        })
        return scheduledPostsApi.publishPost(payload.draft_id)
      }
      return scheduledPostsApi.publishNow({
        facebook_page_id: payload.facebook_page_id,
        title: payload.title,
        content: payload.content,
        media_url: payload.media_url,
        link_url: payload.link_url,
        idempotency_key: payload.idempotency_key,
      })
    },
    onSuccess: (res, vars) => {
      setError('')
      resetComposer()
      invalidatePostQueries()
      if (vars.draft_id && onClearDraft) onClearDraft()
      const msg = res?.meta_post_id
        ? vars.draft_id && vars.file
          ? `Draft updated with uploaded media and published to ${res.page_name || 'Facebook Page'} (Post ID: ${res.meta_post_id}).`
          : `Post published directly to ${res.page_name || 'Facebook Page'} (Post ID: ${res.meta_post_id}).`
        : `Post published directly to ${res?.page_name || 'Facebook Page'}.`
      setNotice(msg)
      if (onSuccess) onSuccess(res, 'publish')
    },
    onError: (err) => {
      const parsed = extractLimitError(err)
      if (parsed && onLimitError) {
        onLimitError(parsed)
        return
      }
      setNotice('')
      setError(formatApiError(err, 'Unable to publish post to Facebook right now.'))
    },
  })

  const saveMutation = useMutation({
    mutationFn: async (payload) => {
      if (payload.file) {
        const media_base64 = await fileToBase64(payload.file)
        return scheduledPostsApi.publishMediaNow({
          facebook_page_id: payload.facebook_page_id,
          ...(payload.draft_id ? { draft_id: payload.draft_id } : {}),
          title: payload.title,
          content: payload.content,
          filename: payload.file.name,
          content_type: payload.file.type,
          media_base64,
          scheduled_for: payload.scheduled_for,
          status: 'scheduled',
          idempotency_key: payload.idempotency_key,
        })
      }
      if (payload.draft_id) {
        return scheduledPostsApi.update(payload.draft_id, {
          facebook_page_id: payload.facebook_page_id,
          title: payload.title,
          content: payload.content,
          media_url: payload.media_url,
          scheduled_for: payload.scheduled_for,
          status: payload.status,
        })
      }
      return scheduledPostsApi.create(payload)
    },
    onSuccess: (res, vars) => {
      setError('')
      invalidatePostQueries()
      if (vars.draft_id && vars.status === 'draft') {
        setNotice(`Draft updated for ${res?.page_name || 'your Facebook Page'}.`)
      } else {
        resetComposer()
        if (vars.draft_id && onClearDraft) onClearDraft()
        setNotice(
          vars.status === 'draft'
            ? `Draft saved for ${res?.page_name || 'your Facebook Page'}.`
            : vars.file
              ? vars.draft_id
                ? `Draft updated with uploaded media and scheduled on ${res?.page_name || 'Facebook Page'} for ${scheduleDate} at ${scheduleTime}.`
                : `Scheduled directly on ${res?.page_name || 'Facebook Page'} for ${scheduleDate} at ${scheduleTime}.`
              : `Post scheduled for ${scheduleDate} at ${scheduleTime}.`,
        )
      }
      if (onSuccess) onSuccess(res, vars.status)
    },
    onError: (err) => {
      const parsed = extractLimitError(err)
      if (parsed && onLimitError) {
        onLimitError(parsed)
        return
      }
      setNotice('')
      setError(formatApiError(err, 'Unable to save post right now.'))
    },
  })

  const busy = publishMutation.isPending || saveMutation.isPending

  function handleAction(kind) {
    if (isViewer) {
      setError('Your workspace role is VIEWER (read-only). Ask an Owner/Admin for MODERATOR access to manage posts.')
      return
    }
    if (!selectedPage) {
      setError('Connect a Facebook Page first before creating or publishing posts.')
      setNotice('')
      return
    }
    if (!finalCaption && !mediaFile && !imageUrl.trim() && !linkUrl.trim()) {
      setError('Add a caption, hashtags, upload an image/video, or enter an image/link URL before submitting.')
      setNotice('')
      return
    }
    if (finalCaption.length > 5000) {
      setError('Caption and hashtags together must be 5000 characters or fewer.')
      setNotice('')
      return
    }
    setError('')
    setNotice('')

    if (kind === 'publish') {
      publishMutation.mutate({
        draft_id: editingDraft ? draftId : null,
        facebook_page_id: selectedPage.id,
        title: title.trim() || null,
        content: finalCaption,
        file: mediaFile,
        media_url: imageUrl.trim() || null,
        link_url: linkUrl.trim() || null,
        idempotency_key: getOrCreateIdempotencyKey(),
      })
      return
    }

    if (kind === 'draft' && mediaFile) {
      setError('Uploaded image/video files support Publish Now and Schedule Post. Use a Public Image URL or Link URL for drafts.')
      return
    }

    const isoTarget = new Date(`${scheduleDate}T${scheduleTime}:00`).toISOString()
    if (kind === 'schedule' && mediaFile) {
      if (missingPostPermission) {
        setError('This Facebook Page is missing pages_manage_posts permission. Reconnect it to schedule uploaded media.')
        return
      }
      saveMutation.mutate({
        draft_id: editingDraft ? draftId : null,
        facebook_page_id: selectedPage.id,
        title: title.trim() || null,
        content: finalCaption,
        file: mediaFile,
        scheduled_for: isoTarget,
        status: 'scheduled',
        idempotency_key: getOrCreateIdempotencyKey(),
      })
      return
    }

    saveMutation.mutate({
      draft_id: editingDraft ? draftId : null,
      facebook_page_id: selectedPage.id,
      title: title.trim() || null,
      content: finalCaption || linkUrl.trim() || '(Photo post)',
      media_url: imageUrl.trim() || linkUrl.trim() || null,
      scheduled_for: isoTarget,
      status: kind === 'draft' ? 'draft' : 'scheduled',
    })
  }

  return (
    <div className="space-y-4">
      {draftId && draftQuery.isError && (
        <div
          role="alert"
          className="flex flex-wrap items-center justify-between gap-3 rounded-xl border px-4 py-3 text-xs font-medium"
          style={{
            backgroundColor: 'var(--bg-offwhite)',
            borderColor: 'var(--border-strong)',
            color: 'var(--text-on-offwhite)',
          }}
        >
          <span>{formatApiError(draftQuery.error, 'Could not load this draft. It may have been deleted or belongs to another workspace.')}</span>
          <div className="flex items-center gap-2">
            <button type="button" onClick={() => draftQuery.refetch()} className="rounded border border-current px-2.5 py-1 text-[11px] cursor-pointer">
              Retry
            </button>
            {onClearDraft && (
              <button type="button" onClick={onClearDraft} className="rounded border border-current px-2.5 py-1 text-[11px] cursor-pointer">
                Start New Post
              </button>
            )}
          </div>
        </div>
      )}

      {editingDraft && (
        <div
          className="flex flex-wrap items-center justify-between gap-3 rounded-xl border px-4 py-2.5 text-xs"
          style={{
            backgroundColor: 'var(--bg-subtle)',
            borderColor: 'var(--border-strong)',
            color: 'var(--text-primary)',
          }}
        >
          <span className="flex items-center gap-2 font-medium">
            <FileEdit className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
            Editing draft: <strong>{draftQuery.data.title || 'Untitled Draft'}</strong>
          </span>
          <div className="flex items-center gap-2">
            <Link to="/drafts" className="text-[11px] underline">
              Back to Drafts
            </Link>
            {onClearDraft && (
              <button
                type="button"
                onClick={() => {
                  resetComposer()
                  setHydratedDraftId('')
                  onClearDraft()
                }}
                className="mj-btn-secondary rounded-md px-2.5 py-1 text-[11px] cursor-pointer"
              >
                New Post
              </button>
            )}
          </div>
        </div>
      )}

      {isViewer && (
        <div
          role="alert"
          className="flex items-start gap-2 rounded-xl border px-4 py-3 text-xs font-medium"
          style={{
            backgroundColor: 'var(--bg-offwhite)',
            borderColor: 'var(--border-strong)',
            color: 'var(--text-on-offwhite)',
          }}
        >
          <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" />
          <span>VIEWER role is read-only and cannot publish or modify Facebook Page posts.</span>
        </div>
      )}

      {missingPostPermission && (
        <div
          role="alert"
          className="flex flex-wrap items-center justify-between gap-3 rounded-xl border px-4 py-3 text-xs font-medium"
          style={{
            backgroundColor: 'var(--bg-offwhite)',
            borderColor: 'var(--border-strong)',
            color: 'var(--text-on-offwhite)',
          }}
        >
          <div className="flex items-center gap-2">
            <AlertTriangle className="h-4 w-4 shrink-0" aria-hidden="true" />
            <span>
              <strong>{selectedPage.name}</strong> is missing the{' '}
              <span className="font-mono">pages_manage_posts</span> permission. Ask the workspace Owner
              to reconnect the Page to enable real Facebook publishing.
            </span>
          </div>
          <Link to="/facebook-pages" className="rounded border border-current px-2.5 py-1 text-[11px]">
            Open Facebook Pages
          </Link>
        </div>
      )}

      {error && (
        <div
          role="alert"
          className="rounded-xl px-4 py-3 text-xs font-medium"
          style={{ backgroundColor: 'var(--bg-offwhite)', color: 'var(--text-on-offwhite)' }}
        >
          {error}
        </div>
      )}

      {notice && (
        <div
          role="status"
          aria-live="polite"
          className="flex items-center gap-2 rounded-xl border px-4 py-3 text-xs font-medium"
          style={{
            backgroundColor: 'var(--bg-subtle)',
            color: 'var(--text-primary)',
            borderColor: 'var(--border-strong)',
          }}
        >
          <Check className="h-4 w-4 shrink-0" aria-hidden="true" />
          <span>{notice}</span>
        </div>
      )}

      {pagesQuery.isLoading || (Boolean(draftId) && draftQuery.isLoading) ? (
        <div className="mj-surface rounded-xl p-6 text-xs" style={{ color: 'var(--text-muted)' }}>
          {draftId && draftQuery.isLoading ? 'Loading draft...' : 'Loading connected Facebook Pages...'}
        </div>
      ) : connectedPages.length === 0 ? (
        <EmptyState
          title="No connected Facebook Pages"
          description="Ask the workspace Owner to connect a Facebook Page with posting permissions first."
          action={
            <Link to="/facebook-pages" className="mj-btn-primary rounded-lg px-3.5 py-1.5 text-xs font-medium">
              Go to Facebook Pages
            </Link>
          }
        />
      ) : (
        <div className="grid grid-cols-1 gap-5 lg:grid-cols-12">
          {/* Composer */}
          <section className="mj-surface space-y-4 rounded-xl p-5 lg:col-span-7">
            <div>
              <label className="mb-1 block text-xs font-medium" style={{ color: 'var(--text-secondary)' }}>
                Target Facebook Page
              </label>
              <FilterDropdown
                value={effectivePageId}
                onChange={setPageId}
                className="w-full"
                ariaLabel="Target page"
                options={connectedPages.map((p) => ({ value: p.id, label: p.name }))}
              />
            </div>

            <div>
              <label htmlFor="composer-post-title" className="mb-1 block text-xs font-medium" style={{ color: 'var(--text-secondary)' }}>
                Internal Title (optional)
              </label>
              <input
                id="composer-post-title"
                type="text"
                maxLength={160}
                value={title}
                onChange={(e) => {
                  setTitle(e.target.value)
                  clearIdempotencyKey()
                }}
                placeholder="e.g. Weekend Flash Offer"
                className="mj-input w-full rounded-lg px-3 py-2 text-xs"
              />
            </div>

            <div>
              <label htmlFor="composer-post-caption" className="mb-1 block text-xs font-medium" style={{ color: 'var(--text-secondary)' }}>
                Post Caption
              </label>
              <textarea
                id="composer-post-caption"
                rows={5}
                maxLength={5000}
                value={caption}
                onChange={(e) => {
                  setCaption(e.target.value)
                  clearIdempotencyKey()
                }}
                placeholder="Write your Facebook Page post caption..."
                className="mj-input w-full rounded-lg px-3 py-2 text-xs leading-relaxed"
              />
              <p className="mt-1 text-right text-[11px] tabular-nums" style={{ color: finalCaption.length > 5000 ? 'var(--text-primary)' : 'var(--text-muted)' }}>
                {finalCaption.length} / 5000
              </p>
            </div>

            {/* Hashtags */}
            <div className="space-y-2">
              <label
                htmlFor="composer-post-hashtags"
                className="flex items-center gap-1.5 text-xs font-medium"
                style={{ color: 'var(--text-secondary)' }}
              >
                <Hash className="h-3.5 w-3.5" aria-hidden="true" />
                Hashtags (optional)
              </label>
              <div className="flex gap-2">
                <input
                  id="composer-post-hashtags"
                  type="text"
                  disabled={busy || isViewer}
                  value={hashtagInput}
                  onChange={(e) => {
                    const val = e.target.value
                    if (/[\s,]/.test(val)) {
                      const endsWithSep = /[\s,]$/.test(val)
                      const parts = val.split(/[\s,]+/)
                      const tail = endsWithSep ? '' : parts.pop() || ''
                      const parsed = parseHashtags(parts.join(' '))
                      if (parsed.length > 0) {
                        setHashtags((prev) => mergeHashtags(prev, parsed))
                      }
                      setHashtagInput(tail)
                    } else {
                      setHashtagInput(val)
                    }
                  }}
                  onKeyDown={handleHashtagKeyDown}
                  onBlur={() => {
                    if (hashtagInput.trim()) commitHashtagInput(hashtagInput)
                  }}
                  placeholder="Type hashtag and press Enter or Space (e.g. offer dhaka)"
                  className="mj-input flex-1 rounded-lg px-3 py-2 text-xs disabled:opacity-50"
                />
                <button
                  type="button"
                  disabled={busy || isViewer || !hashtagInput.trim()}
                  onClick={() => commitHashtagInput(hashtagInput)}
                  className="mj-btn-secondary shrink-0 rounded-lg px-3 py-2 text-xs font-medium cursor-pointer disabled:opacity-50"
                >
                  Add
                </button>
              </div>
              {hashtags.length > 0 && (
                <div className="flex flex-wrap gap-1.5">
                  {hashtags.map((tag) => (
                    <span
                      key={tag}
                      className="inline-flex items-center gap-1 rounded-md border px-2 py-0.5 text-[11px] font-medium"
                      style={{
                        backgroundColor: 'var(--bg-subtle)',
                        borderColor: 'var(--border-strong)',
                        color: 'var(--text-primary)',
                      }}
                    >
                      <span>{tag}</span>
                      <button
                        type="button"
                        onClick={() => removeHashtag(tag)}
                        aria-label={`Remove ${tag}`}
                        className="cursor-pointer opacity-70 hover:opacity-100"
                      >
                        <X className="h-3 w-3" aria-hidden="true" />
                      </button>
                    </span>
                  ))}
                </div>
              )}
            </div>

            {/* Direct Image / Video File Upload */}
            <div className="space-y-2">
              <label className="flex items-center gap-1.5 text-xs font-medium" style={{ color: 'var(--text-secondary)' }}>
                <Upload className="h-3.5 w-3.5" aria-hidden="true" />
                Upload Image or Video (optional)
              </label>
              <input
                ref={fileInputRef}
                id="composer-media-file"
                type="file"
                accept="image/jpeg,image/png,image/gif,image/webp,image/bmp,video/mp4,video/quicktime,video/webm,video/x-msvideo,video/mpeg"
                onChange={handleFileChange}
                className="hidden"
              />

              {mediaFile ? (
                <div
                  className="flex flex-wrap items-center justify-between gap-3 rounded-xl border px-3.5 py-2.5 text-xs"
                  style={{
                    backgroundColor: 'var(--bg-subtle)',
                    borderColor: 'var(--border-strong)',
                  }}
                >
                  <div className="flex min-w-0 items-center gap-2.5">
                    {mediaKind === 'video' ? (
                      <Film className="h-4 w-4 shrink-0" style={{ color: 'var(--text-primary)' }} aria-hidden="true" />
                    ) : (
                      <Image className="h-4 w-4 shrink-0" style={{ color: 'var(--text-primary)' }} aria-hidden="true" />
                    )}
                    <div className="min-w-0">
                      <p className="truncate font-medium" style={{ color: 'var(--text-primary)' }}>
                        {mediaFile.name}
                      </p>
                      <p className="text-[11px] tabular-nums" style={{ color: 'var(--text-muted)' }}>
                        {mediaKind === 'video' ? 'Video' : 'Image'} · {formatFileSize(mediaFile.size)}
                      </p>
                    </div>
                  </div>
                  <button
                    type="button"
                    onClick={clearSelectedFile}
                    className="mj-btn-secondary inline-flex items-center gap-1 rounded-lg px-2.5 py-1 text-[11px] font-medium cursor-pointer"
                  >
                    <X className="h-3 w-3" aria-hidden="true" />
                    Remove
                  </button>
                </div>
              ) : (
                <button
                  type="button"
                  onClick={() => fileInputRef.current?.click()}
                  disabled={busy || isViewer}
                  className="flex w-full cursor-pointer flex-col items-center justify-center gap-1.5 rounded-xl border border-dashed px-4 py-5 text-center transition-colors disabled:opacity-50"
                  style={{
                    borderColor: 'var(--border-strong)',
                    backgroundColor: 'var(--bg-subtle)',
                    color: 'var(--text-secondary)',
                  }}
                >
                  <div className="flex items-center gap-2" style={{ color: 'var(--text-primary)' }}>
                    <Image className="h-4 w-4" aria-hidden="true" />
                    <Film className="h-4 w-4" aria-hidden="true" />
                  </div>
                  <span className="text-xs font-medium">
                    Choose an image or video from your device
                  </span>
                  <span className="text-[11px]" style={{ color: 'var(--text-muted)' }}>
                    Image: JPG/PNG/GIF/WEBP (max 8 MB) · Video: MP4/MOV/WEBM (max 20 MB)
                  </span>
                </button>
              )}
            </div>

            <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
              <div>
                <label htmlFor="composer-image-url" className="mb-1 flex items-center gap-1.5 text-xs font-medium" style={{ color: 'var(--text-secondary)' }}>
                  <Image className="h-3.5 w-3.5" aria-hidden="true" />
                  Or Public Image URL
                </label>
                <input
                  id="composer-image-url"
                  type="url"
                  disabled={Boolean(mediaFile)}
                  value={imageUrl}
                  onChange={(e) => {
                    setImageUrl(e.target.value)
                    clearIdempotencyKey()
                  }}
                  placeholder="https://example.com/photo.jpg"
                  className="mj-input w-full rounded-lg px-3 py-2 text-xs disabled:opacity-50"
                />
              </div>
              <div>
                <label htmlFor="composer-link-url" className="mb-1 flex items-center gap-1.5 text-xs font-medium" style={{ color: 'var(--text-secondary)' }}>
                  <Link2 className="h-3.5 w-3.5" aria-hidden="true" />
                  Or Link URL
                </label>
                <input
                  id="composer-link-url"
                  type="url"
                  disabled={Boolean(mediaFile)}
                  value={linkUrl}
                  onChange={(e) => {
                    setLinkUrl(e.target.value)
                    clearIdempotencyKey()
                  }}
                  placeholder="https://yourstore.com/product"
                  className="mj-input w-full rounded-lg px-3 py-2 text-xs disabled:opacity-50"
                />
              </div>
            </div>

            <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
              <div>
                <label htmlFor="composer-sched-date" className="mb-1 block text-xs font-medium" style={{ color: 'var(--text-secondary)' }}>
                  Schedule Date
                </label>
                <DatePicker
                  id="composer-sched-date"
                  value={scheduleDate}
                  onChange={setScheduleDate}
                  minDate={todayLocalISO()}
                  disabled={busy || isViewer}
                />
              </div>
              <div>
                <label htmlFor="composer-sched-time" className="mb-1 block text-xs font-medium" style={{ color: 'var(--text-secondary)' }}>
                  Schedule Time
                </label>
                <TimePicker
                  id="composer-sched-time"
                  value={scheduleTime}
                  onChange={setScheduleTime}
                  disabled={busy || isViewer}
                />
              </div>
            </div>

            <div className="flex flex-wrap items-center gap-2 pt-2">
              <button
                type="button"
                disabled={busy || isViewer || missingPostPermission}
                onClick={() => handleAction('publish')}
                className="mj-btn-primary inline-flex items-center gap-1.5 rounded-lg px-4 py-2 text-xs font-medium cursor-pointer disabled:opacity-50"
              >
                <Send className="h-3.5 w-3.5" aria-hidden="true" />
                <span>
                  {publishMutation.isPending
                    ? mediaKind === 'video'
                      ? 'Uploading video...'
                      : 'Publishing...'
                    : 'Publish Now'}
                </span>
              </button>
              <button
                type="button"
                disabled={busy || isViewer}
                onClick={() => handleAction('schedule')}
                className="mj-btn-secondary inline-flex items-center gap-1.5 rounded-lg px-3.5 py-2 text-xs font-medium cursor-pointer disabled:opacity-50"
              >
                <Calendar className="h-3.5 w-3.5" aria-hidden="true" />
                <span>{saveMutation.isPending ? 'Saving...' : 'Schedule Post'}</span>
              </button>
              <button
                type="button"
                disabled={busy || isViewer}
                onClick={() => handleAction('draft')}
                className="mj-btn-secondary inline-flex items-center gap-1.5 rounded-lg px-3.5 py-2 text-xs font-medium cursor-pointer disabled:opacity-50"
              >
                <FileEdit className="h-3.5 w-3.5" aria-hidden="true" />
                <span>{editingDraft ? 'Update Draft' : 'Save Draft'}</span>
              </button>
            </div>
          </section>

          {/* Live Preview */}
          <section className="mj-surface space-y-3 rounded-xl p-5 lg:col-span-5">
            <p className="text-xs font-semibold uppercase tracking-wider" style={{ color: 'var(--text-muted)' }}>
              Post Preview
            </p>
            <div className="mj-surface-subtle space-y-3 rounded-xl p-4">
              <div className="flex items-center gap-2.5">
                <div
                  className="flex h-9 w-9 items-center justify-center rounded-full text-xs font-semibold"
                  style={{
                    backgroundColor: 'var(--bg-inverse)',
                    color: 'var(--text-inverse)',
                  }}
                >
                  {(selectedPage?.name || 'P').slice(0, 1).toUpperCase()}
                </div>
                <div>
                  <p className="text-xs font-semibold" style={{ color: 'var(--text-primary)' }}>
                    {selectedPage?.name || 'Facebook Page'}
                  </p>
                  <p className="text-[11px]" style={{ color: 'var(--text-muted)' }}>
                    Just now · Public
                  </p>
                </div>
              </div>
              <p className="whitespace-pre-wrap text-xs leading-relaxed" style={{ color: 'var(--text-primary)' }}>
                {caption.trim() || 'Your post caption will appear here.'}
              </p>
              {effectiveHashtags.length > 0 && (
                <p className="text-xs font-medium leading-relaxed" style={{ color: 'var(--text-secondary)' }}>
                  {effectiveHashtags.join(' ')}
                </p>
              )}
              {mediaPreviewUrl && mediaKind === 'image' && (
                <img
                  src={mediaPreviewUrl}
                  alt="Selected post preview"
                  className="max-h-64 w-full rounded-lg border object-cover"
                  style={{ borderColor: 'var(--border-subtle)' }}
                />
              )}
              {mediaPreviewUrl && mediaKind === 'video' && (
                <video
                  src={mediaPreviewUrl}
                  controls
                  className="max-h-64 w-full rounded-lg border bg-black"
                  style={{ borderColor: 'var(--border-subtle)' }}
                />
              )}
              {!mediaPreviewUrl && imageUrl.trim() && (
                <img
                  src={imageUrl.trim()}
                  alt="Post preview"
                  className="max-h-60 w-full rounded-lg border object-cover"
                  style={{ borderColor: 'var(--border-subtle)' }}
                />
              )}
              {!mediaPreviewUrl && linkUrl.trim() && (
                <p className="truncate rounded-lg border px-2.5 py-1.5 font-mono text-[11px]" style={{ borderColor: 'var(--border-subtle)', color: 'var(--text-secondary)' }}>
                  {linkUrl.trim()}
                </p>
              )}
            </div>
            <p className="text-[11px]" style={{ color: 'var(--text-muted)' }}>
              Uploaded images and videos work with both <strong>Publish Now</strong> and{' '}
              <strong>Schedule Post</strong> (scheduled natively on Facebook, at least 10 minutes ahead).
            </p>
          </section>
        </div>
      )}
    </div>
  )
}
