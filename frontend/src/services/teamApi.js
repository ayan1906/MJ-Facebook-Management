import apiClient from './api'

export const teamApi = {
  getOverview: (options = {}) =>
    apiClient.get('/api/v1/team/overview', options).then((r) => r.data),

  listMembers: (options = {}) =>
    apiClient.get('/api/v1/team/members', options).then((r) => r.data),

  updateMember: (memberId, payload) =>
    apiClient.patch(`/api/v1/team/members/${memberId}`, payload).then((r) => r.data),

  removeMember: (memberId) =>
    apiClient.delete(`/api/v1/team/members/${memberId}`).then((r) => r.data),

  listInvitations: (options = {}) =>
    apiClient.get('/api/v1/team/invitations', options).then((r) => r.data),

  createInvitation: (payload) =>
    apiClient.post('/api/v1/team/invitations', payload).then((r) => r.data),

  revokeInvitation: (invitationId) =>
    apiClient.delete(`/api/v1/team/invitations/${invitationId}`).then((r) => r.data),

  acceptInvitation: (token) =>
    apiClient.post('/api/v1/team/invitations/accept', { token }).then((r) => r.data),
}
