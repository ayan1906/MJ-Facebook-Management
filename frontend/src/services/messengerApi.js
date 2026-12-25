import apiClient from './api'

export const messengerApi = {
  listConversations: (params = {}, options = {}) =>
    apiClient.get('/api/v1/messenger/conversations', { params, ...options }).then((r) => r.data),

  syncMessages: (pageId) =>
    apiClient
      .post('/api/v1/messenger/sync', null, {
        params: pageId && pageId !== 'all' ? { page_id: pageId } : undefined,
      })
      .then((r) => r.data),

  getConversation: (conversationId, options = {}) =>
    apiClient
      .get(`/api/v1/messenger/conversations/${conversationId}`, options)
      .then((r) => r.data),

  replyToConversation: (conversationId, message) =>
    apiClient
      .post(`/api/v1/messenger/conversations/${conversationId}/reply`, { message })
      .then((r) => r.data),

  retryMessage: (messageId) =>
    apiClient.post(`/api/v1/messenger/messages/${messageId}/retry`).then((r) => r.data),

  toggleConversationAutoReply: (conversationId, enabled) =>
    apiClient
      .patch(`/api/v1/messenger/conversations/${conversationId}/auto-reply`, {
        ai_auto_reply_enabled: enabled,
      })
      .then((r) => r.data),

  getSettings: (options = {}) =>
    apiClient.get('/api/v1/messenger/settings', options).then((r) => r.data),

  updateSettings: (payload) =>
    apiClient.put('/api/v1/messenger/settings', payload).then((r) => r.data),

  listRules: (options = {}) =>
    apiClient.get('/api/v1/messenger/rules', options).then((r) => r.data),

  createRule: (payload) =>
    apiClient.post('/api/v1/messenger/rules', payload).then((r) => r.data),

  updateRule: (ruleId, payload) =>
    apiClient.patch(`/api/v1/messenger/rules/${ruleId}`, payload).then((r) => r.data),

  deleteRule: (ruleId) =>
    apiClient.delete(`/api/v1/messenger/rules/${ruleId}`).then((r) => r.data),
}
