import { useState } from "react";
import { api, EXPENSE_CATEGORIES, INCOME_CATEGORIES, label, money, thisMonth, today } from "../api.js";
import { Card, ErrorBox, Loading, MonthPicker } from "../components.jsx";
import { useLoad } from "../hooks.js";

const EMPTY = { kind: "expense", amount: "", category: "food_home", description: "", occurred_on: today(), recurrence: "none" };

function AddForm({ onAdded }) {
  const [form, setForm] = useState(EMPTY);
  const [error, setError] = useState(null);
  const set = (k, v) => setForm((f) => ({ ...f, [k]: v }));
  const cats = form.kind === "income" ? INCOME_CATEGORIES : EXPENSE_CATEGORIES;

  async function submit(e) {
    e.preventDefault();
    setError(null);
    try {
      await api("/tx", { method: "POST", body: form });
      setForm({ ...EMPTY, kind: form.kind, category: form.category, occurred_on: form.occurred_on });
      onAdded();
    } catch (err) {
      setError(err);
    }
  }

  return (
    <form className="inline-form" onSubmit={submit}>
      <select
        value={form.kind}
        onChange={(e) => {
          const kind = e.target.value;
          setForm((f) => ({ ...f, kind, category: kind === "income" ? "salary" : "food_home" }));
        }}
      >
        <option value="expense">Expense</option>
        <option value="income">Income</option>
      </select>
      <input type="number" step="0.01" min="0.01" placeholder="Amount" required value={form.amount} onChange={(e) => set("amount", e.target.value)} />
      <select value={form.category} onChange={(e) => set("category", e.target.value)}>
        {Object.entries(cats).map(([k, v]) => (
          <option key={k} value={k}>
            {v}
          </option>
        ))}
      </select>
      <input placeholder="Description" maxLength={200} value={form.description} onChange={(e) => set("description", e.target.value)} />
      <input type="date" required value={form.occurred_on} onChange={(e) => set("occurred_on", e.target.value)} />
      <select value={form.recurrence} onChange={(e) => set("recurrence", e.target.value)} title="Repeats">
        <option value="none">One-time</option>
        <option value="weekly">Weekly</option>
        <option value="monthly">Monthly</option>
        <option value="yearly">Yearly</option>
      </select>
      <button className="primary">Add</button>
      <ErrorBox error={error} />
    </form>
  );
}

function Import({ onDone }) {
  const [result, setResult] = useState(null);
  const [error, setError] = useState(null);
  async function upload(file) {
    setError(null);
    const form = new FormData();
    form.append("file", file);
    try {
      setResult(await api("/tx/import", { method: "POST", form }));
      onDone();
    } catch (err) {
      setError(err);
    }
  }
  return (
    <div className="import">
      <label className="file">
        Import CSV
        <input type="file" accept=".csv,text/csv" onChange={(e) => e.target.files[0] && upload(e.target.files[0])} />
      </label>
      <span className="muted small">Columns: date, kind, amount, category, description[, recurrence]</span>
      {result && (
        <div className="small">
          Imported {result.imported}.{result.errors.length > 0 && ` ${result.errors.length} rows skipped: ${result.errors.slice(0, 3).join("; ")}`}
        </div>
      )}
      <ErrorBox error={error} />
    </div>
  );
}

export default function Transactions() {
  const [month, setMonth] = useState(thisMonth());
  const { data, error, loading, reload } = useLoad(() => api(`/tx?month=${month}&limit=200`), [month]);

  async function remove(id) {
    await api(`/tx/${id}`, { method: "DELETE" });
    reload();
  }

  return (
    <div className="page">
      <div className="page-head">
        <h1>Transactions</h1>
        <MonthPicker value={month} onChange={setMonth} />
      </div>
      <Card title="Add a transaction">
        <AddForm onAdded={reload} />
        <Import onDone={reload} />
      </Card>
      <Card title={data ? `${data.total} transactions` : "Transactions"}>
        <ErrorBox error={error} />
        {loading && <Loading />}
        {data && data.items.length === 0 && <p className="muted">Nothing recorded for this month.</p>}
        {data && data.items.length > 0 && (
          <table className="table">
            <thead>
              <tr>
                <th>Date</th>
                <th>Description</th>
                <th>Category</th>
                <th>Repeats</th>
                <th className="num">Amount</th>
                <th />
              </tr>
            </thead>
            <tbody>
              {data.items.map((t) => (
                <tr key={t.id}>
                  <td>{t.occurred_on}</td>
                  <td>{t.description}</td>
                  <td>{label(t.category)}</td>
                  <td className="muted">{t.recurrence === "none" ? "" : `${t.recurrence} · next ${t.next_due}`}</td>
                  <td className={`num ${t.kind === "income" ? "pos" : ""}`}>
                    {t.kind === "income" ? "+" : "−"}
                    {money(t.amount, 2)}
                  </td>
                  <td>
                    <button className="link danger" onClick={() => remove(t.id)} title="Delete">
                      ✕
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </Card>
    </div>
  );
}
