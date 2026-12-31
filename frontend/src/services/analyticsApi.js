import apiClient from './api'

function extractFilename(headers, fallback) {
  const disposition = headers?.['content-disposition'] || ''
  const match = disposition.match(/filename="?([^";]+)"?/i)
  return match?.[1] || fallback
}

export const analyticsApi = {
  getAnalytics: (params = {}, options = {}) =>
    apiClient.get('/api/v1/analytics', { params, ...options }).then((r) => r.data),

  getPageAnalytics: (params = {}, options = {}) =>
    apiClient.get('/api/v1/analytics/pages', { params, ...options }).then((r) => r.data),

  getPostAnalytics: (params = {}, options = {}) =>
    apiClient.get('/api/v1/analytics/posts', { params, ...options }).then((r) => r.data),

  getTopPosts: (params = {}, options = {}) =>
    apiClient.get('/api/v1/analytics/posts/top', { params, ...options }).then((r) => r.data),

  getPostDetail: (metaPostId, params = {}, options = {}) =>
    apiClient
      .get(`/api/v1/analytics/posts/${encodeURIComponent(metaPostId)}`, { params, ...options })
      .then((r) => r.data),

  getEngagementAnalytics: (params = {}, options = {}) =>
    apiClient.get('/api/v1/analytics/engagement', { params, ...options }).then((r) => r.data),

  exportCsv: async (params = {}) => {
    const scope = params.scope || 'workspace'
    const fallbackName =
      scope === 'workspace' ? 'mj-analytics-report.csv' : `mj-analytics-${scope}-report.csv`
    const response = await apiClient.get('/api/v1/analytics/export', {
      params: { ...params, format: 'csv' },
      responseType: 'blob',
    })
    return {
      blob: response.data,
      filename: extractFilename(response.headers, fallbackName),
    }
  },
}
