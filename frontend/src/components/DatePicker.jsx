import { useEffect, useMemo, useRef, useState } from 'react'
import { AnimatePresence, motion } from 'motion/react'
import { Calendar, ChevronLeft, ChevronRight } from 'lucide-react'
import { EASE_SMOOTH } from '../utils/motion'

const WEEKDAYS = ['Su', 'Mo', 'Tu', 'We', 'Th', 'Fr', 'Sa']
const MONTHS = [
  'January',
  'February',
  'March',
  'April',
  'May',
  'June',
  'July',
  'August',
  'September',
  'October',
  'November',
  'December',
]

function parseISODate(value) {
  if (!value || !/^\d{4}-\d{2}-\d{2}$/.test(value)) return null
  const [y, m, d] = value.split('-').map(Number)
  return new Date(y, m - 1, d)
}

function toISODate(date) {
  const y = date.getFullYear()
  const m = String(date.getMonth() + 1).padStart(2, '0')
  const d = String(date.getDate()).padStart(2, '0')
  return `${y}-${m}-${d}`
}

function formatDisplayDate(value) {
  const dt = parseISODate(value)
  if (!dt) return 'Select date'
  return dt.toLocaleDateString(undefined, {
    month: 'short',
    day: 'numeric',
    year: 'numeric',
  })
}

export default function DatePicker({
  id,
  value,
  onChange,
  minDate,
  disabled = false,
  className = '',
}) {
  const wrapperRef = useRef(null)
  const [open, setOpen] = useState(false)
  const [viewCursor, setViewCursor] = useState(() => {
    const initial = parseISODate(value) || new Date()
    return new Date(initial.getFullYear(), initial.getMonth(), 1)
  })

  const [todayISO] = useState(() => toISODate(new Date()))
  const [tomorrowISO] = useState(() => {
    const dt = new Date()
    dt.setDate(dt.getDate() + 1)
    return toISODate(dt)
  })
  const minISO = minDate || ''

  useEffect(() => {
    if (!open) return undefined
    function handlePointerDown(e) {
      if (wrapperRef.current && !wrapperRef.current.contains(e.target)) {
        setOpen(false)
      }
    }
    function handleKeyDown(e) {
      if (e.key === 'Escape') setOpen(false)
    }
    document.addEventListener('mousedown', handlePointerDown)
    document.addEventListener('keydown', handleKeyDown)
    return () => {
      document.removeEventListener('mousedown', handlePointerDown)
      document.removeEventListener('keydown', handleKeyDown)
    }
  }, [open])

  function toggleOpen() {
    if (disabled) return
    if (!open) {
      const selected = parseISODate(value) || new Date()
      setViewCursor(new Date(selected.getFullYear(), selected.getMonth(), 1))
    }
    setOpen((prev) => !prev)
  }

  const cells = useMemo(() => {
    const year = viewCursor.getFullYear()
    const month = viewCursor.getMonth()
    const firstDay = new Date(year, month, 1).getDay()
    const daysInMonth = new Date(year, month + 1, 0).getDate()
    const prevMonthDays = new Date(year, month, 0).getDate()

    const list = []
    for (let i = firstDay - 1; i >= 0; i -= 1) {
      const d = new Date(year, month - 1, prevMonthDays - i)
      list.push({ date: d, iso: toISODate(d), inMonth: false })
    }
    for (let day = 1; day <= daysInMonth; day += 1) {
      const d = new Date(year, month, day)
      list.push({ date: d, iso: toISODate(d), inMonth: true })
    }
    const remaining = 42 - list.length
    for (let day = 1; day <= remaining; day += 1) {
      const d = new Date(year, month + 1, day)
      list.push({ date: d, iso: toISODate(d), inMonth: false })
    }
    return list
  }, [viewCursor])

  function selectDate(iso) {
    if (minISO && iso < minISO) return
    onChange(iso)
    setOpen(false)
  }

  return (
    <div ref={wrapperRef} className={`relative ${className}`}>
      <button
        id={id}
        type="button"
        disabled={disabled}
        onClick={toggleOpen}
        aria-haspopup="dialog"
        aria-expanded={open}
        className="mj-input flex h-10 w-full cursor-pointer items-center justify-between gap-2 rounded-lg px-3 text-xs font-medium disabled:opacity-50"
      >
        <span className="tabular-nums" style={{ color: value ? 'var(--text-primary)' : 'var(--text-muted)' }}>
          {formatDisplayDate(value)}
        </span>
        <Calendar className="h-3.5 w-3.5 shrink-0" strokeWidth={1.5} style={{ color: 'var(--text-muted)' }} aria-hidden="true" />
      </button>

      <AnimatePresence>
        {open && (
          <motion.div
            role="dialog"
            aria-label="Choose date"
            initial={{ opacity: 0, y: 6, scale: 0.98 }}
            animate={{ opacity: 1, y: 0, scale: 1 }}
            exit={{ opacity: 0, y: 4, scale: 0.98 }}
            transition={{ duration: 0.16, ease: EASE_SMOOTH }}
            className="absolute left-0 bottom-full z-50 mb-2 w-[272px] rounded-xl border p-3"
            style={{
              backgroundColor: 'var(--bg-surface-elevated)',
              borderColor: 'var(--border-strong)',
              boxShadow: 'var(--shadow-elevated)',
            }}
          >
            {/* Header */}
            <div className="mb-2.5 flex items-center justify-between">
              <span className="text-xs font-semibold" style={{ color: 'var(--text-primary)' }}>
                {MONTHS[viewCursor.getMonth()]} {viewCursor.getFullYear()}
              </span>
              <div className="flex items-center gap-1">
                <button
                  type="button"
                  aria-label="Previous month"
                  onClick={() =>
                    setViewCursor(
                      (prev) => new Date(prev.getFullYear(), prev.getMonth() - 1, 1),
                    )
                  }
                  className="mj-btn-secondary flex h-7 w-7 cursor-pointer items-center justify-center rounded-md"
                >
                  <ChevronLeft className="h-3.5 w-3.5" strokeWidth={1.5} />
                </button>
                <button
                  type="button"
                  aria-label="Next month"
                  onClick={() =>
                    setViewCursor(
                      (prev) => new Date(prev.getFullYear(), prev.getMonth() + 1, 1),
                    )
                  }
                  className="mj-btn-secondary flex h-7 w-7 cursor-pointer items-center justify-center rounded-md"
                >
                  <ChevronRight className="h-3.5 w-3.5" strokeWidth={1.5} />
                </button>
              </div>
            </div>

            {/* Weekdays */}
            <div className="mb-1 grid grid-cols-7 text-center">
              {WEEKDAYS.map((day) => (
                <span
                  key={day}
                  className="py-1 text-[10px] font-medium"
                  style={{ color: 'var(--text-muted)' }}
                >
                  {day}
                </span>
              ))}
            </div>

            {/* Day grid */}
            <div className="grid grid-cols-7 gap-0.5">
              {cells.map(({ date, iso, inMonth }) => {
                const isSelected = iso === value
                const isToday = iso === todayISO
                const isDisabled = Boolean(minISO && iso < minISO)
                return (
                  <button
                    key={iso}
                    type="button"
                    disabled={isDisabled}
                    onClick={() => selectDate(iso)}
                    className="flex h-8 w-full cursor-pointer items-center justify-center rounded-lg text-xs tabular-nums transition-colors disabled:cursor-not-allowed disabled:opacity-30"
                    style={
                      isSelected
                        ? {
                            backgroundColor: 'var(--bg-inverse)',
                            color: 'var(--text-inverse)',
                            fontWeight: 600,
                          }
                        : isToday
                          ? {
                              border: '1px solid var(--border-strong)',
                              color: 'var(--text-primary)',
                              fontWeight: 600,
                            }
                          : {
                              color: inMonth ? 'var(--text-primary)' : 'var(--text-muted)',
                            }
                    }
                  >
                    {date.getDate()}
                  </button>
                )
              })}
            </div>

            {/* Footer quick picks */}
            <div
              className="mt-2.5 flex items-center justify-between gap-2 border-t pt-2.5"
              style={{ borderColor: 'var(--border-subtle)' }}
            >
              <div className="flex items-center gap-1.5">
                <button
                  type="button"
                  disabled={Boolean(minISO && todayISO < minISO)}
                  onClick={() => selectDate(todayISO)}
                  className="mj-btn-secondary cursor-pointer rounded-md px-2 py-1 text-[11px] font-medium disabled:opacity-40"
                >
                  Today
                </button>
                <button
                  type="button"
                  onClick={() => selectDate(tomorrowISO)}
                  className="mj-btn-secondary cursor-pointer rounded-md px-2 py-1 text-[11px] font-medium"
                >
                  Tomorrow
                </button>
              </div>
              <button
                type="button"
                onClick={() => setOpen(false)}
                className="cursor-pointer text-[11px] font-medium hover:underline"
                style={{ color: 'var(--text-secondary)' }}
              >
                Close
              </button>
            </div>
          </motion.div>
        )}
      </AnimatePresence>
    </div>
  )
}
