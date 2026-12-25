import { useState } from 'react'
import { AnimatePresence, motion } from 'motion/react'
import { AlertTriangle, Check, Loader2, Mail, ShieldCheck, User as UserIcon } from 'lucide-react'
import PageHeader from '../components/PageHeader'
import { useAuth } from '../hooks/useAuth'
import { toastVariants } from '../utils/motion'

function getInitials(name, email) {
  const source = (name || email || 'MJ').trim()
  const parts = source.split(/\s+/).filter(Boolean)
  if (parts.length >= 2) {
    return `${parts[0][0]}${parts[1][0]}`.toUpperCase()
  }
  return source.slice(0, 2).toUpperCase()
}

export default function ProfilePage() {
  const { user, appUser, workspace, updateProfile } = useAuth()

  const [draft, setDraft] = useState({})
  const [saving, setSaving] = useState(false)
  const [saved, setSaved] = useState(false)
  const [error, setError] = useState('')

  const fullName =
    draft.full_name ?? appUser?.full_name ?? user?.user_metadata?.full_name ?? ''
  const phone = draft.phone ?? appUser?.phone ?? ''
  const companyName = draft.company_name ?? appUser?.company_name ?? ''
  const workspaceName = draft.workspace_name ?? workspace?.name ?? ''
  const address = draft.address ?? appUser?.address ?? ''
  const bio = draft.bio ?? appUser?.bio ?? ''
  const avatarUrl = draft.avatar_url ?? appUser?.avatar_url ?? ''

  const setField = (field) => (e) => {
    const { value } = e.target
    setDraft((prev) => ({ ...prev, [field]: value }))
  }

  const email = appUser?.email || user?.email || ''
  const previewAvatar = avatarUrl.trim()

  async function handleSubmit(e) {
    e.preventDefault()
    setError('')
    setSaved(false)
    setSaving(true)

    try {
      await updateProfile({
        full_name: fullName,
        phone,
        company_name: companyName,
        workspace_name: workspaceName,
        address,
        bio,
        avatar_url: avatarUrl,
      })
      setDraft({})
      setSaved(true)
      setTimeout(() => setSaved(false), 3000)
    } catch (err) {
      setError(
        err?.response?.data?.detail || err?.message || 'Unable to save profile details.',
      )
    } finally {
      setSaving(false)
    }
  }

  return (
    <div>
      <PageHeader
        title="My Profile"
        subtitle="Update your personal details, contact information, and workspace profile."
      />

      <div className="max-w-2xl space-y-4">
        {/* Profile Summary Card */}
        <section className="mj-surface flex flex-col gap-4 rounded-xl p-5 sm:flex-row sm:items-center">
          {previewAvatar ? (
            <img
              src={previewAvatar}
              alt={fullName || email || 'User avatar'}
              className="h-16 w-16 shrink-0 rounded-full border object-cover"
              style={{ borderColor: 'var(--border-subtle)' }}
            />
          ) : (
            <div
              className="flex h-16 w-16 shrink-0 items-center justify-center rounded-full border text-lg font-semibold"
              style={{
                backgroundColor: 'var(--bg-subtle)',
                borderColor: 'var(--border-subtle)',
                color: 'var(--text-primary)',
              }}
            >
              {getInitials(fullName, email)}
            </div>
          )}

          <div className="min-w-0 flex-1 space-y-1">
            <h2
              className="truncate text-base font-semibold"
              style={{ color: 'var(--text-primary)' }}
            >
              {fullName || 'Complete your profile'}
            </h2>
            <p
              className="flex items-center gap-1.5 truncate text-xs"
              style={{ color: 'var(--text-secondary)' }}
            >
              <Mail className="h-3.5 w-3.5 shrink-0" />
              <span className="truncate">{email}</span>
            </p>
            <div className="flex flex-wrap items-center gap-2 pt-0.5">
              <span
                className="inline-flex items-center gap-1 rounded-md border px-2 py-0.5 text-[11px] font-medium"
                style={{
                  backgroundColor: 'var(--bg-subtle)',
                  borderColor: 'var(--border-subtle)',
                  color: 'var(--text-secondary)',
                }}
              >
                <ShieldCheck className="h-3 w-3" />
                {appUser?.role === 'super_admin' ? 'Super Admin' : 'Customer Account'}
              </span>
              {workspaceName && (
                <span className="text-[11px]" style={{ color: 'var(--text-muted)' }}>
                  {workspaceName}
                </span>
              )}
            </div>
          </div>
        </section>

        {/* Error Banner */}
        {error && (
          <div
            className="flex items-center gap-2 rounded-xl px-4 py-3 text-xs font-medium"
            style={{
              backgroundColor: 'var(--bg-offwhite)',
              color: 'var(--text-on-offwhite)',
            }}
          >
            <AlertTriangle className="h-4 w-4 shrink-0" />
            <span>{error}</span>
          </div>
        )}

        {/* Editable Details Form */}
        <form onSubmit={handleSubmit} className="mj-surface space-y-4 rounded-xl p-5">
          <div className="flex items-center gap-2">
            <UserIcon className="h-4 w-4" style={{ color: 'var(--text-secondary)' }} />
            <h3 className="text-sm font-semibold" style={{ color: 'var(--text-primary)' }}>
              Personal &amp; Business Details
            </h3>
          </div>

          <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
            <div>
              <label
                htmlFor="profile-full-name"
                className="mb-1 block text-xs font-medium"
                style={{ color: 'var(--text-secondary)' }}
              >
                Full Name
              </label>
              <input
                id="profile-full-name"
                type="text"
                value={fullName}
                onChange={setField('full_name')}
                placeholder="Your full name"
                maxLength={120}
                className="mj-input w-full rounded-lg px-3 py-2 text-sm"
              />
            </div>

            <div>
              <label
                htmlFor="profile-email"
                className="mb-1 block text-xs font-medium"
                style={{ color: 'var(--text-secondary)' }}
              >
                Email Address
              </label>
              <input
                id="profile-email"
                type="email"
                value={email}
                disabled
                className="mj-input w-full rounded-lg px-3 py-2 text-sm opacity-70 cursor-not-allowed"
              />
            </div>

            <div>
              <label
                htmlFor="profile-phone"
                className="mb-1 block text-xs font-medium"
                style={{ color: 'var(--text-secondary)' }}
              >
                Phone Number
              </label>
              <input
                id="profile-phone"
                type="tel"
                value={phone}
                onChange={setField('phone')}
                placeholder="+880 1XXX-XXXXXX"
                maxLength={40}
                className="mj-input w-full rounded-lg px-3 py-2 text-sm"
              />
            </div>

            <div>
              <label
                htmlFor="profile-company"
                className="mb-1 block text-xs font-medium"
                style={{ color: 'var(--text-secondary)' }}
              >
                Business / Company Name
              </label>
              <input
                id="profile-company"
                type="text"
                value={companyName}
                onChange={setField('company_name')}
                placeholder="Your business name"
                maxLength={120}
                className="mj-input w-full rounded-lg px-3 py-2 text-sm"
              />
            </div>

            <div className="sm:col-span-2">
              <label
                htmlFor="profile-workspace"
                className="mb-1 block text-xs font-medium"
                style={{ color: 'var(--text-secondary)' }}
              >
                Workspace Name
              </label>
              <input
                id="profile-workspace"
                type="text"
                value={workspaceName}
                onChange={setField('workspace_name')}
                placeholder="Workspace name"
                maxLength={120}
                className="mj-input w-full rounded-lg px-3 py-2 text-sm"
              />
            </div>

            <div className="sm:col-span-2">
              <label
                htmlFor="profile-address"
                className="mb-1 block text-xs font-medium"
                style={{ color: 'var(--text-secondary)' }}
              >
                Address
              </label>
              <input
                id="profile-address"
                type="text"
                value={address}
                onChange={setField('address')}
                placeholder="City, area, or full address"
                maxLength={255}
                className="mj-input w-full rounded-lg px-3 py-2 text-sm"
              />
            </div>

            <div className="sm:col-span-2">
              <label
                htmlFor="profile-avatar"
                className="mb-1 block text-xs font-medium"
                style={{ color: 'var(--text-secondary)' }}
              >
                Profile Picture URL
              </label>
              <input
                id="profile-avatar"
                type="url"
                value={avatarUrl}
                onChange={setField('avatar_url')}
                placeholder="https://example.com/photo.jpg"
                maxLength={500}
                className="mj-input w-full rounded-lg px-3 py-2 text-sm"
              />
            </div>

            <div className="sm:col-span-2">
              <label
                htmlFor="profile-bio"
                className="mb-1 block text-xs font-medium"
                style={{ color: 'var(--text-secondary)' }}
              >
                Bio / About
              </label>
              <textarea
                id="profile-bio"
                rows={3}
                value={bio}
                onChange={setField('bio')}
                placeholder="Tell us a little about yourself or your business..."
                maxLength={1000}
                className="mj-input w-full rounded-lg px-3 py-2 text-sm resize-y"
              />
            </div>
          </div>

          <div className="flex items-center gap-3 pt-1">
            <motion.button
              type="submit"
              whileTap={{ scale: 0.97 }}
              disabled={saving}
              className="mj-btn-primary inline-flex items-center gap-2 rounded-lg px-4 py-2 text-sm font-medium cursor-pointer disabled:opacity-60"
            >
              {saving && <Loader2 className="h-3.5 w-3.5 animate-spin" />}
              <span>{saving ? 'Saving...' : 'Save Profile'}</span>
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
                  Profile updated
                </motion.span>
              )}
            </AnimatePresence>
          </div>
        </form>
      </div>
    </div>
  )
}
