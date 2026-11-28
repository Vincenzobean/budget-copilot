export function Card({ title, action, children, className = "" }) {
  return (
    <section className={`card ${className}`}>
      {(title || action) && (
        <div className="card-head">
          {title && <h2>{title}</h2>}
          {action}
        </div>
      )}
      {children}
    </section>
  );
}

export function ErrorBox({ error }) {
  if (!error) return null;
  return <div className="error">{error.message || String(error)}</div>;
}

export function Loading({ what = "Loading" }) {
  return <div className="muted">{what}…</div>;
}

export function Stat({ label, value, tone }) {
  return (
    <div className={`stat ${tone || ""}`}>
      <div className="stat-label">{label}</div>
      <div className="stat-value">{value}</div>
    </div>
  );
}

export function MonthPicker({ value, onChange }) {
  return (
    <input type="month" className="month" value={value} onChange={(e) => e.target.value && onChange(e.target.value)} />
  );
}
