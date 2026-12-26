import { useMemo, useState } from 'react'
import { Link } from 'react-router-dom'
import { ChevronLeft, ChevronRight, Plus } from 'lucide-react'
import DemoDataBadge from '../components/DemoDataBadge'
import FilterDropdown from '../components/FilterDropdown'
import Modal from '../components/Modal'
import PageHeader from '../components/PageHeader'
import StatusBadge from '../components/StatusBadge'
import Tabs from '../components/Tabs'
import { DEMO_CALENDAR_POSTS, DEMO_PAGES } from '../data/saasDemoData'

const WEEKDAYS = ['Sun', 'Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat']

function pad(n) {
  return String(n).padStart(2, '0')
}

function toIsoDate(date) {
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}`
}

export default function ContentCalendarPage() {
  const [view, setView] = useState('month')
  const [cursorDate, setCursorDate] = useState(() => new Date(2026, 11, 1))
  const [selectedPage, setSelectedPage] = useState('all')
  const [selectedPost, setSelectedPost] = useState(null)

  const filteredPosts = useMemo(
    () =>
      DEMO_CALENDAR_POSTS.filter(
        (p) => selectedPage === 'all' || p.pageId === selectedPage,
      ),
    [selectedPage],
  )

  const postsByDate = useMemo(() => {
    const map = new Map()
    for (const post of filteredPosts) {
      const list = map.get(post.date) || []
      list.push(post)
      map.set(post.date, list)
    }
    return map
  }, [filteredPosts])

  const year = cursorDate.getFullYear()
  const month = cursorDate.getMonth()
  const monthLabel = cursorDate.toLocaleString(undefined, { month: 'long', year: 'numeric' })

  const monthCells = useMemo(() => {
    const firstDay = new Date(year, month, 1).getDay()
    const daysInMonth = new Date(year, month + 1, 0).getDate()
    const cells = []
    for (let i = 0; i < firstDay; i += 1) cells.push(null)
    for (let d = 1; d <= daysInMonth; d += 1) {
      cells.push(new Date(year, month, d))
    }
    return cells
  }, [year, month])

  const weekDays = useMemo(() => {
    const base = new Date(2026, 11, Math.min(28, Math.max(1, cursorDate.getDate() || 1)))
    const start = new Date(base)
    start.setDate(base.getDate() - base.getDay())
    return Array.from({ length: 7 }, (_, i) => {
      const d = new Date(start)
      d.setDate(start.getDate() + i)
      return d
    })
  }, [cursorDate])

  function shiftPeriod(delta) {
    setCursorDate((prev) => {
      const next = new Date(prev)
      if (view === 'month') next.setMonth(prev.getMonth() + delta)
      else if (view === 'week') next.setDate(prev.getDate() + delta * 7)
      else next.setDate(prev.getDate() + delta)
      return next
    })
  }

  return (
    <div className="space-y-5">
      <PageHeader
        title="Content Calendar"
        subtitle="Plan scheduled, draft, and published Facebook Page posts."
        action={
          <div className="flex flex-wrap items-center gap-2">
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

      <div className="mj-surface flex flex-col gap-3 rounded-xl p-3 sm:flex-row sm:items-center sm:justify-between">
        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={() => shiftPeriod(-1)}
            aria-label="Previous period"
            className="mj-btn-secondary flex h-8 w-8 items-center justify-center rounded-lg cursor-pointer"
          >
            <ChevronLeft className="h-4 w-4" />
          </button>
          <span className="min-w-[140px] text-center text-sm font-semibold" style={{ color: 'var(--text-primary)' }}>
            {view === 'day'
              ? cursorDate.toLocaleDateString(undefined, { month: 'short', day: 'numeric', year: 'numeric' })
              : monthLabel}
          </span>
          <button
            type="button"
            onClick={() => shiftPeriod(1)}
            aria-label="Next period"
            className="mj-btn-secondary flex h-8 w-8 items-center justify-center rounded-lg cursor-pointer"
          >
            <ChevronRight className="h-4 w-4" />
          </button>
          <button
            type="button"
            onClick={() => setCursorDate(new Date(2026, 11, 26))}
            className="mj-btn-secondary rounded-lg px-2.5 py-1.5 text-xs cursor-pointer"
          >
            Today
          </button>
        </div>

        <FilterDropdown
          value={selectedPage}
          onChange={setSelectedPage}
          ariaLabel="Filter calendar by page"
          options={[
            { value: 'all', label: 'All Demo Pages' },
            ...DEMO_PAGES.map((p) => ({ value: p.id, label: p.name })),
          ]}
        />
      </div>

      <Tabs
        activeTab={view}
        onChange={setView}
        tabs={[
          { id: 'month', label: 'Monthly' },
          { id: 'week', label: 'Weekly' },
          { id: 'day', label: 'Daily' },
        ]}
      />

      {view === 'month' && (
        <div className="mj-surface overflow-x-auto rounded-xl">
          <div className="min-w-[680px]">
            <div
              className="grid grid-cols-7 border-b text-center text-[11px] font-semibold uppercase tracking-wider"
              style={{ borderColor: 'var(--border-subtle)', backgroundColor: 'var(--bg-subtle)', color: 'var(--text-muted)' }}
            >
              {WEEKDAYS.map((d) => (
                <div key={d} className="px-2 py-2.5">
                  {d}
                </div>
              ))}
            </div>
            <div className="grid grid-cols-7">
              {monthCells.map((day, idx) => {
                if (!day) {
                  return (
                    <div
                      key={`blank-${idx}`}
                      className="min-h-[104px] border-b border-r p-2"
                      style={{ borderColor: 'var(--border-subtle)', backgroundColor: 'var(--bg-subtle)' }}
                    />
                  )
                }
                const iso = toIsoDate(day)
                const dayPosts = postsByDate.get(iso) || []
                return (
                  <div
                    key={iso}
                    className="min-h-[104px] border-b border-r p-2 space-y-1.5"
                    style={{ borderColor: 'var(--border-subtle)' }}
                  >
                    <div className="text-[11px] font-medium" style={{ color: 'var(--text-muted)' }}>
                      {day.getDate()}
                    </div>
                    {dayPosts.map((post) => (
                      <button
                        key={post.id}
                        type="button"
                        onClick={() => setSelectedPost(post)}
                        className="w-full rounded-md border px-2 py-1 text-left text-[11px] transition-opacity hover:opacity-85 cursor-pointer"
                        style={
                          post.status === 'published'
                            ? { backgroundColor: 'var(--bg-inverse)', color: 'var(--text-inverse)', borderColor: 'var(--bg-inverse)' }
                            : post.status === 'scheduled'
                              ? { backgroundColor: 'var(--bg-offwhite)', color: 'var(--text-on-offwhite)', borderColor: 'var(--border-strong)' }
                              : { backgroundColor: 'var(--bg-subtle)', color: 'var(--text-secondary)', borderColor: 'var(--border-subtle)' }
                        }
                      >
                        <p className="truncate font-medium">{post.title}</p>
                        <p className="text-[10px] opacity-75">{post.time}</p>
                      </button>
                    ))}
                  </div>
                )
              })}
            </div>
          </div>
        </div>
      )}

      {view === 'week' && (
        <div className="grid grid-cols-1 gap-3 md:grid-cols-7">
          {weekDays.map((day) => {
            const iso = toIsoDate(day)
            const dayPosts = postsByDate.get(iso) || []
            return (
              <div key={iso} className="mj-surface rounded-xl p-3 space-y-2 min-h-[180px]">
                <div className="flex items-center justify-between text-xs">
                  <span className="font-semibold" style={{ color: 'var(--text-primary)' }}>
                    {WEEKDAYS[day.getDay()]}
                  </span>
                  <span style={{ color: 'var(--text-muted)' }}>{day.getDate()}</span>
                </div>
                {dayPosts.length === 0 ? (
                  <p className="pt-4 text-[11px]" style={{ color: 'var(--text-muted)' }}>
                    No posts
                  </p>
                ) : (
                  dayPosts.map((post) => (
                    <button
                      key={post.id}
                      type="button"
                      onClick={() => setSelectedPost(post)}
                      className="mj-surface-subtle w-full rounded-lg p-2 text-left space-y-1 cursor-pointer hover:opacity-85"
                    >
                      <p className="text-xs font-medium" style={{ color: 'var(--text-primary)' }}>
                        {post.title}
                      </p>
                      <div className="flex items-center justify-between text-[10px]" style={{ color: 'var(--text-muted)' }}>
                        <span>{post.time}</span>
                        <span className="capitalize">{post.status}</span>
                      </div>
                    </button>
                  ))
                )}
              </div>
            )
          })}
        </div>
      )}

      {view === 'day' && (
        <div className="mj-surface rounded-xl p-5 space-y-3">
          <h2 className="text-sm font-semibold" style={{ color: 'var(--text-primary)' }}>
            Posts on {toIsoDate(cursorDate)}
          </h2>
          {(postsByDate.get(toIsoDate(cursorDate)) || []).length === 0 ? (
            <p className="text-xs" style={{ color: 'var(--text-muted)' }}>
              No demo posts scheduled for this day.
            </p>
          ) : (
            (postsByDate.get(toIsoDate(cursorDate)) || []).map((post) => (
              <div
                key={post.id}
                onClick={() => setSelectedPost(post)}
                className="mj-surface-subtle flex cursor-pointer items-start justify-between gap-3 rounded-xl p-4"
              >
                <div className="space-y-1">
                  <p className="text-sm font-semibold" style={{ color: 'var(--text-primary)' }}>
                    {post.title}
                  </p>
                  <p className="text-xs" style={{ color: 'var(--text-secondary)' }}>
                    {post.caption}
                  </p>
                  <p className="text-[11px]" style={{ color: 'var(--text-muted)' }}>
                    {post.pageName} · {post.time} · {post.type}
                  </p>
                </div>
                <StatusBadge
                  status={post.status === 'published' ? 'connected' : 'pending'}
                  label={post.status}
                />
              </div>
            ))
          )}
        </div>
      )}

      <Modal
        open={Boolean(selectedPost)}
        onClose={() => setSelectedPost(null)}
        title={selectedPost?.title || 'Post Details'}
        subtitle={selectedPost ? `${selectedPost.pageName} · ${selectedPost.date} at ${selectedPost.time}` : ''}
      >
        {selectedPost && (
          <div className="space-y-3 text-xs">
            <div className="flex items-center gap-2">
              <StatusBadge
                status={selectedPost.status === 'published' ? 'connected' : 'pending'}
                label={selectedPost.status}
              />
              <span className="capitalize" style={{ color: 'var(--text-muted)' }}>
                Format: {selectedPost.type}
              </span>
            </div>
            <div className="mj-surface-subtle rounded-lg p-3 leading-relaxed" style={{ color: 'var(--text-primary)' }}>
              {selectedPost.caption}
            </div>
            <p className="text-[11px]" style={{ color: 'var(--text-muted)' }}>
              Demo preview only — not synced with Facebook Graph API.
            </p>
          </div>
        )}
      </Modal>
    </div>
  )
}
