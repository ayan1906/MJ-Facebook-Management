import { Link } from 'react-router-dom'
import { motion } from 'motion/react'
import ThemeToggle from './ThemeToggle'
import { pageVariants } from '../utils/motion'

const CURRENT_YEAR = new Date().getFullYear()

export default function LegalLayout({ title, subtitle, updatedAt, children }) {
  return (
    <div
      className="min-h-screen flex flex-col"
      style={{ backgroundColor: 'var(--bg-app)', color: 'var(--text-primary)' }}
    >
      <header
        className="border-b"
        style={{
          backgroundColor: 'var(--bg-app)',
          borderColor: 'var(--border-subtle)',
        }}
      >
        <div className="mx-auto flex h-14 max-w-4xl items-center justify-between px-4 sm:px-6">
          <Link to="/" className="flex items-center gap-2.5">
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
          </Link>

          <div className="flex items-center gap-2.5">
            <ThemeToggle compact />
            <Link
              to="/login"
              className="mj-btn-secondary rounded-lg px-3 py-1.5 text-xs font-medium"
            >
              Sign in
            </Link>
          </div>
        </div>
      </header>

      <main className="flex-1 px-4 py-8 sm:px-6 sm:py-12">
        <motion.article
          variants={pageVariants}
          initial="initial"
          animate="animate"
          className="mx-auto max-w-3xl space-y-6"
        >
          <div className="space-y-2">
            <h1
              className="text-2xl font-semibold tracking-tight sm:text-3xl"
              style={{ color: 'var(--text-primary)' }}
            >
              {title}
            </h1>
            {subtitle && (
              <p className="text-sm" style={{ color: 'var(--text-secondary)' }}>
                {subtitle}
              </p>
            )}
            {updatedAt && (
              <p className="text-xs" style={{ color: 'var(--text-muted)' }}>
                Last updated: {updatedAt}
              </p>
            )}
          </div>

          <div className="mj-surface rounded-2xl p-6 sm:p-8 space-y-6 text-sm leading-relaxed">
            {children}
          </div>
        </motion.article>
      </main>

      <footer
        className="border-t py-6"
        style={{ borderColor: 'var(--border-subtle)' }}
      >
        <div className="mx-auto flex max-w-4xl flex-col items-center justify-between gap-3 px-4 text-xs sm:flex-row sm:px-6">
          <p style={{ color: 'var(--text-muted)' }}>
            © {CURRENT_YEAR} MJ Page Management Platform
          </p>
          <nav className="flex flex-wrap items-center gap-4">
            <Link
              to="/privacy-policy"
              className="hover:underline"
              style={{ color: 'var(--text-secondary)' }}
            >
              Privacy Policy
            </Link>
            <Link
              to="/data-deletion"
              className="hover:underline"
              style={{ color: 'var(--text-secondary)' }}
            >
              Data Deletion
            </Link>
            <Link
              to="/login"
              className="hover:underline"
              style={{ color: 'var(--text-secondary)' }}
            >
              Sign in
            </Link>
          </nav>
        </div>
      </footer>
    </div>
  )
}
