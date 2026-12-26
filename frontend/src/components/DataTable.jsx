import EmptyState from './EmptyState'

export default function DataTable({
  columns = [],
  rows = [],
  rowKey = (row) => row.id,
  onRowClick,
  emptyIcon,
  emptyTitle = 'No records found',
  emptyDescription,
}) {
  if (rows.length === 0) {
    return (
      <EmptyState icon={emptyIcon} title={emptyTitle} description={emptyDescription} />
    )
  }

  return (
    <div className="mj-surface overflow-x-auto rounded-xl">
      <table
        className="min-w-full divide-y text-left text-sm"
        style={{ borderColor: 'var(--border-subtle)' }}
      >
        <thead
          className="text-[11px] font-semibold uppercase tracking-wider"
          style={{
            backgroundColor: 'var(--bg-subtle)',
            color: 'var(--text-muted)',
          }}
        >
          <tr>
            {columns.map((col) => (
              <th key={col.key} className={`whitespace-nowrap px-4 py-3 ${col.headerClassName || ''}`}>
                {col.label}
              </th>
            ))}
          </tr>
        </thead>
        <tbody className="divide-y" style={{ borderColor: 'var(--border-subtle)' }}>
          {rows.map((row) => (
            <tr
              key={rowKey(row)}
              onClick={onRowClick ? () => onRowClick(row) : undefined}
              className={`transition-colors ${onRowClick ? 'cursor-pointer' : ''}`}
              style={{ borderColor: 'var(--border-subtle)' }}
              onMouseEnter={(e) => {
                e.currentTarget.style.backgroundColor = 'var(--bg-surface-hover)'
              }}
              onMouseLeave={(e) => {
                e.currentTarget.style.backgroundColor = 'transparent'
              }}
            >
              {columns.map((col) => (
                <td key={col.key} className={`px-4 py-3 text-xs ${col.className || ''}`}>
                  {col.render ? col.render(row) : row[col.key]}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}
