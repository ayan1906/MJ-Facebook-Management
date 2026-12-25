import { useEffect, useState } from 'react'
import { NavLink, Outlet, useLocation, useNavigate } from 'react-router-dom'
import { AnimatePresence, motion } from 'motion/react'
import {
  Activity,
  AlertTriangle,
  BarChart3,
  Bot,
  Building2,
  CreditCard,
  FileBarChart,
  FileText,
  Layers,
  LayoutDashboard,
  LogOut,
  Megaphone,
  Menu,
  MessageSquare,
  MessagesSquare,
  PanelLeftClose,
  PanelLeftOpen,
  Receipt,
  Server,
  Settings,
  Share2,
  UserCheck,
  Users,
  UserX,
  X,
} from 'lucide-react'
import PageTransition from '../components/PageTransition'
import ThemeToggle from '../components/ThemeToggle'
import Tooltip from '../components/Tooltip'
import { useAuth } from '../hooks/useAuth'
import { EASE_SMOOTH, TRANSITION_FAST } from '../utils/motion'

const ADMIN_SIDEBAR_KEY = 'mj-admin-sidebar-collapsed'

const ADMIN_NAV_GROUPS = [
  {
    label: 'OVERVIEW',
    items: [{ to: '/admin', label: 'Admin Dashboard', icon: LayoutDashboard, end: true }],
  },
  {
    label: 'USER MANAGEMENT',
    items: [
      { to: '/admin/users', label: 'All Users', icon: Users, end: true },
      { to: '/admin/users/active', label: 'Active Users', icon: UserCheck },
      { to: '/admin/users/suspended', label: 'Suspended Users', icon: UserX },
    ],
  },
  {
    label: 'WORKSPACE & PAGES',
    items: [
      { to: '/admin/workspaces', label: 'Workspaces', icon: Building2 },
      { to: '/admin/pages', label: 'Connected Facebook Pages', icon: Share2 },
    ],
  },
  {
    label: 'AUTOMATION',
    items: [
      { to: '/admin/automations', label: 'All Automations', icon: Bot, end: true },
      { to: '/admin/automations/monitoring', label: 'Automation Monitoring', icon: Activity },
      { to: '/admin/automations/failed', label: 'Failed Automations', icon: AlertTriangle },
    ],
  },
  {
    label: 'ANALYTICS',
    items: [
      { to: '/admin/analytics', label: 'Platform Analytics', icon: BarChart3, end: true },
      { to: '/admin/analytics/messages', label: 'Message Analytics', icon: MessagesSquare },
      { to: '/admin/analytics/comments', label: 'Comment Analytics', icon: MessageSquare },
      { to: '/admin/analytics/usage', label: 'Usage Reports', icon: FileBarChart },
    ],
  },
  {
    label: 'BILLING',
    items: [
      { to: '/admin/plans', label: 'Subscription Plans', icon: Layers },
      { to: '/admin/subscriptions', label: 'Customer Subscriptions', icon: CreditCard },
      { to: '/admin/payments', label: 'Payment History', icon: Receipt },
    ],
  },
  {
    label: 'SYSTEM',
    items: [
      { to: '/admin/system', label: 'System Health', icon: Server },
      { to: '/admin/api-monitoring', label: 'API Monitoring', icon: Activity },
      { to: '/admin/activity-logs', label: 'Activity Logs', icon: FileText },
    ],
  },
  {
    label: 'PLATFORM CONTROL',
    items: [
      { to: '/admin/announcements', label: 'Announcements', icon: Megaphone },
      { to: '/admin/settings', label: 'Global Settings', icon: Settings },
    ],
  },
]

function AdminWordmark({ collapsed = false }) {
  return (
    <div className="flex items-center gap-2.5 min-w-0">
      <div
        className="flex h-7 w-7 shrink-0 items-center justify-center rounded-md text-xs font-bold tracking-tight"
        style={{
          backgroundColor: 'var(--bg-inverse)',
          color: 'var(--text-inverse)',
        }}
      >
        MJ
      </div>
      {!collapsed && (
        <span
          className="truncate text-sm font-semibold tracking-tight"
          style={{ color: 'var(--text-primary)' }}
        >
          MJ Admin
        </span>
      )}
    </div>
  )
}

function AdminSidebarContent({ collapsed = false, onToggleCollapse, onNavigate, isMobile = false }) {
  return (
    <div
      className="flex h-full flex-col border-r"
      style={{
        backgroundColor: 'var(--bg-sidebar)',
        borderColor: 'var(--border-subtle)',
      }}
    >
      <div
        className={`flex h-14 items-center border-b px-3 ${
          collapsed ? 'justify-center' : 'justify-between'
        }`}
        style={{ borderColor: 'var(--border-subtle)' }}
      >
        {!collapsed && <AdminWordmark collapsed={false} />}
        {isMobile ? (
          <button
            type="button"
            onClick={onNavigate}
            aria-label="Close navigation menu"
            className="rounded-md p-1.5 cursor-pointer"
            style={{ color: 'var(--text-secondary)' }}
          >
            <X className="h-4 w-4" />
          </button>
        ) : (
          <Tooltip
            label={collapsed ? 'Expand sidebar' : 'Collapse sidebar'}
            enabled={collapsed}
          >
            <button
              type="button"
              onClick={onToggleCollapse}
              aria-label={collapsed ? 'Expand sidebar' : 'Collapse sidebar'}
              className="flex h-8 w-8 items-center justify-center rounded-md transition-colors cursor-pointer hover:opacity-80"
              style={{ color: 'var(--text-secondary)' }}
            >
              {collapsed ? (
                <PanelLeftOpen className="h-4 w-4" />
              ) : (
                <PanelLeftClose className="h-4 w-4" />
              )}
            </button>
          </Tooltip>
        )}
      </div>

      <nav className="flex-1 overflow-y-auto overflow-x-hidden px-2.5 py-4 space-y-5">
        {ADMIN_NAV_GROUPS.map((group) => (
          <div key={group.label}>
            {!collapsed && (
              <p
                className="px-2.5 pb-1.5 text-[10px] font-semibold uppercase tracking-widest"
                style={{ color: 'var(--text-muted)' }}
              >
                {group.label}
              </p>
            )}
            <ul className="space-y-0.5">
              {group.items.map(({ to, label, icon: Icon, end }) => (
                <li key={to} className="flex justify-center">
                  <Tooltip label={label} enabled={collapsed && !isMobile}>
                    <NavLink
                      to={to}
                      end={end}
                      onClick={onNavigate}
                      className={`group relative flex items-center rounded-lg text-[13px] font-medium transition-colors ${
                        collapsed ? 'h-9 w-9 justify-center' : 'w-full gap-2.5 px-2.5 py-1.5'
                      }`}
                      style={({ isActive }) => ({
                        backgroundColor: isActive ? 'var(--bg-surface-elevated)' : 'transparent',
                        color: isActive ? 'var(--text-primary)' : 'var(--text-secondary)',
                        border: isActive
                          ? '1px solid var(--border-subtle)'
                          : '1px solid transparent',
                      })}
                    >
                      <Icon className="h-4 w-4 shrink-0" />
                      {!collapsed && <span className="truncate">{label}</span>}
                    </NavLink>
                  </Tooltip>
                </li>
              ))}
            </ul>
          </div>
        ))}
      </nav>

      <div className="border-t p-3" style={{ borderColor: 'var(--border-subtle)' }}>
        {!collapsed ? (
          <div className="flex items-center justify-between px-1">
            <span className="text-xs font-medium" style={{ color: 'var(--text-secondary)' }}>
              Super Admin
            </span>
            <span className="text-[11px]" style={{ color: 'var(--text-muted)' }}>
              v0.1.0
            </span>
          </div>
        ) : (
          <Tooltip label="MJ Admin v0.1.0" enabled>
            <div
              className="mx-auto flex h-8 w-8 items-center justify-center rounded-md text-[10px] font-bold"
              style={{
                backgroundColor: 'var(--bg-surface)',
                border: '1px solid var(--border-subtle)',
                color: 'var(--text-primary)',
              }}
            >
              SA
            </div>
          </Tooltip>
        )}
      </div>
    </div>
  )
}

export default function AdminLayout() {
  const location = useLocation()
  const navigate = useNavigate()
  const { appUser, user, logout } = useAuth()
  const [mobileOpen, setMobileOpen] = useState(false)
  const [collapsed, setCollapsed] = useState(() => {
    try {
      return localStorage.getItem(ADMIN_SIDEBAR_KEY) === 'true'
    } catch {
      return false
    }
  })

  useEffect(() => {
    try {
      localStorage.setItem(ADMIN_SIDEBAR_KEY, String(collapsed))
    } catch {
      // Ignore storage errors
    }
  }, [collapsed])

  async function handleLogout() {
    await logout()
    navigate('/login', { replace: true })
  }

  return (
    <div
      className="min-h-screen flex flex-col lg:flex-row"
      style={{ backgroundColor: 'var(--bg-app)', color: 'var(--text-primary)' }}
    >
      <header
        className="flex h-14 items-center justify-between border-b px-4 lg:hidden"
        style={{
          backgroundColor: 'var(--bg-sidebar)',
          borderColor: 'var(--border-subtle)',
        }}
      >
        <div className="flex items-center gap-2.5">
          <button
            type="button"
            onClick={() => setMobileOpen(true)}
            aria-label="Open admin menu"
            className="mj-btn-secondary rounded-lg p-1.5 cursor-pointer"
          >
            <Menu className="h-4 w-4" />
          </button>
          <AdminWordmark collapsed={false} />
        </div>
        <div className="flex items-center gap-2">
          <ThemeToggle compact />
          <button
            type="button"
            onClick={handleLogout}
            aria-label="Sign out"
            className="mj-btn-secondary rounded-lg p-1.5 cursor-pointer"
          >
            <LogOut className="h-3.5 w-3.5" />
          </button>
        </div>
      </header>

      <AnimatePresence>
        {mobileOpen && (
          <div className="fixed inset-0 z-50 flex lg:hidden">
            <motion.div
              initial={{ opacity: 0 }}
              animate={{ opacity: 1 }}
              exit={{ opacity: 0 }}
              transition={TRANSITION_FAST}
              className="fixed inset-0 bg-black/60"
              onClick={() => setMobileOpen(false)}
            />
            <motion.aside
              initial={{ x: '-100%' }}
              animate={{ x: 0 }}
              exit={{ x: '-100%' }}
              transition={{ duration: 0.25, ease: EASE_SMOOTH }}
              className="relative z-10 h-full w-64 max-w-[80vw]"
            >
              <AdminSidebarContent isMobile onNavigate={() => setMobileOpen(false)} />
            </motion.aside>
          </div>
        )}
      </AnimatePresence>

      <motion.aside
        initial={false}
        animate={{ width: collapsed ? 68 : 252 }}
        transition={{ duration: 0.25, ease: EASE_SMOOTH }}
        className="hidden lg:block lg:shrink-0 lg:sticky lg:top-0 lg:h-screen"
      >
        <AdminSidebarContent
          collapsed={collapsed}
          onToggleCollapse={() => setCollapsed((prev) => !prev)}
        />
      </motion.aside>

      <div className="flex-1 min-w-0 flex flex-col">
        <div
          className="hidden lg:flex h-14 items-center justify-between gap-3 border-b px-8"
          style={{
            backgroundColor: 'var(--bg-app)',
            borderColor: 'var(--border-subtle)',
          }}
        >
          <div className="flex items-center gap-2 text-xs" style={{ color: 'var(--text-muted)' }}>
            <span>Platform Admin</span>
            <span>·</span>
            <span>{appUser?.email || user?.email}</span>
          </div>
          <div className="flex items-center gap-2.5">
            <ThemeToggle />
            <button
              type="button"
              onClick={handleLogout}
              className="mj-btn-secondary inline-flex items-center gap-1.5 rounded-lg px-2.5 py-1.5 text-xs font-medium cursor-pointer"
            >
              <LogOut className="h-3.5 w-3.5" />
              <span>Sign out</span>
            </button>
          </div>
        </div>

        <main className="flex-1 min-w-0">
          <div className="mx-auto max-w-6xl px-4 py-6 sm:px-6 lg:px-8">
            <AnimatePresence mode="wait">
              <PageTransition key={location.pathname}>
                <Outlet />
              </PageTransition>
            </AnimatePresence>
          </div>
        </main>
      </div>
    </div>
  )
}
