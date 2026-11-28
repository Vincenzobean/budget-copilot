import { useState } from "react";
import { CartesianGrid, Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { api } from "../api.js";
import { Card, ErrorBox, Loading, Stat } from "../components.jsx";
import { useLoad } from "../hooks.js";

const WINDOWS = { 15: "15 min", 60: "1 hour", 1440: "24 hours", 10080: "7 days" };
const pct = (x) => `${(x * 100).toFixed(1)}%`;

export default function Admin() {
  const [minutes, setMinutes] = useState(60);
  const [service, setService] = useState("");
  const q = `minutes=${minutes}${service ? `&service=${service}` : ""}`;
  const stats = useLoad(() => api(`/admin/stats?${q}`), [q]);
  const services = useLoad(() => api(`/admin/stats/services?minutes=${minutes}`), [minutes]);
  const series = useLoad(() => api(`/admin/stats/timeseries?minutes=${Math.min(minutes, 1440)}${service ? `&service=${service}` : ""}`), [minutes, service]);

  const t = stats.data?.totals;
  return (
    <div className="page">
      <div className="page-head">
        <h1>Usage statistics</h1>
        <div className="row">
          <select value={service} onChange={(e) => setService(e.target.value)}>
            <option value="">All services</option>
            {services.data?.map((s) => (
              <option key={s.service} value={s.service}>
                {s.service}
              </option>
            ))}
          </select>
          <select value={minutes} onChange={(e) => setMinutes(Number(e.target.value))}>
            {Object.entries(WINDOWS).map(([k, v]) => (
              <option key={k} value={k}>
                Last {v}
              </option>
            ))}
          </select>
          <button onClick={() => (stats.reload(), services.reload(), series.reload())}>Refresh</button>
        </div>
      </div>
      <ErrorBox error={stats.error} />
      {stats.loading && <Loading />}
      {t && (
        <div className="stats">
          <Stat label="Requests" value={t.count.toLocaleString()} />
          <Stat label="Avg req/s" value={t.avg_rps} />
          <Stat label="p50 latency" value={`${t.p50_ms} ms`} />
          <Stat label="p95 latency" value={`${t.p95_ms} ms`} />
          <Stat label="Error rate" value={pct(t.error_rate)} tone={t.error_rate > 0.05 ? "bad" : ""} />
        </div>
      )}
      <Card title="Requests per minute and p95 latency">
        {series.data && series.data.length > 0 ? (
          <ResponsiveContainer width="100%" height={240}>
            <LineChart data={series.data.map((p) => ({ ...p, minute: p.minute.slice(11) }))}>
              <CartesianGrid stroke="#eee" />
              <XAxis dataKey="minute" />
              <YAxis yAxisId="l" />
              <YAxis yAxisId="r" orientation="right" tickFormatter={(v) => `${v}ms`} />
              <Tooltip />
              <Line yAxisId="l" type="monotone" dataKey="count" name="requests" stroke="#2f6f5e" dot={false} />
              <Line yAxisId="r" type="monotone" dataKey="p95_ms" name="p95 ms" stroke="#c2410c" dot={false} />
            </LineChart>
          </ResponsiveContainer>
        ) : (
          <p className="muted">No traffic in this window.</p>
        )}
      </Card>
      <Card title="Per endpoint">
        {stats.data && (
          <table className="table">
            <thead>
              <tr>
                <th>Service</th>
                <th>Endpoint</th>
                <th className="num">Requests</th>
                <th className="num">4xx</th>
                <th className="num">5xx</th>
                <th className="num">Avg</th>
                <th className="num">p50</th>
                <th className="num">p95</th>
                <th className="num">p99</th>
                <th className="num">Max</th>
              </tr>
            </thead>
            <tbody>
              {stats.data.endpoints.map((e) => (
                <tr key={`${e.service}${e.method}${e.route}`}>
                  <td>{e.service}</td>
                  <td>
                    <code>
                      {e.method} {e.route}
                    </code>
                  </td>
                  <td className="num">{e.count.toLocaleString()}</td>
                  <td className="num">{e.client_errors}</td>
                  <td className={`num ${e.server_errors ? "neg" : ""}`}>{e.server_errors}</td>
                  <td className="num">{e.avg_ms}</td>
                  <td className="num">{e.p50_ms}</td>
                  <td className="num">{e.p95_ms}</td>
                  <td className="num">{e.p99_ms}</td>
                  <td className="num">{e.max_ms}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
        <p className="muted small">Latencies in ms, measured inside each service and streamed through Kafka (usage-events topic).</p>
      </Card>
    </div>
  );
}
