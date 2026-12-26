import apiClient from './api'

export const adminApi = {
  getDashboard: (params, options = {}) =>
    apiClient.get('/api/v1/admin/dashboard', { params, ...options }).then((r) => r.data),

  listUsers: (params, options = {}) =>
    apiClient.get('/api/v1/admin/users', { params, ...options }).then((r) => r.data),
  getUserDetail: (id) => apiClient.get(`/api/v1/admin/users/${id}`).then((r) => r.data),
  updateUserStatus: (id, status) =>
    apiClient.patch(`/api/v1/admin/users/${id}/status`, { status }).then((r) => r.data),
  deleteUser: (id) =>
    apiClient.delete(`/api/v1/admin/users/${id}`, { params: { confirm: true } }).then((r) => r.data),

  listWorkspaces: (params, options = {}) =>
    apiClient.get('/api/v1/admin/workspaces', { params, ...options }).then((r) => r.data),
  getWorkspaceDetail: (id) => apiClient.get(`/api/v1/admin/workspaces/${id}`).then((r) => r.data),
  updateWorkspaceStatus: (id, status) =>
    apiClient.patch(`/api/v1/admin/workspaces/${id}/status`, { status }).then((r) => r.data),

  listPages: (params, options = {}) =>
    apiClient.get('/api/v1/admin/pages', { params, ...options }).then((r) => r.data),
  togglePageAutomation: (id, automation_enabled) =>
    apiClient.patch(`/api/v1/admin/pages/${id}/automation`, { automation_enabled }).then((r) => r.data),
  disconnectPage: (id) =>
    apiClient.patch(`/api/v1/admin/pages/${id}/disconnect`).then((r) => r.data),

  getAutomations: (options = {}) =>
    apiClient.get('/api/v1/admin/automations', options).then((r) => r.data),
  controlAutomation: (pageId, action) =>
    apiClient.post(`/api/v1/admin/automations/${pageId}/action`, { action }).then((r) => r.data),

  getMessageAnalytics: (options = {}) =>
    apiClient.get('/api/v1/admin/analytics/messages', options).then((r) => r.data),
  getCommentAnalytics: (options = {}) =>
    apiClient.get('/api/v1/admin/analytics/comments', options).then((r) => r.data),
  getUsageReports: (options = {}) =>
    apiClient.get('/api/v1/admin/analytics/usage', options).then((r) => r.data),

  listPlans: (options = {}) => apiClient.get('/api/v1/admin/plans', options).then((r) => r.data),
  createPlan: (payload) => apiClient.post('/api/v1/admin/plans', payload).then((r) => r.data),
  updatePlan: (id, payload) =>
    apiClient.patch(`/api/v1/admin/plans/${id}`, payload).then((r) => r.data),

  listSubscriptions: (params, options = {}) =>
    apiClient.get('/api/v1/admin/subscriptions', { params, ...options }).then((r) => r.data),
  updateSubscription: (id, payload) =>
    apiClient.patch(`/api/v1/admin/subscriptions/${id}`, payload).then((r) => r.data),

  getSystemHealth: (options = {}) =>
    apiClient.get('/api/v1/admin/system/health', options).then((r) => r.data),

  listActivityLogs: (params, options = {}) =>
    apiClient.get('/api/v1/admin/activity-logs', { params, ...options }).then((r) => r.data),

  listAnnouncements: (options = {}) =>
    apiClient.get('/api/v1/admin/announcements', options).then((r) => r.data),
  createAnnouncement: (payload) =>
    apiClient.post('/api/v1/admin/announcements', payload).then((r) => r.data),
  updateAnnouncement: (id, payload) =>
    apiClient.patch(`/api/v1/admin/announcements/${id}`, payload).then((r) => r.data),

  getGlobalSettings: (options = {}) =>
    apiClient.get('/api/v1/admin/settings', options).then((r) => r.data),
  updateGlobalSettings: (payload) =>
    apiClient.patch('/api/v1/admin/settings', payload).then((r) => r.data),

  // Billing Step 4 & Main Admin Business Overview
  getBusinessOverview: (options = {}) =>
    apiClient.get('/api/v1/admin/billing/business-overview', options).then((r) => r.data),
  listBillingPlans: (options = {}) =>
    apiClient.get('/api/v1/admin/billing/plans', options).then((r) => r.data),
  updateBillingPlan: (planId, payload) =>
    apiClient.patch(`/api/v1/admin/billing/plans/${planId}`, payload).then((r) => r.data),
  listBillingCustomers: (params, options = {}) =>
    apiClient.get('/api/v1/admin/billing/customers', { params, ...options }).then((r) => r.data),
  listBillingSubscriptions: (params, options = {}) =>
    apiClient.get('/api/v1/admin/billing/subscriptions', { params, ...options }).then((r) => r.data),
  getWorkspaceBillingHistory: (workspaceId, options = {}) =>
    apiClient
      .get(`/api/v1/admin/billing/subscriptions/${workspaceId}/history`, options)
      .then((r) => r.data),
  manageBillingSubscription: (payload) =>
    apiClient.post('/api/v1/admin/billing/subscriptions/manage', payload).then((r) => r.data),
  listAdminPayments: (params, options = {}) =>
    apiClient.get('/api/v1/admin/billing/payments', { params, ...options }).then((r) => r.data),
  getAdminPaymentDetail: (paymentId, options = {}) =>
    apiClient.get(`/api/v1/admin/billing/payments/${paymentId}`, options).then((r) => r.data),
  approveAdminPayment: (paymentId, admin_note) =>
    apiClient
      .post(`/api/v1/admin/billing/payments/${paymentId}/approve`, { admin_note })
      .then((r) => r.data),
  rejectAdminPayment: (paymentId, payload) =>
    apiClient.post(`/api/v1/admin/billing/payments/${paymentId}/reject`, payload).then((r) => r.data),
  listAdminPaymentMethods: (options = {}) =>
    apiClient.get('/api/v1/admin/billing/payment-methods', options).then((r) => r.data),
  updateAdminPaymentMethod: (methodCode, payload) =>
    apiClient
      .patch(`/api/v1/admin/billing/payment-methods/${methodCode}`, payload)
      .then((r) => r.data),
  listAdminInvoices: (params, options = {}) =>
    apiClient.get('/api/v1/admin/billing/invoices', { params, ...options }).then((r) => r.data),
  getAdminInvoiceDetail: (invoiceId, options = {}) =>
    apiClient.get(`/api/v1/admin/billing/invoices/${invoiceId}`, options).then((r) => r.data),
  getComplimentarySummary: (options = {}) =>
    apiClient.get('/api/v1/admin/billing/complimentary/summary', options).then((r) => r.data),
  listComplimentaryGrants: (params, options = {}) =>
    apiClient
      .get('/api/v1/admin/billing/complimentary', { params, ...options })
      .then((r) => r.data),
  getComplimentaryDetail: (subscriptionId, options = {}) =>
    apiClient
      .get(`/api/v1/admin/billing/complimentary/${subscriptionId}`, options)
      .then((r) => r.data),
}
