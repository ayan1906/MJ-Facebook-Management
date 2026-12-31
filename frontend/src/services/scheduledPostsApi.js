import apiClient from './api'

export const scheduledPostsApi = {
  list: (params = {}, options = {}) =>
    apiClient.get('/api/v1/scheduled-posts', { params, ...options }).then((r) => r.data),

  get: (postId, options = {}) =>
    apiClient.get(`/api/v1/scheduled-posts/${postId}`, options).then((r) => r.data),

  create: (payload) =>
    apiClient.post('/api/v1/scheduled-posts', payload).then((r) => r.data),

  duplicate: (postId, idempotencyKey) =>
    apiClient
      .post(
        `/api/v1/scheduled-posts/${postId}/duplicate`,
        idempotencyKey ? { idempotency_key: idempotencyKey } : undefined,
      )
      .then((r) => r.data),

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

export function formatPostStatusLabel(status) {
  const value = String(status || '').trim().toLowerCase()
  if (value === 'published' || value === 'posted' || value === 'uploaded') return 'Uploaded'
  if (value === 'scheduled' || value === 'pending') return 'Scheduled'
  if (value === 'publishing') return 'Uploading'
  if (value === 'draft') return 'Draft'
  if (value === 'failed') return 'Failed'
  if (value === 'needs_review') return 'Needs Review'
  if (value === 'cancelled') return 'Cancelled'
  return value ? value.charAt(0).toUpperCase() + value.slice(1) : 'Scheduled'
}
