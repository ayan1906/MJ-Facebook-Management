import { motion } from 'motion/react'
import { TRANSITION_FAST, fadeUpItem } from '../utils/motion'

export default function StatCard({ label, value, helper, icon: Icon }) {
  return (
    <motion.div
      variants={fadeUpItem}
      whileHover={{ y: -2, transition: TRANSITION_FAST }}
      className="mj-surface rounded-xl p-4 transition-colors"
    >
      <div className="flex items-center justify-between gap-2">
        <span className="text-xs font-medium" style={{ color: 'var(--text-secondary)' }}>
          {label}
        </span>
        {Icon && (
          <span
            className="flex h-7 w-7 items-center justify-center rounded-lg border"
            style={{
              backgroundColor: 'var(--bg-subtle)',
              borderColor: 'var(--border-subtle)',
              color: 'var(--text-primary)',
            }}
          >
            <Icon className="h-3.5 w-3.5" />
          </span>
        )}
      </div>
      <div
        className="mt-2.5 text-2xl font-semibold tracking-tight"
        style={{ color: 'var(--text-primary)' }}
      >
        {value}
      </div>
      {helper && (
        <p className="mt-1 text-xs" style={{ color: 'var(--text-muted)' }}>
          {helper}
        </p>
      )}
    </motion.div>
  )
}
