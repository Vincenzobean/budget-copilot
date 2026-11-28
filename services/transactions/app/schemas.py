from datetime import date
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from budgetcommon.categories import EXPENSE_CATEGORIES, INCOME_CATEGORIES

Kind = Literal["income", "expense"]
Recurrence = Literal["none", "weekly", "monthly", "yearly"]


def _check_category(kind: str | None, category: str | None) -> None:
    if kind is None or category is None:
        return
    allowed = INCOME_CATEGORIES if kind == "income" else EXPENSE_CATEGORIES
    if category not in allowed:
        raise ValueError(f"category '{category}' is not valid for {kind}; allowed: {sorted(allowed)}")


class TxBase(BaseModel):
    kind: Kind
    amount: Decimal = Field(gt=0, max_digits=12, decimal_places=2)
    category: str
    description: str = Field("", max_length=200)
    occurred_on: date
    recurrence: Recurrence = "none"


class TxCreate(TxBase):
    @model_validator(mode="after")
    def valid_category(self):
        _check_category(self.kind, self.category)
        return self


class TxUpdate(BaseModel):
    kind: Kind | None = None
    amount: Decimal | None = Field(None, gt=0, max_digits=12, decimal_places=2)
    category: str | None = None
    description: str | None = Field(None, max_length=200)
    occurred_on: date | None = None
    recurrence: Recurrence | None = None


class TxOut(TxBase):
    model_config = ConfigDict(from_attributes=True)
    id: int
    next_due: date | None = None


class TxPage(BaseModel):
    items: list[TxOut]
    total: int


class CategoryTotal(BaseModel):
    category: str
    kind: Kind
    total: Decimal
    count: int


class MonthSummary(BaseModel):
    month: str
    income: Decimal
    expenses: Decimal
    net: Decimal
    by_category: list[CategoryTotal]


class ImportResult(BaseModel):
    imported: int
    errors: list[str]
