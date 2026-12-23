// Admin Governance page: Campaign/Post moderation, Audit Log viewer, and Platform/AI Health diagnostics.
import { useEffect, useState } from "react";
import api, { errorMessage } from "../api";
import AppLayout from "../components/AppLayout.jsx";

export default function AdminGovernancePage() {
  const [health, setHealth] = useState(null);
  const [campaigns, setCampaigns] = useState([]);
  const [logs, setLogs] = useState([]);
  const [loading, setLoading] = useState(true);
  const [err, setErr] = useState("");
  const [notice, setNotice] = useState("");

  async function loadAll() {
    setLoading(true);
    setErr("");
    try {
      const [hRes, cRes, lRes] = await Promise.all([
        api.get("/api/v1/admin/health"),
        api.get("/api/v1/admin/campaigns"),
        api.get("/api/v1/admin/audit-logs?limit=30"),
      ]);
      setHealth(hRes.data);
      setCampaigns(cRes.data || []);
      setLogs(lRes.data || []);
    } catch (e) {
      setErr(errorMessage(e));
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    loadAll();
  }, []);

  async function moderateCampaign(campaignId, moderation_status) {
    setErr("");
    setNotice("");
    try {
      await api.patch(`/api/v1/admin/campaigns/${campaignId}/moderate`, { moderation_status });
      setNotice(`Campaign #${campaignId} marked ${moderation_status}.`);
      await loadAll();
    } catch (e) {
      setErr(errorMessage(e));
    }
  }

  return (
    <AppLayout>
    <div className="dash-page">
      <div className="dash-head">
        <div>
          <h1>Governance, Moderation & Health</h1>
          <p className="sub">Monitor AI/RAG health, moderate campaigns, and inspect the immutable audit trail.</p>
        </div>
        <button type="button" className="btn-outline" onClick={loadAll}>Refresh</button>
      </div>

      {err && <div className="error" role="alert">{err}</div>}
      {notice && <div className="ok" role="status">{notice}</div>}

      {loading ? (
        <div className="card" style={{ display: "grid", gap: 10 }}>
          <div className="skeleton" style={{ width: "45%" }} />
          <div className="skeleton" style={{ width: "90%" }} />
        </div>
      ) : (
        <>
          {health && (
            <section className="kpis">
              <div className="card kpi">
                <div className="kpi-label">Gemini Key</div>
                <div className="kpi-main"><strong>{health.ai_health?.key_configured ? "Configured" : "Fallback"}</strong></div>
                <p className="kpi-sub">{health.ai_health?.model_resolved}</p>
              </div>
              <div className="card kpi">
                <div className="kpi-label">Embedding Model</div>
                <div className="kpi-main"><strong>{health.ai_health?.embedding_model}</strong></div>
                <p className="kpi-sub">{health.ai_health?.index_size ?? 0} chunks indexed</p>
              </div>
              <div className="card kpi">
                <div className="kpi-label">Unverified Marketing</div>
                <div className="kpi-main"><strong>{health.counts?.unverified_marketing ?? 0}</strong></div>
                <p className="kpi-sub">Verify in User Management</p>
              </div>
              <div className="card kpi">
                <div className="kpi-label">Failed Index Jobs</div>
                <div className="kpi-main"><strong>{health.failed_index_jobs?.length ?? 0}</strong></div>
                <p className="kpi-sub">{health.ai_health?.last_error ? health.ai_health.last_error.slice(0, 40) : "No recent errors"}</p>
              </div>
            </section>
          )}

          <section className="card">
            <h2>Campaign Moderation</h2>
            {campaigns.length === 0 ? (
              <p className="muted">No campaigns on the platform yet.</p>
            ) : (
              <div className="table-wrap">
                <table>
                  <thead>
                    <tr><th>ID</th><th>Title</th><th>Status</th><th>Moderation</th><th>Action</th></tr>
                  </thead>
                  <tbody>
                    {campaigns.map((c) => (
                      <tr key={c.campaign_id}>
                        <td>#{c.campaign_id}</td>
                        <td><strong>{c.title}</strong></td>
                        <td>{c.status}</td>
                        <td><span className="role-tag">{c.moderation_status}</span></td>
                        <td>
                          <select
                            className="sel"
                            aria-label={`Moderate campaign ${c.title}`}
                            value={c.moderation_status}
                            onChange={(e) => moderateCampaign(c.campaign_id, e.target.value)}
                          >
                            <option value="approved">Approved</option>
                            <option value="flagged">Flagged</option>
                            <option value="removed">Removed</option>
                          </select>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </section>

          <section className="card">
            <h2>Audit Log</h2>
            {logs.length === 0 ? (
              <p className="muted">No audit events recorded yet.</p>
            ) : (
              <div className="table-wrap">
                <table>
                  <thead>
                    <tr><th>Time</th><th>Actor</th><th>Action</th><th>Target</th></tr>
                  </thead>
                  <tbody>
                    {logs.map((l) => (
                      <tr key={l.log_id}>
                        <td><small>{l.created_at ? new Date(l.created_at).toLocaleString() : "—"}</small></td>
                        <td>{l.actor_role || "system"} #{l.actor_user_id || "—"}</td>
                        <td><code>{l.action}</code></td>
                        <td>{l.target_type} #{l.target_id || "—"}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </section>
        </>
      )}
    </div>
    </AppLayout>
  );
}
