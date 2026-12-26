import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { motion } from 'motion/react'
import {
  AlertTriangle,
  ArrowRight,
  Check,
  Clock,
  CreditCard,
  Gift,
  RefreshCw,
  ShieldCheck,
} from 'lucide-react'
import EmptyState from '../components/EmptyState'
import LimitReachedModal from '../components/LimitReachedModal'
import Modal from '../components/Modal'
import PageHeader from '../components/PageHeader'
import StatusBadge from '../components/StatusBadge'
import { TableSkeleton } from '../components/TableSkeleton'
import UsageMeter from '../components/UsageMeter'
import { useAuth } from '../hooks/useAuth'
import { STALE_TIME } from '../lib/queryClient'
import { billingApi, extractLimitError } from '../services/billingApi'

function formatBdt(amount) {
  const num = Number(amount ?? 0)
  return `৳${num.toLocaleString('en-US', { maximumFractionDigits: 2 })}`
}

function formatDate(iso) {
  if (!iso) return '—'
  const dt = new Date(iso)
  if (Number.isNaN(dt.getTime())) return '—'
  return dt.toLocaleDateString(undefined, {
    year: 'numeric',
    month: 'short',
    day: 'numeric',
  })
}

function formatLimit(val) {
  if (val === -1) return 'Unlimited'
  if (val === 0) return 'Not included'
  if (val === undefined || val === null) return '—'
  return Number(val).toLocaleString()
}

function methodLabel(code) {
  if (code === 'bkash') return 'bKash'
  if (code === 'nagad') return 'Nagad'
  if (code === 'ific_bank') return 'IFIC Bank Transfer'
  return code || '—'
}

function statusBadgeType(status) {
  if (status === 'active' || status === 'approved') return 'connected'
  if (status === 'pending') return 'pending'
  if (status === 'rejected' || status === 'expired' || status === 'cancelled' || status === 'suspended')
    return 'failed'
  return 'neutral'
}

function formatApiError(err, fallback) {
  const detail = err?.response?.data?.detail
  if (typeof detail === 'string') return detail
  if (detail && typeof detail === 'object' && typeof detail.detail === 'string') {
    return detail.detail
  }
  return fallback
}

export default function BillingPage() {
  const { user } = useAuth()
  const queryClient = useQueryClient()

  const [notice, setNotice] = useState('')
  const [errorMsg, setErrorMsg] = useState('')
  const [limitError, setLimitError] = useState(null)
  const [confirmPlan, setConfirmPlan] = useState(null)
  const [confirmError, setConfirmError] = useState('')

  // Manual payment modal state
  const [checkoutPlan, setCheckoutPlan] = useState(null)
  const [selectedMethodCode, setSelectedMethodCode] = useState('')
  const [transactionId, setTransactionId] = useState('')
  const [senderRef, setSenderRef] = useState('')
  const [paymentError, setPaymentError] = useState('')
  const [paymentSubmittedRef, setPaymentSubmittedRef] = useState(null)
  const [selectedInvoiceId, setSelectedInvoiceId] = useState(null)

  const plansQuery = useQuery({
    queryKey: ['billing', 'plans'],
    queryFn: ({ signal }) => billingApi.getPlans({ signal }),
    staleTime: STALE_TIME.REALTIME,
    refetchInterval: 15_000,
    refetchOnWindowFocus: true,
  })

  const subQuery = useQuery({
    queryKey: ['customer', user?.id, 'billing-subscription'],
    queryFn: ({ signal }) => billingApi.getSubscription({ signal }),
    staleTime: STALE_TIME.REALTIME,
    refetchInterval: 15_000,
    refetchOnWindowFocus: true,
  })

  const usageQuery = useQuery({
    queryKey: ['customer', user?.id, 'billing-usage'],
    queryFn: ({ signal }) => billingApi.getUsage({ signal }),
    staleTime: 5_000,
    refetchInterval: 10_000,
    refetchOnWindowFocus: true,
  })

  const methodsQuery = useQuery({
    queryKey: ['customer', user?.id, 'billing-payment-methods'],
    queryFn: ({ signal }) => billingApi.getPaymentMethods({ signal }),
    staleTime: STALE_TIME.SETTINGS,
  })

  const paymentsQuery = useQuery({
    queryKey: ['customer', user?.id, 'billing-payments'],
    queryFn: ({ signal }) => billingApi.listPayments({ page: 1, page_size: 20 }, { signal }),
    staleTime: STALE_TIME.LIST,
  })

  const historyQuery = useQuery({
    queryKey: ['customer', user?.id, 'billing-history'],
    queryFn: ({ signal }) =>
      billingApi.getSubscriptionHistory({ page: 1, page_size: 20 }, { signal }),
    staleTime: STALE_TIME.LIST,
  })

  const invoicesQuery = useQuery({
    queryKey: ['customer', user?.id, 'billing-invoices'],
    queryFn: ({ signal }) => billingApi.listInvoices({ page: 1, page_size: 20 }, { signal }),
    staleTime: STALE_TIME.LIST,
  })

  const invoiceDetailQuery = useQuery({
    queryKey: ['customer', user?.id, 'billing-invoice-detail', selectedInvoiceId],
    queryFn: ({ signal }) => billingApi.getInvoiceDetail(selectedInvoiceId, { signal }),
    enabled: Boolean(selectedInvoiceId),
  })

  const renewalQuery = useQuery({
    queryKey: ['customer', user?.id, 'billing-renewal'],
    queryFn: ({ signal }) => billingApi.getRenewalStatus({ signal }),
    staleTime: STALE_TIME.LIST,
  })

  function invalidateAll() {
    queryClient.invalidateQueries({ queryKey: ['customer', user?.id, 'billing-subscription'] })
    queryClient.invalidateQueries({ queryKey: ['customer', user?.id, 'billing-usage'] })
    queryClient.invalidateQueries({ queryKey: ['customer', user?.id, 'billing-payments'] })
    queryClient.invalidateQueries({ queryKey: ['customer', user?.id, 'billing-history'] })
    queryClient.invalidateQueries({ queryKey: ['customer', user?.id, 'billing-invoices'] })
    queryClient.invalidateQueries({ queryKey: ['customer', user?.id, 'billing-renewal'] })
  }

  const selectPlanMutation = useMutation({
    mutationFn: (planId) => billingApi.selectPlan(planId),
    onSuccess: (res) => {
      setErrorMsg('')
      setConfirmError('')
      setConfirmPlan(null)
      invalidateAll()
      if (res?.payment_required && res?.requested_plan) {
        setCheckoutPlan(res.requested_plan)
        setPaymentSubmittedRef(null)
        setPaymentError('')
        setTransactionId('')
        setSenderRef('')
        const enabledMethods = methodsQuery.data?.items || []
        setSelectedMethodCode(enabledMethods[0]?.method_code || '')
        return
      }
      setNotice(res?.message || 'Subscription updated.')
    },
    onError: (err) => {
      const parsed = extractLimitError(err)
      if (parsed) {
        setConfirmPlan(null)
        setLimitError(parsed)
        return
      }
      const msg = formatApiError(err, 'Unable to select this plan right now.')
      setConfirmError(msg)
      setErrorMsg(msg)
    },
  })

  const submitPaymentMutation = useMutation({
    mutationFn: (payload) => billingApi.submitPayment(payload),
    onSuccess: (res) => {
      setErrorMsg('')
      setPaymentError('')
      setPaymentSubmittedRef(res?.payment || null)
      setTransactionId('')
      setSenderRef('')
      setNotice(
        res?.message ||
          'Payment submitted and awaiting Main Admin verification. Your current plan stays active until approval.',
      )
      invalidateAll()
    },
    onError: (err) => {
      const parsed = extractLimitError(err)
      if (parsed) {
        setLimitError(parsed)
        return
      }
      // Preserve transactionId and senderRef so the user can fix and retry without re-typing.
      const msg = formatApiError(err, 'Unable to submit payment. Check your details.')
      setPaymentError(msg)
    },
  })

  const plans = plansQuery.data?.items || []
  const subData = subQuery.data
  const activePlan = subData?.plan || usageQuery.data?.plan || null
  const usageMetrics = usageQuery.data?.metrics || []
  const enabledMethods = methodsQuery.data?.items || []
  const paymentHistory = paymentsQuery.data?.items || []
  const subHistory = historyQuery.data?.items || []
  const invoices = invoicesQuery.data?.items || []
  const invoiceDetail = invoiceDetailQuery.data || null
  const renewal = renewalQuery.data || null

  const selectedMethod = enabledMethods.find((m) => m.method_code === selectedMethodCode) || null

  const initialLoading =
    (plansQuery.isLoading && !plansQuery.data) || (subQuery.isLoading && !subQuery.data)

  return (
    <div className="space-y-6">
      <PageHeader
        title="Subscription & Billing"
        subtitle="Manage your monthly BDT plan, real-time usage quotas, and manual payment verification."
        action={
          <button
            type="button"
            onClick={() => {
              plansQuery.refetch()
              subQuery.refetch()
              usageQuery.refetch()
              methodsQuery.refetch()
              paymentsQuery.refetch()
              historyQuery.refetch()
              invoicesQuery.refetch()
              renewalQuery.refetch()
            }}
            className="mj-btn-secondary inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-medium cursor-pointer"
          >
            <RefreshCw className="h-3.5 w-3.5" aria-hidden="true" />
            Refresh
          </button>
        }
      />

      {errorMsg && (
        <div
          className="flex items-center justify-between gap-3 rounded-xl px-4 py-3 text-xs font-medium"
          style={{ backgroundColor: 'var(--bg-offwhite)', color: 'var(--text-on-offwhite)' }}
        >
          <div className="flex items-center gap-2">
            <AlertTriangle className="h-4 w-4 shrink-0" />
            <span>{errorMsg}</span>
          </div>
          <button
            type="button"
            onClick={() => setErrorMsg('')}
            className="rounded border border-current px-2 py-0.5 text-[11px] cursor-pointer"
          >
            Dismiss
          </button>
        </div>
      )}

      {notice && (
        <div
          className="flex items-center justify-between gap-3 rounded-xl border px-4 py-3 text-xs font-medium"
          style={{
            backgroundColor: 'var(--bg-subtle)',
            borderColor: 'var(--border-strong)',
            color: 'var(--text-primary)',
          }}
        >
          <div className="flex items-center gap-2">
            <Check className="h-4 w-4 shrink-0" />
            <span>{notice}</span>
          </div>
          <button
            type="button"
            onClick={() => setNotice('')}
            className="text-[11px] underline cursor-pointer"
          >
            Dismiss
          </button>
        </div>
      )}

      {initialLoading ? (
        <TableSkeleton rows={4} columns={3} />
      ) : (
        <>
          {/* Current Subscription + Usage Dashboard */}
          <div className="grid grid-cols-1 gap-4 lg:grid-cols-12">
            <section className="mj-surface flex flex-col justify-between rounded-xl p-5 space-y-4 lg:col-span-5">
              <div className="space-y-3">
                <div className="flex items-center justify-between gap-2">
                  <span className="text-xs font-medium" style={{ color: 'var(--text-muted)' }}>
                    Current Subscription
                  </span>
                  <div className="flex items-center gap-1.5">
                    {subData?.is_complimentary && (
                      <span
                        className="inline-flex items-center gap-1 rounded-md border px-2 py-0.5 text-[11px] font-medium"
                        style={{
                          backgroundColor: 'var(--bg-subtle)',
                          borderColor: 'var(--border-strong)',
                          color: 'var(--text-primary)',
                        }}
                      >
                        <Gift className="h-3 w-3" aria-hidden="true" />
                        <span>Complimentary Plan</span>
                      </span>
                    )}
                    <StatusBadge
                      status={statusBadgeType(subData?.status)}
                      label={
                        subData?.has_subscription
                          ? subData.status
                          : activePlan?.slug === 'free'
                            ? 'Free tier'
                            : 'No active plan'
                      }
                    />
                  </div>
                </div>
                <div>
                  <h2 className="text-2xl font-semibold tabular-nums" style={{ color: 'var(--text-primary)' }}>
                    {activePlan?.name || 'Free'}
                  </h2>
                  <p className="mt-0.5 text-xs tabular-nums" style={{ color: 'var(--text-secondary)' }}>
                    {subData?.is_complimentary
                      ? `${formatBdt(0)} · Complimentary Plan (No payment required)`
                      : `${formatBdt(activePlan?.monthly_price ?? 0)} / month · Billing cycle: Monthly (BDT)`}
                  </p>
                </div>
                <div className="mj-surface-subtle grid grid-cols-3 gap-2 rounded-lg p-3 text-xs">
                  <div>
                    <p style={{ color: 'var(--text-muted)' }}>Start Date</p>
                    <p className="mt-0.5 font-medium" style={{ color: 'var(--text-primary)' }}>
                      {formatDate(subData?.starts_at)}
                    </p>
                  </div>
                  <div>
                    <p style={{ color: 'var(--text-muted)' }}>Expiry Date</p>
                    <p className="mt-0.5 font-medium" style={{ color: 'var(--text-primary)' }}>
                      {subData?.has_subscription && !subData?.expires_at
                        ? 'No expiry'
                        : formatDate(subData?.expires_at)}
                    </p>
                  </div>
                  <div>
                    <p style={{ color: 'var(--text-muted)' }}>Remaining</p>
                    <p className="mt-0.5 font-medium" style={{ color: 'var(--text-primary)' }}>
                      {subData?.has_subscription && !subData?.expires_at
                        ? 'No expiry'
                        : subData?.remaining_days !== null && subData?.remaining_days !== undefined
                          ? `${subData.remaining_days} day(s)`
                          : '—'}
                    </p>
                  </div>
                </div>
                {subData?.is_complimentary && activePlan && (
                  <div className="mj-surface-subtle rounded-lg p-3 text-xs space-y-2">
                    <p className="font-semibold" style={{ color: 'var(--text-primary)' }}>
                      Included Features &amp; Limits
                    </p>
                    <div className="grid grid-cols-2 gap-x-3 gap-y-1 text-[11px]" style={{ color: 'var(--text-secondary)' }}>
                      <span>{formatLimit(activePlan.limits?.pages)} Connected Pages</span>
                      <span>{formatLimit(activePlan.limits?.comments_per_day)} Comments / day</span>
                      <span>{formatLimit(activePlan.limits?.messenger_per_day)} Messenger / day</span>
                      <span>{formatLimit(activePlan.limits?.team_members)} Team members</span>
                      <span>{formatLimit(activePlan.limits?.scheduled_posts_per_month)} Scheduled posts / mo</span>
                      <span>{formatLimit(activePlan.limits?.automation_rules)} Automation rules</span>
                      <span>{formatLimit(activePlan.limits?.reply_history_days)} days reply history</span>
                      {activePlan.features?.ai_reply_byok && <span>AI Reply (BYOK)</span>}
                    </div>
                  </div>
                )}
              </div>
              <div className="flex flex-wrap items-center gap-2">
                <a
                  href="#available-plans"
                  className="mj-btn-primary inline-flex w-fit items-center gap-1.5 rounded-lg px-3.5 py-2 text-xs font-medium"
                >
                  <span>Upgrade / Change Plan</span>
                  <ArrowRight className="h-3.5 w-3.5" />
                </a>
                {!subData?.is_complimentary && renewal?.eligible_for_renewal && renewal?.current_plan && (
                  <button
                    type="button"
                    disabled={renewal.has_pending_renewal_payment}
                    onClick={() => {
                      setCheckoutPlan(renewal.current_plan)
                      setPaymentSubmittedRef(null)
                      setTransactionId('')
                      setSenderRef('')
                      setSelectedMethodCode(enabledMethods[0]?.method_code || '')
                    }}
                    className="mj-btn-secondary inline-flex items-center gap-1.5 rounded-lg px-3.5 py-2 text-xs font-medium cursor-pointer disabled:opacity-50"
                  >
                    {renewal.has_pending_renewal_payment ? 'Renewal Pending' : 'Renew Plan'}
                  </button>
                )}
              </div>
              {renewal?.reminders?.length > 0 && (
                <div className="mj-surface-subtle space-y-1 rounded-lg p-2.5 text-[11px]">
                  <p className="font-semibold" style={{ color: 'var(--text-primary)' }}>
                    Renewal Reminder ({renewal.reminders[0].delivery_status})
                  </p>
                  <p style={{ color: 'var(--text-secondary)' }}>{renewal.reminders[0].message}</p>
                </div>
              )}
            </section>

            <section className="mj-surface rounded-xl p-5 space-y-3.5 lg:col-span-7">
              <div className="flex items-center justify-between gap-2">
                <h3 className="text-sm font-semibold" style={{ color: 'var(--text-primary)' }}>
                  Usage Dashboard
                </h3>
                <span className="text-[11px]" style={{ color: 'var(--text-muted)' }}>
                  {usageQuery.data?.timezone || 'Asia/Dhaka'} · {usageQuery.data?.usage_date || ''}
                </span>
              </div>
              {usageMetrics.length === 0 ? (
                <p className="text-xs" style={{ color: 'var(--text-muted)' }}>
                  Usage metrics will appear once plans are active.
                </p>
              ) : (
                <div className="space-y-3">
                  {usageMetrics.map((m) => (
                    <UsageMeter
                      key={m.metric}
                      label={m.label}
                      period={m.period}
                      used={m.used}
                      limit={m.limit}
                      unlimited={m.unlimited}
                      notIncluded={m.not_included}
                      resetAt={m.reset_at || (m.period === 'daily' ? usageQuery.data?.reset_at : null)}
                    />
                  ))}
                </div>
              )}
            </section>
          </div>

          {/* Available Plans (DB-driven) */}
          <section id="available-plans" className="space-y-3">
            <div>
              <h2 className="text-base font-semibold" style={{ color: 'var(--text-primary)' }}>
                Available Plans
              </h2>
              <p className="text-xs" style={{ color: 'var(--text-secondary)' }}>
                All limits and prices come directly from the server. Paid plans require verified
                manual payment before activation.
              </p>
            </div>
            {plans.length === 0 ? (
              <EmptyState title="No plans available" description="Plans could not be loaded right now." />
            ) : (
              <div className="grid grid-cols-1 gap-4 md:grid-cols-2 xl:grid-cols-4">
                {plans.map((plan) => {
                  const isCurrent =
                    subData?.status === 'active' && subData?.plan?.id === plan.id
                  const lim = plan.limits || {}
                  const feat = plan.features || {}
                  return (
                    <motion.div
                      key={plan.id}
                      whileHover={{ y: -2 }}
                      className="mj-surface flex flex-col justify-between rounded-xl p-5 space-y-4"
                      style={isCurrent ? { borderColor: 'var(--border-focus)' } : undefined}
                    >
                      <div className="space-y-3">
                        <div className="flex items-center justify-between gap-2">
                          <h3 className="text-sm font-semibold" style={{ color: 'var(--text-primary)' }}>
                            {plan.name}
                          </h3>
                          {isCurrent && <StatusBadge status="connected" label="Current" />}
                        </div>
                        <div className="flex items-baseline gap-1">
                          <span className="text-2xl font-semibold" style={{ color: 'var(--text-primary)' }}>
                            {formatBdt(plan.monthly_price)}
                          </span>
                          <span className="text-xs" style={{ color: 'var(--text-muted)' }}>
                            /month
                          </span>
                        </div>
                        {plan.description && (
                          <p className="text-xs" style={{ color: 'var(--text-secondary)' }}>
                            {plan.description}
                          </p>
                        )}
                        <ul className="space-y-1.5 text-xs" style={{ color: 'var(--text-secondary)' }}>
                          <li className="flex items-center gap-2">
                            <Check className="h-3.5 w-3.5 shrink-0" style={{ color: 'var(--text-primary)' }} />
                            <span>{formatLimit(lim.pages)} Connected Pages</span>
                          </li>
                          <li className="flex items-center gap-2">
                            <Check className="h-3.5 w-3.5 shrink-0" style={{ color: 'var(--text-primary)' }} />
                            <span>{formatLimit(lim.comments_per_day)} Comments / day</span>
                          </li>
                          <li className="flex items-center gap-2">
                            <Check className="h-3.5 w-3.5 shrink-0" style={{ color: 'var(--text-primary)' }} />
                            <span>{formatLimit(lim.messenger_per_day)} Messenger / day</span>
                          </li>
                          <li className="flex items-center gap-2">
                            <Check className="h-3.5 w-3.5 shrink-0" style={{ color: 'var(--text-primary)' }} />
                            <span>{formatLimit(lim.team_members)} Team members</span>
                          </li>
                          <li className="flex items-center gap-2">
                            <Check className="h-3.5 w-3.5 shrink-0" style={{ color: 'var(--text-primary)' }} />
                            <span>{formatLimit(lim.scheduled_posts_per_month)} Scheduled posts / mo</span>
                          </li>
                          <li className="flex items-center gap-2">
                            <Check className="h-3.5 w-3.5 shrink-0" style={{ color: 'var(--text-primary)' }} />
                            <span>{formatLimit(lim.automation_rules)} Automation rules</span>
                          </li>
                          <li className="flex items-center gap-2">
                            <Check className="h-3.5 w-3.5 shrink-0" style={{ color: 'var(--text-primary)' }} />
                            <span>{formatLimit(lim.reply_history_days)} days reply history</span>
                          </li>
                          {feat.comment_auto_reply && (
                            <li className="flex items-center gap-2">
                              <Check className="h-3.5 w-3.5 shrink-0" style={{ color: 'var(--text-primary)' }} />
                              <span>Comment Auto Reply</span>
                            </li>
                          )}
                          {feat.messenger_auto_reply && (
                            <li className="flex items-center gap-2">
                              <Check className="h-3.5 w-3.5 shrink-0" style={{ color: 'var(--text-primary)' }} />
                              <span>Messenger Auto Reply</span>
                            </li>
                          )}
                          {feat.ai_reply_byok && (
                            <li className="flex items-center gap-2">
                              <Check className="h-3.5 w-3.5 shrink-0" style={{ color: 'var(--text-primary)' }} />
                              <span>AI Reply (BYOK)</span>
                            </li>
                          )}
                          {feat.lead_capture && (
                            <li className="flex items-center gap-2">
                              <Check className="h-3.5 w-3.5 shrink-0" style={{ color: 'var(--text-primary)' }} />
                              <span>Lead Capture</span>
                            </li>
                          )}
                          {feat.priority_support && (
                            <li className="flex items-center gap-2">
                              <Check className="h-3.5 w-3.5 shrink-0" style={{ color: 'var(--text-primary)' }} />
                              <span>Priority Support</span>
                            </li>
                          )}
                        </ul>
                      </div>

                      <button
                        type="button"
                        disabled={isCurrent || selectPlanMutation.isPending}
                        onClick={() => {
                          setConfirmError('')
                          setConfirmPlan(plan)
                        }}
                        className={`w-full rounded-lg px-3 py-2 text-xs font-medium cursor-pointer disabled:opacity-50 ${
                          isCurrent ? 'mj-btn-secondary' : 'mj-btn-primary'
                        }`}
                      >
                        {isCurrent
                          ? 'Active Plan'
                          : plan.is_free
                            ? 'Select Free Plan'
                            : `Choose ${plan.name}`}
                      </button>
                    </motion.div>
                  )
                })}
              </div>
            )}

            {/* Full Feature Comparison Table */}
            {plans.length > 0 && (
              <div className="mj-surface overflow-x-auto rounded-xl">
                <table className="w-full text-left text-xs">
                  <thead>
                    <tr
                      className="border-b text-[11px] uppercase"
                      style={{
                        backgroundColor: 'var(--bg-subtle)',
                        borderColor: 'var(--border-subtle)',
                        color: 'var(--text-muted)',
                      }}
                    >
                      <th className="whitespace-nowrap px-4 py-2.5 font-semibold">Feature</th>
                      {plans.map((p) => (
                        <th
                          key={p.id}
                          className="whitespace-nowrap px-4 py-2.5 text-right font-semibold tabular-nums"
                          style={{ color: 'var(--text-primary)' }}
                        >
                          {p.name}
                        </th>
                      ))}
                    </tr>
                  </thead>
                  <tbody className="divide-y" style={{ borderColor: 'var(--border-subtle)' }}>
                    {[
                      { label: 'Monthly Price (BDT)', render: (p) => `${formatBdt(p.monthly_price)}/mo` },
                      { label: 'Connected Pages', render: (p) => formatLimit(p.limits?.pages) },
                      { label: 'Comments / Day', render: (p) => formatLimit(p.limits?.comments_per_day) },
                      { label: 'Messenger / Day', render: (p) => formatLimit(p.limits?.messenger_per_day) },
                      { label: 'Team Members', render: (p) => formatLimit(p.limits?.team_members) },
                      { label: 'Scheduled Posts / Month', render: (p) => formatLimit(p.limits?.scheduled_posts_per_month) },
                      { label: 'Automation Rules', render: (p) => formatLimit(p.limits?.automation_rules) },
                      { label: 'Reply History', render: (p) => (p.limits?.reply_history_days ? `${formatLimit(p.limits.reply_history_days)} days` : '—') },
                      { label: 'Comment Auto Reply', render: (p) => (p.features?.comment_auto_reply ? 'Included' : 'Not included') },
                      { label: 'Messenger Auto Reply', render: (p) => (p.features?.messenger_auto_reply ? 'Included' : 'Not included') },
                      { label: 'AI Reply (BYOK)', render: (p) => (p.features?.ai_reply_byok ? 'Included' : 'Not included') },
                      { label: 'Lead Capture', render: (p) => (p.features?.lead_capture ? 'Included' : 'Not included') },
                      { label: 'Priority Support / Processing', render: (p) => (p.features?.priority_processing || p.features?.priority_support ? 'Included' : 'Standard') },
                    ].map((row) => (
                      <tr key={row.label} className="hover:opacity-95">
                        <td className="whitespace-nowrap px-4 py-2.5 font-medium" style={{ color: 'var(--text-secondary)' }}>
                          {row.label}
                        </td>
                        {plans.map((p) => (
                          <td
                            key={p.id}
                            className="whitespace-nowrap px-4 py-2.5 text-right tabular-nums"
                            style={{ color: 'var(--text-primary)' }}
                          >
                            {row.render(p)}
                          </td>
                        ))}
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </section>

          {/* Payment History */}
          <section className="mj-surface rounded-xl p-5 space-y-3">
            <h3 className="text-sm font-semibold" style={{ color: 'var(--text-primary)' }}>
              Payment History
            </h3>
            {paymentHistory.length === 0 ? (
              <p className="text-xs" style={{ color: 'var(--text-muted)' }}>
                No payment submissions yet.
              </p>
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full text-left text-xs">
                  <thead>
                    <tr className="border-b" style={{ borderColor: 'var(--border-subtle)', color: 'var(--text-muted)' }}>
                      <th className="py-2 pr-3 font-medium">Reference</th>
                      <th className="py-2 pr-3 font-medium">Plan</th>
                      <th className="py-2 pr-3 font-medium">Method</th>
                      <th className="py-2 pr-3 font-medium">Amount</th>
                      <th className="py-2 pr-3 font-medium">Transaction ID</th>
                      <th className="py-2 pr-3 font-medium">Submitted</th>
                      <th className="py-2 pr-3 font-medium">Status</th>
                    </tr>
                  </thead>
                  <tbody>
                    {paymentHistory.map((p) => (
                      <tr
                        key={p.id}
                        className="border-b align-top"
                        style={{ borderColor: 'var(--border-subtle)' }}
                      >
                        <td className="py-2.5 pr-3 font-mono text-[11px]" style={{ color: 'var(--text-secondary)' }}>
                          {String(p.reference).slice(0, 8)}
                        </td>
                        <td className="py-2.5 pr-3 font-medium" style={{ color: 'var(--text-primary)' }}>
                          {p.plan?.name || '—'}
                        </td>
                        <td className="py-2.5 pr-3" style={{ color: 'var(--text-secondary)' }}>
                          {methodLabel(p.payment_method)}
                        </td>
                        <td className="py-2.5 pr-3 font-medium" style={{ color: 'var(--text-primary)' }}>
                          {formatBdt(p.amount)}
                        </td>
                        <td className="py-2.5 pr-3 font-mono text-[11px]" style={{ color: 'var(--text-secondary)' }}>
                          {p.transaction_id}
                        </td>
                        <td className="py-2.5 pr-3" style={{ color: 'var(--text-muted)' }}>
                          {formatDate(p.submitted_at)}
                        </td>
                        <td className="py-2.5 pr-3 space-y-1">
                          <StatusBadge status={statusBadgeType(p.status)} label={p.status} />
                          {p.status === 'rejected' && p.rejection_reason && (
                            <p className="text-[11px]" style={{ color: 'var(--text-secondary)' }}>
                              Reason: {p.rejection_reason}
                            </p>
                          )}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </section>

          {/* Invoices */}
          <section className="mj-surface rounded-xl p-5 space-y-3">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <h3 className="text-sm font-semibold" style={{ color: 'var(--text-primary)' }}>
                Invoices
              </h3>
              <span className="text-[11px]" style={{ color: 'var(--text-muted)' }}>
                Immutable receipts (PDF download not enabled yet)
              </span>
            </div>
            {invoices.length === 0 ? (
              <p className="text-xs" style={{ color: 'var(--text-muted)' }}>
                No invoices issued yet. Invoices are generated automatically when payments are
                approved.
              </p>
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full text-left text-xs">
                  <thead>
                    <tr className="border-b" style={{ borderColor: 'var(--border-subtle)', color: 'var(--text-muted)' }}>
                      <th className="py-2 pr-3 font-medium">Invoice #</th>
                      <th className="py-2 pr-3 font-medium">Plan</th>
                      <th className="py-2 pr-3 font-medium">Amount</th>
                      <th className="py-2 pr-3 font-medium">Billing Period</th>
                      <th className="py-2 pr-3 font-medium">Issued</th>
                      <th className="py-2 text-right font-medium">View</th>
                    </tr>
                  </thead>
                  <tbody>
                    {invoices.map((inv) => (
                      <tr key={inv.id} className="border-b" style={{ borderColor: 'var(--border-subtle)' }}>
                        <td className="py-2.5 pr-3 font-mono font-medium" style={{ color: 'var(--text-primary)' }}>
                          {inv.invoice_number}
                        </td>
                        <td className="py-2.5 pr-3" style={{ color: 'var(--text-secondary)' }}>
                          {inv.plan_name || '—'}
                        </td>
                        <td className="py-2.5 pr-3 font-medium" style={{ color: 'var(--text-primary)' }}>
                          {formatBdt(inv.amount)}
                        </td>
                        <td className="py-2.5 pr-3" style={{ color: 'var(--text-muted)' }}>
                          {formatDate(inv.billing_period_start)} – {formatDate(inv.billing_period_end)}
                        </td>
                        <td className="py-2.5 pr-3" style={{ color: 'var(--text-muted)' }}>
                          {formatDate(inv.issued_at)}
                        </td>
                        <td className="py-2.5 text-right">
                          <button
                            type="button"
                            onClick={() => setSelectedInvoiceId(inv.id)}
                            className="mj-btn-secondary rounded-md px-2.5 py-1 text-[11px] cursor-pointer"
                          >
                            Details
                          </button>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </section>

          {/* Subscription History */}
          <section className="mj-surface rounded-xl p-5 space-y-3">
            <h3 className="text-sm font-semibold" style={{ color: 'var(--text-primary)' }}>
              Subscription History
            </h3>
            {subHistory.length === 0 ? (
              <p className="text-xs" style={{ color: 'var(--text-muted)' }}>
                No subscription records yet.
              </p>
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full text-left text-xs">
                  <thead>
                    <tr className="border-b" style={{ borderColor: 'var(--border-subtle)', color: 'var(--text-muted)' }}>
                      <th className="py-2 pr-3 font-medium">Plan</th>
                      <th className="py-2 pr-3 font-medium">Type</th>
                      <th className="py-2 pr-3 font-medium">Status</th>
                      <th className="py-2 pr-3 font-medium">Cycle</th>
                      <th className="py-2 pr-3 font-medium">Start</th>
                      <th className="py-2 pr-3 font-medium">Expiry</th>
                    </tr>
                  </thead>
                  <tbody>
                    {subHistory.map((s) => (
                      <tr key={s.id} className="border-b" style={{ borderColor: 'var(--border-subtle)' }}>
                        <td className="py-2.5 pr-3 font-medium" style={{ color: 'var(--text-primary)' }}>
                          {s.plan?.name || '—'}
                        </td>
                        <td className="py-2.5 pr-3">
                          {s.is_complimentary ? (
                            <span
                              className="inline-flex items-center gap-1 rounded-md border px-2 py-0.5 text-[11px] font-medium"
                              style={{
                                backgroundColor: 'var(--bg-subtle)',
                                borderColor: 'var(--border-strong)',
                                color: 'var(--text-primary)',
                              }}
                            >
                              <Gift className="h-3 w-3" aria-hidden="true" />
                              Complimentary
                            </span>
                          ) : (
                            <span className="capitalize" style={{ color: 'var(--text-secondary)' }}>
                              {s.grant_type || 'paid'}
                            </span>
                          )}
                        </td>
                        <td className="py-2.5 pr-3">
                          <StatusBadge status={statusBadgeType(s.status)} label={s.status} />
                        </td>
                        <td className="py-2.5 pr-3 capitalize" style={{ color: 'var(--text-secondary)' }}>
                          {s.billing_cycle}
                        </td>
                        <td className="py-2.5 pr-3" style={{ color: 'var(--text-muted)' }}>
                          {formatDate(s.starts_at)}
                        </td>
                        <td className="py-2.5 pr-3" style={{ color: 'var(--text-muted)' }}>
                          {s.expires_at ? formatDate(s.expires_at) : 'No expiry'}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </section>
        </>
      )}

      {/* Invoice Detail Modal */}
      <Modal
        open={Boolean(selectedInvoiceId)}
        title={invoiceDetail ? `Invoice ${invoiceDetail.invoice_number}` : 'Invoice Details'}
        onClose={() => setSelectedInvoiceId(null)}
      >
        {invoiceDetailQuery.isLoading || !invoiceDetail ? (
          <p className="text-xs" style={{ color: 'var(--text-muted)' }}>
            Loading invoice...
          </p>
        ) : (
          <div className="space-y-3 text-xs">
            <div className="mj-surface-subtle grid grid-cols-2 gap-2.5 rounded-lg p-3">
              <div>
                <p style={{ color: 'var(--text-muted)' }}>Issued By</p>
                <p className="font-medium">{invoiceDetail.business_name || '—'}</p>
              </div>
              <div>
                <p style={{ color: 'var(--text-muted)' }}>Status</p>
                <StatusBadge status="connected" label={invoiceDetail.status} />
              </div>
              <div>
                <p style={{ color: 'var(--text-muted)' }}>Workspace</p>
                <p className="font-medium">{invoiceDetail.workspace_name || '—'}</p>
              </div>
              <div>
                <p style={{ color: 'var(--text-muted)' }}>Customer Email</p>
                <p className="font-medium">{invoiceDetail.customer_email || '—'}</p>
              </div>
              <div>
                <p style={{ color: 'var(--text-muted)' }}>Plan</p>
                <p className="font-medium">{invoiceDetail.plan_name || '—'}</p>
              </div>
              <div>
                <p style={{ color: 'var(--text-muted)' }}>Amount</p>
                <p className="font-semibold">{formatBdt(invoiceDetail.amount)} {invoiceDetail.currency}</p>
              </div>
              <div>
                <p style={{ color: 'var(--text-muted)' }}>Method</p>
                <p className="font-medium">{methodLabel(invoiceDetail.payment_method)}</p>
              </div>
              <div>
                <p style={{ color: 'var(--text-muted)' }}>Transaction ID</p>
                <p className="font-mono text-[11px]">{invoiceDetail.transaction_id || '—'}</p>
              </div>
              <div className="col-span-2">
                <p style={{ color: 'var(--text-muted)' }}>Billing Period</p>
                <p className="font-medium">
                  {formatDate(invoiceDetail.billing_period_start)} – {formatDate(invoiceDetail.billing_period_end)}
                </p>
              </div>
            </div>
            <p className="text-[11px]" style={{ color: 'var(--text-muted)' }}>
              PDF export is deferred because server-side object storage and PDF rendering are not
              configured yet.
            </p>
          </div>
        )}
      </Modal>

      {/* Confirm Plan Selection Modal */}
      <Modal
        open={Boolean(confirmPlan)}
        title={confirmPlan ? `Confirm ${confirmPlan.name} Plan` : 'Confirm Plan'}
        onClose={() => {
          setConfirmError('')
          setConfirmPlan(null)
        }}
      >
        {confirmPlan && (
          <div className="space-y-4 text-xs">
            {confirmError && (
              <div
                role="alert"
                className="flex items-start gap-2 rounded-lg border px-3 py-2"
                style={{
                  backgroundColor: 'var(--bg-offwhite)',
                  borderColor: 'var(--border-strong)',
                  color: 'var(--text-on-offwhite)',
                }}
              >
                <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0" aria-hidden="true" />
                <span>{confirmError}</span>
              </div>
            )}
            <p style={{ color: 'var(--text-secondary)' }}>
              {confirmPlan.is_free
                ? 'Activate the Free monthly plan on your workspace. If you currently have an active paid plan, your paid limits remain intact until expiry.'
                : `Selecting ${confirmPlan.name} (${formatBdt(confirmPlan.monthly_price)}/month) will NOT activate the plan automatically. You will continue to manual payment submission for Main Admin verification.`}
            </p>
            <div className="flex justify-end gap-2">
              <button
                type="button"
                onClick={() => {
                  setConfirmError('')
                  setConfirmPlan(null)
                }}
                className="mj-btn-secondary rounded-lg px-3 py-1.5 font-medium cursor-pointer"
              >
                Cancel
              </button>
              <button
                type="button"
                disabled={selectPlanMutation.isPending}
                onClick={() => selectPlanMutation.mutate(confirmPlan.id)}
                className="mj-btn-primary rounded-lg px-3.5 py-1.5 font-medium cursor-pointer disabled:opacity-50"
              >
                {selectPlanMutation.isPending
                  ? 'Processing...'
                  : confirmPlan.is_free
                    ? 'Confirm Free Plan'
                    : 'Continue to Manual Payment'}
              </button>
            </div>
          </div>
        )}
      </Modal>

      {/* Manual Payment Flow Modal */}
      <Modal
        open={Boolean(checkoutPlan)}
        title={checkoutPlan ? `Manual Payment — ${checkoutPlan.name}` : 'Manual Payment'}
        onClose={() => {
          setCheckoutPlan(null)
          setPaymentSubmittedRef(null)
          setPaymentError('')
        }}
      >
        {checkoutPlan && paymentSubmittedRef ? (
          <div className="space-y-4 text-xs">
            <div className="mj-surface-subtle rounded-lg p-4 space-y-2">
              <div className="flex items-center gap-2 font-semibold" style={{ color: 'var(--text-primary)' }}>
                <Clock className="h-4 w-4" />
                <span>Payment Pending Verification</span>
              </div>
              <p style={{ color: 'var(--text-secondary)' }}>
                Reference: <strong className="font-mono">{String(paymentSubmittedRef.reference).slice(0, 8)}</strong>
                <br />
                Plan: <strong>{checkoutPlan.name}</strong> · Amount:{' '}
                <strong>{formatBdt(paymentSubmittedRef.amount)}</strong>
                <br />
                Transaction ID: <strong className="font-mono">{paymentSubmittedRef.transaction_id}</strong>
              </p>
              <p style={{ color: 'var(--text-muted)' }}>
                Your subscription will activate only after Main Admin verifies this transaction.
              </p>
            </div>
            <div className="flex justify-end">
              <button
                type="button"
                onClick={() => {
                  setCheckoutPlan(null)
                  setPaymentSubmittedRef(null)
                }}
                className="mj-btn-primary rounded-lg px-4 py-1.5 font-medium cursor-pointer"
              >
                Done
              </button>
            </div>
          </div>
        ) : checkoutPlan ? (
          <form
            className="space-y-4 text-xs"
            onSubmit={(e) => {
              e.preventDefault()
              if (!selectedMethod) {
                setPaymentError('Please select an enabled payment method.')
                return
              }
              if (transactionId.trim().length < 4) {
                setPaymentError('Transaction ID must be at least 4 characters.')
                return
              }
              setPaymentError('')
              submitPaymentMutation.mutate({
                plan_id: checkoutPlan.id,
                payment_method: selectedMethod.method_code,
                transaction_id: transactionId.trim(),
                sender_reference: senderRef.trim() || null,
              })
            }}
          >
            {paymentError && (
              <div
                id="billing-payment-error"
                role="alert"
                className="flex items-start gap-2 rounded-lg border px-3 py-2"
                style={{
                  backgroundColor: 'var(--bg-offwhite)',
                  borderColor: 'var(--border-strong)',
                  color: 'var(--text-on-offwhite)',
                }}
              >
                <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0" aria-hidden="true" />
                <span>{paymentError}</span>
              </div>
            )}

            {/* Exact server plan amount */}
            <div className="mj-surface-subtle flex items-center justify-between rounded-lg p-3">
              <div>
                <p style={{ color: 'var(--text-muted)' }}>Selected Plan (Monthly)</p>
                <p className="text-sm font-semibold" style={{ color: 'var(--text-primary)' }}>
                  {checkoutPlan.name}
                </p>
              </div>
              <div className="text-right">
                <p style={{ color: 'var(--text-muted)' }}>Exact Amount</p>
                <p className="text-base font-semibold tabular-nums" style={{ color: 'var(--text-primary)' }}>
                  {formatBdt(checkoutPlan.monthly_price)}
                </p>
              </div>
            </div>

            {/* Step 1: Enabled payment methods only */}
            {enabledMethods.length === 0 ? (
              <div className="mj-surface-subtle rounded-lg p-3.5 space-y-1.5">
                <p className="font-semibold" style={{ color: 'var(--text-primary)' }}>
                  No payment methods configured yet
                </p>
                <p style={{ color: 'var(--text-secondary)' }}>
                  Manual payment accounts (bKash, Nagad, IFIC Bank) have not been configured and
                  enabled by the Main Admin yet. Please check back later.
                </p>
              </div>
            ) : (
              <>
                <div className="space-y-1.5">
                  <label className="block font-medium" style={{ color: 'var(--text-secondary)' }}>
                    1. Select Payment Method
                  </label>
                  <div className="grid grid-cols-1 gap-2 sm:grid-cols-3">
                    {enabledMethods.map((m) => {
                      const active = m.method_code === selectedMethodCode
                      return (
                        <button
                          key={m.method_code}
                          type="button"
                          onClick={() => setSelectedMethodCode(m.method_code)}
                          className={`flex items-center justify-center gap-1.5 rounded-lg border px-3 py-2 font-medium cursor-pointer ${
                            active ? 'mj-btn-primary' : 'mj-btn-secondary'
                          }`}
                        >
                          <CreditCard className="h-3.5 w-3.5" />
                          <span>{m.display_name}</span>
                        </button>
                      )
                    })}
                  </div>
                </div>

                {/* Step 2: Account details & instructions */}
                {selectedMethod && (
                  <div className="mj-surface-subtle space-y-1.5 rounded-lg p-3">
                    <p className="font-semibold" style={{ color: 'var(--text-primary)' }}>
                      2. Send {formatBdt(checkoutPlan.monthly_price)} to {selectedMethod.display_name}
                    </p>
                    <p className="font-mono text-sm font-semibold" style={{ color: 'var(--text-primary)' }}>
                      {selectedMethod.account_identifier}
                    </p>
                    <p style={{ color: 'var(--text-secondary)' }}>{selectedMethod.instructions}</p>
                  </div>
                )}

                {/* Step 3 & 4: TrxID & Sender reference */}
                <div className="space-y-2.5">
                  <div>
                    <label
                      htmlFor="billing-trx-id"
                      className="mb-1 block font-medium"
                      style={{ color: 'var(--text-secondary)' }}
                    >
                      3. Transaction ID (required)
                    </label>
                    <input
                      id="billing-trx-id"
                      type="text"
                      required
                      minLength={4}
                      maxLength={128}
                      aria-describedby={paymentError ? 'billing-payment-error' : undefined}
                      value={transactionId}
                      onChange={(e) => setTransactionId(e.target.value)}
                      placeholder="Enter exact TrxID from payment confirmation"
                      className="mj-input w-full rounded-lg px-3 py-2 text-xs font-mono"
                    />
                  </div>
                  <div>
                    <label
                      htmlFor="billing-sender-ref"
                      className="mb-1 block font-medium"
                      style={{ color: 'var(--text-secondary)' }}
                    >
                      4. Sender Reference / Mobile (optional)
                    </label>
                    <input
                      id="billing-sender-ref"
                      type="text"
                      maxLength={128}
                      value={senderRef}
                      onChange={(e) => setSenderRef(e.target.value)}
                      placeholder="Sender number or bank account name"
                      className="mj-input w-full rounded-lg px-3 py-2 text-xs"
                    />
                  </div>
                  <p className="flex items-start gap-1.5 text-[11px]" style={{ color: 'var(--text-muted)' }}>
                    <ShieldCheck className="mt-0.5 h-3.5 w-3.5 shrink-0" />
                    <span>
                      Never enter PINs, OTPs, or passwords. Direct payment screenshot upload is not
                      enabled yet — Main Admin verifies using your Transaction ID.
                    </span>
                  </p>
                </div>

                <div className="flex justify-end gap-2">
                  <button
                    type="button"
                    onClick={() => setCheckoutPlan(null)}
                    className="mj-btn-secondary rounded-lg px-3 py-1.5 font-medium cursor-pointer"
                  >
                    Cancel
                  </button>
                  <button
                    type="submit"
                    disabled={submitPaymentMutation.isPending || !transactionId.trim()}
                    className="mj-btn-primary rounded-lg px-4 py-1.5 font-medium cursor-pointer disabled:opacity-50"
                  >
                    {submitPaymentMutation.isPending ? 'Submitting...' : 'Submit Payment for Review'}
                  </button>
                </div>
              </>
            )}
          </form>
        ) : null}
      </Modal>

      <LimitReachedModal
        open={Boolean(limitError)}
        onClose={() => setLimitError(null)}
        limitError={limitError}
      />
    </div>
  )
}
