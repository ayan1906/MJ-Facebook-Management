export default function StatusBadge({ status, label }) {
  const key = String(status || '').toLowerCase()
  const text = label || (key ? key.charAt(0).toUpperCase() + key.slice(1) : '')

  const isHighContrast =
    key === 'replied' ||
    key === 'success' ||
    key === 'connected' ||
    key === 'auto' ||
    key === 'ai_reply' ||
    key === 'sent' ||
    key === 'delivered'
  const isFailed =
    key === 'failed' ||
    key === 'expired' ||
    key === 'needs_reauthorization' ||
    key === 'permission_missing'

  const style = isFailed
    ? {
        backgroundColor: 'var(--bg-offwhite)',
        color: 'var(--text-on-offwhite)',
        borderColor: 'var(--border-strong)',
      }
    : isHighContrast
      ? {
          backgroundColor: 'var(--bg-inverse)',
          color: 'var(--text-inverse)',
          borderColor: 'var(--bg-inverse)',
        }
      : {
          backgroundColor: 'var(--bg-subtle)',
          color: 'var(--text-secondary)',
          borderColor: 'var(--border-subtle)',
        }

  return (
    <span
      style={style}
      className="inline-flex items-center gap-1 rounded-md border px-2 py-0.5 text-[11px] font-medium leading-tight"
    >
      {isFailed && (
        <span
          className="inline-block h-1.5 w-1.5 rounded-full"
          style={{ backgroundColor: 'var(--text-on-offwhite)' }}
        />
      )}
      {text}
    </span>
  )
}
