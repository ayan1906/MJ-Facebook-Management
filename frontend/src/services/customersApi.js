import apiClient from './api'

export const customersApi = {
  listCustomers: (params = {}, options = {}) =>
    apiClient.get('/api/v1/customers', { params, ...options }).then((r) => r.data),

  updateCustomer: (customerId, payload = {}) =>
    apiClient.patch(`/api/v1/customers/${customerId}`, payload).then((r) => r.data),

  deleteCustomer: (customerId) =>
    apiClient.delete(`/api/v1/customers/${customerId}`).then((r) => r.data),

  exportCsv: (params = {}) =>
    apiClient
      .get('/api/v1/customers/export', { params, responseType: 'blob' })
      .then((r) => r.data),
}
