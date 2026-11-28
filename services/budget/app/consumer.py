"""Applies `transactions` events to the MonthTotal read model."""
import logging
from decimal import Decimal

from sqlalchemy.orm import Session, sessionmaker

from .models import MonthTotal, ProcessedEvent

log = logging.getLogger("budget.consumer")


def _apply(db: Session, user_id: int, tx: dict, sign: int) -> None:
    key = (user_id, tx["month"], tx["category"])
    row = db.get(MonthTotal, key)
    if row is None:
        row = MonthTotal(user_id=user_id, month=tx["month"], category=tx["category"],
                         kind=tx["kind"], total=Decimal("0"))
        db.add(row)
    row.total = Decimal(row.total) + sign * Decimal(tx["amount"])


def handle_transaction_event(session_factory: sessionmaker, event: dict) -> None:
    with session_factory() as db:
        if db.get(ProcessedEvent, event["event_id"]) is not None:
            return  # duplicate delivery
        user_id = int(event["user_id"])
        # An update is "remove the old row's contribution, add the new one", which also
        # handles a transaction moving between months or categories.
        if event.get("before"):
            _apply(db, user_id, event["before"], -1)
        if event.get("after"):
            _apply(db, user_id, event["after"], +1)
        db.add(ProcessedEvent(event_id=event["event_id"]))
        db.commit()  # totals and the processed marker commit atomically
