// Thin fetch wrapper. All services sit behind one gateway, so paths are relative.
// The JWT is kept in sessionStorage (cleared when the tab closes).

const TOKEN_KEY = "bc_token";
const USER_KEY = "bc_user";

export const session = {
  get token() {
    return sessionStorage.getItem(TOKEN_KEY);
  },
  get user() {
    const raw = sessionStorage.getItem(USER_KEY);
    return raw ? JSON.parse(raw) : null;
  },
  save(token, user) {
    sessionStorage.setItem(TOKEN_KEY, token);
    sessionStorage.setItem(USER_KEY, JSON.stringify(user));
  },
  clear() {
    sessionStorage.removeItem(TOKEN_KEY);
    sessionStorage.removeItem(USER_KEY);
  },
};

export class ApiError extends Error {
  constructor(status, message) {
    super(message);
    this.status = status;
  }
}

let onUnauthorized = () => {};
export function setUnauthorizedHandler(fn) {
  onUnauthorized = fn;
}

function errorMessage(body, status) {
  if (!body) return `Request failed (${status})`;
  if (typeof body.detail === "string") return body.detail;
  if (Array.isArray(body.detail)) return body.detail.map((d) => d.msg).join("; ");
  return `Request failed (${status})`;
}

export async function api(path, { method = "GET", body, form } = {}) {
  const headers = {};
  if (session.token) headers.Authorization = `Bearer ${session.token}`;
  let payload;
  if (form) payload = form;
  else if (body !== undefined) {
    headers["Content-Type"] = "application/json";
    payload = JSON.stringify(body);
  }
  const res = await fetch(path, { method, headers, body: payload });
  if (res.status === 204) return null;
  const data = await res.json().catch(() => null);
  if (res.status === 401 && session.token) {
    session.clear();
    onUnauthorized();
  }
  if (!res.ok) throw new ApiError(res.status, errorMessage(data, res.status));
  return data;
}

export const thisMonth = () => new Date().toISOString().slice(0, 7);
export const today = () => new Date().toISOString().slice(0, 10);

export const money = (v, digits = 0) =>
  v === null || v === undefined || v === ""
    ? "—"
    : Number(v).toLocaleString("en-US", {
        style: "currency",
        currency: "USD",
        minimumFractionDigits: digits,
        maximumFractionDigits: digits,
      });

export const EXPENSE_CATEGORIES = {
  housing: "Housing",
  utilities: "Utilities",
  food_home: "Groceries",
  food_away: "Dining out",
  transportation: "Transportation",
  healthcare: "Healthcare",
  insurance: "Insurance",
  entertainment: "Entertainment",
  apparel: "Apparel",
  education: "Education",
  personal_care: "Personal care",
  debt: "Debt payments",
  savings: "Savings",
  other: "Other",
};

export const INCOME_CATEGORIES = {
  salary: "Salary / wages",
  freelance: "Freelance",
  other_income: "Other income",
};

export const label = (c) => EXPENSE_CATEGORIES[c] || INCOME_CATEGORIES[c] || c;

export const AGE_BRACKETS = {
  under_25: "Under 25",
  "25_34": "25–34",
  "35_44": "35–44",
  "45_54": "45–54",
  "55_64": "55–64",
  "65_plus": "65+",
};
export const REGIONS = { northeast: "Northeast", midwest: "Midwest", south: "South", west: "West" };
export const OCCUPATIONS = {
  managers_professionals: "Manager / professional",
  technical_sales_clerical: "Technical, sales or clerical",
  service: "Service worker",
  construction_mechanics: "Construction or mechanic",
  operators_laborers: "Operator or laborer",
  self_employed: "Self-employed",
  retired: "Retired",
};
