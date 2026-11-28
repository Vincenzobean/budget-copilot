import { useEffect, useState } from "react";
import { session, setUnauthorizedHandler } from "./api.js";
import Login from "./pages/Login.jsx";
import Dashboard from "./pages/Dashboard.jsx";
import Transactions from "./pages/Transactions.jsx";
import Budgets from "./pages/Budgets.jsx";
import Compare from "./pages/Compare.jsx";
import Assistant from "./pages/Assistant.jsx";
import Admin from "./pages/Admin.jsx";
import Profile from "./pages/Profile.jsx";

const PAGES = [
  { id: "dashboard", label: "Dashboard", el: Dashboard },
  { id: "assistant", label: "Copilot", el: Assistant },
  { id: "transactions", label: "Transactions", el: Transactions },
  { id: "budgets", label: "Budgets", el: Budgets },
  { id: "compare", label: "Compare", el: Compare },
  { id: "profile", label: "Profile", el: Profile },
  { id: "admin", label: "Admin", el: Admin, admin: true },
];

export default function App() {
  const [user, setUser] = useState(session.user);
  const [page, setPage] = useState(() => location.hash.slice(1) || "dashboard");

  useEffect(() => {
    setUnauthorizedHandler(() => setUser(null));
  }, []);
  useEffect(() => {
    const onHash = () => setPage(location.hash.slice(1) || "dashboard");
    window.addEventListener("hashchange", onHash);
    return () => window.removeEventListener("hashchange", onHash);
  }, []);

  if (!user) return <Login onLogin={(u) => setUser(u)} />;

  const visible = PAGES.filter((p) => !p.admin || user.role === "admin");
  const current = visible.find((p) => p.id === page) || visible[0];
  const Page = current.el;

  return (
    <div className="shell">
      <header className="topbar">
        <div className="brand">
          <span className="logo">$</span> Budget Copilot
        </div>
        <nav>
          {visible.map((p) => (
            <a key={p.id} href={`#${p.id}`} className={p.id === current.id ? "active" : ""}>
              {p.label}
            </a>
          ))}
        </nav>
        <div className="who">
          <span>{user.display_name || user.email}</span>
          <button
            className="link"
            onClick={() => {
              session.clear();
              setUser(null);
            }}
          >
            Sign out
          </button>
        </div>
      </header>
      <main>
        <Page user={user} onUserChange={setUser} go={(id) => (location.hash = id)} />
      </main>
    </div>
  );
}
