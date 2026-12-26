export default function Pagination({ page = 1, totalPages = 1, total = 0, onPageChange }) {
  if (totalPages <= 1) return null
  return (
    <div
      className="flex flex-wrap items-center justify-between gap-2 text-xs"
      style={{ color: 'var(--text-muted)' }}
    >
      <span>
        Page {page} of {totalPages}
        {total > 0 ? ` (${total} total)` : ''}
      </span>
      <div className="flex gap-2">
        <button
          type="button"
          disabled={page <= 1}
          onClick={() => onPageChange(Math.max(1, page - 1))}
          className="mj-btn-secondary rounded-lg px-3 py-1 cursor-pointer disabled:opacity-40"
        >
          Previous
        </button>
        <button
          type="button"
          disabled={page >= totalPages}
          onClick={() => onPageChange(Math.min(totalPages, page + 1))}
          className="mj-btn-secondary rounded-lg px-3 py-1 cursor-pointer disabled:opacity-40"
        >
          Next
        </button>
      </div>
    </div>
  )
}
