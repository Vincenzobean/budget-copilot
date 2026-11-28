"""Tool definitions and their implementations (HTTP calls to our services as the user)."""
import json
from dataclasses import dataclass, field
from datetime import date

import httpx

EXPENSE_CATEGORIES = ["housing", "utilities", "food_home", "food_away", "transportation", "healthcare",
                      "insurance", "entertainment", "apparel", "education", "personal_care", "debt",
                      "savings", "other"]
MONTH = {"type": "string", "pattern": r"^\d{4}-(0[1-9]|1[0-2])$",
         "description": "Month as YYYY-MM; defaults to the current month"}


def _schema(properties: dict, required: list[str] | None = None) -> dict:
    return {"type": "object", "properties": properties, "required": required or [],
            "additionalProperties": False}


TOOL_DEFINITIONS = [
    {
        "name": "get_budget_status",
        "description": "Budget limits vs. actual spending per category for a month, plus income, "
                       "total expenses, surplus (income - expenses) and unallocated income.",
        "input_schema": _schema({"month": MONTH}),
    },
    {
        "name": "get_transactions",
        "description": "List the user's recorded transactions, newest first.",
        "input_schema": _schema({
            "month": MONTH,
            "category": {"type": "string", "description": "Optional category filter"},
            "limit": {"type": "integer", "minimum": 1, "maximum": 100},
        }),
    },
    {
        "name": "get_spending_history",
        "description": "Monthly income/expense totals by category for the last N months.",
        "input_schema": _schema({"months": {"type": "integer", "minimum": 1, "maximum": 12}}, ["months"]),
    },
    {
        "name": "get_cash_flow_projection",
        "description": "Forecast of income and expenses over the next N days from recurring bills/paychecks "
                       "and average variable spending. Includes the list of upcoming recurring items.",
        "input_schema": _schema({"days": {"type": "integer", "minimum": 7, "maximum": 180}}, ["days"]),
    },
    {
        "name": "get_peer_comparison",
        "description": "Compare the user's average monthly spending per category with U.S. households of "
                       "similar age, region and occupation (BLS Consumer Expenditure Survey).",
        "input_schema": _schema({}),
    },
    {
        "name": "propose_rebalance",
        "description": "Compute a plan that absorbs a surprise expense by raising that category's budget and "
                       "trimming unspent discretionary budgets (never essentials). Does NOT change anything; "
                       "the plan is shown to the user to approve.",
        "input_schema": _schema({
            "category": {"type": "string", "enum": EXPENSE_CATEGORIES},
            "amount": {"type": "number", "exclusiveMinimum": 0},
            "month": MONTH,
            "summary": {"type": "string", "description": "One-line description, e.g. 'Car repair'"},
        }, ["category", "amount", "summary"]),
    },
    {
        "name": "present_surplus_plan",
        "description": "Show the user a suggested split of surplus money as a card in the app. Call after you "
                       "have looked at their status/projection. Allocations should sum to the total.",
        "input_schema": _schema({
            "total": {"type": "number", "exclusiveMinimum": 0},
            "allocations": {
                "type": "array", "minItems": 1, "maxItems": 6,
                "items": _schema({
                    "label": {"type": "string"},
                    "amount": {"type": "number", "minimum": 0},
                    "rationale": {"type": "string"},
                }, ["label", "amount", "rationale"]),
            },
        }, ["total", "allocations"]),
    },
]


@dataclass
class ToolContext:
    """Per-request context: who the user is (their JWT) and where the APIs live."""
    api_base_url: str
    user_token: str
    proposals: list[dict] = field(default_factory=list)
    calls: list[str] = field(default_factory=list)
    http: httpx.Client | None = None

    def _client(self) -> httpx.Client:
        if self.http is None:
            self.http = httpx.Client(base_url=self.api_base_url.rstrip("/"), timeout=15.0,
                                     headers={"Authorization": f"Bearer {self.user_token}"})
        return self.http

    def get(self, path: str, params: dict | None = None):
        r = self._client().get(path, params={k: v for k, v in (params or {}).items() if v is not None})
        r.raise_for_status()
        return r.json()

    def post(self, path: str, body: dict):
        r = self._client().post(path, json=body)
        r.raise_for_status()
        return r.json()

    def close(self) -> None:
        if self.http is not None:
            self.http.close()


def _this_month() -> str:
    return date.today().strftime("%Y-%m")


def execute(ctx: ToolContext, name: str, args: dict) -> str:
    """Run one tool and return its result as a JSON string for the model."""
    ctx.calls.append(name)
    if name == "get_budget_status":
        result = ctx.get("/budgets/status", {"month": args.get("month")})
    elif name == "get_transactions":
        page = ctx.get("/tx", {"month": args.get("month"), "category": args.get("category"),
                               "limit": args.get("limit", 25)})
        result = {"total": page["total"], "items": [
            {k: t[k] for k in ("occurred_on", "kind", "amount", "category", "description", "recurrence")}
            for t in page["items"]]}
    elif name == "get_spending_history":
        result = ctx.get("/tx/history", {"months": args["months"]})
    elif name == "get_cash_flow_projection":
        result = ctx.get("/budgets/projection", {"days": args["days"]})
    elif name == "get_peer_comparison":
        result = ctx.get("/benchmark/compare")
    elif name == "propose_rebalance":
        plan = ctx.post("/budgets/rebalance/propose", {
            "category": args["category"], "amount": args["amount"], "month": args.get("month") or _this_month()})
        proposal = {"type": "rebalance", "summary": args.get("summary", ""), **plan}
        ctx.proposals.append(proposal)
        result = {**plan, "note": "Plan shown to the user with an Apply button; not applied yet."}
    elif name == "present_surplus_plan":
        ctx.proposals.append({"type": "surplus", "total": args["total"], "allocations": args["allocations"]})
        result = {"shown_to_user": True}
    else:
        raise ValueError(f"unknown tool {name}")
    return json.dumps(result, default=str)
