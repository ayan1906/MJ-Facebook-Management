import { BrowserRouter, Navigate, Route, Routes } from 'react-router-dom'
import {
  ProtectedRoute,
  PublicOnlyRoute,
  RoleHomeRedirect,
  SuperAdminRoute,
} from '../components/RouteGuards'
import AdminLayout from '../layouts/AdminLayout'
import AppLayout from '../layouts/AppLayout'
import AiKnowledgePage from '../pages/AiKnowledgePage'
import CommentsPage from '../pages/CommentsPage'
import DashboardPage from '../pages/DashboardPage'
import FacebookPagesPage from '../pages/FacebookPagesPage'
import MessengerInboxPage from '../pages/MessengerInboxPage'
import ProfilePage from '../pages/ProfilePage'
import ReplyLogsPage from '../pages/ReplyLogsPage'
import ReplySettingsPage from '../pages/ReplySettingsPage'
import SettingsPage from '../pages/SettingsPage'
import AdminActivityLogsPage from '../pages/admin/AdminActivityLogsPage'
import AdminAnalyticsPage from '../pages/admin/AdminAnalyticsPage'
import AdminAnnouncementsPage from '../pages/admin/AdminAnnouncementsPage'
import AdminAutomationsPage from '../pages/admin/AdminAutomationsPage'
import AdminBillingPage from '../pages/admin/AdminBillingPage'
import AdminDashboardPage from '../pages/admin/AdminDashboardPage'
import AdminPagesPage from '../pages/admin/AdminPagesPage'
import AdminSettingsPage from '../pages/admin/AdminSettingsPage'
import AdminSystemPage from '../pages/admin/AdminSystemPage'
import AdminUsersPage from '../pages/admin/AdminUsersPage'
import AdminWorkspacesPage from '../pages/admin/AdminWorkspacesPage'
import ForgotPasswordPage from '../pages/auth/ForgotPasswordPage'
import LoginPage from '../pages/auth/LoginPage'
import RegisterPage from '../pages/auth/RegisterPage'
import ResetPasswordPage from '../pages/auth/ResetPasswordPage'
import DataDeletionPage from '../pages/legal/DataDeletionPage'
import PrivacyPolicyPage from '../pages/legal/PrivacyPolicyPage'

export default function AppRoutes() {
  return (
    <BrowserRouter>
      <Routes>
        <Route path="/" element={<RoleHomeRedirect />} />
        <Route path="/privacy-policy" element={<PrivacyPolicyPage />} />
        <Route path="/data-deletion" element={<DataDeletionPage />} />

        <Route element={<PublicOnlyRoute />}>
          <Route path="/login" element={<LoginPage />} />
          <Route path="/register" element={<RegisterPage />} />
          <Route path="/forgot-password" element={<ForgotPasswordPage />} />
        </Route>

        <Route path="/reset-password" element={<ResetPasswordPage />} />

        {/* Customer Admin Dashboard Routes */}
        <Route element={<ProtectedRoute />}>
          <Route element={<AppLayout />}>
            <Route path="/dashboard" element={<DashboardPage />} />
            <Route path="/comments" element={<CommentsPage />} />
            <Route path="/inbox" element={<MessengerInboxPage />} />
            <Route path="/pages" element={<FacebookPagesPage />} />
            <Route path="/knowledge" element={<AiKnowledgePage />} />
            <Route path="/reply-settings" element={<ReplySettingsPage />} />
            <Route path="/reply-logs" element={<ReplyLogsPage />} />
            <Route path="/settings" element={<SettingsPage />} />
            <Route path="/profile" element={<ProfilePage />} />
          </Route>
        </Route>

        {/* Super Admin Dashboard Routes */}
        <Route element={<SuperAdminRoute />}>
          <Route path="/admin" element={<AdminLayout />}>
            <Route index element={<AdminDashboardPage />} />
            <Route path="users" element={<AdminUsersPage key="users-all" initialStatus="all" title="All Users" />} />
            <Route path="users/active" element={<AdminUsersPage key="users-active" initialStatus="active" title="Active Users" />} />
            <Route path="users/suspended" element={<AdminUsersPage key="users-suspended" initialStatus="suspended" title="Suspended Users" />} />
            <Route path="workspaces" element={<AdminWorkspacesPage />} />
            <Route path="pages" element={<AdminPagesPage />} />
            <Route path="automations" element={<AdminAutomationsPage mode="all" title="All Automations" />} />
            <Route path="automations/monitoring" element={<AdminAutomationsPage mode="monitoring" title="Automation Monitoring" />} />
            <Route path="automations/failed" element={<AdminAutomationsPage mode="failed" title="Failed Automations" />} />
            <Route path="analytics" element={<AdminAnalyticsPage key="an-platform" initialTab="platform" title="Platform Analytics" />} />
            <Route path="analytics/messages" element={<AdminAnalyticsPage key="an-msg" initialTab="messages" title="Message Analytics" />} />
            <Route path="analytics/comments" element={<AdminAnalyticsPage key="an-cmt" initialTab="comments" title="Comment Analytics" />} />
            <Route path="analytics/usage" element={<AdminAnalyticsPage key="an-use" initialTab="usage" title="Usage Reports" />} />
            <Route path="plans" element={<AdminBillingPage key="bill-plans" initialTab="plans" title="Subscription Plans" />} />
            <Route path="subscriptions" element={<AdminBillingPage key="bill-subs" initialTab="subscriptions" title="Customer Subscriptions" />} />
            <Route path="payments" element={<AdminBillingPage key="bill-pay" initialTab="payments" title="Payment History" />} />
            <Route path="system" element={<AdminSystemPage title="System Health" />} />
            <Route path="api-monitoring" element={<AdminSystemPage title="API Monitoring" />} />
            <Route path="activity-logs" element={<AdminActivityLogsPage />} />
            <Route path="announcements" element={<AdminAnnouncementsPage />} />
            <Route path="settings" element={<AdminSettingsPage />} />
          </Route>
        </Route>

        <Route path="*" element={<Navigate to="/" replace />} />
      </Routes>
    </BrowserRouter>
  )
}
