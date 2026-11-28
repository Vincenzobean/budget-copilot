from fastapi import FastAPI

from budgetcommon.app import build_app
from budgetcommon.db import Database
from budgetcommon.events import EventBus, bus_from_env
from budgetcommon.settings import env

from .models import Base
from .routes import router


def create_app(database_url: str | None = None, bus: EventBus | None = None) -> FastAPI:
    return build_app(
        service="transactions",
        prefix="/tx",
        title="Budget Copilot - Transactions Service",
        description="Income/expense records, recurring items, monthly summaries. "
                    "Publishes every change to the Kafka `transactions` topic.",
        routers=[router],
        db=Database(database_url or env("DATABASE_URL", "sqlite:///./transactions.db")),
        base=Base,
        bus=bus or bus_from_env(),
    )


app = create_app()
