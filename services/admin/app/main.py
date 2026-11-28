import asyncio
import logging

from fastapi import FastAPI

from budgetcommon.app import build_app
from budgetcommon.db import Database
from budgetcommon.events import TOPIC_USAGE, EventBus, bus_from_env
from budgetcommon.settings import env

from .aggregator import Aggregator
from .models import Base
from .routes import router

log = logging.getLogger("admin")
FLUSH_SECONDS = 2.0


def create_app(database_url: str | None = None, bus: EventBus | None = None,
               background_flush: bool = True) -> FastAPI:
    db = Database(database_url or env("DATABASE_URL", "sqlite:///./admin.db"))
    aggregator = Aggregator(db.SessionLocal)
    bus = bus or bus_from_env()
    bus.subscribe(TOPIC_USAGE, "admin-svc", aggregator.record)

    async def flush_loop() -> None:
        while True:
            await asyncio.sleep(FLUSH_SECONDS)
            try:
                await asyncio.to_thread(aggregator.flush)
            except Exception:
                log.exception("usage flush failed")

    async def start(app: FastAPI) -> None:
        if background_flush:
            app.state.flush_task = asyncio.create_task(flush_loop())

    async def stop(app: FastAPI) -> None:
        task = getattr(app.state, "flush_task", None)
        if task:
            task.cancel()
        aggregator.flush()

    app = build_app(
        service="admin",
        prefix="/admin",
        title="Budget Copilot - Admin Service",
        description="Per-endpoint usage statistics for every service, built from the Kafka "
                    "`usage-events` topic. All endpoints require the admin role.",
        routers=[router],
        db=db,
        base=Base,
        bus=bus,
        on_startup=start,
        on_shutdown=stop,
    )
    app.state.aggregator = aggregator
    return app


app = create_app()
