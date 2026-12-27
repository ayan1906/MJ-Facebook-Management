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
      className="flex min-h-screen flex-col justify-between px-4 py-4 sm:px-6 sm:py-6 lg:px-8"
      style={{ backgroundColor: 'var(--bg-app)', color: 'var(--text-primary)' }}
    >
      {/* Top quiet header */}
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

      {/* Main split card with persistent sliding visual panel */}
      <main className="mx-auto my-6 w-full max-w-5xl">
        <div
          className="relative overflow-hidden rounded-[24px] border"
          style={{
            backgroundColor: 'var(--bg-surface)',
            borderColor: 'var(--border-subtle)',
            boxShadow: 'var(--shadow-elevated)',
          }}
        >
          {/* Compact editorial image banner on mobile/tablet only */}
          <div
            className="relative h-28 w-full overflow-hidden border-b bg-[#0b0b0d] sm:h-32 lg:hidden"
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
                  'linear-gradient(180deg, rgba(9,9,11,0.28) 0%, rgba(9,9,11,0.84) 100%)',
              }}
            />
            <div className="absolute inset-x-0 bottom-0 flex items-center justify-between px-5 pb-3.5 text-white">
              <span className="inline-flex items-center gap-2 text-xs font-medium">
                <span className="h-1.5 w-1.5 rounded-full bg-white" aria-hidden="true" />
                MJ Page Management
              </span>
              <span
                className="text-[11px] text-white/75"
                style={{ fontFamily: 'var(--font-mono)' }}
              >
                {isRegister ? 'Create account' : mode === 'forgot' ? 'Recovery' : 'Sign in'}
              </span>
            </div>
          </div>

          {/* Desktop 2-column grid */}
          <div className="relative grid grid-cols-1 lg:min-h-[640px] lg:grid-cols-2">
            {/* LEFT column: Login & Forgot password forms */}
            <div
              className={`${
                !isRegister ? 'flex' : 'hidden lg:flex'
              } flex-col justify-center px-6 py-8 sm:px-10 sm:py-10 lg:px-12 lg:py-12`}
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
              } flex-col justify-center px-6 py-8 sm:px-10 sm:py-10 lg:px-12 lg:py-12`}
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
