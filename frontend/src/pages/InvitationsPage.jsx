// Creator Invitations & Agency Consent Inbox: accept/decline campaign invites, link posts, and approve/revoke agency link requests.
import { useEffect, useState } from "react";
import api, { errorMessage } from "../api";
import AppLayout from "../components/AppLayout.jsx";

export default function InvitationsPage() {
  const [invites, setInvites] = useState([]);
  const [agencyRequests, setAgencyRequests] = useState([]);
  const [posts, setPosts] = useState([]);
  const [selectedPostByCampaign, setSelectedPostByCampaign] = useState({});
  const [loading, setLoading] = useState(true);
  const [err, setErr] = useState("");
  const [notice, setNotice] = useState("");
  const [busy, setBusy] = useState(false);

  async function loadAll() {
    setLoading(true);
    setErr("");
    try {
      const [invRes, agRes, postRes] = await Promise.all([
        api.get("/api/v1/campaigns/invites/me"),
        api.get("/api/v1/creators/me/agency-requests"),
        api.get("/api/v1/analytics/posts").catch(() => ({ data: [] })),
      ]);
      setInvites(invRes.data || []);
      setAgencyRequests(agRes.data || []);
      setPosts(postRes.data || []);
    } catch (e) {
      setErr(errorMessage(e));
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    loadAll();
  }, []);

  async function respondInvite(inviteId, action) {
    setBusy(true);
    setErr("");
    setNotice("");
    try {
      await api.post(`/api/v1/campaigns/invites/${inviteId}/respond`, { action });
      setNotice(`Campaign invite ${action}ed.`);
      await loadAll();
    } catch (e) {
      setErr(errorMessage(e));
    } finally {
      setBusy(false);
    }
  }

  async function linkPost(campaignId) {
    const postId = selectedPostByCampaign[campaignId] || posts[0]?.post_id;
    if (!postId) return setErr("Sync a YouTube or Instagram post first before linking.");
    setBusy(true);
    setErr("");
    setNotice("");
    try {
      await api.post(`/api/v1/campaigns/${campaignId}/posts`, { post_id: Number(postId) });
      setNotice("Post linked to campaign! Campaign performance updated.");
      await loadAll();
    } catch (e) {
      setErr(errorMessage(e));
    } finally {
      setBusy(false);
    }
  }

  async function respondAgency(agencyId, action) {
    setBusy(true);
    setErr("");
    setNotice("");
    try {
      await api.post(`/api/v1/creators/me/agency-requests/${agencyId}/respond`, {
        action,
        visibility_scopes: ["analytics", "campaigns", "revenue"],
      });
      setNotice(`Agency request ${action}ed.`);
      await loadAll();
    } catch (e) {
      setErr(errorMessage(e));
    } finally {
      setBusy(false);
    }
  }

  return (
    <AppLayout>
    <div className="dash-page">
      <div className="dash-head">
        <div>
          <h1>Invitations & Agency Requests</h1>
          <p className="sub">Review brand campaign invites, link published posts, and control which agencies can view your data.</p>
        </div>
      </div>

      {err && <div className="error" role="alert">{err}</div>}
      {notice && <div className="ok" role="status">{notice}</div>}

      {loading ? (
        <div className="card" style={{ display: "grid", gap: 10 }}>
          <div className="skeleton" style={{ width: "40%" }} />
          <div className="skeleton" style={{ width: "85%" }} />
        </div>
      ) : (
        <>
          <section className="card">
            <h2>Campaign Invitations</h2>
            {invites.length === 0 ? (
              <p className="muted">No campaign invitations yet. Verified marketing teams can invite you directly.</p>
            ) : (
              <div className="table-wrap">
                <table>
                  <thead>
                    <tr>
                      <th>Campaign</th>
                      <th>Rate (INR)</th>
                      <th>Status</th>
                      <th>Actions</th>
                      <th>Link Published Post</th>
                    </tr>
                  </thead>
                  <tbody>
                    {invites.map((inv) => (
                      <tr key={inv.invite_id}>
                        <td>
                          <strong>{inv.campaign_title}</strong>
                          <div><small className="muted">{inv.campaign_brief?.slice(0, 80)}</small></div>
                        </td>
                        <td>₹{Number(inv.agreed_rate_inr || 0).toLocaleString()}</td>
                        <td><span className="role-tag">{inv.status}</span></td>
                        <td>
                          {inv.status === "pending" ? (
                            <div style={{ display: "flex", gap: 6, flexWrap: "wrap" }}>
                              <button type="button" className="btn-ai" disabled={busy} onClick={() => respondInvite(inv.invite_id, "accept")}>Accept</button>
                              <button type="button" className="btn-outline" disabled={busy} onClick={() => respondInvite(inv.invite_id, "decline")}>Decline</button>
                            </div>
                          ) : (
                            <span>—</span>
                          )}
                        </td>
                        <td>
                          {inv.status === "accepted" || inv.status === "completed" ? (
                            <div style={{ display: "flex", gap: 6, flexWrap: "wrap", alignItems: "center" }}>
                              <select
                                className="sel"
                                aria-label={`Select post for ${inv.campaign_title}`}
                                value={selectedPostByCampaign[inv.campaign_id] || posts[0]?.post_id || ""}
                                onChange={(e) => setSelectedPostByCampaign({ ...selectedPostByCampaign, [inv.campaign_id]: e.target.value })}
                              >
                                {posts.length === 0 && <option value="">No synced posts</option>}
                                {posts.map((p) => (
                                  <option key={p.post_id} value={p.post_id}>{(p.caption || `Post #${p.post_id}`).slice(0, 36)}</option>
                                ))}
                              </select>
                              <button type="button" className="btn-outline" disabled={busy || posts.length === 0} onClick={() => linkPost(inv.campaign_id)}>
                                Link Post
                              </button>
                            </div>
                          ) : (
                            <small className="muted">Accept invite first</small>
                          )}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </section>

          <section className="card">
            <h2>Agency Link Requests</h2>
            {agencyRequests.length === 0 ? (
              <p className="muted">No agency link requests.</p>
            ) : (
              <div className="table-wrap">
                <table>
                  <thead>
                    <tr><th>Agency</th><th>Status</th><th>Visibility Scopes</th><th>Action</th></tr>
                  </thead>
                  <tbody>
                    {agencyRequests.map((req) => (
                      <tr key={req.agency_id}>
                        <td><strong>{req.agency_name}</strong></td>
                        <td><span className="role-tag">{req.status}</span></td>
                        <td>{(req.visibility_scopes || []).join(", ")}</td>
                        <td>
                          {req.status === "requested" ? (
                            <div style={{ display: "flex", gap: 6, flexWrap: "wrap" }}>
                              <button type="button" className="btn-ai" disabled={busy} onClick={() => respondAgency(req.agency_id, "accept")}>Accept</button>
                              <button type="button" className="btn-outline" disabled={busy} onClick={() => respondAgency(req.agency_id, "decline")}>Decline</button>
                            </div>
                          ) : req.status === "accepted" ? (
                            <button type="button" className="btn-outline" disabled={busy} onClick={() => respondAgency(req.agency_id, "revoke")}>Revoke</button>
                          ) : (
                            <span>—</span>
                          )}
                        </td>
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
