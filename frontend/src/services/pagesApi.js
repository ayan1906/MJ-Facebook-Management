import apiClient from './api'

export const pagesApi = {
  listConnected: (options = {}) =>
    apiClient.get('/api/v1/pages', options).then((r) => r.data),

  initiateMetaOAuth: () =>
    apiClient.get('/api/v1/pages/connect/meta').then((r) => r.data),

  getAvailablePages: (options = {}) =>
    apiClient.get('/api/v1/pages/available', options).then((r) => r.data),

  cancelAvailablePages: () =>
    apiClient.post('/api/v1/pages/available/cancel').then((r) => r.data),

  connectSelected: (pageIds) =>
    apiClient.post('/api/v1/pages/connect', { page_ids: pageIds }).then((r) => r.data),

  toggleAutomation: (pageId, automationEnabled) =>
    apiClient
      .patch(`/api/v1/pages/${pageId}/automation`, { automation_enabled: automationEnabled })
      .then((r) => r.data),

  toggleMessengerAutomation: (pageId, messengerAutomationEnabled) =>
    apiClient
      .patch(`/api/v1/pages/${pageId}/messenger-automation`, {
        messenger_automation_enabled: messengerAutomationEnabled,
      })
      .then((r) => r.data),

  syncPage: (pageId) =>
    apiClient.post(`/api/v1/pages/${pageId}/sync`).then((r) => r.data),

  subscribeWebhook: (pageId) =>
    apiClient.post(`/api/v1/pages/${pageId}/webhook/subscribe`).then((r) => r.data),

  listPosts: (pageId, params = {}, options = {}) =>
    apiClient.get(`/api/v1/pages/${pageId}/posts`, { params, ...options }).then((r) => r.data),

  disconnectPage: (pageId) =>
    apiClient.delete(`/api/v1/pages/${pageId}`).then((r) => r.data),
}
