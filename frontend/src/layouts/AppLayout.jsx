import { useEffect, useState } from 'react'
import { Link, NavLink, Outlet, useLocation, useNavigate } from 'react-router-dom'
import { useQuery } from '@tanstack/react-query'
import { AnimatePresence, motion } from 'motion/react'
import {
  BarChart3,
  Bell,
  BookOpen,
  CalendarDays,
  CalendarClock,
  CheckSquare,
  CreditCard,
  FileEdit,
  FileText,
  Image,
  Inbox,
  LayoutDashboard,
  LogOut,
  Menu,
  MessageCircle,
  MessageSquare,
  MessagesSquare,
  PanelLeftClose,
  PanelLeftOpen,
  PenSquare,
  Settings,
  Share2,
  Sliders,
  Sparkles,
  User as UserIcon,
  Users,
  UsersRound,
  X,
  Zap,
} from 'lucide-react'
import MjLogo from '../components/MjLogo'
import PageTransition from '../components/PageTransition'
import ThemeToggle from '../components/ThemeToggle'
import Tooltip from '../components/Tooltip'
import { STALE_TIME } from '../lib/queryClient'
import { automationApi } from '../services/automationApi'
import { useAuth } from '../hooks/useAuth'
import { EASE_SMOOTH, TRANSITION_FAST, modalContentVariants } from '../utils/motion'

const SIDEBAR_STORAGE_KEY = 'mj-sidebar-collapsed'
const APP_VERSION = 'v0.1.0'

const NAV_GROUPS = [
  {
    label: 'OVERVIEW',
    items: [{ to: '/dashboard', label: 'Dashboard', icon: LayoutDashboard, end: true }],
  },
  {
    label: 'INBOX & ENGAGEMENT',
    items: [
      { to: '/messenger', label: 'Messenger Inbox', icon: Inbox },
      { to: '/comments', label: 'Comment Manager', icon: MessageSquare },
      { to: '/dm-logs', label: 'DM Logs', icon: MessageCircle },
      { to: '/comment-logs', label: 'Comment Logs', icon: MessagesSquare },
    ],
  },
  {
    label: 'PUBLISHING',
    items: [
      { to: '/content-calendar', label: 'Content Calendar', icon: CalendarDays },
      { to: '/create-post', label: 'Create Post', icon: PenSquare },
      { to: '/scheduled-posts', label: 'Scheduled Posts', icon: CalendarClock },
      { to: '/drafts', label: 'Drafts', icon: FileEdit },
      { to: '/media-library', label: 'Media Library', icon: Image },
    ],
  },
  {
    label: 'AUTOMATION',
    items: [
      { to: '/ai-settings', label: 'AI Settings', icon: Sparkles },
      { to: '/knowledge-base', label: 'AI Knowledge Base', icon: BookOpen },
      { to: '/automation-rules', label: 'Automation Rules', icon: Zap },
    ],
  },
  {
    label: 'PAGE MANAGEMENT',
    items: [
      { to: '/facebook-pages', label: 'Facebook Pages', icon: Share2 },
      { to: '/customers', label: 'Audience & Customers', icon: Users },
      { to: '/analytics', label: 'Analytics & Reports', icon: BarChart3 },
    ],
  },
  {
    label: 'MANAGEMENT',
    items: [
      { to: '/reply-settings', label: 'Reply Settings', icon: Sliders },
      { to: '/reply-history', label: 'Reply History', icon: FileText },
      { to: '/team-members', label: 'Team Members', icon: UsersRound },
      { to: '/tasks', label: 'Tasks & Assignments', icon: CheckSquare },
    ],
  },
  {
    label: 'PREFERENCES',
    items: [
      { to: '/general-settings', label: 'General Settings', icon: Settings },
      { to: '/billing', label: 'Subscription & Billing', icon: CreditCard },
    ],
  },
]

function MjWordmark({ collapsed = false }) {
  return (
    <div className="flex items-center gap-2.5 min-w-0">
      <MjLogo size={32} />
      {!collapsed && (
        <span
          className="truncate text-sm font-semibold tracking-tight"
          style={{ color: 'var(--text-primary)' }}
        >
          MJ
        </span>
      )}
    </div>
  )
}

function NotificationBell() {
  const { user } = useAuth()
  const [open, setOpen] = useState(false)

  const alertsQuery = useQuery({
    queryKey: ['customer', user?.id, 'alerts'],
    queryFn: ({ signal }) => automationApi.getAlerts({ signal }),
    enabled: Boolean(user?.id),
    staleTime: STALE_TIME.REALTIME,
    refetchInterval: 30_000,
    refetchIntervalInBackground: false,
  })

  const alerts = alertsQuery.data || {}
  const failedComments = Number(alerts.failed_comments || 0)
  const failedMessages = Number(alerts.failed_messages || 0)
  const reauthPages = Number(alerts.reauth_pages || 0)
  const unreadMessages = Number(alerts.unread_messages || 0)
  const totalAlerts = Number(alerts.total_alerts || 0)
  const hasIndicator = totalAlerts > 0 || unreadMessages > 0

  return (
    <div className="relative">
      <motion.button
        type="button"
        whileTap={{ scale: 0.96 }}
        onClick={() => setOpen((prev) => !prev)}
        aria-label="Notifications"
        title="Notifications"
        className="mj-btn-secondary relative flex h-8 w-8 items-center justify-center rounded-lg cursor-pointer"
      >
        <Bell className="h-3.5 w-3.5" />
        {hasIndicator && (
          <span
            className="absolute right-1.5 top-1.5 h-1.5 w-1.5 rounded-full"
            style={{ backgroundColor: 'var(--text-primary)' }}
          />
        )}
      </motion.button>

      <AnimatePresence>
        {open && (
          <>
            <div className="fixed inset-0 z-30" onClick={() => setOpen(false)} />
            <motion.div
              variants={modalContentVariants}
              initial="initial"
              animate="animate"
              exit="exit"
              className="mj-surface absolute right-0 z-40 mt-2 w-72 rounded-xl p-3"
              style={{ boxShadow: 'var(--shadow-elevated)' }}
            >
              <div
                className="flex items-center justify-between border-b pb-2"
                style={{ borderColor: 'var(--border-subtle)' }}
              >
                <span className="text-xs font-semibold" style={{ color: 'var(--text-primary)' }}>
                  Notifications
                </span>
                <span className="text-[11px]" style={{ color: 'var(--text-muted)' }}>
                  {alertsQuery.isLoading ? 'Loading...' : `${totalAlerts} alerts`}
                </span>
              </div>

              <div className="mt-2 space-y-1.5">
                {reauthPages > 0 && (
                  <Link
                    to="/facebook-pages"
                    onClick={() => setOpen(false)}
                    className="block rounded-lg p-2 text-xs transition-colors hover:opacity-85"
                    style={{ backgroundColor: 'var(--bg-subtle)' }}
                  >
                    <p className="font-medium" style={{ color: 'var(--text-primary)' }}>
                      {reauthPages} {reauthPages === 1 ? 'Page needs' : 'Pages need'} attention
                    </p>
                    <p className="mt-0.5 text-[11px]" style={{ color: 'var(--text-muted)' }}>
                      Reconnect or check permissions
                    </p>
                  </Link>
                )}

                {failedComments > 0 && (
                  <Link
                    to="/comments?status=failed"
                    onClick={() => setOpen(false)}
                    className="block rounded-lg p-2 text-xs transition-colors hover:opacity-85"
                    style={{ backgroundColor: 'var(--bg-subtle)' }}
                  >
                    <p className="font-medium" style={{ color: 'var(--text-primary)' }}>
                      {failedComments} failed comment {failedComments === 1 ? 'reply' : 'replies'}
                    </p>
                    <p className="mt-0.5 text-[11px]" style={{ color: 'var(--text-muted)' }}>
                      Review in Comment Manager
                    </p>
                  </Link>
                )}

                {failedMessages > 0 && (
                  <Link
                    to="/messenger"
                    onClick={() => setOpen(false)}
                    className="block rounded-lg p-2 text-xs transition-colors hover:opacity-85"
                    style={{ backgroundColor: 'var(--bg-subtle)' }}
                  >
                    <p className="font-medium" style={{ color: 'var(--text-primary)' }}>
                      {failedMessages} failed Messenger{' '}
                      {failedMessages === 1 ? 'reply' : 'replies'}
                    </p>
                    <p className="mt-0.5 text-[11px]" style={{ color: 'var(--text-muted)' }}>
                      Open Messenger Inbox
                    </p>
                  </Link>
                )}

                {unreadMessages > 0 && (
                  <Link
                    to="/messenger"
                    onClick={() => setOpen(false)}
                    className="block rounded-lg p-2 text-xs transition-colors hover:opacity-85"
                    style={{ backgroundColor: 'var(--bg-subtle)' }}
                  >
                    <p className="font-medium" style={{ color: 'var(--text-primary)' }}>
                      {unreadMessages} unread Messenger{' '}
                      {unreadMessages === 1 ? 'message' : 'messages'}
                    </p>
                    <p className="mt-0.5 text-[11px]" style={{ color: 'var(--text-muted)' }}>
                      Open Messenger Inbox
                    </p>
                  </Link>
                )}

                {!alertsQuery.isLoading && !alertsQuery.isError && !hasIndicator && (
                  <p className="py-3 text-center text-xs" style={{ color: 'var(--text-muted)' }}>
                    No new notifications.
                  </p>
                )}

                {alertsQuery.isError && (
                  <p className="py-3 text-center text-xs" style={{ color: 'var(--text-muted)' }}>
                    Unable to load alerts.
                  </p>
                )}
              </div>
            </motion.div>
          </>
        )}
      </AnimatePresence>
    </div>
  )
}

function SidebarContent({ collapsed = false, onToggleCollapse, onNavigate, isMobile = false }) {
  return (
    <div
      className="flex h-full flex-col border-r"
      style={{
        backgroundColor: 'var(--bg-sidebar)',
        borderColor: 'var(--border-subtle)',
      }}
    >
      {/* Sidebar Header */}
      <div
        className={`flex h-14 items-center border-b px-3 ${
          collapsed ? 'justify-center' : 'justify-between'
        }`}
        style={{ borderColor: 'var(--border-subtle)' }}
      >
        {!collapsed && <MjWordmark collapsed={false} />}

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

      {/* Navigation */}
      <nav className="flex-1 overflow-y-auto overflow-x-hidden px-2.5 py-4 space-y-5">
        {NAV_GROUPS.map((group) => (
          <div key={group.label}>
            {!collapsed && (
              <p
                className="px-2.5 pb-1.5 text-[10px] font-semibold uppercase tracking-widest"
                style={{ color: 'var(--text-muted)' }}
              >
                {group.label}
              </p>
            )}
            <ul className="space-y-1">
              {group.items.map(({ to, label, icon: Icon, end }) => (
                <li key={to} className="flex justify-center">
                  <Tooltip label={label} enabled={collapsed && !isMobile}>
                    <NavLink
                      to={to}
                      end={end}
                      onClick={onNavigate}
                      className={`group relative flex items-center rounded-lg text-[13px] font-medium transition-colors ${
                        collapsed ? 'h-9 w-9 justify-center' : 'w-full gap-2.5 px-2.5 py-2'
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

      {/* Minimal Bottom Section */}
      <div className="border-t p-3" style={{ borderColor: 'var(--border-subtle)' }}>
        {collapsed ? (
          <Tooltip label={`MJ ${APP_VERSION}`} enabled>
            <div className="mx-auto flex items-center justify-center">
              <MjLogo size={32} />
            </div>
          </Tooltip>
        ) : (
          <div className="flex items-center justify-between px-1">
            <div className="flex items-center gap-2">
              <MjLogo size={24} className="rounded" />
              <span className="text-xs font-medium" style={{ color: 'var(--text-secondary)' }}>
                MJ Platform
              </span>
            </div>
            <span className="text-[11px]" style={{ color: 'var(--text-muted)' }}>
              {APP_VERSION}
            </span>
          </div>
        )}
      </div>
    </div>
  )
}

export default function AppLayout() {
  const location = useLocation()
  const navigate = useNavigate()
  const { user, appUser, logout } = useAuth()
  const [mobileOpen, setMobileOpen] = useState(false)

  async function handleLogout() {
    await logout()
    navigate('/login', { replace: true })
  }
  const [collapsed, setCollapsed] = useState(() => {
    try {
      return localStorage.getItem(SIDEBAR_STORAGE_KEY) === 'true'
    } catch {
      return false
    }
  })

  useEffect(() => {
    try {
      localStorage.setItem(SIDEBAR_STORAGE_KEY, String(collapsed))
    } catch {
      // Ignore storage errors
    }
  }, [collapsed])

  return (
    <div
      className="min-h-screen flex flex-col lg:flex-row"
      style={{ backgroundColor: 'var(--bg-app)', color: 'var(--text-primary)' }}
    >
      {/* Mobile Header */}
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
            aria-label="Open navigation menu"
            className="mj-btn-secondary rounded-lg p-1.5 cursor-pointer"
          >
            <Menu className="h-4 w-4" />
          </button>
          <MjWordmark collapsed={false} />
        </div>
        <div className="flex items-center gap-2">
          <NotificationBell />
          <ThemeToggle compact />
          <Link
            to="/profile"
            aria-label="My Profile"
            title="My Profile"
            className="mj-btn-secondary flex h-8 w-8 items-center justify-center rounded-lg overflow-hidden cursor-pointer"
          >
            {appUser?.avatar_url ? (
              <img
                src={appUser.avatar_url}
                alt="Profile"
                className="h-full w-full object-cover"
              />
            ) : (
              <UserIcon className="h-3.5 w-3.5" />
            )}
          </Link>
          <button
            type="button"
            onClick={handleLogout}
            aria-label="Sign out"
            title="Sign out"
            className="mj-btn-secondary rounded-lg p-1.5 cursor-pointer"
          >
            <LogOut className="h-3.5 w-3.5" />
          </button>
        </div>
      </header>

      {/* Mobile Slide-In Drawer */}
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
              <SidebarContent isMobile onNavigate={() => setMobileOpen(false)} />
            </motion.aside>
          </div>
        )}
      </AnimatePresence>

      {/* Desktop Collapsible Sidebar */}
      <motion.aside
        initial={false}
        animate={{ width: collapsed ? 68 : 240 }}
        transition={{ duration: 0.25, ease: EASE_SMOOTH }}
        className="hidden lg:block lg:shrink-0 lg:sticky lg:top-0 lg:h-screen"
      >
        <SidebarContent
          collapsed={collapsed}
          onToggleCollapse={() => setCollapsed((prev) => !prev)}
        />
      </motion.aside>

      {/* Main Content */}
      <div className="flex-1 min-w-0 flex flex-col">
        {/* Desktop Top Utility Bar */}
        <div
          className="hidden lg:flex h-14 items-center justify-between gap-2.5 border-b px-8"
          style={{
            backgroundColor: 'var(--bg-app)',
            borderColor: 'var(--border-subtle)',
          }}
        >
          <div className="text-xs" style={{ color: 'var(--text-muted)' }}>
            {appUser?.email || user?.email || ''}
          </div>
          <div className="flex items-center gap-2.5">
            <NotificationBell />
            <ThemeToggle />
            <Link
              to="/profile"
              aria-label="My Profile"
              title="My Profile"
              className="mj-btn-secondary flex h-8 w-8 items-center justify-center rounded-lg overflow-hidden cursor-pointer"
            >
              {appUser?.avatar_url ? (
                <img
                  src={appUser.avatar_url}
                  alt="Profile"
                  className="h-full w-full object-cover"
                />
              ) : (
                <UserIcon className="h-3.5 w-3.5" />
              )}
            </Link>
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
