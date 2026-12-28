import apiClient from './api'

export const scheduledPostsApi = {
  list: (params = {}, options = {}) =>
    apiClient.get('/api/v1/scheduled-posts', { params, ...options }).then((r) => r.data),

  create: (payload) =>
    apiClient.post('/api/v1/scheduled-posts', payload).then((r) => r.data),

  publishNow: (payload) =>
    apiClient.post('/api/v1/scheduled-posts/publish-now', payload).then((r) => r.data),

  publishMediaNow: (payload) =>
    apiClient.post('/api/v1/scheduled-posts/publish-media-now', payload).then((r) => r.data),

  publishPost: (postId) =>
    apiClient.post(`/api/v1/scheduled-posts/${postId}/publish`).then((r) => r.data),

  update: (postId, payload) =>
    apiClient.patch(`/api/v1/scheduled-posts/${postId}`, payload).then((r) => r.data),

  remove: (postId) =>
    apiClient.delete(`/api/v1/scheduled-posts/${postId}`).then((r) => r.data),
}
