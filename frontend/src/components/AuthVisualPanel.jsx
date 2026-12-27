import { Link } from 'react-router-dom'
import { AnimatePresence, motion } from 'motion/react'
import { ArrowLeft, ArrowRight, CornerDownRight, MessageSquareText } from 'lucide-react'
import { EASE_SMOOTH } from '../utils/motion'

const PANEL_COPY = {
  login: {
    eyebrow: 'Workspace access',
    heading: 'Every Page reply in one calm workspace',
    description:
      'Keep Facebook comments, Messenger conversations, and scheduled posts organized across your team.',
    ctaLabel: 'Create account',
    ctaTo: '/register',
    ctaIcon: 'right',
    prompt: 'New to MJ?',
  },
  register: {
    eyebrow: 'Team onboarding',
    heading: 'Built for teams running active Facebook Pages',
    description:
      'Connect your Pages once, track every reply state, and collaborate with moderators from a single inbox.',
    ctaLabel: 'Sign in',
    ctaTo: '/login',
    ctaIcon: 'left',
    prompt: 'Already have an account?',
  },
  forgot: {
    eyebrow: 'Account recovery',
    heading: 'Get back to your inbox securely',
    description:
      'Request a single-use password reset link and return straight to your connected Facebook Pages.',
    ctaLabel: 'Back to sign in',
    ctaTo: '/login',
    ctaIcon: 'left',
    prompt: 'Remembered your password?',
  },
  static: {
    eyebrow: 'MJ Workspace',
    heading: 'Quiet control over every Page conversation',
    description:
      'Verify your credentials safely before entering your Facebook Page management console.',
    ctaLabel: null,
    ctaTo: null,
    ctaIcon: null,
    prompt: null,
  },
}

export default function AuthVisualPanel({ mode = 'login', className = '' }) {
  const copy = PANEL_COPY[mode] || PANEL_COPY.login

  return (
    <div
      className={`relative flex h-full w-full flex-col justify-between overflow-hidden bg-[#0b0b0d] p-7 text-[#fafafa] xl:p-8 ${className}`}
    >
      {/* Monochrome editorial studio workspace visual */}
      <img
        src="/auth-workspace.jpg"
        alt=""
        aria-hidden="true"
        className="pointer-events-none absolute inset-0 h-full w-full select-none object-cover object-top grayscale"
        loading="eager"
      />

      {/* Smooth matte scrim keeping upper photo visible and lower typography razor sharp */}
      <div
        aria-hidden="true"
        className="pointer-events-none absolute inset-0"
        style={{
          background:
            'linear-gradient(180deg, rgba(9,9,11,0.44) 0%, rgba(9,9,11,0.22) 32%, rgba(9,9,11,0.78) 62%, rgba(9,9,11,0.96) 100%)',
        }}
      />

      {/* Subtle hairline inner border */}
      <div
        aria-hidden="true"
        className="pointer-events-none absolute inset-0 rounded-[inherit] border border-white/12"
      />

      {/* Top metadata row */}
      <div className="relative z-10 flex items-center justify-between gap-4">
        <span className="inline-flex items-center gap-2 rounded-full border border-white/16 bg-[#0b0b0d]/70 px-3 py-1 text-[11px] font-medium text-white/95 backdrop-blur-sm">
          <span className="h-1.5 w-1.5 rounded-full bg-white" aria-hidden="true" />
          MJ Page Management
        </span>
        <span
          className="text-[11px] text-white/75"
          style={{ fontFamily: 'var(--font-mono)', fontVariantNumeric: 'tabular-nums' }}
        >
          {copy.eyebrow}
        </span>
      </div>

      {/* Product preview moment + mode switch copy */}
      <div className="relative z-10 mt-auto space-y-6">
        {/* Matte solid-tinted conversation preview card — zero blotchy bleed-through */}
        <div
          aria-hidden="true"
          className="rounded-xl border border-white/12 bg-[#0e0e11]/92 p-4 shadow-[0_12px_32px_rgba(0,0,0,0.45)] backdrop-blur-sm"
        >
          <div className="flex items-center justify-between gap-2 pb-3 text-[11px] text-white/65">
            <span className="inline-flex items-center gap-1.5">
              <MessageSquareText className="h-3.5 w-3.5 text-white/80" strokeWidth={1.5} />
              Comment thread
            </span>
            <span style={{ fontFamily: 'var(--font-mono)' }}>Preview</span>
          </div>

          <div className="space-y-2.5 border-t border-white/10 pt-3">
            <div className="rounded-lg border border-white/10 bg-[#17171b] px-3 py-2.5">
              <p className="text-[11px] text-white/60">Incoming comment</p>
              <p className="mt-0.5 text-xs leading-relaxed text-white/95">
                Do you deliver inside Dhaka today?
              </p>
            </div>

            <div className="flex items-start gap-2 pl-2">
              <CornerDownRight
                className="mt-2.5 h-3.5 w-3.5 shrink-0 text-white/50"
                strokeWidth={1.5}
              />
              <div className="flex-1 rounded-lg border border-white/16 bg-[#1e1e23] px-3 py-2.5">
                <div className="flex items-center justify-between gap-2 text-[11px] text-white/70">
                  <span>Page reply</span>
                  <span style={{ fontFamily: 'var(--font-mono)' }}>Active</span>
                </div>
                <p className="mt-0.5 text-xs leading-relaxed text-white">
                  Yes, inside Dhaka delivery is available. Check your inbox for details.
                </p>
              </div>
            </div>
          </div>
        </div>

        {/* Dynamic heading + CTA synced with active auth route */}
        <AnimatePresence mode="wait" initial={false}>
          <motion.div
            key={mode}
            initial={{ opacity: 0, y: 10 }}
            animate={{ opacity: 1, y: 0 }}
            exit={{ opacity: 0, y: -8 }}
            transition={{ duration: 0.24, ease: EASE_SMOOTH }}
            className="space-y-4"
          >
            <div>
              <h2 className="text-xl font-medium leading-snug tracking-tight text-white xl:text-2xl">
                {copy.heading}
              </h2>
              <p className="mt-2 max-w-sm text-xs leading-relaxed text-white/75 xl:text-[13px]">
                {copy.description}
              </p>
            </div>

            {copy.ctaTo && (
              <div className="flex flex-wrap items-center gap-3 pt-1">
                <Link
                  to={copy.ctaTo}
                  className="inline-flex h-10 items-center gap-2 rounded-lg bg-[#fafafa] px-4 text-xs font-medium text-[#09090b] transition-colors hover:bg-[#e4e4e7] focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-white"
                >
                  {copy.ctaIcon === 'left' && <ArrowLeft className="h-3.5 w-3.5" strokeWidth={1.5} />}
                  <span>{copy.ctaLabel}</span>
                  {copy.ctaIcon === 'right' && <ArrowRight className="h-3.5 w-3.5" strokeWidth={1.5} />}
                </Link>
                <span className="text-xs text-white/65">{copy.prompt}</span>
              </div>
            )}
          </motion.div>
        </AnimatePresence>
      </div>
    </div>
  )
}
