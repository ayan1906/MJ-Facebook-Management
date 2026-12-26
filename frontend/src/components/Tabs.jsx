export default function Tabs({ tabs = [], activeTab, onChange, className = '' }) {
  return (
    <div
      className={`flex flex-wrap items-center gap-1.5 border-b pb-3 ${className}`}
      style={{ borderColor: 'var(--border-subtle)' }}
    >
      {tabs.map((tab) => {
        const isActive = tab.id === activeTab
        return (
          <button
            key={tab.id}
            type="button"
            onClick={() => onChange(tab.id)}
            className="inline-flex items-center gap-1.5 rounded-lg border px-3 py-1.5 text-xs font-medium transition-colors cursor-pointer"
            style={
              isActive
                ? {
                    backgroundColor: 'var(--bg-inverse)',
                    color: 'var(--text-inverse)',
                    borderColor: 'var(--bg-inverse)',
                  }
                : {
                    backgroundColor: 'transparent',
                    color: 'var(--text-secondary)',
                    borderColor: 'var(--border-subtle)',
                  }
            }
          >
            {tab.label}
            {typeof tab.count === 'number' && (
              <span
                className="rounded px-1.5 py-0.5 text-[10px]"
                style={{
                  backgroundColor: isActive ? 'rgba(255,255,255,0.18)' : 'var(--bg-subtle)',
                }}
              >
                {tab.count}
              </span>
            )}
          </button>
        )
      })}
    </div>
  )
}
