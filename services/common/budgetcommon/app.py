"""App factory shared by every service: lifespan, CORS, usage stats, health, docs paths."""
import logging
from collections.abc import Awaitable, Callable
from contextlib import asynccontextmanager

from fastapi import APIRouter, FastAPI
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy.orm import DeclarativeBase

from . import settings
from .db import Database
from .events import EventBus
from .usage import UsageMiddleware

Hook = Callable[[FastAPI], Awaitable[None] | None]

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")


def build_app(
    *,
    service: str,
    prefix: str,
    title: str,
    description: str,
    routers: list[APIRouter],
    db: Database,
    base: type[DeclarativeBase],
    bus: EventBus,
    on_startup: Hook | None = None,
    on_shutdown: Hook | None = None,
) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI):
        db.create_all(base)
        if on_startup:
            result = on_startup(app)
            if result is not None:
                await result
        await bus.start()
        yield
        await bus.stop()
        if on_shutdown:
            result = on_shutdown(app)
            if result is not None:
                await result

    # Docs live under the service prefix so they stay reachable behind the shared gateway,
    # e.g. http://<host>/tx/docs
    app = FastAPI(
        title=title,
        description=description,
        version="1.0.0",
        lifespan=lifespan,
        docs_url=f"{prefix}/docs",
        openapi_url=f"{prefix}/openapi.json",
        redoc_url=None,
    )
    app.state.db = db
    app.state.bus = bus
    app.state.service = service

    app.add_middleware(UsageMiddleware, service=service, bus=bus)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins(),
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.get(f"{prefix}/health", tags=["ops"], summary="Liveness/readiness probe")
    def health() -> dict:
        return {"status": "ok", "service": service}

    for router in routers:
        app.include_router(router)
    return app
