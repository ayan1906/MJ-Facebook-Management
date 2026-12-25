import { motion } from 'motion/react'
import { TRANSITION_BASE } from '../utils/motion'

export default function EmptyState({ icon: Icon, title, description }) {
  return (
    <motion.div
      initial={{ opacity: 0, y: 6 }}
      animate={{ opacity: 1, y: 0 }}
      transition={TRANSITION_BASE}
      className="mj-surface rounded-xl p-10 text-center"
    >
      {Icon && (
        <div
          className="mx-auto mb-3 flex h-10 w-10 items-center justify-center rounded-full border"
          style={{
            backgroundColor: 'var(--bg-subtle)',
            borderColor: 'var(--border-subtle)',
            color: 'var(--text-secondary)',
          }}
        >
          <Icon className="h-4 w-4" />
        </div>
      )}
      <p className="text-sm font-medium" style={{ color: 'var(--text-primary)' }}>
        {title}
      </p>
      {description && (
        <p className="mt-1 text-xs" style={{ color: 'var(--text-muted)' }}>
          {description}
        </p>
      )}
    </motion.div>
  )
}
