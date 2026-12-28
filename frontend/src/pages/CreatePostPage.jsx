import { useEffect, useRef, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import {
  AlertTriangle,
  Calendar,
  Check,
  FileEdit,
  Film,
  Image,
  Link2,
  Send,
  Upload,
  X,
} from 'lucide-react'
import { Link } from 'react-router-dom'
import EmptyState from '../components/EmptyState'
import FilterDropdown from '../components/FilterDropdown'
import LimitReachedModal from '../components/LimitReachedModal'
import PageHeader from '../components/PageHeader'
import StatusBadge from '../components/StatusBadge'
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

function defaultScheduleDate() {
  return new Date(Date.now() + 86400000).toISOString().slice(0, 10)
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

export default function CreatePostPage() {
  const { user } = useAuth()
  const queryClient = useQueryClient()
  const fileInputRef = useRef(null)

  const [pageId, setPageId] = useState('')
  const [title, setTitle] = useState('')
  const [caption, setCaption] = useState('')
  const [linkUrl, setLinkUrl] = useState('')
  const [imageUrl, setImageUrl] = useState('')
  const [mediaFile, setMediaFile] = useState(null)
  const [mediaKind, setMediaKind] = useState('') // 'image' | 'video' | ''
  const [mediaPreviewUrl, setMediaPreviewUrl] = useState('')
  const [scheduleDate, setScheduleDate] = useState(() => defaultScheduleDate())
  const [scheduleTime, setScheduleTime] = useState('18:00')
  const [notice, setNotice] = useState('')
  const [error, setError] = useState('')
  const [limitError, setLimitError] = useState(null)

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

  const connectedPages = (pagesQuery.data?.items || []).filter(
    (p) => p.is_connected && p.connection_status !== 'disconnected',
  )
  const effectivePageId = pageId || connectedPages[0]?.id || ''
  const selectedPage = connectedPages.find((p) => p.id === effectivePageId) || null
  const missingPostPermission = Boolean(selectedPage && !pageHasPostPermission(selectedPage))

  const callerRole = teamQuery.data?.role || 'OWNER'
  const isViewer = callerRole === 'VIEWER'

  function invalidatePostQueries() {
    queryClient.invalidateQueries({ queryKey: ['customer', user?.id, 'scheduled-posts'] })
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
    setLinkUrl('')
    setImageUrl('')
    clearSelectedFile()
  }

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
  }

  const publishMutation = useMutation({
    mutationFn: async (payload) => {
      if (payload.file) {
        const media_base64 = await fileToBase64(payload.file)
        return scheduledPostsApi.publishMediaNow({
          facebook_page_id: payload.facebook_page_id,
          title: payload.title,
          content: payload.content,
          filename: payload.file.name,
          content_type: payload.file.type,
          media_base64,
        })
      }
      return scheduledPostsApi.publishNow({
        facebook_page_id: payload.facebook_page_id,
        title: payload.title,
        content: payload.content,
        media_url: payload.media_url,
        link_url: payload.link_url,
      })
    },
    onSuccess: (res) => {
      setError('')
      resetComposer()
      invalidatePostQueries()
      setNotice(
        res?.meta_post_id
          ? `Post published directly to ${res.page_name || 'Facebook Page'} (Post ID: ${res.meta_post_id}).`
          : `Post published directly to ${res?.page_name || 'Facebook Page'}.`,
      )
    },
    onError: (err) => {
      const parsed = extractLimitError(err)
      if (parsed) {
        setLimitError(parsed)
        return
      }
      setNotice('')
      setError(formatApiError(err, 'Unable to publish post to Facebook right now.'))
    },
  })

  const saveMutation = useMutation({
    mutationFn: (payload) => scheduledPostsApi.create(payload),
    onSuccess: (res, vars) => {
      setError('')
      resetComposer()
      invalidatePostQueries()
      setNotice(
        vars.status === 'draft'
          ? `Draft saved for ${res?.page_name || 'your Facebook Page'}.`
          : `Post scheduled for ${scheduleDate} at ${scheduleTime}.`,
      )
    },
    onError: (err) => {
      const parsed = extractLimitError(err)
      if (parsed) {
        setLimitError(parsed)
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
    if (!caption.trim() && !mediaFile && !imageUrl.trim() && !linkUrl.trim()) {
      setError('Add a caption, upload an image/video, or enter an image/link URL before submitting.')
      setNotice('')
      return
    }
    setError('')
    setNotice('')

    if (kind === 'publish') {
      publishMutation.mutate({
        facebook_page_id: selectedPage.id,
        title: title.trim() || null,
        content: caption.trim(),
        file: mediaFile,
        media_url: imageUrl.trim() || null,
        link_url: linkUrl.trim() || null,
      })
      return
    }

    if (mediaFile) {
      setError('Direct image/video file upload works with Publish Now. For scheduled posts or drafts, remove the file and use a Public Image URL or Link URL.')
      return
    }

    const isoTarget = new Date(`${scheduleDate}T${scheduleTime}:00`).toISOString()
    saveMutation.mutate({
      facebook_page_id: selectedPage.id,
      title: title.trim() || null,
      content: caption.trim() || linkUrl.trim() || '(Photo post)',
      media_url: imageUrl.trim() || linkUrl.trim() || null,
      scheduled_for: isoTarget,
      status: kind === 'draft' ? 'draft' : 'scheduled',
    })
  }

  return (
    <div className="space-y-5">
      <PageHeader
        title="Create Post"
        subtitle="Publish immediately to your connected Facebook Page or save as a draft/scheduled post."
        action={
          <StatusBadge
            status={isViewer ? 'neutral' : 'connected'}
            label={`Role: ${callerRole}`}
          />
        }
      />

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

      {pagesQuery.isLoading ? (
        <div className="mj-surface rounded-xl p-6 text-xs" style={{ color: 'var(--text-muted)' }}>
          Loading connected Facebook Pages...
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
              <label htmlFor="post-title" className="mb-1 block text-xs font-medium" style={{ color: 'var(--text-secondary)' }}>
                Internal Title (optional)
              </label>
              <input
                id="post-title"
                type="text"
                maxLength={160}
                value={title}
                onChange={(e) => setTitle(e.target.value)}
                placeholder="e.g. Weekend Flash Offer"
                className="mj-input w-full rounded-lg px-3 py-2 text-xs"
              />
            </div>

            <div>
              <label htmlFor="post-caption" className="mb-1 block text-xs font-medium" style={{ color: 'var(--text-secondary)' }}>
                Post Caption
              </label>
              <textarea
                id="post-caption"
                rows={5}
                maxLength={5000}
                value={caption}
                onChange={(e) => setCaption(e.target.value)}
                placeholder="Write your Facebook Page post caption..."
                className="mj-input w-full rounded-lg px-3 py-2 text-xs leading-relaxed"
              />
              <p className="mt-1 text-right text-[11px] tabular-nums" style={{ color: 'var(--text-muted)' }}>
                {caption.length} / 5000
              </p>
            </div>

            {/* Direct Image / Video File Upload */}
            <div className="space-y-2">
              <label className="flex items-center gap-1.5 text-xs font-medium" style={{ color: 'var(--text-secondary)' }}>
                <Upload className="h-3.5 w-3.5" aria-hidden="true" />
                Upload Image or Video (optional · Publish Now)
              </label>
              <input
                ref={fileInputRef}
                id="post-media-file"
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
                <label htmlFor="post-image-url" className="mb-1 flex items-center gap-1.5 text-xs font-medium" style={{ color: 'var(--text-secondary)' }}>
                  <Image className="h-3.5 w-3.5" aria-hidden="true" />
                  Or Public Image URL
                </label>
                <input
                  id="post-image-url"
                  type="url"
                  disabled={Boolean(mediaFile)}
                  value={imageUrl}
                  onChange={(e) => setImageUrl(e.target.value)}
                  placeholder="https://example.com/photo.jpg"
                  className="mj-input w-full rounded-lg px-3 py-2 text-xs disabled:opacity-50"
                />
              </div>
              <div>
                <label htmlFor="post-link-url" className="mb-1 flex items-center gap-1.5 text-xs font-medium" style={{ color: 'var(--text-secondary)' }}>
                  <Link2 className="h-3.5 w-3.5" aria-hidden="true" />
                  Or Link URL
                </label>
                <input
                  id="post-link-url"
                  type="url"
                  disabled={Boolean(mediaFile)}
                  value={linkUrl}
                  onChange={(e) => setLinkUrl(e.target.value)}
                  placeholder="https://yourstore.com/product"
                  className="mj-input w-full rounded-lg px-3 py-2 text-xs disabled:opacity-50"
                />
              </div>
            </div>

            <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
              <div>
                <label htmlFor="post-sched-date" className="mb-1 block text-xs font-medium" style={{ color: 'var(--text-secondary)' }}>
                  Schedule Date
                </label>
                <input
                  id="post-sched-date"
                  type="date"
                  value={scheduleDate}
                  onChange={(e) => setScheduleDate(e.target.value)}
                  className="mj-input w-full rounded-lg px-3 py-2 text-xs"
                />
              </div>
              <div>
                <label htmlFor="post-sched-time" className="mb-1 block text-xs font-medium" style={{ color: 'var(--text-secondary)' }}>
                  Schedule Time
                </label>
                <input
                  id="post-sched-time"
                  type="time"
                  value={scheduleTime}
                  onChange={(e) => setScheduleTime(e.target.value)}
                  className="mj-input w-full rounded-lg px-3 py-2 text-xs"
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
                <span>Save Draft</span>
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
              Direct image/video file uploads publish immediately via <strong>Publish Now</strong>.
              For scheduled posts or drafts, use a Public Image URL or Link URL.
            </p>
          </section>
        </div>
      )}

      <LimitReachedModal
        open={Boolean(limitError)}
        limitError={limitError}
        onClose={() => setLimitError(null)}
      />
    </div>
  )
}
