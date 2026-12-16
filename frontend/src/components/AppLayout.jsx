// Authenticated application shell combining responsive Sidebar, Topbar, main content, and AIDrawer.
import { useEffect, useState } from "react";
import { useAuth } from "../AuthContext.jsx";
import Sidebar from "../dashboard/Sidebar.jsx";
import Topbar from "../dashboard/Topbar.jsx";
import AIDrawer from "./AIDrawer.jsx";
import "../dashboard/dashboard.css";

export default function AppLayout({ children }) {
  const { user, logout } = useAuth();
  const [aiOpen, setAiOpen] = useState(false);
  const [mobileNavOpen, setMobileNavOpen] = useState(false);

  useEffect(() => {
    const onKey = (e) => {
      if (e.key === "Escape") {
        setMobileNavOpen(false);
        setAiOpen(false);
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  return (
    <div className="dash">
      <Sidebar role={user.role} mobileOpen={mobileNavOpen} onClose={() => setMobileNavOpen(false)} />
      <div className="dash-main">
        <Topbar
          user={user}
          onLogout={logout}
          onOpenAI={() => setAiOpen(true)}
          onOpenMenu={() => setMobileNavOpen(true)}
        />
        <main className="dash-body">{children}</main>
      </div>
      <AIDrawer open={aiOpen} onClose={() => setAiOpen(false)} />
    </div>
  );
}
