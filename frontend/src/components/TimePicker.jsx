import { useEffect, useMemo, useRef, useState } from 'react'
import { AnimatePresence, motion } from 'motion/react'
import { Clock } from 'lucide-react'
import { EASE_SMOOTH } from '../utils/motion'

const HOURS_12 = Array.from({ length: 12 }, (_, i) => i + 1)
const PRESETS = [
  { label: '9:00 AM', value: '09:00' },
  { label: '12:00 PM', value: '12:00' },
  { label: '6:00 PM', value: '18:00' },
  { label: '9:00 PM', value: '21:00' },
]

function parseTime24(value) {
  if (!value || !/^\d{2}:\d{2}$/.test(value)) {
    return { hour12: 6, minute: 0, period: 'PM' }
  }
  const [hRaw, mRaw] = value.split(':').map(Number)
  const h = Math.max(0, Math.min(23, hRaw))
  const m = Math.max(0, Math.min(59, mRaw))
  const period = h >= 12 ? 'PM' : 'AM'
  const hour12 = h % 12 === 0 ? 12 : h % 12
  return { hour12, minute: m, period }
}

function toTime24(hour12, minute, period) {
  let h24 = hour12 % 12
  if (period === 'PM') h24 += 12
  return `${String(h24).padStart(2, '0')}:${String(minute).padStart(2, '0')}`
}

function formatDisplayTime(value) {
  const { hour12, minute, period } = parseTime24(value)
  return `${String(hour12).padStart(2, '0')}:${String(minute).padStart(2, '0')} ${period}`
}

export default function TimePicker({
  id,
  value,
  onChange,
  disabled = false,
  className = '',
}) {
  const wrapperRef = useRef(null)
  const [open, setOpen] = useState(false)
  const { hour12, minute, period } = useMemo(() => parseTime24(value), [value])

  const minuteOptions = useMemo(() => {
    const base = Array.from({ length: 12 }, (_, i) => i * 5)
    if (!base.includes(minute)) {
      return [...base, minute].sort((a, b) => a - b)
    }
    return base
  }, [minute])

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

  function update(nextHour, nextMin, nextPeriod) {
    onChange(toTime24(nextHour, nextMin, nextPeriod))
  }

  return (
    <div ref={wrapperRef} className={`relative ${className}`}>
      <button
        id={id}
        type="button"
        disabled={disabled}
        onClick={() => !disabled && setOpen((prev) => !prev)}
        aria-haspopup="dialog"
        aria-expanded={open}
        className="mj-input flex h-10 w-full cursor-pointer items-center justify-between gap-2 rounded-lg px-3 text-xs font-medium disabled:opacity-50"
      >
        <span className="tabular-nums" style={{ color: 'var(--text-primary)' }}>
          {formatDisplayTime(value)}
        </span>
        <Clock className="h-3.5 w-3.5 shrink-0" strokeWidth={1.5} style={{ color: 'var(--text-muted)' }} aria-hidden="true" />
      </button>

      <AnimatePresence>
        {open && (
          <motion.div
            role="dialog"
            aria-label="Choose time"
            initial={{ opacity: 0, y: 6, scale: 0.98 }}
            animate={{ opacity: 1, y: 0, scale: 1 }}
            exit={{ opacity: 0, y: 4, scale: 0.98 }}
            transition={{ duration: 0.16, ease: EASE_SMOOTH }}
            className="absolute right-0 bottom-full z-50 mb-2 w-[256px] rounded-xl border p-3 sm:left-0 sm:right-auto"
            style={{
              backgroundColor: 'var(--bg-surface-elevated)',
              borderColor: 'var(--border-strong)',
              boxShadow: 'var(--shadow-elevated)',
            }}
          >
            {/* Column labels */}
            <div className="mb-1.5 grid grid-cols-3 gap-1.5 text-center text-[10px] font-medium" style={{ color: 'var(--text-muted)' }}>
              <span>Hour</span>
              <span>Min</span>
              <span>Period</span>
            </div>

            {/* 3-column selector */}
            <div className="grid grid-cols-3 gap-1.5">
              {/* Hours */}
              <div
                className="max-h-48 space-y-0.5 overflow-y-auto rounded-lg border p-1"
                style={{ borderColor: 'var(--border-subtle)', backgroundColor: 'var(--bg-subtle)' }}
              >
                {HOURS_12.map((h) => {
                  const active = h === hour12
                  return (
                    <button
                      key={h}
                      type="button"
                      onClick={() => update(h, minute, period)}
                      className="flex h-8 w-full cursor-pointer items-center justify-center rounded-md text-xs tabular-nums transition-colors"
                      style={
                        active
                          ? {
                              backgroundColor: 'var(--bg-inverse)',
                              color: 'var(--text-inverse)',
                              fontWeight: 600,
                            }
                          : { color: 'var(--text-primary)' }
                      }
                    >
                      {String(h).padStart(2, '0')}
                    </button>
                  )
                })}
              </div>

              {/* Minutes */}
              <div
                className="max-h-48 space-y-0.5 overflow-y-auto rounded-lg border p-1"
                style={{ borderColor: 'var(--border-subtle)', backgroundColor: 'var(--bg-subtle)' }}
              >
                {minuteOptions.map((m) => {
                  const active = m === minute
                  return (
                    <button
                      key={m}
                      type="button"
                      onClick={() => update(hour12, m, period)}
                      className="flex h-8 w-full cursor-pointer items-center justify-center rounded-md text-xs tabular-nums transition-colors"
                      style={
                        active
                          ? {
                              backgroundColor: 'var(--bg-inverse)',
                              color: 'var(--text-inverse)',
                              fontWeight: 600,
                            }
                          : { color: 'var(--text-primary)' }
                      }
                    >
                      {String(m).padStart(2, '0')}
                    </button>
                  )
                })}
              </div>

              {/* AM / PM */}
              <div
                className="flex flex-col gap-1 rounded-lg border p-1"
                style={{ borderColor: 'var(--border-subtle)', backgroundColor: 'var(--bg-subtle)' }}
              >
                {['AM', 'PM'].map((p) => {
                  const active = p === period
                  return (
                    <button
                      key={p}
                      type="button"
                      onClick={() => update(hour12, minute, p)}
                      className="flex h-9 w-full cursor-pointer items-center justify-center rounded-md text-xs font-medium transition-colors"
                      style={
                        active
                          ? {
                              backgroundColor: 'var(--bg-inverse)',
                              color: 'var(--text-inverse)',
                              fontWeight: 600,
                            }
                          : { color: 'var(--text-primary)' }
                      }
                    >
                      {p}
                    </button>
                  )
                })}
              </div>
            </div>

            {/* Quick presets */}
            <div
              className="mt-2.5 grid grid-cols-2 gap-1.5 border-t pt-2.5"
              style={{ borderColor: 'var(--border-subtle)' }}
            >
              {PRESETS.map((preset) => {
                const active = preset.value === value
                return (
                  <button
                    key={preset.value}
                    type="button"
                    onClick={() => {
                      onChange(preset.value)
                      setOpen(false)
                    }}
                    className="cursor-pointer rounded-md border px-2 py-1 text-[11px] font-medium tabular-nums transition-colors"
                    style={
                      active
                        ? {
                            backgroundColor: 'var(--bg-inverse)',
                            color: 'var(--text-inverse)',
                            borderColor: 'var(--bg-inverse)',
                          }
                        : {
                            backgroundColor: 'var(--bg-surface)',
                            color: 'var(--text-secondary)',
                            borderColor: 'var(--border-subtle)',
                          }
                    }
                  >
                    {preset.label}
                  </button>
                )
              })}
            </div>

            <div className="mt-2 flex justify-end">
              <button
                type="button"
                onClick={() => setOpen(false)}
                className="mj-btn-primary cursor-pointer rounded-md px-3 py-1 text-[11px] font-medium"
              >
                Done
              </button>
            </div>
          </motion.div>
        )}
      </AnimatePresence>
    </div>
  )
}
