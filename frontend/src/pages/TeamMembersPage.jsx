import { useState } from 'react'
import { Plus, Trash2, UserPlus } from 'lucide-react'
import ConfirmDialog from '../components/ConfirmDialog'
import DataTable from '../components/DataTable'
import DemoDataBadge from '../components/DemoDataBadge'
import Modal from '../components/Modal'
import PageHeader from '../components/PageHeader'
import StatusBadge from '../components/StatusBadge'
import { DEMO_TEAM_MEMBERS } from '../data/saasDemoData'

const ROLES = ['Owner', 'Admin', 'Manager', 'Agent', 'Viewer']

export default function TeamMembersPage() {
  const [members, setMembers] = useState(DEMO_TEAM_MEMBERS)
  const [inviteOpen, setInviteOpen] = useState(false)
  const [inviteForm, setInviteForm] = useState({ name: '', email: '', role: 'Agent' })
  const [removeTarget, setRemoveTarget] = useState(null)

  function handleInvite() {
    if (!inviteForm.name.trim() || !inviteForm.email.trim()) return
    setMembers((prev) => [
      ...prev,
      {
        id: `tm-${Date.now()}`,
        name: inviteForm.name.trim(),
        email: inviteForm.email.trim(),
        role: inviteForm.role,
        status: 'invited',
        pages: ['All Demo Pages'],
        lastActive: 'Pending invite (demo)',
      },
    ])
    setInviteForm({ name: '', email: '', role: 'Agent' })
    setInviteOpen(false)
  }

  return (
    <div className="space-y-5">
      <PageHeader
        title="Team Members"
        subtitle="Manage workspace collaborators, roles, and assigned Facebook Pages."
        action={
          <div className="flex items-center gap-2">
            <DemoDataBadge />
            <button
              type="button"
              onClick={() => setInviteOpen(true)}
              className="mj-btn-primary inline-flex items-center gap-1.5 rounded-lg px-3.5 py-2 text-xs font-medium cursor-pointer"
            >
              <UserPlus className="h-3.5 w-3.5" />
              <span>Invite Member</span>
            </button>
          </div>
        }
      />

      <DataTable
        rows={members}
        columns={[
          {
            key: 'name',
            label: 'Member',
            render: (r) => (
              <div>
                <p className="font-semibold" style={{ color: 'var(--text-primary)' }}>{r.name}</p>
                <p className="text-[11px]" style={{ color: 'var(--text-muted)' }}>{r.email}</p>
              </div>
            ),
          },
          {
            key: 'role',
            label: 'Role',
            render: (r) => (
              <select
                value={r.role}
                disabled={r.role === 'Owner'}
                onChange={(e) =>
                  setMembers((prev) =>
                    prev.map((m) => (m.id === r.id ? { ...m, role: e.target.value } : m)),
                  )
                }
                aria-label={`Role for ${r.name}`}
                className="mj-input rounded-md px-2 py-1 text-xs disabled:opacity-60"
              >
                {ROLES.map((role) => (
                  <option key={role} value={role}>
                    {role}
                  </option>
                ))}
              </select>
            ),
          },
          {
            key: 'pages',
            label: 'Assigned Pages',
            render: (r) => <span style={{ color: 'var(--text-secondary)' }}>{r.pages.join(', ')}</span>,
          },
          {
            key: 'status',
            label: 'Status',
            render: (r) => (
              <StatusBadge status={r.status === 'active' ? 'connected' : 'pending'} label={r.status} />
            ),
          },
          { key: 'lastActive', label: 'Last Active', className: 'whitespace-nowrap' },
          {
            key: 'actions',
            label: '',
            render: (r) =>
              r.role !== 'Owner' ? (
                <button
                  type="button"
                  onClick={() => setRemoveTarget(r)}
                  aria-label={`Remove ${r.name}`}
                  className="mj-btn-secondary rounded-md p-1 cursor-pointer"
                >
                  <Trash2 className="h-3.5 w-3.5" />
                </button>
              ) : null,
          },
        ]}
      />

      <Modal
        open={inviteOpen}
        onClose={() => setInviteOpen(false)}
        title="Invite Team Member (Demo)"
        subtitle="Adds a member to the local preview table only — no email is sent."
        footer={
          <>
            <button type="button" onClick={() => setInviteOpen(false)} className="mj-btn-secondary rounded-lg px-3 py-1.5 text-xs cursor-pointer">
              Cancel
            </button>
            <button type="button" onClick={handleInvite} className="mj-btn-primary inline-flex items-center gap-1 rounded-lg px-3 py-1.5 text-xs cursor-pointer">
              <Plus className="h-3.5 w-3.5" />
              Add Invite
            </button>
          </>
        }
      >
        <div className="space-y-3">
          <input
            type="text"
            value={inviteForm.name}
            onChange={(e) => setInviteForm((f) => ({ ...f, name: e.target.value }))}
            placeholder="Full name"
            className="mj-input w-full rounded-lg px-3 py-2 text-sm"
          />
          <input
            type="email"
            value={inviteForm.email}
            onChange={(e) => setInviteForm((f) => ({ ...f, email: e.target.value }))}
            placeholder="member@example.com"
            className="mj-input w-full rounded-lg px-3 py-2 text-sm"
          />
          <select
            value={inviteForm.role}
            onChange={(e) => setInviteForm((f) => ({ ...f, role: e.target.value }))}
            className="mj-input w-full rounded-lg px-3 py-2 text-sm"
          >
            {ROLES.filter((r) => r !== 'Owner').map((role) => (
              <option key={role} value={role}>
                {role}
              </option>
            ))}
          </select>
        </div>
      </Modal>

      <ConfirmDialog
        open={Boolean(removeTarget)}
        onClose={() => setRemoveTarget(null)}
        title="Remove Team Member?"
        description={`Remove "${removeTarget?.name}" from this local demo workspace list?`}
        confirmLabel="Remove"
        onConfirm={() => setMembers((prev) => prev.filter((m) => m.id !== removeTarget.id))}
      />
    </div>
  )
}
