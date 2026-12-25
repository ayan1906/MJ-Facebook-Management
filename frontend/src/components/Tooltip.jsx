import { useState } from 'react'
import { AnimatePresence, motion } from 'motion/react'
import { TRANSITION_FAST } from '../utils/motion'

export default function Tooltip({ label, enabled = true, children }) {
  const [open, setOpen] = useState(false)

  if (!enabled || !label) {
    return children
  }

  return (
    <div
      className="relative flex w-full items-center justify-center"
      onMouseEnter={() => setOpen(true)}
      onMouseLeave={() => setOpen(false)}
      onFocus={() => setOpen(true)}
      onBlur={() => setOpen(false)}
    >
      {children}
      <AnimatePresence>
        {open && (
          <motion.div
            initial={{ opacity: 0, x: -4 }}
            animate={{ opacity: 1, x: 0 }}
            exit={{ opacity: 0, x: -4 }}
            transition={TRANSITION_FAST}
            role="tooltip"
            style={{
              backgroundColor: 'var(--bg-offwhite)',
              color: 'var(--text-on-offwhite)',
              boxShadow: 'var(--shadow-elevated)',
            }}
            className="pointer-events-none absolute left-full top-1/2 z-50 ml-2.5 -translate-y-1/2 whitespace-nowrap rounded-md px-2.5 py-1 text-xs font-medium"
          >
            {label}
          </motion.div>
        )}
      </AnimatePresence>
    </div>
  )
}
