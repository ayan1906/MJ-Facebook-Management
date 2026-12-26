export default function FilterDropdown({
  value,
  onChange,
  options = [],
  ariaLabel = 'Filter',
  className = '',
}) {
  return (
    <select
      value={value}
      onChange={(e) => onChange(e.target.value)}
      aria-label={ariaLabel}
      className={`mj-input rounded-lg px-3 py-1.5 text-sm cursor-pointer ${className}`}
    >
      {options.map((opt) => (
        <option key={opt.value} value={opt.value}>
          {opt.label}
        </option>
      ))}
    </select>
  )
}
