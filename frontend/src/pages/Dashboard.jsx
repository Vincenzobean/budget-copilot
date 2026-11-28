import { useState } from "react";
import { Bar, BarChart, CartesianGrid, Cell, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { api, label, money, thisMonth } from "../api.js";
import { Card, ErrorBox, Loading, MonthPicker, Stat } from "../components.jsx";
import { useLoad } from "../hooks.js";

function BudgetBars({ categories }) {
  if (!categories.length) return <p className="muted">No spending or budgets for this month yet.</p>;
  return (
    <div className="bars">
      {categories.map((c) => {
        const pct = c.limit ? Math.min(100, (Number(c.spent) / Number(c.limit)) * 100) : 100;
        return (
          <div key={c.category} className="bar-row">
            <div className="bar-label">
              <span>{label(c.category)}</span>
              <span className="muted">
                {money(c.spent)} {c.limit !== null ? `of ${money(c.limit)}` : "· no budget"}
              </span>
            </div>
            <div className="bar-track">
              <div className={`bar-fill ${c.status}`} style={{ width: `${pct}%` }} />
            </div>
          </div>
        );
      })}
    </div>
  );
}

function Projection() {
  const [days, setDays] = useState(30);
  const { data, error, loading } = useLoad(() => api(`/budgets/projection?days=${days}`), [days]);
  const chart = data
    ? Object.entries(data.expenses_by_category).map(([c, v]) => ({ name: label(c), value: Number(v) }))
    : [];
  return (
    <Card
      title={`Cash flow: next ${days} days`}
      action={
        <div className="seg">
          {[30, 60, 90].map((d) => (
            <button key={d} className={d === days ? "active" : ""} onClick={() => setDays(d)}>
              {d}d
            </button>
          ))}
        </div>
      }
    >
      <ErrorBox error={error} />
      {loading && <Loading />}
      {data && (
        <>
          <div className="stats">
            <Stat label="Expected income" value={money(data.expected_income)} />
            <Stat label="Expected spending" value={money(data.expected_expenses)} />
            <Stat label="Projected net" value={money(data.expected_net)} tone={Number(data.expected_net) < 0 ? "bad" : "good"} />
          </div>
          {chart.length > 0 && (
            <ResponsiveContainer width="100%" height={220}>
              <BarChart data={chart} layout="vertical" margin={{ left: 20, right: 20 }}>
                <CartesianGrid horizontal={false} stroke="#eee" />
                <XAxis type="number" tickFormatter={(v) => `$${v}`} />
                <YAxis type="category" dataKey="name" width={110} />
                <Tooltip formatter={(v) => money(v)} />
                <Bar dataKey="value" fill="#2f6f5e" radius={[0, 4, 4, 0]} />
              </BarChart>
            </ResponsiveContainer>
          )}
          <h3>Upcoming recurring items</h3>
          {data.upcoming_recurring.length === 0 ? (
            <p className="muted">No recurring items. Mark rent, bills or paychecks as recurring when you add them.</p>
          ) : (
            <table className="table compact">
              <tbody>
                {data.upcoming_recurring.slice(0, 8).map((u, i) => (
                  <tr key={i}>
                    <td>{u.date}</td>
                    <td>{u.description || label(u.category)}</td>
                    <td className={`num ${u.kind === "income" ? "pos" : ""}`}>
                      {u.kind === "income" ? "+" : "−"}
                      {money(u.amount, 2)}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
          <p className="muted small">Based on recurring items plus your average variable spending over the last {data.basis_months} months.</p>
        </>
      )}
    </Card>
  );
}

export default function Dashboard({ go }) {
  const [month, setMonth] = useState(thisMonth());
  const { data, error, loading } = useLoad(() => api(`/budgets/status?month=${month}`), [month]);
  const chart = data ? data.categories.map((c) => ({ name: label(c.category), spent: Number(c.spent), status: c.status })) : [];

  return (
    <div className="page">
      <div className="page-head">
        <h1>Dashboard</h1>
        <MonthPicker value={month} onChange={setMonth} />
      </div>
      <ErrorBox error={error} />
      {loading && <Loading />}
      {data && (
        <>
          <div className="stats">
            <Stat label="Income" value={money(data.income)} />
            <Stat label="Spent" value={money(data.expenses)} />
            <Stat label="Left this month" value={money(data.surplus)} tone={Number(data.surplus) < 0 ? "bad" : "good"} />
            <Stat label="Not yet budgeted" value={money(data.unallocated)} />
          </div>
          {Number(data.surplus) > 0 && (
            <div className="callout">
              You have {money(data.surplus)} left this month.{" "}
              <button className="link" onClick={() => go("assistant")}>
                Ask Copilot how to use it →
              </button>
            </div>
          )}
          <div className="grid2">
            <Card title="Budgets">
              <BudgetBars categories={data.categories} />
            </Card>
            <Card title="Spending by category">
              {chart.length === 0 ? (
                <p className="muted">Nothing recorded yet.</p>
              ) : (
                <ResponsiveContainer width="100%" height={260}>
                  <BarChart data={chart} margin={{ bottom: 40 }}>
                    <CartesianGrid vertical={false} stroke="#eee" />
                    <XAxis dataKey="name" angle={-35} textAnchor="end" interval={0} height={60} />
                    <YAxis tickFormatter={(v) => `$${v}`} />
                    <Tooltip formatter={(v) => money(v)} />
                    <Bar dataKey="spent" radius={[4, 4, 0, 0]}>
                      {chart.map((c, i) => (
                        <Cell key={i} fill={c.status === "over" ? "#c2410c" : c.status === "warning" ? "#d4a017" : "#2f6f5e"} />
                      ))}
                    </Bar>
                  </BarChart>
                </ResponsiveContainer>
              )}
            </Card>
          </div>
        </>
      )}
      <Projection />
    </div>
  );
}
