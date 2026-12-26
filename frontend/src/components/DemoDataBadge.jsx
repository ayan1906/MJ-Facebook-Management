import { Info } from 'lucide-react'

export default function DemoDataBadge({ label = 'DEMO DATA', note }) {
  return (
    <span
      title={note || 'Showing local demo data for UI preview only.'}
      className="inline-flex items-center gap-1 rounded-md border px-2 py-0.5 text-[10px] font-semibold uppercase tracking-wider"
      style={{
        backgroundColor: 'var(--bg-subtle)',
        color: 'var(--text-secondary)',
        borderColor: 'var(--border-strong)',
      }}
    >
      <Info className="h-3 w-3" />
      <span>{label}</span>
    </span>
  )
}
