import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Check } from 'lucide-react'
import PageHeader from '../../components/PageHeader'
import { TableSkeleton } from '../../components/TableSkeleton'
import { useAuth } from '../../hooks/useAuth'
import { STALE_TIME } from '../../lib/queryClient'
import { adminApi } from '../../services/adminApi'

export default function AdminSettingsPage() {
  const { user } = useAuth()
  const queryClient = useQueryClient()
  const [draft, setDraft] = useState(null)
  const [saved, setSaved] = useState(false)

  const { data, isLoading } = useQuery({
    queryKey: ['admin', user?.id, 'global-settings'],
    queryFn: ({ signal }) => adminApi.getGlobalSettings({ signal }),
    staleTime: STALE_TIME.SETTINGS,
  })

  const settings = draft || data

  const saveMutation = useMutation({
    mutationFn: (payload) => adminApi.updateGlobalSettings(payload),
    onSuccess: () => {
      setDraft(null)
      queryClient.invalidateQueries({ queryKey: ['admin', user?.id, 'global-settings'] })
      setSaved(true)
      setTimeout(() => setSaved(false), 2500)
    },
  })

  function handleSave(e) {
    e.preventDefault()
    if (!settings) return
    saveMutation.mutate(settings)
  }

  return (
    <div className="space-y-4">
      <PageHeader
        title="Global Settings"
        subtitle="Control platform-wide registration and maintenance settings."
      />

      {isLoading && !settings ? (
        <TableSkeleton rows={3} columns={2} />
      ) : settings ? (
        <form onSubmit={handleSave} className="mj-surface max-w-2xl space-y-4 rounded-xl p-5">
          <label className="flex items-center justify-between text-sm cursor-pointer">
            <span>Maintenance Mode</span>
            <input
              type="checkbox"
              checked={settings.maintenance_mode}
              onChange={(e) => setDraft({ ...settings, maintenance_mode: e.target.checked })}
            />
          </label>

          <label className="flex items-center justify-between text-sm cursor-pointer">
            <span>Allow New User Registrations</span>
            <input
              type="checkbox"
              checked={settings.allow_new_registrations}
              onChange={(e) => setDraft({ ...settings, allow_new_registrations: e.target.checked })}
            />
          </label>

          <div>
            <label className="mb-1 block text-xs font-medium" style={{ color: 'var(--text-secondary)' }}>
              Default Plan Code
            </label>
            <input
              type="text"
              value={settings.default_plan_code}
              onChange={(e) => setDraft({ ...settings, default_plan_code: e.target.value })}
              className="mj-input w-full rounded-lg px-3 py-1.5 text-sm"
            />
          </div>

          <div className="flex items-center gap-3">
            <button
              type="submit"
              disabled={saveMutation.isPending}
              className="mj-btn-primary rounded-lg px-4 py-2 text-xs font-medium cursor-pointer"
            >
              Save Global Settings
            </button>
            {saved && (
              <span className="inline-flex items-center gap-1 text-xs font-medium">
                <Check className="h-3.5 w-3.5" />
                Saved &amp; audited
              </span>
            )}
          </div>
        </form>
      ) : null}
    </div>
  )
}
