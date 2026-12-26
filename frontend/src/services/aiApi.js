import apiClient from './api'

export const aiApi = {
  getProviders: (options = {}) =>
    apiClient.get('/api/v1/ai/providers', options).then((r) => r.data),

  saveProvider: (provider, payload = {}) =>
    apiClient
      .put(`/api/v1/ai/providers/${encodeURIComponent(provider)}`, payload)
      .then((r) => r.data),

  deleteProvider: (provider) =>
    apiClient.delete(`/api/v1/ai/providers/${encodeURIComponent(provider)}`).then((r) => r.data),

  testProvider: (provider, payload = null) =>
    apiClient
      .post(`/api/v1/ai/providers/${encodeURIComponent(provider)}/test`, payload || undefined)
      .then((r) => r.data),

  getProviderModels: (provider, options = {}) =>
    apiClient
      .get(`/api/v1/ai/providers/${encodeURIComponent(provider)}/models`, options)
      .then((r) => r.data),

  getAISettings: (options = {}) =>
    apiClient.get('/api/v1/ai/settings', options).then((r) => r.data),

  updateAISettings: (payload = {}) =>
    apiClient.put('/api/v1/ai/settings', payload).then((r) => r.data),

  enhancePrompt: (target, draftText) =>
    apiClient
      .post('/api/v1/ai/enhance-prompt', { target, draft_text: draftText })
      .then((r) => r.data),
}
