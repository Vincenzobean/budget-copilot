import asyncio

from fastapi import FastAPI

from budgetcommon.app import build_app
from budgetcommon.db import Database
from budgetcommon.events import EventBus, bus_from_env
from budgetcommon.settings import env

from . import loader
from .clients import UpstreamClient
from .models import Base
from .routes import router


def create_app(database_url: str | None = None, bus: EventBus | None = None,
               upstream: UpstreamClient | None = None, fetcher=None) -> FastAPI:
    db = Database(database_url or env("DATABASE_URL", "sqlite:///./benchmark.db"))

    async def start(app: FastAPI) -> None:
        await asyncio.to_thread(loader.ensure_loaded, db.SessionLocal, fetcher)

    async def stop(app: FastAPI) -> None:
        await app.state.upstream.aclose()

    app = build_app(
        service="benchmark",
        prefix="/benchmark",
        title="Budget Copilot - Benchmark Service",
        description="Peer spending comparisons using the U.S. Bureau of Labor Statistics "
                    "Consumer Expenditure Survey (by age, region and occupation).",
        routers=[router],
        db=db,
        base=Base,
        bus=bus or bus_from_env(),
        on_startup=start,
        on_shutdown=stop,
    )
    app.state.upstream = upstream or UpstreamClient()
    app.state.fetcher = fetcher  # None -> live BLS API
    return app


app = create_app()
