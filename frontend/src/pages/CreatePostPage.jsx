import { useState } from 'react'
import { Calendar, Check, FileEdit, Image, Link2, Send, Video, X } from 'lucide-react'
import DemoDataBadge from '../components/DemoDataBadge'
import FilterDropdown from '../components/FilterDropdown'
import PageHeader from '../components/PageHeader'
import { DEMO_PAGES } from '../data/saasDemoData'

export default function CreatePostPage() {
  const [pageId, setPageId] = useState(DEMO_PAGES[0].id)
  const [caption, setCaption] = useState('')
  const [linkUrl, setLinkUrl] = useState('')
  const [scheduleDate, setScheduleDate] = useState('2026-12-28')
  const [scheduleTime, setScheduleTime] = useState('18:00')
  const [mediaFile, setMediaFile] = useState(null)
  const [mediaPreview, setMediaPreview] = useState('')
  const [mediaType, setMediaType] = useState('')
  const [notice, setNotice] = useState('')
  const [error, setError] = useState('')

  const selectedPage = DEMO_PAGES.find((p) => p.id === pageId) || DEMO_PAGES[0]

  function handleFileChange(e) {
    const file = e.target.files?.[0]
    if (!file) return
    if (mediaPreview) URL.revokeObjectURL(mediaPreview)
    setMediaFile(file)
    setMediaType(file.type.startsWith('video/') ? 'video' : 'image')
    setMediaPreview(URL.createObjectURL(file))
  }

  function clearMedia() {
    if (mediaPreview) URL.revokeObjectURL(mediaPreview)
    setMediaFile(null)
    setMediaPreview('')
    setMediaType('')
  }

  function handleAction(kind) {
    if (!caption.trim() && !mediaFile && !linkUrl.trim()) {
      setError('Add a caption, media file, or link before saving.')
      setNotice('')
      return
    }
    setError('')
    if (kind === 'publish') {
      setNotice('Demo UI action recorded locally — real Facebook publishing is not connected yet.')
    } else if (kind === 'schedule') {
      setNotice(
        `Demo schedule preview set for ${scheduleDate} at ${scheduleTime} (not saved to backend).`,
      )
    } else {
      setNotice('Demo draft preview saved locally (not saved to backend).')
    }
  }

  return (
    <div className="space-y-5">
      <PageHeader
        title="Create Post"
        subtitle="Compose and preview Facebook Page posts before scheduling or publishing."
        action={<DemoDataBadge label="DEMO COMPOSER" />}
      />

      {error && (
        <div
          className="rounded-xl px-4 py-3 text-xs font-medium"
          style={{ backgroundColor: 'var(--bg-offwhite)', color: 'var(--text-on-offwhite)' }}
        >
          {error}
        </div>
      )}
      {notice && (
        <div
          className="flex items-center gap-2 rounded-xl border px-4 py-3 text-xs font-medium"
          style={{
            backgroundColor: 'var(--bg-subtle)',
            color: 'var(--text-primary)',
            borderColor: 'var(--border-strong)',
          }}
        >
          <Check className="h-4 w-4 shrink-0" />
          <span>{notice}</span>
        </div>
      )}

      <div className="grid grid-cols-1 gap-5 lg:grid-cols-12">
        {/* Composer */}
        <section className="mj-surface space-y-4 rounded-xl p-5 lg:col-span-7">
          <div>
            <label className="mb-1 block text-xs font-medium" style={{ color: 'var(--text-secondary)' }}>
              Target Facebook Page (Demo)
            </label>
            <FilterDropdown
              value={pageId}
              onChange={setPageId}
              className="w-full"
              ariaLabel="Target page"
              options={DEMO_PAGES.map((p) => ({ value: p.id, label: p.name }))}
            />
          </div>

          <div>
            <div className="mb-1 flex items-center justify-between text-xs">
              <label style={{ color: 'var(--text-secondary)' }}>Caption</label>
              <span style={{ color: 'var(--text-muted)' }}>{caption.length} / 2000</span>
            </div>
            <textarea
              rows={6}
              maxLength={2000}
              value={caption}
              onChange={(e) => setCaption(e.target.value)}
              placeholder="Write your Facebook post caption..."
              className="mj-input w-full rounded-lg px-3 py-2.5 text-sm"
            />
          </div>

          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
            <label className="mj-btn-secondary flex items-center justify-center gap-2 rounded-lg px-3 py-2 text-xs font-medium cursor-pointer">
              <Image className="h-3.5 w-3.5" />
              <span>Attach Image</span>
              <input type="file" accept="image/*" onChange={handleFileChange} className="hidden" />
            </label>
            <label className="mj-btn-secondary flex items-center justify-center gap-2 rounded-lg px-3 py-2 text-xs font-medium cursor-pointer">
              <Video className="h-3.5 w-3.5" />
              <span>Attach Video</span>
              <input type="file" accept="video/*" onChange={handleFileChange} className="hidden" />
            </label>
          </div>

          {mediaFile && (
            <div className="mj-surface-subtle flex items-center justify-between gap-2 rounded-lg px-3 py-2 text-xs">
              <span className="truncate" style={{ color: 'var(--text-primary)' }}>
                {mediaFile.name} ({mediaType})
              </span>
              <button type="button" onClick={clearMedia} className="cursor-pointer" style={{ color: 'var(--text-muted)' }}>
                <X className="h-3.5 w-3.5" />
              </button>
            </div>
          )}

          <div>
            <label className="mb-1 flex items-center gap-1.5 text-xs font-medium" style={{ color: 'var(--text-secondary)' }}>
              <Link2 className="h-3.5 w-3.5" />
              <span>Link Preview URL (Optional)</span>
            </label>
            <input
              type="url"
              value={linkUrl}
              onChange={(e) => setLinkUrl(e.target.value)}
              placeholder="https://example.com/campaign"
              className="mj-input w-full rounded-lg px-3 py-2 text-sm"
            />
          </div>

          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
            <div>
              <label className="mb-1 block text-xs font-medium" style={{ color: 'var(--text-secondary)' }}>
                Schedule Date
              </label>
              <input
                type="date"
                value={scheduleDate}
                onChange={(e) => setScheduleDate(e.target.value)}
                className="mj-input w-full rounded-lg px-3 py-2 text-sm"
              />
            </div>
            <div>
              <label className="mb-1 block text-xs font-medium" style={{ color: 'var(--text-secondary)' }}>
                Schedule Time
              </label>
              <input
                type="time"
                value={scheduleTime}
                onChange={(e) => setScheduleTime(e.target.value)}
                className="mj-input w-full rounded-lg px-3 py-2 text-sm"
              />
            </div>
          </div>

          <div className="flex flex-wrap gap-2 pt-2">
            <button
              type="button"
              onClick={() => handleAction('publish')}
              className="mj-btn-primary inline-flex items-center gap-1.5 rounded-lg px-4 py-2 text-xs font-medium cursor-pointer"
            >
              <Send className="h-3.5 w-3.5" />
              <span>Publish Now</span>
            </button>
            <button
              type="button"
              onClick={() => handleAction('schedule')}
              className="mj-btn-secondary inline-flex items-center gap-1.5 rounded-lg px-4 py-2 text-xs font-medium cursor-pointer"
            >
              <Calendar className="h-3.5 w-3.5" />
              <span>Schedule Post</span>
            </button>
            <button
              type="button"
              onClick={() => handleAction('draft')}
              className="mj-btn-secondary inline-flex items-center gap-1.5 rounded-lg px-4 py-2 text-xs font-medium cursor-pointer"
            >
              <FileEdit className="h-3.5 w-3.5" />
              <span>Save Draft</span>
            </button>
          </div>
        </section>

        {/* Live Preview */}
        <section className="space-y-2 lg:col-span-5">
          <p className="text-[11px] font-semibold uppercase tracking-wider" style={{ color: 'var(--text-muted)' }}>
            Post Preview
          </p>
          <div className="mj-surface rounded-xl p-4 space-y-3">
            <div className="flex items-center gap-2.5">
              <div
                className="flex h-9 w-9 items-center justify-center rounded-full text-xs font-bold"
                style={{ backgroundColor: 'var(--bg-inverse)', color: 'var(--text-inverse)' }}
              >
                {selectedPage.name.slice(0, 2).toUpperCase()}
              </div>
              <div>
                <p className="text-xs font-semibold" style={{ color: 'var(--text-primary)' }}>
                  {selectedPage.name}
                </p>
                <p className="text-[11px]" style={{ color: 'var(--text-muted)' }}>
                  Scheduled · {scheduleDate} {scheduleTime}
                </p>
              </div>
            </div>

            <p className="whitespace-pre-wrap text-sm leading-relaxed" style={{ color: 'var(--text-primary)' }}>
              {caption || 'Your post caption will appear here as you type.'}
            </p>

            {mediaPreview && mediaType === 'image' && (
              <img src={mediaPreview} alt="Upload preview" className="max-h-64 w-full rounded-lg object-cover border" style={{ borderColor: 'var(--border-subtle)' }} />
            )}
            {mediaPreview && mediaType === 'video' && (
              <video src={mediaPreview} controls className="max-h-64 w-full rounded-lg border" style={{ borderColor: 'var(--border-subtle)' }} />
            )}
            {linkUrl.trim() && (
              <div className="mj-surface-subtle rounded-lg p-3 text-xs">
                <p className="truncate font-medium" style={{ color: 'var(--text-primary)' }}>
                  {linkUrl}
                </p>
                <p className="mt-0.5 text-[11px]" style={{ color: 'var(--text-muted)' }}>
                  Link preview card (demo)
                </p>
              </div>
            )}

            <div className="flex justify-between border-t pt-2.5 text-[11px]" style={{ borderColor: 'var(--border-subtle)', color: 'var(--text-muted)' }}>
              <span>Like</span>
              <span>Comment</span>
              <span>Share</span>
            </div>
          </div>
        </section>
      </div>
    </div>
  )
}
