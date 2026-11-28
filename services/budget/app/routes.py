from datetime import date, timedelta
from decimal import Decimal
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Path, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from budgetcommon.categories import EXPENSE_CATEGORIES
from budgetcommon.db import get_session
from budgetcommon.security import CurrentUser, require_user

from . import planning
from .models import BudgetLimit, MonthTotal, RebalanceLog
from .txclient import TransactionsClient

router = APIRouter(prefix="/budgets", tags=["budgets"])
MONTH_PATTERN = r"^\d{4}-(0[1-9]|1[0-2])$"


def this_month() -> str:
    return date.today().strftime("%Y-%m")


ExpenseCategory = Literal[tuple(EXPENSE_CATEGORIES)]  # type: ignore[valid-type]
MonthPath = Annotated[str, Path(pattern=MONTH_PATTERN, description="YYYY-MM")]


class LimitsBody(BaseModel):
    limits: dict[ExpenseCategory, Annotated[Decimal, Field(ge=0)]] = Field(
        description="category -> monthly limit")


class RebalanceRequest(BaseModel):
    month: str = Field(default_factory=this_month, pattern=MONTH_PATTERN)
    category: ExpenseCategory = Field(description="Category the surprise expense falls in")
    amount: Decimal = Field(gt=0, description="Size of the surprise expense")


class LimitChange(BaseModel):
    category: ExpenseCategory
    new_limit: Decimal = Field(ge=0)


class ApplyRequest(BaseModel):
    month: str = Field(pattern=MONTH_PATTERN)
    changes: list[LimitChange] = Field(min_length=1, max_length=len(EXPENSE_CATEGORIES))
    reason: str = Field("", max_length=500)


def load_limits(db: Session, user_id: int, month: str) -> dict[str, Decimal]:
    rows = db.scalars(select(BudgetLimit).where(BudgetLimit.user_id == user_id, BudgetLimit.month == month))
    return {r.category: Decimal(r.limit_amount) for r in rows}


def load_status(db: Session, user_id: int, month: str) -> dict:
    totals = db.execute(
        select(MonthTotal.category, MonthTotal.kind, MonthTotal.total)
        .where(MonthTotal.user_id == user_id, MonthTotal.month == month)
    ).all()
    return {"month": month, **planning.budget_status(load_limits(db, user_id, month), totals)}


def get_tx_client(request: Request) -> TransactionsClient:
    return request.app.state.tx_client


@router.get("/status", summary="Spent vs. limit per category for a month (served from the Kafka-fed read model)")
def get_status(month: str = Query(default_factory=this_month, pattern=MONTH_PATTERN),
               user: CurrentUser = Depends(require_user), db: Session = Depends(get_session)) -> dict:
    return load_status(db, user.id, month)


@router.get("/projection", summary="Forecast income/expenses for the next N days")
async def projection(days: int = Query(30, ge=7, le=180), basis_months: int = Query(3, ge=1, le=12),
                     user: CurrentUser = Depends(require_user),
                     tx: TransactionsClient = Depends(get_tx_client)) -> dict:
    today = date.today()
    # Use completed months only, so a half-finished current month doesn't drag the average down.
    end_month = (today.replace(day=1) - timedelta(days=1)).strftime("%Y-%m")
    recurring = await tx.recurring(user.token)
    history = await tx.history(user.token, basis_months, end_month)
    return planning.project(recurring, history, days, today)


@router.post("/rebalance/propose",
             summary="Deterministic plan to absorb a surprise expense (does not change anything)")
def propose(body: RebalanceRequest, user: CurrentUser = Depends(require_user),
            db: Session = Depends(get_session)) -> dict:
    status_ = load_status(db, user.id, body.month)
    return {"month": body.month, **planning.propose_rebalance(status_, body.category, body.amount)}


@router.post("/rebalance/apply", summary="Apply new limits (user-confirmed plan from the UI)")
def apply(body: ApplyRequest, user: CurrentUser = Depends(require_user),
          db: Session = Depends(get_session)) -> dict:
    current = load_limits(db, user.id, body.month)
    log_changes = []
    for change in body.changes:
        row = db.get(BudgetLimit, (user.id, body.month, change.category))
        if row is None:
            db.add(BudgetLimit(user_id=user.id, month=body.month, category=change.category,
                               limit_amount=change.new_limit))
        else:
            row.limit_amount = change.new_limit
        log_changes.append({"category": change.category,
                            "old_limit": str(current.get(change.category, Decimal("0"))),
                            "new_limit": str(change.new_limit)})
    entry = RebalanceLog(user_id=user.id, month=body.month, changes=log_changes, reason=body.reason)
    db.add(entry)
    db.commit()
    return {"applied": log_changes, "rebalance_id": entry.id, "status": load_status(db, user.id, body.month)}


@router.get("/rebalance/history", summary="Previously applied rebalances")
def rebalance_history(limit: int = Query(20, ge=1, le=100), user: CurrentUser = Depends(require_user),
                      db: Session = Depends(get_session)) -> list[dict]:
    rows = db.scalars(select(RebalanceLog).where(RebalanceLog.user_id == user.id)
                      .order_by(RebalanceLog.id.desc()).limit(limit))
    return [{"id": r.id, "month": r.month, "changes": r.changes, "reason": r.reason,
             "created_at": r.created_at.isoformat()} for r in rows]


@router.get("/categories", summary="Valid expense categories")
def categories() -> dict:
    return EXPENSE_CATEGORIES


@router.get("/{month}", summary="Budget limits for a month")
def get_limits(month: MonthPath, user: CurrentUser = Depends(require_user),
               db: Session = Depends(get_session)) -> dict:
    return {"month": month, "limits": {c: str(v) for c, v in load_limits(db, user.id, month).items()}}


@router.put("/{month}", summary="Replace all budget limits for a month")
def put_limits(month: MonthPath, body: LimitsBody, user: CurrentUser = Depends(require_user),
               db: Session = Depends(get_session)) -> dict:
    db.execute(delete(BudgetLimit).where(BudgetLimit.user_id == user.id, BudgetLimit.month == month))
    for category, amount in body.limits.items():
        db.add(BudgetLimit(user_id=user.id, month=month, category=category, limit_amount=amount))
    db.commit()
    return {"month": month, "limits": {c: str(v) for c, v in body.limits.items()}}
