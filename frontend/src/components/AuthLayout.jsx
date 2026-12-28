import { Link } from 'react-router-dom'
import { motion } from 'motion/react'
import MjLogo from './MjLogo'
import ThemeToggle from './ThemeToggle'
import AuthVisualPanel from './AuthVisualPanel'
import { EASE_SMOOTH } from '../utils/motion'

export default function AuthLayout({ title, subtitle, children }) {
  return (
    <div
      className="flex min-h-[100dvh] flex-col justify-between overflow-x-hidden px-3 py-3 sm:px-6 sm:py-6 lg:px-8"
      style={{ backgroundColor: 'var(--bg-app)', color: 'var(--text-primary)' }}
    >
      <header className="mx-auto flex w-full max-w-5xl items-center justify-between gap-3">
        <Link
          to="/login"
          className="inline-flex min-w-0 items-center gap-2 rounded-lg py-1 focus-visible:outline-2 focus-visible:outline-offset-2"
        >
          <MjLogo size={28} />
          <span className="truncate text-sm font-semibold tracking-tight">MJ Management</span>
        </Link>
        <ThemeToggle />
      </header>

      <main className="mx-auto my-4 w-full max-w-5xl sm:my-6">
        <motion.div
          initial={{ opacity: 0, y: 10 }}
          animate={{ opacity: 1, y: 0 }}
          transition={{ duration: 0.28, ease: EASE_SMOOTH }}
          className="relative overflow-hidden rounded-[20px] border sm:rounded-[24px]"
          style={{
            backgroundColor: 'var(--bg-surface)',
            borderColor: 'var(--border-subtle)',
            boxShadow: 'var(--shadow-elevated)',
          }}
        >
          <div
            className="relative h-28 w-full overflow-hidden border-b bg-[#0b0b0d] sm:h-36 lg:hidden"
            style={{ borderColor: 'var(--border-subtle)' }}
          >
            <img
              src="/auth-workspace.jpg"
              alt=""
              aria-hidden="true"
              className="h-full w-full object-cover object-[50%_18%] grayscale"
            />
            <div
              aria-hidden="true"
              className="absolute inset-0"
              style={{
                background:
                  'linear-gradient(180deg, rgba(9,9,11,0.32) 0%, rgba(9,9,11,0.88) 100%)',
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
            <div className="flex flex-col justify-center px-5 py-6 sm:px-10 sm:py-10 lg:px-12 lg:py-12">
              <div className="mx-auto w-full max-w-sm">
                <div className="mb-6 sm:mb-7">
                  <h1
                    className="text-xl font-medium tracking-tight sm:text-2xl"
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
        className="mx-auto flex w-full max-w-5xl flex-col items-center justify-between gap-2 pb-1 text-center text-[11px] sm:flex-row sm:text-left"
        style={{ color: 'var(--text-muted)' }}
      >
        <span>MJ Page Management Platform</span>
        <div className="flex flex-wrap items-center justify-center gap-x-4 gap-y-1">
          <Link
            to="/privacy-policy"
            className="transition-colors hover:underline"
            style={{ color: 'var(--text-secondary)' }}
          >
            Privacy policy
          </Link>
          <Link
            to="/terms"
            className="transition-colors hover:underline"
            style={{ color: 'var(--text-secondary)' }}
          >
            Terms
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
