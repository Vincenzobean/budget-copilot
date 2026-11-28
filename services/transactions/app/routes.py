import csv
import io
from collections import defaultdict
from datetime import date
from decimal import Decimal, InvalidOperation

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, UploadFile, status
from pydantic import ValidationError
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from budgetcommon.db import get_session
from budgetcommon.events import TOPIC_TRANSACTIONS, new_event
from budgetcommon.security import CurrentUser, require_user

from .models import Transaction, add_months, next_occurrence
from .schemas import (
    CategoryTotal,
    ImportResult,
    MonthSummary,
    TxCreate,
    TxOut,
    TxPage,
    TxUpdate,
    _check_category,
)

router = APIRouter(prefix="/tx", tags=["transactions"])
MONTH_PATTERN = r"^\d{4}-(0[1-9]|1[0-2])$"


def month_bounds(month: str) -> tuple[date, date]:
    start = date.fromisoformat(f"{month}-01")
    return start, add_months(start, 1)


def to_out(tx: Transaction, today: date | None = None) -> TxOut:
    out = TxOut.model_validate(tx)
    out.next_due = next_occurrence(tx.occurred_on, tx.recurrence, today or date.today())
    return out


def publish(request: Request, type_: str, user_id: int, before: dict | None, after: dict | None) -> None:
    request.app.state.bus.publish(
        TOPIC_TRANSACTIONS, new_event(type_, user_id=user_id, before=before, after=after)
    )


def get_owned(db: Session, user: CurrentUser, tx_id: int) -> Transaction:
    tx = db.get(Transaction, tx_id)
    # 404 (not 403) for other users' rows so ids can't be probed.
    if tx is None or tx.user_id != user.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Transaction not found")
    return tx


@router.post("", response_model=TxOut, status_code=status.HTTP_201_CREATED,
             summary="Record an income or expense")
def create_tx(body: TxCreate, request: Request, user: CurrentUser = Depends(require_user),
              db: Session = Depends(get_session)) -> TxOut:
    tx = Transaction(user_id=user.id, **body.model_dump())
    db.add(tx)
    db.commit()
    publish(request, "created", user.id, None, tx.to_event())
    return to_out(tx)


@router.get("", response_model=TxPage, summary="List transactions (newest first)")
def list_tx(
    month: str | None = Query(None, pattern=MONTH_PATTERN, description="YYYY-MM"),
    kind: str | None = Query(None, pattern="^(income|expense)$"),
    category: str | None = None,
    limit: int = Query(50, ge=1, le=500),
    offset: int = Query(0, ge=0),
    user: CurrentUser = Depends(require_user),
    db: Session = Depends(get_session),
) -> TxPage:
    q = select(Transaction).where(Transaction.user_id == user.id)
    if month:
        start, end = month_bounds(month)
        q = q.where(Transaction.occurred_on >= start, Transaction.occurred_on < end)
    if kind:
        q = q.where(Transaction.kind == kind)
    if category:
        q = q.where(Transaction.category == category)
    total = db.scalar(select(func.count()).select_from(q.subquery()))
    rows = db.scalars(
        q.order_by(Transaction.occurred_on.desc(), Transaction.id.desc()).limit(limit).offset(offset)
    ).all()
    today = date.today()
    return TxPage(items=[to_out(t, today) for t in rows], total=total)


@router.get("/recurring", response_model=list[TxOut],
            summary="Recurring bills and income with their next due date")
def recurring(user: CurrentUser = Depends(require_user), db: Session = Depends(get_session)) -> list[TxOut]:
    rows = db.scalars(
        select(Transaction).where(Transaction.user_id == user.id, Transaction.recurrence != "none")
    ).all()
    today = date.today()
    return sorted((to_out(t, today) for t in rows), key=lambda t: t.next_due)


def summarize(db: Session, user_id: int, month: str, exclude_recurring: bool = False) -> MonthSummary:
    start, end = month_bounds(month)
    q = (
        select(Transaction.kind, Transaction.category, func.sum(Transaction.amount), func.count())
        .where(Transaction.user_id == user_id, Transaction.occurred_on >= start, Transaction.occurred_on < end)
        .group_by(Transaction.kind, Transaction.category)
    )
    if exclude_recurring:
        q = q.where(Transaction.recurrence == "none")
    rows = db.execute(q).all()
    totals = defaultdict(Decimal)
    by_category = []
    for kind, category, total, count in rows:
        total = Decimal(total).quantize(Decimal("0.01"))
        totals[kind] += total
        by_category.append(CategoryTotal(category=category, kind=kind, total=total, count=count))
    by_category.sort(key=lambda c: c.total, reverse=True)
    return MonthSummary(
        month=month,
        income=totals["income"],
        expenses=totals["expense"],
        net=totals["income"] - totals["expense"],
        by_category=by_category,
    )


@router.get("/summary", response_model=MonthSummary, summary="Income/expense totals for one month")
def month_summary(month: str = Query(default_factory=lambda: date.today().strftime("%Y-%m"),
                                     pattern=MONTH_PATTERN),
                  user: CurrentUser = Depends(require_user),
                  db: Session = Depends(get_session)) -> MonthSummary:
    return summarize(db, user.id, month)


@router.get("/history", response_model=list[MonthSummary],
            summary="Monthly summaries for the last N months (oldest first)")
def history(months: int = Query(3, ge=1, le=24),
            end_month: str = Query(default_factory=lambda: date.today().strftime("%Y-%m"),
                                   pattern=MONTH_PATTERN),
            exclude_recurring: bool = Query(False, description="Only one-off (variable) items"),
            user: CurrentUser = Depends(require_user),
            db: Session = Depends(get_session)) -> list[MonthSummary]:
    end = date.fromisoformat(f"{end_month}-01")
    return [summarize(db, user.id, add_months(end, -i).strftime("%Y-%m"), exclude_recurring)
            for i in range(months - 1, -1, -1)]


@router.post("/import", response_model=ImportResult,
             summary="Bulk import from CSV (columns: date,kind,amount,category,description[,recurrence])")
async def import_csv(file: UploadFile, request: Request, user: CurrentUser = Depends(require_user),
                     db: Session = Depends(get_session)) -> ImportResult:
    raw = await file.read()
    if len(raw) > 1_000_000:
        raise HTTPException(status.HTTP_413_REQUEST_ENTITY_TOO_LARGE, "CSV must be under 1 MB")
    reader = csv.DictReader(io.StringIO(raw.decode("utf-8-sig")))
    created, errors = [], []
    for line_no, row in enumerate(reader, start=2):
        try:
            body = TxCreate(
                kind=(row.get("kind") or "").strip().lower(),
                amount=Decimal((row.get("amount") or "").strip().lstrip("$").replace(",", "")),
                category=(row.get("category") or "").strip().lower(),
                description=(row.get("description") or "").strip()[:200],
                occurred_on=date.fromisoformat((row.get("date") or "").strip()),
                recurrence=(row.get("recurrence") or "none").strip().lower() or "none",
            )
        except (ValidationError, ValueError, InvalidOperation) as exc:
            errors.append(f"line {line_no}: {str(exc).splitlines()[0]}")
            continue
        tx = Transaction(user_id=user.id, **body.model_dump())
        db.add(tx)
        created.append(tx)
    db.commit()
    for tx in created:
        publish(request, "created", user.id, None, tx.to_event())
    return ImportResult(imported=len(created), errors=errors[:50])


@router.get("/{tx_id:int}", response_model=TxOut, summary="Get one transaction")
def get_tx(tx_id: int, user: CurrentUser = Depends(require_user), db: Session = Depends(get_session)) -> TxOut:
    return to_out(get_owned(db, user, tx_id))


@router.patch("/{tx_id:int}", response_model=TxOut, summary="Update a transaction")
def update_tx(tx_id: int, body: TxUpdate, request: Request, user: CurrentUser = Depends(require_user),
              db: Session = Depends(get_session)) -> TxOut:
    tx = get_owned(db, user, tx_id)
    changes = body.model_dump(exclude_unset=True, exclude_none=True)
    try:
        _check_category(changes.get("kind", tx.kind), changes.get("category", tx.category))
    except ValueError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(exc))
    before = tx.to_event()
    for field, value in changes.items():
        setattr(tx, field, value)
    db.commit()
    publish(request, "updated", user.id, before, tx.to_event())
    return to_out(tx)


@router.delete("/{tx_id:int}", status_code=status.HTTP_204_NO_CONTENT, summary="Delete a transaction")
def delete_tx(tx_id: int, request: Request, user: CurrentUser = Depends(require_user),
              db: Session = Depends(get_session)) -> Response:
    tx = get_owned(db, user, tx_id)
    before = tx.to_event()
    db.delete(tx)
    db.commit()
    publish(request, "deleted", user.id, before, None)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
