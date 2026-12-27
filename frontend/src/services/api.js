import axios from 'axios'
import { supabase } from '../lib/supabase'

const rawApiBaseUrl = (import.meta.env.VITE_API_BASE_URL || '').trim().replace(/\/+$/, '')
const apiBaseUrl = rawApiBaseUrl || (import.meta.env.DEV ? 'http://localhost:8000' : '')

const apiClient = axios.create({
  baseURL: apiBaseUrl,
  timeout: 25000,
  headers: {
    'Content-Type': 'application/json',
  },
})

let refreshPromise = null
let onAuthInvalidHandler = null

export function setOnAuthInvalidHandler(handler) {
  onAuthInvalidHandler = typeof handler === 'function' ? handler : null
}

async function refreshAccessTokenOnce() {
  if (!supabase) return null
  if (refreshPromise) return refreshPromise

  refreshPromise = supabase.auth
    .refreshSession()
    .then(({ data, error }) => {
      if (error || !data?.session?.access_token) {
        return null
      }
      return data.session.access_token
    })
    .catch(() => null)
    .finally(() => {
      refreshPromise = null
    })

  return refreshPromise
}

apiClient.interceptors.request.use(async (config) => {
  if (supabase && !config.headers?.Authorization) {
    const {
      data: { session },
    } = await supabase.auth.getSession()
    if (session?.access_token) {
      config.headers = config.headers || {}
      config.headers.Authorization = `Bearer ${session.access_token}`
    }
  }
  return config
})

apiClient.interceptors.response.use(
  (response) => response,
  async (error) => {
    const status = error?.response?.status
    const originalRequest = error?.config

    // Never auto-retry 429 or 403 or already-retried requests.
    if (
      status !== 401 ||
      !originalRequest ||
      originalRequest._authRetried ||
      originalRequest._skipAuthRefresh ||
      !supabase
    ) {
      return Promise.reject(error)
    }

    originalRequest._authRetried = true
    const newToken = await refreshAccessTokenOnce()
    if (!newToken) {
      onAuthInvalidHandler?.()
      return Promise.reject(error)
    }

    originalRequest.headers = originalRequest.headers || {}
    originalRequest.headers.Authorization = `Bearer ${newToken}`
    return apiClient(originalRequest)
  },
)

export default apiClient
