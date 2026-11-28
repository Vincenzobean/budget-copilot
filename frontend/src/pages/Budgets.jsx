import { useEffect, useState } from "react";
import { api, EXPENSE_CATEGORIES, money, thisMonth } from "../api.js";
import { Card, ErrorBox, Loading, MonthPicker } from "../components.jsx";
import { useLoad } from "../hooks.js";

function prevMonth(m) {
  const [y, mo] = m.split("-").map(Number);
  const d = new Date(Date.UTC(y, mo - 2, 1));
  return d.toISOString().slice(0, 7);
}

export default function Budgets() {
  const [month, setMonth] = useState(thisMonth());
  const { data, error, loading, reload } = useLoad(() => api(`/budgets/${month}`), [month]);
  const history = useLoad(() => api("/budgets/rebalance/history?limit=10"), []);
  const [draft, setDraft] = useState({});
  const [saveState, setSaveState] = useState(null);

  useEffect(() => {
    if (data) setDraft(Object.fromEntries(Object.keys(EXPENSE_CATEGORIES).map((c) => [c, data.limits[c] ?? ""])));
  }, [data]);

  const total = Object.values(draft).reduce((s, v) => s + (Number(v) || 0), 0);

  async function save() {
    setSaveState(null);
    const limits = Object.fromEntries(Object.entries(draft).filter(([, v]) => v !== "" && v !== null));
    try {
      await api(`/budgets/${month}`, { method: "PUT", body: { limits } });
      setSaveState({ ok: true });
      reload();
    } catch (err) {
      setSaveState({ error: err });
    }
  }

  async function copyPrevious() {
    const prev = await api(`/budgets/${prevMonth(month)}`);
    setDraft(Object.fromEntries(Object.keys(EXPENSE_CATEGORIES).map((c) => [c, prev.limits[c] ?? ""])));
  }

  return (
    <div className="page">
      <div className="page-head">
        <h1>Budgets</h1>
        <MonthPicker value={month} onChange={setMonth} />
      </div>
      <div className="grid2">
        <Card title={`Monthly limits · ${money(total)} total`} action={<button className="link" onClick={copyPrevious}>Copy last month</button>}>
          <ErrorBox error={error} />
          {loading && <Loading />}
          <div className="limits">
            {Object.entries(EXPENSE_CATEGORIES).map(([c, name]) => (
              <label key={c} className="limit-row">
                <span>{name}</span>
                <input
                  type="number"
                  min="0"
                  step="1"
                  placeholder="—"
                  value={draft[c] ?? ""}
                  onChange={(e) => setDraft((d) => ({ ...d, [c]: e.target.value }))}
                />
              </label>
            ))}
          </div>
          <div className="row">
            <button className="primary" onClick={save}>
              Save budgets
            </button>
            {saveState?.ok && <span className="ok">Saved</span>}
            <ErrorBox error={saveState?.error} />
          </div>
        </Card>
        <Card title="Rebalancing history">
          {history.data && history.data.length === 0 && (
            <p className="muted">No rebalances yet. When Copilot proposes a plan and you apply it, it shows up here.</p>
          )}
          {history.data?.map((h) => (
            <div key={h.id} className="history-item">
              <div>
                <strong>{h.reason || "Rebalance"}</strong> <span className="muted small">{h.month} · {h.created_at.slice(0, 10)}</span>
              </div>
              <ul className="small">
                {h.changes.map((c) => (
                  <li key={c.category}>
                    {EXPENSE_CATEGORIES[c.category] || c.category}: {money(c.old_limit)} → {money(c.new_limit)}
                  </li>
                ))}
              </ul>
            </div>
          ))}
        </Card>
      </div>
    </div>
  );
}
