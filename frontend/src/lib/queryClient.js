import { QueryClient } from '@tanstack/react-query'

export const STALE_TIME = {
  REALTIME: 15_000,
  LIST: 30_000,
  DASHBOARD: 45_000,
  SETTINGS: 180_000,
}

const NON_RETRYABLE_STATUSES = new Set([400, 401, 403, 404, 409, 422, 429])

export function shouldRetryQuery(failureCount, error) {
  const status = error?.response?.status
  if (status && NON_RETRYABLE_STATUSES.has(status)) {
    return false
  }
  return failureCount < 1
}

export const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      staleTime: STALE_TIME.LIST,
      gcTime: 10 * 60 * 1000,
      refetchOnWindowFocus: false,
      retry: shouldRetryQuery,
      retryDelay: (attemptIndex) => Math.min(1000 * 2 ** attemptIndex, 5000),
    },
  },
})
