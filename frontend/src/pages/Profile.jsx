import { useState } from "react";
import { api, session, AGE_BRACKETS, OCCUPATIONS, REGIONS } from "../api.js";
import { Card, ErrorBox } from "../components.jsx";

export default function Profile({ user, onUserChange }) {
  const [form, setForm] = useState({
    display_name: user.display_name || "",
    age_bracket: user.age_bracket || "",
    region: user.region || "",
    occupation: user.occupation || "",
    household_size: user.household_size ?? "",
  });
  const [state, setState] = useState(null);

  async function save(e) {
    e.preventDefault();
    try {
      const body = Object.fromEntries(Object.entries(form).map(([k, v]) => [k, v === "" ? null : v]));
      const updated = await api("/auth/me", { method: "PATCH", body });
      session.save(session.token, updated);
      onUserChange(updated);
      setState({ ok: true });
    } catch (err) {
      setState({ error: err });
    }
  }

  const select = (name, title, options) => (
    <label>
      {title}
      <select value={form[name]} onChange={(e) => setForm((f) => ({ ...f, [name]: e.target.value }))}>
        <option value="">Prefer not to say</option>
        {Object.entries(options).map(([k, v]) => (
          <option key={k} value={k}>
            {v}
          </option>
        ))}
      </select>
    </label>
  );

  return (
    <div className="page narrow">
      <h1>Profile</h1>
      <Card>
        <form className="stack" onSubmit={save}>
          <label>
            Email
            <input value={user.email} disabled />
          </label>
          <label>
            Name
            <input value={form.display_name} onChange={(e) => setForm((f) => ({ ...f, display_name: e.target.value }))} />
          </label>
          {select("age_bracket", "Age", AGE_BRACKETS)}
          {select("region", "Region", REGIONS)}
          {select("occupation", "Occupation", OCCUPATIONS)}
          <label>
            People in your household
            <input
              type="number"
              min="1"
              max="12"
              value={form.household_size}
              onChange={(e) => setForm((f) => ({ ...f, household_size: e.target.value }))}
            />
          </label>
          <p className="muted small">These fields are only used to pick and size-adjust comparison groups from public BLS data.</p>
          <div className="row">
            <button className="primary">Save</button>
            {state?.ok && <span className="ok">Saved</span>}
          </div>
          <ErrorBox error={state?.error} />
        </form>
      </Card>
    </div>
  );
}
