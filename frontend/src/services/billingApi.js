import apiClient from './api'

export const LIMIT_ERROR_CODES = new Set([
  'DAILY_COMMENT_LIMIT_REACHED',
  'DAILY_MESSENGER_LIMIT_REACHED',
  'MONTHLY_POST_LIMIT_REACHED',
  'PAGE_LIMIT_REACHED',
  'TEAM_MEMBER_LIMIT_REACHED',
  'AUTOMATION_LIMIT_REACHED',
  'FEATURE_NOT_INCLUDED',
  'subscription_limit_exceeded',
])

export function extractLimitError(err) {
  const data = err?.response?.data
  if (!data) return null
  const detailObj =
    data.detail && typeof data.detail === 'object' && !Array.isArray(data.detail)
      ? data.detail
      : null
  const candidate = detailObj || data
  const code = candidate?.error
  if (!code) return null
  if (LIMIT_ERROR_CODES.has(code) || candidate?.upgrade_required === true) {
    return {
      error: code,
      metric: candidate.metric || '',
      used: Number(candidate.used ?? 0),
      limit: Number(candidate.limit ?? 0),
      remaining: Number(
        candidate.remaining ?? Math.max(0, Number(candidate.limit ?? 0) - Number(candidate.used ?? 0)),
      ),
      plan: candidate.plan || 'Current plan',
      reset_at: candidate.reset_at || null,
      upgrade_required: true,
      detail:
        typeof candidate.detail === 'string'
          ? candidate.detail
          : typeof data.detail === 'string'
            ? data.detail
            : 'You have reached the limit allowed by your current subscription plan.',
    }
  }
  return null
}

export const billingApi = {
  getPlans: (options = {}) =>
    apiClient.get('/api/v1/billing/plans', options).then((r) => r.data),

  getPlanDetail: (planId, options = {}) =>
    apiClient.get(`/api/v1/billing/plans/${planId}`, options).then((r) => r.data),

  getSubscription: (options = {}) =>
    apiClient.get('/api/v1/billing/subscription', options).then((r) => r.data),

  selectPlan: (planId) =>
    apiClient.post('/api/v1/billing/subscription/select', { plan_id: planId }).then((r) => r.data),

  getSubscriptionHistory: (params = {}, options = {}) =>
    apiClient.get('/api/v1/billing/subscription/history', { params, ...options }).then((r) => r.data),

  getUsage: (options = {}) =>
    apiClient.get('/api/v1/billing/usage', options).then((r) => r.data),

  getPaymentMethods: (options = {}) =>
    apiClient.get('/api/v1/billing/payment-methods', options).then((r) => r.data),

  submitPayment: (payload) =>
    apiClient.post('/api/v1/billing/payments/submit', payload).then((r) => r.data),

  listPayments: (params = {}, options = {}) =>
    apiClient.get('/api/v1/billing/payments', { params, ...options }).then((r) => r.data),

  listInvoices: (params = {}, options = {}) =>
    apiClient.get('/api/v1/billing/invoices', { params, ...options }).then((r) => r.data),

  getInvoiceDetail: (invoiceId, options = {}) =>
    apiClient.get(`/api/v1/billing/invoices/${invoiceId}`, options).then((r) => r.data),

  getRenewalStatus: (options = {}) =>
    apiClient.get('/api/v1/billing/renewal', options).then((r) => r.data),
}
