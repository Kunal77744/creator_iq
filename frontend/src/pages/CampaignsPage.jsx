// Campaigns page: Marketing Team creates/manages campaigns, invites creators, and settles payouts; Agency views accepted creators' campaigns.
import { useEffect, useState } from "react";
import api, { errorMessage } from "../api";
import { useAuth } from "../AuthContext.jsx";
import AppLayout from "../components/AppLayout.jsx";

export default function CampaignsPage() {
  const { user } = useAuth();
  const isMarketing = user?.role === "marketing_team";
  const [campaigns, setCampaigns] = useState([]);
  const [selected, setSelected] = useState(null);
  const [loading, setLoading] = useState(true);
  const [err, setErr] = useState("");
  const [notice, setNotice] = useState("");

  // Create campaign form
  const [showCreate, setShowCreate] = useState(false);
  const [form, setForm] = useState({ title: "", brief: "", budget_inr: "50000", deliverables: "1 dedicated YouTube video", platforms: "YouTube" });
  const [busy, setBusy] = useState(false);

  // Invite & payout forms inside selected campaign
  const [inviteCreatorId, setInviteCreatorId] = useState("");
  const [inviteRate, setInviteRate] = useState("25000");
  const [payoutCreatorId, setPayoutCreatorId] = useState("");
  const [payoutAmount, setPayoutAmount] = useState("25000");

  async function loadCampaigns() {
    setLoading(true);
    setErr("");
    try {
      const res = await api.get("/api/v1/campaigns");
      setCampaigns(res.data || []);
    } catch (e) {
      setErr(errorMessage(e));
    } finally {
      setLoading(false);
    }
  }

  async function openDetail(campaignId) {
    setErr("");
    try {
      const res = await api.get(`/api/v1/campaigns/${campaignId}`);
      setSelected(res.data);
    } catch (e) {
      setErr(errorMessage(e));
    }
  }

  useEffect(() => {
    loadCampaigns();
  }, []);

  async function handleCreate(e) {
    e.preventDefault();
    setBusy(true);
    setErr("");
    setNotice("");
    try {
      await api.post("/api/v1/campaigns", {
        title: form.title.trim(),
        brief: form.brief.trim(),
        budget_inr: Number(form.budget_inr) || 0,
        deliverables: form.deliverables.trim(),
        platforms: form.platforms.split(",").map((p) => p.trim()).filter(Boolean),
      });
      setForm({ title: "", brief: "", budget_inr: "50000", deliverables: "1 dedicated YouTube video", platforms: "YouTube" });
      setShowCreate(false);
      setNotice("Campaign created.");
      await loadCampaigns();
    } catch (e2) {
      setErr(errorMessage(e2));
    } finally {
      setBusy(false);
    }
  }

  async function handleInvite(e) {
    e.preventDefault();
    if (!selected) return;
    setBusy(true);
    setErr("");
    setNotice("");
    try {
      await api.post(`/api/v1/campaigns/${selected.campaign_id}/invites`, {
        creator_id: Number(inviteCreatorId),
        agreed_rate_inr: Number(inviteRate) || 0,
      });
      setInviteCreatorId("");
      setNotice("Invitation sent to creator.");
      await openDetail(selected.campaign_id);
      await loadCampaigns();
    } catch (e2) {
      setErr(errorMessage(e2));
    } finally {
      setBusy(false);
    }
  }

  async function handleCreatePayout(e) {
    e.preventDefault();
    if (!selected) return;
    setBusy(true);
    setErr("");
    try {
      await api.post(`/api/v1/campaigns/${selected.campaign_id}/payouts`, {
        creator_id: Number(payoutCreatorId),
        amount_inr: Number(payoutAmount),
      });
      setPayoutCreatorId("");
      setNotice("Payout created.");
      await openDetail(selected.campaign_id);
    } catch (e2) {
      setErr(errorMessage(e2));
    } finally {
      setBusy(false);
    }
  }

  async function handleMarkPaid(payoutId) {
    if (!selected) return;
    setBusy(true);
    setErr("");
    try {
      await api.post(`/api/v1/campaigns/${selected.campaign_id}/payouts/${payoutId}/mark-paid`);
      setNotice("Payout marked paid and RevenueEntry created for the creator.");
      await openDetail(selected.campaign_id);
      await loadCampaigns();
    } catch (e2) {
      setErr(errorMessage(e2));
    } finally {
      setBusy(false);
    }
  }

  return (
    <AppLayout>
    <div className="dash-page">
      <div className="dash-head">
        <div>
          <h1>Campaigns</h1>
          <p className="sub">
            {isMarketing
              ? "Create brand campaigns, invite verified creators, and track real post performance & payouts."
              : "View active campaigns and payouts for creators who accepted your agency link."}
          </p>
        </div>
        {isMarketing && (
          <button type="button" className="btn-ai" onClick={() => setShowCreate((s) => !s)}>
            {showCreate ? "Cancel" : "+ New Campaign"}
          </button>
        )}
      </div>

      {isMarketing && user?.is_verified === false && (
        <div className="card" style={{ borderColor: "#f59e0b", background: "#fffbeb" }}>
          <strong>Pending Admin Verification:</strong> You can create and browse campaigns, but an admin must verify your account before you can send creator invitations.
        </div>
      )}

      {err && <div className="error" role="alert">{err}</div>}
      {notice && <div className="ok" role="status">{notice}</div>}

      {showCreate && isMarketing && (
        <form className="card form-card" onSubmit={handleCreate}>
          <h2>Create Campaign</h2>
          <div style={{ display: "grid", gap: 12, marginTop: 12 }}>
            <label>
              Title
              <input value={form.title} onChange={(e) => setForm({ ...form, title: e.target.value })} placeholder="Q4 Product Launch" required />
            </label>
            <label>
              Brief
              <textarea rows={3} value={form.brief} onChange={(e) => setForm({ ...form, brief: e.target.value })} placeholder="Campaign goals, messaging, and CTA..." required />
            </label>
            <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(160px, 1fr))", gap: 12 }}>
              <label>
                Budget (INR)
                <input type="number" min="0" value={form.budget_inr} onChange={(e) => setForm({ ...form, budget_inr: e.target.value })} required />
              </label>
              <label>
                Platforms (comma-separated)
                <input value={form.platforms} onChange={(e) => setForm({ ...form, platforms: e.target.value })} />
              </label>
            </div>
            <label>
              Deliverables
              <input value={form.deliverables} onChange={(e) => setForm({ ...form, deliverables: e.target.value })} />
            </label>
            <button type="submit" className="btn" disabled={busy}>
              {busy ? "Creating..." : "Create Campaign"}
            </button>
          </div>
        </form>
      )}

      {loading ? (
        <div className="card" style={{ display: "grid", gap: 10 }}>
          <div className="skeleton" style={{ width: "45%" }} />
          <div className="skeleton" style={{ width: "90%" }} />
          <div className="skeleton" style={{ width: "70%" }} />
        </div>
      ) : campaigns.length === 0 ? (
        <div className="card">
          <h3>No campaigns yet</h3>
          <p className="muted">
            {isMarketing
              ? "Click '+ New Campaign' above to launch your first creator collaboration."
              : "Campaigns appear here once your accepted creators receive campaign invitations."}
          </p>
        </div>
      ) : (
        <div className="card table-wrap">
          <table>
            <thead>
              <tr>
                <th>Title</th>
                <th>Status</th>
                <th>Budget</th>
                <th>Invites</th>
                <th>Linked Posts</th>
                <th>Total Views</th>
                <th>Paid Out</th>
                <th>Action</th>
              </tr>
            </thead>
            <tbody>
              {campaigns.map((c) => (
                <tr key={c.campaign_id}>
                  <td><strong>{c.title}</strong></td>
                  <td><span className="role-tag">{c.status}</span></td>
                  <td>₹{Number(c.budget_inr || 0).toLocaleString()}</td>
                  <td>{c.accepted_count}/{c.invites_count}</td>
                  <td>{c.performance?.linked_posts ?? 0}</td>
                  <td>{(c.performance?.total_views ?? 0).toLocaleString()}</td>
                  <td>₹{(c.payouts_summary?.total_paid_inr ?? 0).toLocaleString()}</td>
                  <td>
                    <button type="button" className="btn-outline" onClick={() => openDetail(c.campaign_id)}>
                      Manage
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {selected && (
        <div className="card" style={{ display: "grid", gap: 16 }}>
          <div className="card-head">
            <div>
              <h2>{selected.title}</h2>
              <p className="muted" style={{ margin: "4px 0 0" }}>{selected.brief}</p>
            </div>
            <button type="button" className="btn-outline" onClick={() => setSelected(null)}>Close</button>
          </div>

          <div className="kpis">
            <div className="card kpi">
              <div className="kpi-label">Linked Posts</div>
              <div className="kpi-main"><strong>{selected.performance?.linked_posts ?? 0}</strong></div>
            </div>
            <div className="card kpi">
              <div className="kpi-label">Computed Views</div>
              <div className="kpi-main"><strong>{(selected.performance?.total_views ?? 0).toLocaleString()}</strong></div>
            </div>
            <div className="card kpi">
              <div className="kpi-label">Avg Engagement</div>
              <div className="kpi-main"><strong>{selected.performance?.avg_engagement_rate ?? 0}%</strong></div>
            </div>
            <div className="card kpi">
              <div className="kpi-label">Paid Payouts</div>
              <div className="kpi-main"><strong>₹{(selected.payouts_summary?.total_paid_inr ?? 0).toLocaleString()}</strong></div>
            </div>
          </div>

          {isMarketing && (
            <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(260px, 1fr))", gap: 16 }}>
              <form onSubmit={handleInvite} style={{ display: "grid", gap: 8 }}>
                <h3>Invite Creator</h3>
                <input
                  type="number"
                  min="1"
                  placeholder="Creator ID (e.g. 1)"
                  aria-label="Creator ID to invite"
                  value={inviteCreatorId}
                  onChange={(e) => setInviteCreatorId(e.target.value)}
                  required
                />
                <input
                  type="number"
                  min="0"
                  placeholder="Agreed Rate (INR)"
                  aria-label="Agreed Rate in INR"
                  value={inviteRate}
                  onChange={(e) => setInviteRate(e.target.value)}
                  required
                />
                <button type="submit" className="btn" disabled={busy || user?.is_verified === false}>
                  Send Invite
                </button>
              </form>

              <form onSubmit={handleCreatePayout} style={{ display: "grid", gap: 8 }}>
                <h3>Create Payout</h3>
                <input
                  type="number"
                  min="1"
                  placeholder="Accepted Creator ID"
                  aria-label="Accepted Creator ID for payout"
                  value={payoutCreatorId}
                  onChange={(e) => setPayoutCreatorId(e.target.value)}
                  required
                />
                <input
                  type="number"
                  min="1"
                  placeholder="Amount (INR)"
                  aria-label="Payout Amount in INR"
                  value={payoutAmount}
                  onChange={(e) => setPayoutAmount(e.target.value)}
                  required
                />
                <button type="submit" className="btn-outline" disabled={busy}>
                  Add Pending Payout
                </button>
              </form>
            </div>
          )}

          {selected.payouts && selected.payouts.length > 0 && (
            <>
              <h3>Payouts</h3>
              <div className="table-wrap">
                <table>
                <thead>
                  <tr><th>Creator ID</th><th>Amount</th><th>Status</th><th>Action</th></tr>
                </thead>
                <tbody>
                  {selected.payouts.map((p) => (
                    <tr key={p.payout_id}>
                      <td>#{p.creator_id}</td>
                      <td>₹{Number(p.amount_inr).toLocaleString()}</td>
                      <td><span className={p.status === "paid" ? "badge-verified" : "badge-pending"}>{p.status}</span></td>
                      <td>
                        {isMarketing && p.status !== "paid" ? (
                          <button type="button" className="btn-ai" disabled={busy} onClick={() => handleMarkPaid(p.payout_id)}>
                            Mark Paid
                          </button>
                        ) : (
                          <span>{p.revenue_entry_id ? `Revenue #${p.revenue_entry_id}` : "—"}</span>
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
              </div>
            </>
          )}
        </div>
      )}
    </div>
    </AppLayout>
  );
}
