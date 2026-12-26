import apiClient from './api'

export const analyticsApi = {
  getAnalytics: (params = {}, options = {}) =>
    apiClient.get('/api/v1/analytics', { params, ...options }).then((r) => r.data),

  exportCsv: async (params = {}) => {
    const response = await apiClient.get('/api/v1/analytics/export', {
      params: { ...params, format: 'csv' },
      responseType: 'blob',
    })
    const disposition = response.headers?.['content-disposition'] || ''
    const match = disposition.match(/filename="?([^";]+)"?/i)
    const filename = match?.[1] || 'mj-analytics-report.csv'
    return { blob: response.data, filename }
  },
}
