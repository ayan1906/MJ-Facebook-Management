import { Link } from 'react-router-dom'
import { AnimatePresence, motion } from 'motion/react'
import { ArrowLeft, ArrowRight, Inbox, ShieldCheck, SlidersHorizontal } from 'lucide-react'
import { EASE_SMOOTH } from '../utils/motion'

const PANEL_COPY = {
  login: {
    eyebrow: 'Workspace access',
    heading: 'Run every Facebook Page from one desk',
    description:
      'Centralized replies, publishing schedules, and team access for growing businesses.',
    ctaLabel: 'Create account',
    ctaTo: '/register',
    ctaIcon: 'right',
    prompt: 'New to MJ?',
  },
  register: {
    eyebrow: 'New workspace',
    heading: 'One workspace for your entire Page team',
    description:
      'Connect your Pages, organize conversations, and assign moderator roles without switching tabs.',
    ctaLabel: 'Sign in',
    ctaTo: '/login',
    ctaIcon: 'left',
    prompt: 'Already have an account?',
  },
  forgot: {
    eyebrow: 'Account recovery',
    heading: 'Secure access to your Page operations',
    description:
      'Request a single-use password reset link to return straight to your workspace.',
    ctaLabel: 'Back to sign in',
    ctaTo: '/login',
    ctaIcon: 'left',
    prompt: 'Remembered your password?',
  },
  static: {
    eyebrow: 'Security check',
    heading: 'Built for disciplined Page operations',
    description:
      'Confirm your credentials before entering your MJ Management workspace.',
    ctaLabel: null,
    ctaTo: null,
    ctaIcon: null,
    prompt: null,
  },
}

const CAPABILITIES = [
  {
    icon: Inbox,
    label: 'Unified inbox',
    meta: 'Comments & Messenger',
  },
  {
    icon: SlidersHorizontal,
    label: 'Reply modes',
    meta: 'AI, rules & manual',
  },
  {
    icon: ShieldCheck,
    label: 'Role-based access',
    meta: 'Owners & moderators',
  },
]

export default function AuthVisualPanel({ mode = 'login', className = '' }) {
  const copy = PANEL_COPY[mode] || PANEL_COPY.login

  return (
    <div
      className={`relative flex h-full w-full flex-col justify-between overflow-hidden bg-[#0b0b0d] p-8 text-[#fafafa] xl:p-9 ${className}`}
    >
      {/* Monochrome editorial studio workspace visual — upper area left unobstructed */}
      <img
        src="/auth-workspace.jpg"
        alt=""
        aria-hidden="true"
        className="pointer-events-none absolute inset-0 h-full w-full select-none object-cover object-top grayscale"
        loading="eager"
      />

      {/* Smooth matte scrim: keeps laptop/cup photo clear above, dark ground below */}
      <div
        aria-hidden="true"
        className="pointer-events-none absolute inset-0"
        style={{
          background:
            'linear-gradient(180deg, rgba(9,9,11,0.34) 0%, rgba(9,9,11,0.08) 30%, rgba(9,9,11,0.58) 54%, rgba(9,9,11,0.94) 82%, rgba(9,9,11,0.98) 100%)',
        }}
      />

      {/* Quiet inner hairline frame */}
      <div
        aria-hidden="true"
        className="pointer-events-none absolute inset-0 rounded-[inherit] border border-white/10"
      />

      {/* Top row — clean, restrained editorial header */}
      <div className="relative z-10 flex items-center justify-between gap-4">
        <span className="inline-flex items-center gap-2 text-xs font-medium tracking-tight text-white/90">
          <span className="h-1.5 w-1.5 rounded-full bg-white" aria-hidden="true" />
          MJ Management
        </span>
        <span className="text-[11px] font-medium text-white/55">
          {copy.eyebrow}
        </span>
      </div>

      {/* Bottom anchor: editorial headline + ruled capability ledger + CTA */}
      <div className="relative z-10 mt-auto space-y-6">
        <AnimatePresence mode="wait" initial={false}>
          <motion.div
            key={mode}
            initial={{ opacity: 0, y: 10 }}
            animate={{ opacity: 1, y: 0 }}
            exit={{ opacity: 0, y: -8 }}
            transition={{ duration: 0.24, ease: EASE_SMOOTH }}
            className="space-y-2.5"
          >
            <h2
              className="max-w-[18ch] text-2xl font-medium leading-[1.18] tracking-[-0.025em] text-white xl:text-[26px]"
              style={{ textWrap: 'balance' }}
            >
              {copy.heading}
            </h2>
            <p className="max-w-[38ch] text-[13px] leading-[1.55] text-white/68">
              {copy.description}
            </p>
          </motion.div>
        </AnimatePresence>

        {/* Minimal hairline-ruled capabilities list (replaces nested chat preview card) */}
        <ul className="divide-y divide-white/10 border-y border-white/10">
          {CAPABILITIES.map(({ icon: Icon, label, meta }) => (
            <li
              key={label}
              className="flex items-center justify-between gap-3 py-3 text-xs"
            >
              <span className="inline-flex items-center gap-2.5 font-medium text-white/90">
                <Icon
                  className="h-4 w-4 shrink-0 text-white/55"
                  strokeWidth={1.5}
                  aria-hidden="true"
                />
                {label}
              </span>
              <span
                className="shrink-0 text-[11px] text-white/50"
                style={{ fontVariantNumeric: 'tabular-nums' }}
              >
                {meta}
              </span>
            </li>
          ))}
        </ul>

        {copy.ctaTo && (
          <div className="flex flex-wrap items-center gap-3.5">
            <Link
              to={copy.ctaTo}
              className="inline-flex h-10 items-center gap-2 rounded-lg bg-[#fafafa] px-4 text-xs font-medium text-[#09090b] transition-colors hover:bg-[#e4e4e7] focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-white"
            >
              {copy.ctaIcon === 'left' && (
                <ArrowLeft className="h-3.5 w-3.5" strokeWidth={1.5} aria-hidden="true" />
              )}
              <span>{copy.ctaLabel}</span>
              {copy.ctaIcon === 'right' && (
                <ArrowRight className="h-3.5 w-3.5" strokeWidth={1.5} aria-hidden="true" />
              )}
            </Link>
            <span className="text-xs text-white/55">{copy.prompt}</span>
          </div>
        )}
      </div>
    </div>
  )
}
