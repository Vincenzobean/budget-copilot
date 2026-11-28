import { useEffect, useRef, useState } from "react";
import { api, label, money } from "../api.js";
import { ErrorBox } from "../components.jsx";
import { useLoad } from "../hooks.js";

const SUGGESTIONS = [
  "My car needed a $600 repair this week. Can you rebalance my budget?",
  "I have money left over this month. What should I do with it?",
  "Am I spending more than people like me?",
  "What bills are coming up in the next 30 days?",
];

function RebalanceCard({ p }) {
  const [state, setState] = useState(p.applied ? "applied" : "idle");
  const [error, setError] = useState(null);
  async function apply() {
    setState("busy");
    setError(null);
    try {
      await api("/budgets/rebalance/apply", {
        method: "POST",
        body: {
          month: p.month,
          reason: p.summary || `Cover ${label(p.target_category)} expense`,
          changes: p.changes.map((c) => ({ category: c.category, new_limit: c.new_limit })),
        },
      });
      setState("applied");
    } catch (err) {
      setError(err);
      setState("idle");
    }
  }
  return (
    <div className="proposal">
      <div className="proposal-head">
        <strong>Rebalance plan</strong> · {p.summary || label(p.target_category)} · {money(p.amount)}
      </div>
      <table className="table compact">
        <tbody>
          {p.changes.map((c) => (
            <tr key={c.category}>
              <td>{label(c.category)}</td>
              <td className="num muted">{money(c.old_limit)}</td>
              <td>→</td>
              <td className="num">{money(c.new_limit)}</td>
              <td className={`num ${Number(c.delta) > 0 ? "pos" : "neg"}`}>
                {Number(c.delta) > 0 ? "+" : ""}
                {money(c.delta)}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      {Number(p.uncovered) > 0 && <div className="warn small">{money(p.uncovered)} could not be covered by trimming.</div>}
      <div className="row">
        {state === "applied" ? (
          <span className="ok">✓ Applied to your {p.month} budget</span>
        ) : (
          <button className="primary" disabled={state === "busy"} onClick={apply}>
            {state === "busy" ? "Applying…" : "Apply this plan"}
          </button>
        )}
      </div>
      <ErrorBox error={error} />
    </div>
  );
}

function SurplusCard({ p }) {
  return (
    <div className="proposal">
      <div className="proposal-head">
        <strong>Suggested use of {money(p.total)}</strong>
      </div>
      <ul className="alloc">
        {p.allocations.map((a, i) => (
          <li key={i}>
            <span className="alloc-amt">{money(a.amount)}</span> <strong>{a.label}</strong>
            <div className="muted small">{a.rationale}</div>
          </li>
        ))}
      </ul>
    </div>
  );
}

function Message({ m }) {
  return (
    <div className={`msg ${m.role}`}>
      <div className="bubble">{m.text}</div>
      {m.proposals?.map((p) =>
        p.type === "rebalance" ? <RebalanceCard key={p.id} p={p} /> : <SurplusCard key={p.id} p={p} />
      )}
    </div>
  );
}

export default function Assistant() {
  const convs = useLoad(() => api("/assistant/conversations"), []);
  const info = useLoad(() => api("/assistant/info"), []);
  const [conversationId, setConversationId] = useState(null);
  const [turns, setTurns] = useState([]);
  const [input, setInput] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);
  const endRef = useRef(null);

  // Braces matter: an effect's return value is treated as its cleanup function, and newer
  // browsers return a Promise from scrollIntoView, which crashed React on the next render.
  useEffect(() => {
    endRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [turns, busy]);

  async function open(id) {
    setError(null);
    const c = await api(`/assistant/conversations/${id}`);
    setConversationId(id);
    setTurns(c.turns);
  }

  async function send(text) {
    const message = (text ?? input).trim();
    if (!message || busy) return;
    setInput("");
    setError(null);
    setTurns((t) => [...t, { role: "user", text: message }]);
    setBusy(true);
    try {
      const res = await api("/assistant/chat", { method: "POST", body: { message, conversation_id: conversationId } });
      setConversationId(res.conversation_id);
      setTurns((t) => [...t, { role: "assistant", text: res.reply, proposals: res.proposals }]);
      convs.reload();
    } catch (err) {
      setError(err);
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="page chat-page">
      <aside className="conv-list">
        <button
          className="primary block"
          onClick={() => {
            setConversationId(null);
            setTurns([]);
          }}
        >
          + New chat
        </button>
        {convs.data?.map((c) => (
          <button key={c.id} className={`conv ${c.id === conversationId ? "active" : ""}`} onClick={() => open(c.id)}>
            {c.title}
          </button>
        ))}
      </aside>
      <section className="chat">
        <div className="chat-scroll">
          {turns.length === 0 && (
            <div className="chat-empty">
              <h2>Ask your budgeting copilot</h2>
              <p className="muted">It reads your budget, transactions and projections, and proposes changes you can apply with one click.</p>
              <div className="suggestions">
                {SUGGESTIONS.map((s) => (
                  <button key={s} onClick={() => send(s)}>
                    {s}
                  </button>
                ))}
              </div>
            </div>
          )}
          {turns.map((m, i) => (
            <Message key={i} m={m} />
          ))}
          {busy && (
            <div className="msg assistant">
              <div className="bubble typing">Thinking and checking your numbers…</div>
            </div>
          )}
          <div ref={endRef} />
        </div>
        <ErrorBox error={error} />
        <form
          className="composer"
          onSubmit={(e) => {
            e.preventDefault();
            send();
          }}
        >
          <input value={input} maxLength={2000} placeholder="Ask about your budget…" onChange={(e) => setInput(e.target.value)} />
          <button className="primary" disabled={busy || !input.trim()}>
            Send
          </button>
        </form>
        <p className="muted small disclaimer">
          Budgeting guidance only, not financial advice. Copilot never changes your budget unless you press Apply.
          {info.data && info.data.mode !== "agentcore" && info.data.mode !== "local" && ` (agent mode: ${info.data.mode})`}
        </p>
      </section>
    </div>
  );
}
