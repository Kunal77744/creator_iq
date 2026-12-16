// Login page with email/password form and one-click seeded demo account buttons.
import { useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import AuthLayout from "../components/AuthLayout.jsx";
import { useAuth } from "../AuthContext.jsx";
import { errorMessage } from "../api";

const DEMO_ACCOUNTS = [
  { role: "Creator", email: "creator@creatoriq.com" },
  { role: "Agency", email: "agency@creatoriq.com" },
  { role: "Marketing", email: "marketing@creatoriq.com" },
  { role: "Admin", email: "admin@creatoriq.com" },
];

export default function Login() {
  const { login } = useAuth();
  const navigate = useNavigate();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  async function doLogin(eVal, pVal) {
    setError("");
    setBusy(true);
    try {
      await login(eVal, pVal);
      navigate("/dashboard");
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  }

  async function onSubmit(e) {
    e.preventDefault();
    await doLogin(email.trim(), password);
  }

  return (
    <AuthLayout>
      <h1>Welcome back</h1>
      <p className="sub">Log in to see how your content is performing.</p>

      <form onSubmit={onSubmit} noValidate>
        <label>
          Email
          <input
            type="email"
            value={email}
            onChange={(e) => setEmail(e.target.value)}
            placeholder="you@example.com"
            autoComplete="email"
            required
          />
        </label>
        <label>
          Password
          <input
            type="password"
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            placeholder="Your password"
            autoComplete="current-password"
            required
          />
        </label>

        {error && <div className="error" role="alert">{error}</div>}

        <button className="btn" disabled={busy || !email || !password}>
          {busy ? "Logging in..." : "Log in"}
        </button>
      </form>

      <div className="demo-box">
        <div className="demo-head">
          <span className="badge-demo">Seeded Demo Accounts</span>
          <small>One-click try without signing up</small>
        </div>
        <div className="demo-grid">
          {DEMO_ACCOUNTS.map((acc) => (
            <button
              key={acc.role}
              type="button"
              className="demo-btn"
              disabled={busy}
              onClick={() => doLogin(acc.email, "Demo@1234")}
            >
              Try demo as {acc.role}
            </button>
          ))}
        </div>
      </div>

      <p className="switch">
        New to CreatorIQ? <Link to="/register">Create an account</Link>
      </p>
    </AuthLayout>
  );
}
