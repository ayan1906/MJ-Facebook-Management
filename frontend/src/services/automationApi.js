import apiClient from './api'

export const automationApi = {
  // Dashboard
  getDashboard: (params = {}, options = {}) =>
    apiClient.get('/api/v1/dashboard', { params, ...options }).then((r) => r.data),

  getAlerts: (options = {}) =>
    apiClient.get('/api/v1/dashboard/alerts', options).then((r) => r.data),

  // Comments
  listComments: (params = {}, options = {}) =>
    apiClient.get('/api/v1/comments', { params, ...options }).then((r) => r.data),

  syncComments: (pageId) =>
    apiClient
      .post('/api/v1/comments/sync', null, {
        params: pageId && pageId !== 'all' ? { page_id: pageId } : undefined,
      })
      .then((r) => r.data),

  replyToComment: (commentId, message) =>
    apiClient.post(`/api/v1/comments/${commentId}/reply`, { message }).then((r) => r.data),

  retryComment: (commentId) =>
    apiClient.post(`/api/v1/comments/${commentId}/retry`).then((r) => r.data),

  // Reply settings
  getReplySettings: (options = {}) =>
    apiClient.get('/api/v1/settings/reply', options).then((r) => r.data),

  updateReplySettings: (payload) =>
    apiClient.put('/api/v1/settings/reply', payload).then((r) => r.data),

  // Keyword reply rules
  listRules: (options = {}) =>
    apiClient.get('/api/v1/settings/rules', options).then((r) => r.data),

  createRule: (payload) =>
    apiClient.post('/api/v1/settings/rules', payload).then((r) => r.data),

  updateRule: (ruleId, payload) =>
    apiClient.patch(`/api/v1/settings/rules/${ruleId}`, payload).then((r) => r.data),

  deleteRule: (ruleId) =>
    apiClient.delete(`/api/v1/settings/rules/${ruleId}`).then((r) => r.data),

  // Reply logs
  listLogs: (params = {}, options = {}) =>
    apiClient.get('/api/v1/logs', { params, ...options }).then((r) => r.data),
}
