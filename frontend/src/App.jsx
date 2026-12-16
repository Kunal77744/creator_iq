// Root application router defining public, protected, and role-restricted routes.
import { Navigate, Route, Routes } from "react-router-dom";
import { useAuth } from "./AuthContext.jsx";
import { DateRangeProvider } from "./dashboard/DateRangeContext.jsx";
import Login from "./pages/Login.jsx";
import Register from "./pages/Register.jsx";
import Dashboard from "./pages/Dashboard.jsx";
import Profile from "./pages/Profile.jsx";
import Settings from "./pages/Settings.jsx";
import AdminUsers from "./pages/AdminUsers.jsx";
import AdminGovernancePage from "./pages/AdminGovernancePage.jsx";
import AgencyRosterPage from "./pages/AgencyRosterPage.jsx";
import CampaignsPage from "./pages/CampaignsPage.jsx";
import InvitationsPage from "./pages/InvitationsPage.jsx";
import SocialAccounts from "./pages/SocialAccounts.jsx";
import ContentAnalytics from "./pages/ContentAnalytics.jsx";
import AudiencePage from "./pages/AudiencePage.jsx";
import RevenuePage from "./pages/RevenuePage.jsx";
import ReportsPage from "./pages/ReportsPage.jsx";
import NotificationsPage from "./pages/NotificationsPage.jsx";
import AICopilot from "./pages/AICopilot.jsx";

function Protected({ roles, children }) {
  const { user, loading } = useAuth();
  if (loading) return <div style={{ padding: 24 }}><div className="skeleton" style={{ width: 220 }} /></div>;
  if (!user) return <Navigate to="/login" replace />;
  if (roles && !roles.includes(user.role)) return <Navigate to="/dashboard" replace />;
  return children;
}

function GuestOnly({ children }) {
  const { user, loading } = useAuth();
  if (loading) return <div style={{ padding: 24 }}><div className="skeleton" style={{ width: 220 }} /></div>;
  return user ? <Navigate to="/dashboard" replace /> : children;
}

export default function App() {
  return (
    <DateRangeProvider>
      <Routes>
        <Route path="/login" element={<GuestOnly><Login /></GuestOnly>} />
        <Route path="/register" element={<GuestOnly><Register /></GuestOnly>} />

        <Route path="/dashboard" element={<Protected><Dashboard /></Protected>} />
        <Route path="/profile" element={<Protected><Profile /></Protected>} />
        <Route path="/settings" element={<Protected><Settings /></Protected>} />

        <Route path="/admin/users" element={<Protected roles={["admin"]}><AdminUsers /></Protected>} />
        <Route path="/admin/governance" element={<Protected roles={["admin"]}><AdminGovernancePage /></Protected>} />

        <Route path="/agency/roster" element={<Protected roles={["agency"]}><AgencyRosterPage /></Protected>} />
        <Route path="/campaigns" element={<Protected roles={["marketing_team", "agency", "admin"]}><CampaignsPage /></Protected>} />
        <Route path="/invitations" element={<Protected roles={["creator"]}><InvitationsPage /></Protected>} />

        <Route path="/social-accounts" element={<Protected><SocialAccounts /></Protected>} />
        <Route path="/content" element={<Protected><ContentAnalytics /></Protected>} />
        <Route path="/analytics" element={<Protected><ContentAnalytics /></Protected>} />
        <Route path="/audience" element={<Protected><AudiencePage /></Protected>} />
        <Route path="/revenue" element={<Protected><RevenuePage /></Protected>} />
        <Route path="/reports" element={<Protected><ReportsPage /></Protected>} />
        <Route path="/notifications" element={<Protected><NotificationsPage /></Protected>} />
        <Route path="/ai-copilot" element={<Protected><AICopilot /></Protected>} />

        <Route path="*" element={<Navigate to="/dashboard" replace />} />
      </Routes>
    </DateRangeProvider>
  );
}
