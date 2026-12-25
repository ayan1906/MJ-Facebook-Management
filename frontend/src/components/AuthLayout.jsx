import { Link } from 'react-router-dom'
import { motion } from 'motion/react'
import ThemeToggle from './ThemeToggle'
import { pageVariants } from '../utils/motion'

export default function AuthLayout({ title, subtitle, children }) {
  return (
    <div
      className="min-h-screen flex flex-col justify-between p-4 sm:p-6"
      style={{ backgroundColor: 'var(--bg-app)', color: 'var(--text-primary)' }}
    >
      <div className="flex items-center justify-between">
        <div className="flex items-center gap-2.5">
          <div
            className="flex h-7 w-7 items-center justify-center rounded-md text-xs font-bold tracking-tight"
            style={{
              backgroundColor: 'var(--bg-inverse)',
              color: 'var(--text-inverse)',
            }}
          >
            MJ
          </div>
          <span className="text-sm font-semibold tracking-tight">MJ</span>
        </div>
        <ThemeToggle />
      </div>

      <motion.div
        variants={pageVariants}
        initial="initial"
        animate="animate"
        className="mx-auto my-8 w-full max-w-sm"
      >
        <div className="mj-surface rounded-2xl p-6 sm:p-7">
          <div className="mb-6">
            <h1
              className="text-xl font-semibold tracking-tight"
              style={{ color: 'var(--text-primary)' }}
            >
              {title}
            </h1>
            {subtitle && (
              <p className="mt-1 text-xs" style={{ color: 'var(--text-secondary)' }}>
                {subtitle}
              </p>
            )}
          </div>
          {children}
        </div>
      </motion.div>

      <footer className="flex flex-wrap items-center justify-center gap-x-4 gap-y-1 text-[11px]" style={{ color: 'var(--text-muted)' }}>
        <span>MJ Page Management Platform</span>
        <Link to="/privacy-policy" className="hover:underline" style={{ color: 'var(--text-secondary)' }}>
          Privacy Policy
        </Link>
        <Link to="/data-deletion" className="hover:underline" style={{ color: 'var(--text-secondary)' }}>
          Data Deletion
        </Link>
      </footer>
    </div>
  )
}
