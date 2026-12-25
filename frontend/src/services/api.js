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

apiClient.interceptors.request.use(async (config) => {
  if (supabase) {
    const {
      data: { session },
    } = await supabase.auth.getSession()
    if (session?.access_token) {
      config.headers.Authorization = `Bearer ${session.access_token}`
    }
  }
  return config
})

export default apiClient
