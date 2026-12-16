// Admin User Management page: lists all users and allows admins to change roles or toggle account status.
import { useEffect, useState } from "react";
import { useAuth } from "../AuthContext.jsx";
import AppLayout from "../components/AppLayout.jsx";
import api, { errorMessage } from "../api";

// Available user roles that an administrator can assign
const ROLES = [
  { value: "creator", label: "Creator" },
  { value: "agency", label: "Agency" },
  { value: "marketing_team", label: "Marketing Team" },
  { value: "admin", label: "Administrator" },
];

// AdminUsers page component for viewing and managing platform user accounts
export default function AdminUsers() {
  const { user: me } = useAuth();
  const [users, setUsers] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [busyId, setBusyId] = useState(null);

  // Load all user accounts on initial mount
  useEffect(() => {
    api.get("/api/v1/admin/users")
      .then((r) => setUsers(r.data))
      .catch((e) => setError(errorMessage(e)))
      .finally(() => setLoading(false));
  }, []);

  // Send partial user update (role or active status) and sync local state
  async function update(id, changes) {
    setError("");
    setBusyId(id);
    try {
      const res = await api.patch(`/api/v1/admin/users/${id}`, changes);
      setUsers((list) => list.map((u) => (u.user_id === id ? res.data : u)));
    } catch (e) {
      setError(errorMessage(e));
    } finally {
      setBusyId(null);
    }
  }

  return (
    <AppLayout>
      {/* Page header */}
      <div className="hello">
        <div>
          <h1>User Management</h1>
          <p className="muted">Assign roles and enable or disable accounts. Marketing Team and Administrator roles can only be given here.</p>
        </div>
      </div>

      {error && <div className="error" role="alert">{error}</div>}

      {/* Users table card */}
      <article className="card">
        {loading ? (
          <div style={{ display: "grid", gap: 10 }}>
            <div className="skeleton" style={{ width: "40%" }} />
            <div className="skeleton" style={{ width: "90%" }} />
          </div>
        ) : (
          <div className="table-wrap">
            <table className="users-table">
              <thead>
                <tr><th>Name</th><th>Email</th><th>Role</th><th>Verified</th><th>Status</th><th>Joined</th></tr>
              </thead>
              <tbody>
                {users.map((u) => {
                  const self = u.user_id === me.user_id;
                  return (
                    <tr key={u.user_id}>
                      <td><strong>{u.name}</strong>{self && <span className="you">You</span>}</td>
                      <td className="muted">{u.email}</td>
                      <td>
                        <select
                          className="sel"
                          value={u.role}
                          disabled={self || busyId === u.user_id}
                          aria-label={`Role for ${u.name}`}
                          onChange={(e) => update(u.user_id, { role: e.target.value })}
                        >
                          {ROLES.map((r) => <option key={r.value} value={r.value}>{r.label}</option>)}
                        </select>
                      </td>
                      <td>
                        <button
                          className={"status " + (u.is_verified !== false ? "on" : "off")}
                          disabled={self || busyId === u.user_id}
                          onClick={() => update(u.user_id, { is_verified: !(u.is_verified !== false) })}
                          aria-label={`${u.is_verified !== false ? "Unverify" : "Verify"} ${u.name}`}
                        >
                          {u.is_verified !== false ? "Verified" : "Pending"}
                        </button>
                      </td>
                      <td>
                        <button
                          className={"status " + (u.is_active ? "on" : "off")}
                          disabled={self || busyId === u.user_id}
                          onClick={() => update(u.user_id, { is_active: !u.is_active })}
                          aria-label={`${u.is_active ? "Disable" : "Enable"} ${u.name}`}
                        >
                          {u.is_active ? "Active" : "Disabled"}
                        </button>
                      </td>
                      <td className="muted">{new Date(u.created_at).toLocaleDateString()}</td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </article>
    </AppLayout>
  );
}
