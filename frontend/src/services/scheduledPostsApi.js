import apiClient from './api'

export const scheduledPostsApi = {
  list: (params = {}, options = {}) =>
    apiClient.get('/api/v1/scheduled-posts', { params, ...options }).then((r) => r.data),

  create: (payload) =>
    apiClient.post('/api/v1/scheduled-posts', payload).then((r) => r.data),

  update: (postId, payload) =>
    apiClient.patch(`/api/v1/scheduled-posts/${postId}`, payload).then((r) => r.data),

  remove: (postId) =>
    apiClient.delete(`/api/v1/scheduled-posts/${postId}`).then((r) => r.data),
}
