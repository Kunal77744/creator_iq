// Agency Roster & Consent Requests page: send link requests to creators and manage accepted roster.
import { useEffect, useState } from "react";
import api, { errorMessage } from "../api";
import AppLayout from "../components/AppLayout.jsx";

export default function AgencyRosterPage() {
  const [requests, setRequests] = useState([]);
  const [creatorId, setCreatorId] = useState("");
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  const [notice, setNotice] = useState("");

  async function loadRequests() {
    setLoading(true);
    setErr("");
    try {
      const res = await api.get("/api/v1/agencies/me/creator-requests");
      setRequests(res.data || []);
    } catch (e) {
      setErr(errorMessage(e));
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    loadRequests();
  }, []);

  async function sendRequest(e) {
    e.preventDefault();
    setBusy(true);
    setErr("");
    setNotice("");
    try {
      await api.post("/api/v1/agencies/me/creators", { creator_id: Number(creatorId) });
      setCreatorId("");
      setNotice("Link request sent. The creator must accept before analytics & campaigns become visible.");
      await loadRequests();
    } catch (e2) {
      setErr(errorMessage(e2));
    } finally {
      setBusy(false);
    }
  }

  async function removeLink(cid) {
    setBusy(true);
    setErr("");
    try {
      await api.delete(`/api/v1/agencies/me/creators/${cid}`);
      setNotice("Link removed.");
      await loadRequests();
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
          <h1>Creator Roster & Link Requests</h1>
          <p className="sub">Send consent-based link requests to creators. Only accepted creators appear in your overview.</p>
        </div>
      </div>

      <form className="card" onSubmit={sendRequest} style={{ display: "flex", gap: 10, flexWrap: "wrap", alignItems: "center" }}>
        <input
          type="number"
          min="1"
          placeholder="Creator ID (e.g. 1)"
          aria-label="Creator ID"
          value={creatorId}
          onChange={(e) => setCreatorId(e.target.value)}
          required
        />
        <button type="submit" className="btn-ai" disabled={busy}>
          {busy ? "Sending..." : "Send Link Request"}
        </button>
      </form>

      {err && <div className="error" role="alert">{err}</div>}
      {notice && <div className="ok" role="status">{notice}</div>}

      {loading ? (
        <div className="card" style={{ display: "grid", gap: 10 }}>
          <div className="skeleton" style={{ width: "50%" }} />
          <div className="skeleton" style={{ width: "80%" }} />
        </div>
      ) : requests.length === 0 ? (
        <div className="card">
          <h3>No roster requests yet</h3>
          <p className="muted">Enter a Creator ID above to request permission to manage their analytics and campaigns.</p>
        </div>
      ) : (
        <div className="card table-wrap">
          <table>
            <thead>
              <tr><th>Creator</th><th>Status</th><th>Visibility Scopes</th><th>Action</th></tr>
            </thead>
            <tbody>
              {requests.map((r) => (
                <tr key={r.creator_id}>
                  <td><strong>{r.creator_name}</strong> <small className="muted">(#{r.creator_id})</small></td>
                  <td><span className={r.status === "accepted" ? "badge-verified" : "badge-pending"}>{r.status}</span></td>
                  <td>{(r.visibility_scopes || []).join(", ")}</td>
                  <td>
                    <button type="button" className="btn-outline" disabled={busy} onClick={() => removeLink(r.creator_id)}>
                      Remove
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
    </AppLayout>
  );
}
