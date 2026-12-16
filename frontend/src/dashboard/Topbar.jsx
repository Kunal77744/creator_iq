// Global top navigation bar with mobile menu button, quick jump, date-range selector, AI trigger, and logout.
import { useState } from "react";
import { useNavigate } from "react-router-dom";
import { Icon } from "./Icons";
import { useDateRange } from "./DateRangeContext";
import { NAV_BY_ROLE } from "./data";

export default function Topbar({ user, onLogout, onOpenAI, onOpenMenu }) {
  const navigate = useNavigate();
  const { days, setDays } = useDateRange();
  const [search, setSearch] = useState("");
  const initials = user.name.split(" ").map((s) => s[0]).slice(0, 2).join("").toUpperCase();

  const handleSearchSubmit = (e) => {
    e.preventDefault();
    const q = search.trim().toLowerCase();
    if (!q) return;
    const navItems = NAV_BY_ROLE[user.role] || NAV_BY_ROLE.creator;
    const match = navItems.find((item) => item.label.toLowerCase().includes(q));
    if (match) {
      navigate(match.to);
      setSearch("");
    }
  };

  return (
    <header className="tb">
      <div className="tb-left">
        <button
          type="button"
          className="icon-btn tb-menu-btn"
          onClick={onOpenMenu}
          aria-label="Open navigation menu"
        >
          ☰
        </button>

        <form className="tb-search" onSubmit={handleSearchSubmit}>
          <Icon name="search" />
          <input
            type="search"
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            placeholder="Jump to page (e.g. Campaigns, Revenue)..."
            aria-label="Jump to page"
          />
        </form>
      </div>

      <div className="tb-right">
        <label className="tb-range">
          <Icon name="calendar" />
          <select aria-label="Date range" value={days} onChange={(e) => setDays(Number(e.target.value))}>
            <option value="7">Last 7 Days</option>
            <option value="30">Last 30 Days</option>
            <option value="90">Last 90 Days</option>
          </select>
        </label>

        {onOpenAI && (
          <button type="button" className="btn-ai" onClick={onOpenAI}>
            Ask AI
          </button>
        )}

        <button type="button" className="icon-btn" aria-label="Notifications" onClick={() => navigate("/notifications")}>
          <Icon name="bell" />
        </button>

        <div className="tb-user">
          <span className="avatar">{initials}</span>
          <span className="tb-name">
            <strong>{user.name}</strong>
            <small>{user.role_label}</small>
          </span>
        </div>

        <button type="button" className="icon-btn" onClick={onLogout} aria-label="Log out" title="Log out">
          <Icon name="logout" />
        </button>
      </div>
    </header>
  );
}
