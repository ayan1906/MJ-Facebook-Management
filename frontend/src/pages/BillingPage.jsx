import { useState } from 'react'
import { Check, CreditCard, Download } from 'lucide-react'
import DataTable from '../components/DataTable'
import DemoDataBadge from '../components/DemoDataBadge'
import Modal from '../components/Modal'
import PageHeader from '../components/PageHeader'
import StatusBadge from '../components/StatusBadge'
import { DEMO_INVOICES, DEMO_PLANS } from '../data/saasDemoData'

function UsageMeter({ label, used, limit }) {
  const pct = Math.min(100, Math.round((used / limit) * 100))
  return (
    <div className="space-y-1.5">
      <div className="flex justify-between text-xs">
        <span style={{ color: 'var(--text-secondary)' }}>{label}</span>
        <span className="font-medium" style={{ color: 'var(--text-primary)' }}>
          {used.toLocaleString()} / {limit.toLocaleString()}
        </span>
      </div>
      <div className="h-2 overflow-hidden rounded-full" style={{ backgroundColor: 'var(--bg-subtle)' }}>
        <div
          className="h-full rounded-full transition-all"
          style={{ width: `${pct}%`, backgroundColor: 'var(--bg-inverse)' }}
        />
      </div>
    </div>
  )
}

export default function BillingPage() {
  const [selectedPlan, setSelectedPlan] = useState(null)
  const [notice, setNotice] = useState('')

  return (
    <div className="space-y-6">
      <PageHeader
        title="Subscription & Billing"
        subtitle="Preview plan limits, usage meters, and billing history (no live payment integration)."
        action={<DemoDataBadge label="DEMO BILLING" />}
      />

      {notice && (
        <div
          className="rounded-xl border px-4 py-3 text-xs font-medium"
          style={{ backgroundColor: 'var(--bg-subtle)', borderColor: 'var(--border-strong)', color: 'var(--text-primary)' }}
        >
          {notice}
        </div>
      )}

      {/* Current Plan & Usage */}
      <div className="grid grid-cols-1 gap-4 lg:grid-cols-12">
        <section className="mj-surface rounded-xl p-5 space-y-3 lg:col-span-5">
          <div className="flex items-center justify-between">
            <span className="text-xs font-medium" style={{ color: 'var(--text-muted)' }}>
              Current Plan (Demo)
            </span>
            <StatusBadge status="connected" label="Active" />
          </div>
          <div>
            <h2 className="text-2xl font-semibold" style={{ color: 'var(--text-primary)' }}>
              Growth Plan
            </h2>
            <p className="mt-0.5 text-xs" style={{ color: 'var(--text-secondary)' }}>
              $29 / month · Renews Jan 01, 2027 (demo)
            </p>
          </div>
          <div className="mj-surface-subtle flex items-center gap-2.5 rounded-lg p-3 text-xs">
            <CreditCard className="h-4 w-4 shrink-0" style={{ color: 'var(--text-secondary)' }} />
            <span style={{ color: 'var(--text-primary)' }}>Payment method placeholder · •••• 4242</span>
          </div>
        </section>

        <section className="mj-surface rounded-xl p-5 space-y-4 lg:col-span-7">
          <h3 className="text-sm font-semibold" style={{ color: 'var(--text-primary)' }}>
            Usage Overview (Demo)
          </h3>
          <UsageMeter label="Connected Facebook Pages" used={1} limit={5} />
          <UsageMeter label="Monthly Auto Replies" used={1840} limit={10000} />
          <UsageMeter label="AI Generation Credits" used={620} limit={5000} />
        </section>
      </div>

      {/* Plan Comparison */}
      <section className="grid grid-cols-1 gap-4 md:grid-cols-3">
        {DEMO_PLANS.map((plan) => (
          <div
            key={plan.id}
            className="mj-surface flex flex-col justify-between rounded-xl p-5 space-y-4"
            style={plan.current ? { borderColor: 'var(--border-focus)' } : undefined}
          >
            <div className="space-y-3">
              <div className="flex items-center justify-between">
                <h3 className="text-sm font-semibold" style={{ color: 'var(--text-primary)' }}>
                  {plan.name}
                </h3>
                {plan.current && <StatusBadge status="connected" label="Current" />}
              </div>
              <div className="flex items-baseline gap-1">
                <span className="text-2xl font-semibold" style={{ color: 'var(--text-primary)' }}>
                  {plan.price}
                </span>
                <span className="text-xs" style={{ color: 'var(--text-muted)' }}>
                  {plan.period}
                </span>
              </div>
              <p className="text-xs" style={{ color: 'var(--text-secondary)' }}>
                {plan.description}
              </p>
              <ul className="space-y-1.5 text-xs" style={{ color: 'var(--text-secondary)' }}>
                {plan.features.map((feat) => (
                  <li key={feat} className="flex items-center gap-2">
                    <Check className="h-3.5 w-3.5 shrink-0" style={{ color: 'var(--text-primary)' }} />
                    <span>{feat}</span>
                  </li>
                ))}
              </ul>
            </div>

            <button
              type="button"
              disabled={plan.current}
              onClick={() => setSelectedPlan(plan)}
              className={`${plan.current ? 'mj-btn-secondary opacity-60 cursor-not-allowed' : 'mj-btn-primary cursor-pointer'} w-full rounded-lg px-3 py-2 text-xs font-medium`}
            >
              {plan.current ? 'Current Plan' : `Select ${plan.name}`}
            </button>
          </div>
        ))}
      </section>

      {/* Billing History */}
      <div className="space-y-2">
        <h3 className="text-xs font-semibold uppercase tracking-wider" style={{ color: 'var(--text-muted)' }}>
          Billing History (Demo)
        </h3>
        <DataTable
          rows={DEMO_INVOICES}
          columns={[
            { key: 'id', label: 'Invoice', className: 'font-medium' },
            { key: 'date', label: 'Date' },
            { key: 'plan', label: 'Plan' },
            { key: 'amount', label: 'Amount' },
            { key: 'status', label: 'Status', render: (r) => <StatusBadge status="connected" label={r.status} /> },
            {
              key: 'download',
              label: '',
              render: (r) => (
                <button
                  type="button"
                  onClick={() => {
                    setNotice(`Demo invoice preview only — PDF generation for ${r.id} is not connected yet.`)
                    setTimeout(() => setNotice(''), 3000)
                  }}
                  className="mj-btn-secondary inline-flex items-center gap-1 rounded-md px-2 py-1 text-[11px] cursor-pointer"
                >
                  <Download className="h-3 w-3" />
                  Invoice
                </button>
              ),
            },
          ]}
        />
      </div>

      <Modal
        open={Boolean(selectedPlan)}
        onClose={() => setSelectedPlan(null)}
        title={`Switch to ${selectedPlan?.name || ''}? (Demo)`}
        footer={
          <>
            <button type="button" onClick={() => setSelectedPlan(null)} className="mj-btn-secondary rounded-lg px-3 py-1.5 text-xs cursor-pointer">
              Close
            </button>
            <button
              type="button"
              onClick={() => {
                setNotice(`Demo UI preview: no payment was charged to switch to ${selectedPlan.name}.`)
                setSelectedPlan(null)
              }}
              className="mj-btn-primary rounded-lg px-3 py-1.5 text-xs cursor-pointer"
            >
              Acknowledge Demo
            </button>
          </>
        }
      >
        <p className="text-xs leading-relaxed" style={{ color: 'var(--text-secondary)' }}>
          Real payment processing is intentionally disabled in this UI phase. Selecting{' '}
          <strong>{selectedPlan?.name}</strong> ({selectedPlan?.price}{selectedPlan?.period}) shows a
          preview confirmation only.
        </p>
      </Modal>
    </div>
  )
}
