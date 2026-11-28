from functools import partial

from fastapi import FastAPI

from budgetcommon.app import build_app
from budgetcommon.db import Database
from budgetcommon.events import TOPIC_TRANSACTIONS, EventBus, bus_from_env
from budgetcommon.settings import env

from .consumer import handle_transaction_event
from .models import Base
from .routes import router
from .txclient import TransactionsClient


def create_app(database_url: str | None = None, bus: EventBus | None = None,
               tx_client: TransactionsClient | None = None) -> FastAPI:
    db = Database(database_url or env("DATABASE_URL", "sqlite:///./budget.db"))
    bus = bus or bus_from_env()
    bus.subscribe(TOPIC_TRANSACTIONS, "budget-svc", partial(handle_transaction_event, db.SessionLocal))

    async def close_client(app: FastAPI) -> None:
        await app.state.tx_client.aclose()

    app = build_app(
        service="budget",
        prefix="/budgets",
        title="Budget Copilot - Budget Service",
        description="Monthly category limits, live status, cash-flow projection and rebalancing. "
                    "Consumes the Kafka `transactions` topic to maintain spending totals.",
        routers=[router],
        db=db,
        base=Base,
        bus=bus,
        on_shutdown=close_client,
    )
    app.state.tx_client = tx_client or TransactionsClient()
    return app


app = create_app()
