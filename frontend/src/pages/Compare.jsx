import { useState } from "react";
import { Bar, BarChart, CartesianGrid, Legend, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { api, money } from "../api.js";
import { Card, ErrorBox, Loading } from "../components.jsx";
import { useLoad } from "../hooks.js";

const COLORS = { you: "#2f6f5e", age: "#7aa7c7", region: "#c7a27a", occupation: "#a78bc7", all: "#bbbbbb" };

export default function Compare({ go }) {
  const [months, setMonths] = useState(3);
  const { data, error, loading } = useLoad(() => api(`/benchmark/compare?months=${months}`), [months]);

  const series = data ? ["you", ...Object.keys(data.groups).filter((d) => d !== "all"), "all"] : [];
  const nameOf = (s) => (s === "you" ? "You" : data.groups[s]?.label);
  const rows = data
    ? data.categories.filter((c) => c.category !== "total").map((c) => ({ name: c.label.split(" (")[0], ...c }))
    : [];
  const total = data?.categories.find((c) => c.category === "total");

  return (
    <div className="page">
      <div className="page-head">
        <h1>How do I compare?</h1>
        <select value={months} onChange={(e) => setMonths(Number(e.target.value))}>
          <option value={1}>Last month</option>
          <option value={3}>Last 3 months</option>
          <option value={6}>Last 6 months</option>
        </select>
      </div>
      <ErrorBox error={error} />
      {loading && <Loading />}
      {data && (
        <>
          {data.missing_profile_fields.length > 0 && (
            <div className="callout">
              Add your {data.missing_profile_fields.map((f) => f.replace("_bracket", "").replace("_", " ")).join(", ")} for a closer comparison
              {data.household_size_assumed && " (assuming a 1-person household for now)"}.{" "}
              <button className="link" onClick={() => go("profile")}>
                Update profile →
              </button>
            </div>
          )}
          {total && (
            <div className="stats">
              {series.map((s) => (
                <div key={s} className="stat">
                  <div className="stat-label">{nameOf(s)}</div>
                  <div className="stat-value">{money(total[s])}/mo</div>
                </div>
              ))}
            </div>
          )}
          <div className="grid2">
            <Card title="Monthly spending by category">
              <ResponsiveContainer width="100%" height={420}>
                <BarChart data={rows} layout="vertical" margin={{ left: 10, right: 20 }}>
                  <CartesianGrid horizontal={false} stroke="#eee" />
                  <XAxis type="number" tickFormatter={(v) => `$${v}`} />
                  <YAxis type="category" dataKey="name" width={120} />
                  <Tooltip formatter={(v) => money(v)} />
                  <Legend />
                  {series.map((s) => (
                    <Bar key={s} dataKey={s} name={nameOf(s)} fill={COLORS[s]} />
                  ))}
                </BarChart>
              </ResponsiveContainer>
            </Card>
            <Card title="What stands out">
              {data.insights.length === 0 ? (
                <p className="muted">Your spending is broadly in line with your peers (or there isn't enough history yet).</p>
              ) : (
                <ul className="insights">
                  {data.insights.map((i, k) => (
                    <li key={k} className={i.pct_diff > 0 ? "up" : "down"}>
                      {i.text}
                    </li>
                  ))}
                </ul>
              )}
              <p className="muted small">
                {data.caveat} Source: U.S. Bureau of Labor Statistics, Consumer Expenditure Survey ({data.data_year}).
              </p>
            </Card>
          </div>
        </>
      )}
    </div>
  );
}
