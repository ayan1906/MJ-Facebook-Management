import { useState } from 'react'
import { AnimatePresence, motion } from 'motion/react'
import { Check } from 'lucide-react'
import DemoDataBadge from '../components/DemoDataBadge'
import PageHeader from '../components/PageHeader'
import ThemeToggle from '../components/ThemeToggle'
import { useAuth } from '../hooks/useAuth'
import { useTheme } from '../hooks/useTheme'
import { demoUser } from '../data/demoData'
import { toastVariants } from '../utils/motion'

export default function SettingsPage() {
  const { theme } = useTheme()
  const { user, appUser, workspace } = useAuth()
  const [workspaceName, setWorkspaceName] = useState(
    workspace?.name || demoUser.workspaceName,
  )
  const [ownerName, setOwnerName] = useState(
    appUser?.full_name || user?.user_metadata?.full_name || user?.email || demoUser.name,
  )
  const [language, setLanguage] = useState('English')
  const [timezone, setTimezone] = useState('Asia/Dhaka (UTC+6)')
  const [businessName, setBusinessName] = useState('')
  const [notifyOnFailure, setNotifyOnFailure] = useState(true)
  const [saved, setSaved] = useState(false)

  function handleSubmit(e) {
    e.preventDefault()
    setSaved(true)
    setTimeout(() => setSaved(false), 2500)
  }

  return (
    <div>
      <PageHeader
        title="General Settings"
        subtitle="Manage your workspace details, appearance, preferences, and security."
        action={<DemoDataBadge label="LOCAL PREVIEW" note="Theme toggle persists; other preferences save locally in this UI phase." />}
      />

      <div className="max-w-2xl space-y-4">
        <section className="mj-surface flex items-center justify-between gap-4 rounded-xl p-4">
          <div>
            <h2 className="text-sm font-semibold" style={{ color: 'var(--text-primary)' }}>
              Appearance
            </h2>
            <p className="mt-0.5 text-xs" style={{ color: 'var(--text-secondary)' }}>
              Current theme: <span className="font-medium capitalize">{theme}</span> mode
            </p>
          </div>
          <ThemeToggle />
        </section>

        <form onSubmit={handleSubmit} className="mj-surface space-y-4 rounded-xl p-4">
          <h2 className="text-sm font-semibold" style={{ color: 'var(--text-primary)' }}>
            Workspace &amp; Profile
          </h2>

          <div>
            <label
              className="mb-1 block text-xs font-medium"
              style={{ color: 'var(--text-secondary)' }}
            >
              Workspace Name
            </label>
            <input
              type="text"
              value={workspaceName}
              onChange={(e) => setWorkspaceName(e.target.value)}
              className="mj-input w-full rounded-lg px-3 py-1.5 text-sm"
            />
          </div>

          <div>
            <label
              className="mb-1 block text-xs font-medium"
              style={{ color: 'var(--text-secondary)' }}
            >
              Account Owner
            </label>
            <input
              type="text"
              value={ownerName}
              onChange={(e) => setOwnerName(e.target.value)}
              className="mj-input w-full rounded-lg px-3 py-1.5 text-sm"
            />
          </div>

          <div>
            <label
              className="mb-1 block text-xs font-medium"
              style={{ color: 'var(--text-secondary)' }}
            >
              Business Name
            </label>
            <input
              type="text"
              value={businessName}
              onChange={(e) => setBusinessName(e.target.value)}
              placeholder="e.g. Urban Threads Studio"
              className="mj-input w-full rounded-lg px-3 py-1.5 text-sm"
            />
          </div>

          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
            <div>
              <label className="mb-1 block text-xs font-medium" style={{ color: 'var(--text-secondary)' }}>
                Language
              </label>
              <select value={language} onChange={(e) => setLanguage(e.target.value)} className="mj-input w-full rounded-lg px-3 py-1.5 text-sm">
                <option value="English">English</option>
                <option value="Bangla">Bangla</option>
                <option value="Banglish">Banglish</option>
              </select>
            </div>
            <div>
              <label className="mb-1 block text-xs font-medium" style={{ color: 'var(--text-secondary)' }}>
                Timezone
              </label>
              <select value={timezone} onChange={(e) => setTimezone(e.target.value)} className="mj-input w-full rounded-lg px-3 py-1.5 text-sm">
                <option value="Asia/Dhaka (UTC+6)">Asia/Dhaka (UTC+6)</option>
                <option value="UTC">UTC</option>
                <option value="America/New_York">America/New_York</option>
              </select>
            </div>
          </div>

          <label
            className="flex items-center gap-2 text-xs cursor-pointer"
            style={{ color: 'var(--text-secondary)' }}
          >
            <input
              type="checkbox"
              checked={notifyOnFailure}
              onChange={(e) => setNotifyOnFailure(e.target.checked)}
              className="rounded accent-current"
            />
            Show dashboard alerts when automated replies fail
          </label>

          <div className="flex items-center gap-3 pt-1">
            <motion.button
              type="submit"
              whileTap={{ scale: 0.97 }}
              className="mj-btn-primary rounded-lg px-4 py-1.5 text-sm font-medium cursor-pointer"
            >
              Save Changes
            </motion.button>

            <AnimatePresence>
              {saved && (
                <motion.span
                  variants={toastVariants}
                  initial="initial"
                  animate="animate"
                  exit="exit"
                  className="inline-flex items-center gap-1.5 rounded-md px-2.5 py-1 text-xs font-medium"
                  style={{
                    backgroundColor: 'var(--bg-offwhite)',
                    color: 'var(--text-on-offwhite)',
                  }}
                >
                  <Check className="h-3.5 w-3.5" />
                  Saved locally
                </motion.span>
              )}
            </AnimatePresence>
          </div>
        </form>

        <section className="mj-surface rounded-xl p-4">
          <h2 className="text-sm font-semibold" style={{ color: 'var(--text-primary)' }}>
            Subscription Plan
          </h2>
          <p className="mt-1 text-xs" style={{ color: 'var(--text-secondary)' }}>
            Current plan:{' '}
            <span className="font-medium" style={{ color: 'var(--text-primary)' }}>
              {demoUser.plan.name}
            </span>{' '}
            ({demoUser.plan.billingCycle})
          </p>
          <p className="mt-1 text-xs" style={{ color: 'var(--text-muted)' }}>
            Daily limit: {demoUser.plan.dailyReplyLimit} automated replies
          </p>
        </section>
      </div>
    </div>
  )
}
