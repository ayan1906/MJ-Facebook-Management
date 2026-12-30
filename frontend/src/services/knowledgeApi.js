import apiClient from './api'

export const knowledgeApi = {
  overview: (options = {}) =>
    apiClient.get('/api/v1/knowledge/overview', options).then((r) => r.data),

  listItems: (params = {}, options = {}) =>
    apiClient.get('/api/v1/knowledge/items', { params, ...options }).then((r) => r.data),

  createItem: (payload) =>
    apiClient.post('/api/v1/knowledge/items', payload).then((r) => r.data),

  updateItem: (itemId, payload) =>
    apiClient.patch(`/api/v1/knowledge/items/${itemId}`, payload).then((r) => r.data),

  deleteItem: (itemId) =>
    apiClient.delete(`/api/v1/knowledge/items/${itemId}`).then((r) => r.data),

  listDocuments: (params = {}, options = {}) =>
    apiClient.get('/api/v1/knowledge/documents', { params, ...options }).then((r) => r.data),

  uploadDocument: (payload) =>
    apiClient.post('/api/v1/knowledge/documents/upload', payload).then((r) => r.data),

  reindexDocument: (documentId) =>
    apiClient.post(`/api/v1/knowledge/documents/${documentId}/reindex`).then((r) => r.data),

  deleteDocument: (documentId) =>
    apiClient.delete(`/api/v1/knowledge/documents/${documentId}`).then((r) => r.data),

  retrieve: (payload) =>
    apiClient.post('/api/v1/knowledge/retrieve', payload).then((r) => r.data),
}
