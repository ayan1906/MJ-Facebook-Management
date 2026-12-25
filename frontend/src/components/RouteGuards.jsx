import { Navigate, Outlet, useLocation } from 'react-router-dom'
import { Loader2 } from 'lucide-react'
import { useAuth } from '../hooks/useAuth'

function AuthLoadingScreen() {
  return (
    <div
      className="min-h-screen flex items-center justify-center"
      style={{ backgroundColor: 'var(--bg-app)', color: 'var(--text-secondary)' }}
    >
      <div className="flex items-center gap-2.5 text-xs font-medium">
        <Loader2 className="h-4 w-4 animate-spin" />
        <span>Loading session...</span>
      </div>
    </div>
  )
}

export function RoleHomeRedirect() {
  const { isAuthenticated, loading, appUser } = useAuth()

  if (loading) {
    return <AuthLoadingScreen />
  }
  if (!isAuthenticated) {
    return <Navigate to="/login" replace />
  }
  if (appUser?.role === 'super_admin') {
    return <Navigate to="/admin" replace />
  }
  return <Navigate to="/dashboard" replace />
}

export function ProtectedRoute() {
  const { isAuthenticated, loading, appUser } = useAuth()
  const location = useLocation()

  if (loading) {
    return <AuthLoadingScreen />
  }

  if (!isAuthenticated) {
    return <Navigate to="/login" state={{ from: location }} replace />
  }

  if (appUser?.role === 'super_admin') {
    return <Navigate to="/admin" replace />
  }

  return <Outlet />
}

export function SuperAdminRoute() {
  const { isAuthenticated, loading, appUser } = useAuth()
  const location = useLocation()

  if (loading) {
    return <AuthLoadingScreen />
  }

  if (!isAuthenticated) {
    return <Navigate to="/login" state={{ from: location }} replace />
  }

  if (appUser?.role !== 'super_admin') {
    return <Navigate to="/dashboard" replace />
  }

  return <Outlet />
}

export function PublicOnlyRoute() {
  const { isAuthenticated, loading, appUser } = useAuth()

  if (loading) {
    return <AuthLoadingScreen />
  }

  if (isAuthenticated) {
    return <Navigate to={appUser?.role === 'super_admin' ? '/admin' : '/dashboard'} replace />
  }

  return <Outlet />
}
