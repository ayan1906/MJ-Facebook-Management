import { BrowserRouter, Navigate, Route, Routes } from 'react-router-dom'
import AuthSplitShell from '../components/AuthSplitShell'
import {
  ProtectedRoute,
  PublicOnlyRoute,
  RoleHomeRedirect,
  SuperAdminRoute,
} from '../components/RouteGuards'
import AdminLayout from '../layouts/AdminLayout'
import AppLayout from '../layouts/AppLayout'
import AiKnowledgePage from '../pages/AiKnowledgePage'
import AiSettingsPage from '../pages/AiSettingsPage'
import AnalyticsReportsPage from '../pages/AnalyticsReportsPage'
import AudienceCustomersPage from '../pages/AudienceCustomersPage'
import AutomationRulesPage from '../pages/AutomationRulesPage'
import BillingPage from '../pages/BillingPage'
import CommentsPage from '../pages/CommentsPage'
import ContentCalendarPage from '../pages/ContentCalendarPage'
import CreatePostPage from '../pages/CreatePostPage'
import DashboardPage from '../pages/DashboardPage'
import DraftsPage from '../pages/DraftsPage'
import FacebookPagesPage from '../pages/FacebookPagesPage'
import MediaLibraryPage from '../pages/MediaLibraryPage'
import MessengerInboxPage from '../pages/MessengerInboxPage'
import ProfilePage from '../pages/ProfilePage'
import ReplyLogsPage from '../pages/ReplyLogsPage'
import ReplySettingsPage from '../pages/ReplySettingsPage'
import ScheduledPostsPage from '../pages/ScheduledPostsPage'
import SettingsPage from '../pages/SettingsPage'
import TasksAssignmentsPage from '../pages/TasksAssignmentsPage'
import TeamInviteAcceptPage from '../pages/TeamInviteAcceptPage'
import TeamMembersPage from '../pages/TeamMembersPage'
import AdminActivityLogsPage from '../pages/admin/AdminActivityLogsPage'
import AdminAnalyticsPage from '../pages/admin/AdminAnalyticsPage'
import AdminAnnouncementsPage from '../pages/admin/AdminAnnouncementsPage'
import AdminAutomationsPage from '../pages/admin/AdminAutomationsPage'
import AdminBillingPage from '../pages/admin/AdminBillingPage'
import AdminBusinessOverviewPage from '../pages/admin/AdminBusinessOverviewPage'
import AdminComplimentaryPlansPage from '../pages/admin/AdminComplimentaryPlansPage'
import AdminDashboardPage from '../pages/admin/AdminDashboardPage'
import AdminPagesPage from '../pages/admin/AdminPagesPage'
import AdminSettingsPage from '../pages/admin/AdminSettingsPage'
import AdminSystemPage from '../pages/admin/AdminSystemPage'
import AdminUsersPage from '../pages/admin/AdminUsersPage'
import AdminWorkspacesPage from '../pages/admin/AdminWorkspacesPage'
import AuthCallbackPage from '../pages/auth/AuthCallbackPage'
import ResetPasswordPage from '../pages/auth/ResetPasswordPage'
import DataDeletionPage from '../pages/legal/DataDeletionPage'
import PrivacyPolicyPage from '../pages/legal/PrivacyPolicyPage'
import TermsOfServicePage from '../pages/legal/TermsOfServicePage'

export default function AppRoutes() {
  return (
    <BrowserRouter>
      <Routes>
        <Route path="/" element={<RoleHomeRedirect />} />
        <Route path="/privacy-policy" element={<PrivacyPolicyPage />} />
        <Route path="/terms" element={<TermsOfServicePage />} />
        <Route path="/data-deletion" element={<DataDeletionPage />} />

        <Route element={<PublicOnlyRoute />}>
          <Route element={<AuthSplitShell />}>
            <Route path="/login" element={null} />
            <Route path="/register" element={null} />
            <Route path="/forgot-password" element={null} />
          </Route>
        </Route>

        <Route path="/reset-password" element={<ResetPasswordPage />} />
        <Route path="/auth/callback" element={<AuthCallbackPage />} />
        <Route path="/team/accept-invite" element={<TeamInviteAcceptPage />} />

        {/* Customer Admin Dashboard Routes (all 20 SaaS pages + legacy redirects) */}
        <Route element={<ProtectedRoute />}>
          <Route element={<AppLayout />}>
            <Route path="/dashboard" element={<DashboardPage />} />
            <Route path="/messenger" element={<MessengerInboxPage />} />
            <Route path="/comments" element={<CommentsPage />} />
            <Route
              path="/dm-logs"
              element={
                <ReplyLogsPage
                  key="dm-logs"
                  fixedPlatform="messenger"
                  pageTitle="DM Logs"
                  pageSubtitle="Real-time log showing which customer received each Messenger DM."
                />
              }
            />
            <Route
              path="/comment-logs"
              element={
                <ReplyLogsPage
                  key="comment-logs"
                  fixedPlatform="comment"
                  pageTitle="Comment Logs"
                  pageSubtitle="Real-time log showing which customer received each Facebook comment reply."
                />
              }
            />
            <Route path="/content-calendar" element={<ContentCalendarPage />} />
            <Route path="/create-post" element={<CreatePostPage />} />
            <Route path="/scheduled-posts" element={<ScheduledPostsPage />} />
            <Route path="/drafts" element={<DraftsPage />} />
            <Route path="/media-library" element={<MediaLibraryPage />} />
            <Route path="/ai-settings" element={<AiSettingsPage />} />
            <Route path="/knowledge-base" element={<AiKnowledgePage />} />
            <Route path="/automation-rules" element={<AutomationRulesPage />} />
            <Route path="/facebook-pages" element={<FacebookPagesPage />} />
            <Route path="/customers" element={<AudienceCustomersPage />} />
            <Route path="/analytics" element={<AnalyticsReportsPage />} />
            <Route path="/reply-settings" element={<ReplySettingsPage />} />
            <Route path="/reply-history" element={<ReplyLogsPage />} />
            <Route path="/team-members" element={<TeamMembersPage />} />
            <Route path="/tasks" element={<TasksAssignmentsPage />} />
            <Route path="/general-settings" element={<SettingsPage />} />
            <Route path="/billing" element={<BillingPage />} />
            <Route path="/profile" element={<ProfilePage />} />

            {/* Legacy aliases (preserve OAuth redirect /pages?oauth=... and old bookmarks) */}
            <Route path="/pages" element={<FacebookPagesPage />} />
            <Route path="/inbox" element={<Navigate to="/messenger" replace />} />
            <Route path="/knowledge" element={<Navigate to="/knowledge-base" replace />} />
            <Route path="/reply-logs" element={<Navigate to="/reply-history" replace />} />
            <Route path="/settings" element={<Navigate to="/general-settings" replace />} />
          </Route>
        </Route>

        {/* Super Admin Dashboard Routes */}
        <Route element={<SuperAdminRoute />}>
          <Route path="/admin" element={<AdminLayout />}>
            <Route index element={<AdminDashboardPage />} />
            <Route path="business-overview" element={<AdminBusinessOverviewPage />} />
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
            <Route path="complimentary-plans" element={<AdminComplimentaryPlansPage />} />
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
