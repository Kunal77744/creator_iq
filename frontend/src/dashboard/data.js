// Dashboard color palettes and role-based sidebar navigation definitions.

export const PLATFORM_COLORS = { YouTube: "#ef4444", Instagram: "#d946a8", LinkedIn: "#2563eb" };
export const AUDIENCE_SHADES = ["#5b3fd6", "#7c63ee", "#a396f5", "#c8bff9", "#e2dcfc"];

const N = (label, icon, to) => ({ label, icon, to });

export const NAV_BY_ROLE = {
  creator: [
    N("Dashboard", "dash", "/dashboard"),
    N("AI Copilot", "crown", "/ai-copilot"),
    N("Invitations", "campaign", "/invitations"),
    N("Social Accounts", "link", "/social-accounts"),
    N("Content & Analytics", "content", "/content"),
    N("Audience", "audience", "/audience"),
    N("Revenue", "revenue", "/revenue"),
    N("Reports", "reports", "/reports"),
    N("Notifications", "bell", "/notifications"),
    N("My Profile", "user", "/profile"),
    N("Settings", "settings", "/settings"),
  ],
  agency: [
    N("Dashboard", "dash", "/dashboard"),
    N("AI Copilot", "crown", "/ai-copilot"),
    N("Roster & Requests", "audience", "/agency/roster"),
    N("Campaigns", "campaign", "/campaigns"),
    N("Reports", "reports", "/reports"),
    N("Notifications", "bell", "/notifications"),
    N("Agency Profile", "user", "/profile"),
    N("Settings", "settings", "/settings"),
  ],
  marketing_team: [
    N("Dashboard", "dash", "/dashboard"),
    N("AI Copilot", "crown", "/ai-copilot"),
    N("Campaigns", "campaign", "/campaigns"),
    N("Analytics", "analytics", "/analytics"),
    N("Reports", "reports", "/reports"),
    N("Notifications", "bell", "/notifications"),
    N("Settings", "settings", "/settings"),
  ],
  admin: [
    N("Dashboard", "dash", "/dashboard"),
    N("AI Copilot", "crown", "/ai-copilot"),
    N("User Management", "shield", "/admin/users"),
    N("Governance & Health", "moderation", "/admin/governance"),
    N("Notifications", "bell", "/notifications"),
    N("Settings", "settings", "/settings"),
  ],
};
