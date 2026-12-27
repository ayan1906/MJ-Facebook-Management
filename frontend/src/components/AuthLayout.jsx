import { Link } from 'react-router-dom'
import { motion } from 'motion/react'
import MjLogo from './MjLogo'
import ThemeToggle from './ThemeToggle'
import AuthVisualPanel from './AuthVisualPanel'
import { EASE_SMOOTH } from '../utils/motion'

export default function AuthLayout({ title, subtitle, children }) {
  return (
    <div
      className="flex min-h-screen flex-col justify-between px-4 py-4 sm:px-6 sm:py-6 lg:px-8"
      style={{ backgroundColor: 'var(--bg-app)', color: 'var(--text-primary)' }}
    >
      <header className="mx-auto flex w-full max-w-5xl items-center justify-between">
        <Link
          to="/login"
          className="inline-flex items-center gap-2.5 rounded-lg focus-visible:outline-2 focus-visible:outline-offset-2"
        >
          <MjLogo size={28} />
          <span className="text-sm font-semibold tracking-tight">MJ Management</span>
        </Link>
        <ThemeToggle />
      </header>

      <main className="mx-auto my-6 w-full max-w-5xl">
        <motion.div
          initial={{ opacity: 0, y: 10 }}
          animate={{ opacity: 1, y: 0 }}
          transition={{ duration: 0.28, ease: EASE_SMOOTH }}
          className="relative overflow-hidden rounded-[24px] border"
          style={{
            backgroundColor: 'var(--bg-surface)',
            borderColor: 'var(--border-subtle)',
            boxShadow: 'var(--shadow-elevated)',
          }}
        >
          <div
            className="relative h-24 w-full overflow-hidden border-b bg-[#0b0b0d] sm:h-28 lg:hidden"
            style={{ borderColor: 'var(--border-subtle)' }}
          >
            <img
              src="/auth-panel.jpg"
              alt=""
              aria-hidden="true"
              className="h-full w-full object-cover object-center grayscale contrast-[1.04]"
            />
            <div
              aria-hidden="true"
              className="absolute inset-0"
              style={{
                background:
                  'linear-gradient(180deg, rgba(9,9,11,0.3) 0%, rgba(9,9,11,0.84) 100%)',
              }}
            />
            <div className="absolute inset-x-0 bottom-0 flex items-center justify-between px-5 pb-3 text-white">
              <span className="inline-flex items-center gap-2 text-xs font-medium">
                <span className="h-1.5 w-1.5 rounded-full bg-white" aria-hidden="true" />
                MJ Page Management
              </span>
            </div>
          </div>

          <div className="grid grid-cols-1 lg:min-h-[600px] lg:grid-cols-2">
            {/* Left form column */}
            <div className="flex flex-col justify-center px-6 py-8 sm:px-10 sm:py-10 lg:px-12 lg:py-12">
              <div className="mx-auto w-full max-w-sm">
                <div className="mb-7">
                  <h1
                    className="text-2xl font-medium tracking-tight"
                    style={{ color: 'var(--text-primary)' }}
                  >
                    {title}
                  </h1>
                  {subtitle && (
                    <p
                      className="mt-1.5 text-[13px] leading-relaxed"
                      style={{ color: 'var(--text-secondary)' }}
                    >
                      {subtitle}
                    </p>
                  )}
                </div>
                {children}
              </div>
            </div>

            {/* Right editorial panel */}
            <div className="hidden p-3 lg:block">
              <AuthVisualPanel mode="static" className="rounded-[12px]" />
            </div>
          </div>
        </motion.div>
      </main>

      <footer
        className="mx-auto flex w-full max-w-5xl flex-wrap items-center justify-between gap-x-6 gap-y-2 text-[11px]"
        style={{ color: 'var(--text-muted)' }}
      >
        <span>MJ Page Management Platform</span>
        <div className="flex items-center gap-4">
          <Link
            to="/privacy-policy"
            className="transition-colors hover:underline"
            style={{ color: 'var(--text-secondary)' }}
          >
            Privacy policy
          </Link>
          <Link
            to="/data-deletion"
            className="transition-colors hover:underline"
            style={{ color: 'var(--text-secondary)' }}
          >
            Data deletion
          </Link>
        </div>
      </footer>
    </div>
  )
}
