import { QueryClient } from '@tanstack/react-query'

export const STALE_TIME = {
  REALTIME: 15_000,
  LIST: 30_000,
  DASHBOARD: 45_000,
  SETTINGS: 180_000,
}

export const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      staleTime: STALE_TIME.LIST,
      gcTime: 10 * 60 * 1000,
      refetchOnWindowFocus: false,
      retry: 1,
    },
  },
})
