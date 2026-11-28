import { useState } from "react";
import { api, session, AGE_BRACKETS, REGIONS, OCCUPATIONS } from "../api.js";
import { ErrorBox } from "../components.jsx";

function Select({ name, label, options, value, onChange }) {
  return (
    <label>
      {label}
      <select value={value} onChange={(e) => onChange(name, e.target.value)}>
        <option value="">Prefer not to say</option>
        {Object.entries(options).map(([k, v]) => (
          <option key={k} value={k}>
            {v}
          </option>
        ))}
      </select>
    </label>
  );
}

export default function Login({ onLogin }) {
  const [mode, setMode] = useState("login");
  const [form, setForm] = useState({ email: "", password: "", display_name: "", age_bracket: "", region: "", occupation: "", household_size: "" });
  const [error, setError] = useState(null);
  const [busy, setBusy] = useState(false);
  const set = (k, v) => setForm((f) => ({ ...f, [k]: v }));

  async function submit(e) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const body =
        mode === "login"
          ? { email: form.email, password: form.password }
          : Object.fromEntries(Object.entries(form).filter(([, v]) => v !== ""));
      const res = await api(`/auth/${mode === "login" ? "login" : "register"}`, { method: "POST", body });
      session.save(res.access_token, res.user);
      onLogin(res.user);
    } catch (err) {
      setError(err);
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="auth-page">
      <div className="auth-intro">
        <div className="brand big">
          <span className="logo">$</span> Budget Copilot
        </div>
        <p>
          Track income and spending, see what's coming, and get help from an AI copilot that rebalances your budget
          when life happens — with comparisons to households like yours from U.S. government data.
        </p>
      </div>
      <form className="card auth-card" onSubmit={submit}>
        <div className="tabs">
          <button type="button" className={mode === "login" ? "active" : ""} onClick={() => setMode("login")}>
            Sign in
          </button>
          <button type="button" className={mode === "register" ? "active" : ""} onClick={() => setMode("register")}>
            Create account
          </button>
        </div>
        <label>
          Email
          <input type="email" required value={form.email} onChange={(e) => set("email", e.target.value)} autoComplete="email" />
        </label>
        <label>
          Password
          <input
            type="password"
            required
            minLength={mode === "register" ? 8 : undefined}
            value={form.password}
            onChange={(e) => set("password", e.target.value)}
            autoComplete={mode === "login" ? "current-password" : "new-password"}
          />
        </label>
        {mode === "register" && (
          <>
            <label>
              Name (optional)
              <input value={form.display_name} onChange={(e) => set("display_name", e.target.value)} />
            </label>
            <p className="muted small">Used only to compare your spending with similar households:</p>
            <Select name="age_bracket" label="Age" options={AGE_BRACKETS} value={form.age_bracket} onChange={set} />
            <Select name="region" label="Region" options={REGIONS} value={form.region} onChange={set} />
            <Select name="occupation" label="Occupation" options={OCCUPATIONS} value={form.occupation} onChange={set} />
            <label>
              People in your household
              <input type="number" min="1" max="12" value={form.household_size} onChange={(e) => set("household_size", e.target.value)} />
            </label>
          </>
        )}
        <ErrorBox error={error} />
        <button className="primary" disabled={busy}>
          {busy ? "Please wait…" : mode === "login" ? "Sign in" : "Create account"}
        </button>
      </form>
    </div>
  );
}
