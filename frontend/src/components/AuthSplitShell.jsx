import { Link, useLocation } from 'react-router-dom'
import { AnimatePresence, motion } from 'motion/react'
import MjLogo from './MjLogo'
import ThemeToggle from './ThemeToggle'
import AuthVisualPanel from './AuthVisualPanel'
import LoginPage from '../pages/auth/LoginPage'
import RegisterPage from '../pages/auth/RegisterPage'
import ForgotPasswordPage from '../pages/auth/ForgotPasswordPage'
import { EASE_SMOOTH } from '../utils/motion'

function getPanelMode(pathname) {
  if (pathname === '/register') return 'register'
  if (pathname === '/forgot-password') return 'forgot'
  return 'login'
}

export default function AuthSplitShell() {
  const location = useLocation()
  const mode = getPanelMode(location.pathname)
  const isRegister = mode === 'register'

  return (
    <div
      className="flex min-h-[100dvh] flex-col justify-between overflow-x-hidden px-3 py-3 sm:px-6 sm:py-6 lg:px-8"
      style={{ backgroundColor: 'var(--bg-app)', color: 'var(--text-primary)' }}
    >
      {/* Top quiet header */}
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

      {/* Main split card with persistent sliding visual panel */}
      <main className="mx-auto my-4 w-full max-w-5xl sm:my-6">
        <div
          className="relative overflow-hidden rounded-[20px] border sm:rounded-[24px]"
          style={{
            backgroundColor: 'var(--bg-surface)',
            borderColor: 'var(--border-subtle)',
            boxShadow: 'var(--shadow-elevated)',
          }}
        >
          {/* Compact editorial image banner on mobile/tablet only */}
          <div
            className="relative h-32 w-full overflow-hidden border-b bg-[#0b0b0d] sm:h-40 lg:hidden"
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
            <div className="absolute inset-x-0 bottom-0 flex items-end justify-between gap-3 px-5 pb-3.5 text-white">
              <div className="min-w-0">
                <span className="inline-flex items-center gap-2 text-[11px] font-medium text-white/85">
                  <span className="h-1.5 w-1.5 rounded-full bg-white" aria-hidden="true" />
                  MJ Page Management
                </span>
                <p className="mt-1 truncate text-sm font-medium tracking-tight text-white">
                  {isRegister
                    ? 'Create your workspace'
                    : mode === 'forgot'
                      ? 'Account recovery'
                      : 'Calm control for your Pages'}
                </p>
              </div>
            </div>
          </div>

          {/* Mobile/tablet quick mode switcher (Sign in / Create account) */}
          {mode !== 'forgot' && (
            <div className="px-5 pt-5 sm:px-10 sm:pt-7 lg:hidden">
              <div
                className="grid grid-cols-2 rounded-lg border p-1"
                style={{
                  backgroundColor: 'var(--bg-subtle)',
                  borderColor: 'var(--border-subtle)',
                }}
              >
                <Link
                  to="/login"
                  aria-current={!isRegister ? 'page' : undefined}
                  className="flex h-10 items-center justify-center rounded-md text-xs font-medium transition-colors"
                  style={
                    !isRegister
                      ? {
                          backgroundColor: 'var(--bg-inverse)',
                          color: 'var(--text-inverse)',
                        }
                      : { color: 'var(--text-secondary)' }
                  }
                >
                  Sign in
                </Link>
                <Link
                  to="/register"
                  aria-current={isRegister ? 'page' : undefined}
                  className="flex h-10 items-center justify-center rounded-md text-xs font-medium transition-colors"
                  style={
                    isRegister
                      ? {
                          backgroundColor: 'var(--bg-inverse)',
                          color: 'var(--text-inverse)',
                        }
                      : { color: 'var(--text-secondary)' }
                  }
                >
                  Create account
                </Link>
              </div>
            </div>
          )}

          {/* Desktop 2-column grid */}
          <div className="relative grid grid-cols-1 lg:min-h-[640px] lg:grid-cols-2">
            {/* LEFT column: Login & Forgot password forms */}
            <div
              className={`${
                !isRegister ? 'flex' : 'hidden lg:flex'
              } flex-col justify-center px-5 py-6 sm:px-10 sm:py-9 lg:px-12 lg:py-12`}
            >
              <AnimatePresence mode="wait" initial={false}>
                {!isRegister && (
                  <motion.div
                    key={mode}
                    initial={{ opacity: 0, y: 10 }}
                    animate={{
                      opacity: 1,
                      y: 0,
                      transition: { duration: 0.28, delay: 0.14, ease: EASE_SMOOTH },
                    }}
                    exit={{
                      opacity: 0,
                      y: -8,
                      transition: { duration: 0.16, ease: EASE_SMOOTH },
                    }}
                    className="mx-auto w-full max-w-sm"
                  >
                    {mode === 'forgot' ? <ForgotPasswordPage /> : <LoginPage />}
                  </motion.div>
                )}
              </AnimatePresence>
            </div>

            {/* RIGHT column: Register form */}
            <div
              className={`${
                isRegister ? 'flex' : 'hidden lg:flex'
              } flex-col justify-center px-5 py-6 sm:px-10 sm:py-9 lg:px-12 lg:py-12`}
            >
              <AnimatePresence mode="wait" initial={false}>
                {isRegister && (
                  <motion.div
                    key="register"
                    initial={{ opacity: 0, y: 10 }}
                    animate={{
                      opacity: 1,
                      y: 0,
                      transition: { duration: 0.28, delay: 0.14, ease: EASE_SMOOTH },
                    }}
                    exit={{
                      opacity: 0,
                      y: -8,
                      transition: { duration: 0.16, ease: EASE_SMOOTH },
                    }}
                    className="mx-auto w-full max-w-sm"
                  >
                    <RegisterPage />
                  </motion.div>
                )}
              </AnimatePresence>
            </div>

            {/* Persistent sliding visual panel (desktop lg+) — GPU transform only */}
            <motion.div
              initial={false}
              animate={{ x: isRegister ? '0%' : '100%' }}
              transition={{ duration: 0.56, ease: EASE_SMOOTH }}
              className="pointer-events-auto absolute inset-y-0 left-0 z-20 hidden w-1/2 p-3 will-change-transform lg:block"
            >
              <AuthVisualPanel mode={mode} className="rounded-[12px]" />
            </motion.div>
          </div>
        </div>
      </main>

      {/* Quiet footer */}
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
