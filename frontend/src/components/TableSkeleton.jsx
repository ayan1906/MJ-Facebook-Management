export function TableSkeleton({ rows = 5, columns = 5 }) {
  return (
    <div className="mj-surface overflow-hidden rounded-xl p-4 space-y-3">
      <div className="grid gap-3" style={{ gridTemplateColumns: `repeat(${columns}, minmax(0, 1fr))` }}>
        {Array.from({ length: columns }).map((_, idx) => (
          <div
            key={`head-${idx}`}
            className="h-3 rounded animate-pulse"
            style={{ backgroundColor: 'var(--bg-subtle)' }}
          />
        ))}
      </div>
      <div className="space-y-2.5 pt-2">
        {Array.from({ length: rows }).map((_, rIdx) => (
          <div
            key={`row-${rIdx}`}
            className="grid gap-3"
            style={{ gridTemplateColumns: `repeat(${columns}, minmax(0, 1fr))` }}
          >
            {Array.from({ length: columns }).map((__, cIdx) => (
              <div
                key={`cell-${rIdx}-${cIdx}`}
                className="h-4 rounded animate-pulse"
                style={{ backgroundColor: 'var(--bg-subtle)' }}
              />
            ))}
          </div>
        ))}
      </div>
    </div>
  )
}

export function CardGridSkeleton({ count = 4 }) {
  return (
    <div className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-5">
      {Array.from({ length: count }).map((_, idx) => (
        <div key={`card-${idx}`} className="mj-surface rounded-xl p-4 space-y-3">
          <div
            className="h-3 w-20 rounded animate-pulse"
            style={{ backgroundColor: 'var(--bg-subtle)' }}
          />
          <div
            className="h-7 w-14 rounded animate-pulse"
            style={{ backgroundColor: 'var(--bg-subtle)' }}
          />
        </div>
      ))}
    </div>
  )
}
