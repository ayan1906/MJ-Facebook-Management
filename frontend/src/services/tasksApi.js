import apiClient from './api'

export const tasksApi = {
  list: (params = {}, options = {}) =>
    apiClient.get('/api/v1/tasks', { params, ...options }).then((r) => r.data),

  create: (payload) =>
    apiClient.post('/api/v1/tasks', payload).then((r) => r.data),

  update: (taskId, payload) =>
    apiClient.patch(`/api/v1/tasks/${taskId}`, payload).then((r) => r.data),

  remove: (taskId) =>
    apiClient.delete(`/api/v1/tasks/${taskId}`).then((r) => r.data),
}
