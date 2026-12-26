import apiClient from './api'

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
