from fastapi import FastAPI

from budgetcommon.app import build_app
from budgetcommon.db import Database
from budgetcommon.events import EventBus, bus_from_env
from budgetcommon.settings import env

from .models import Base
from .routes import router
from .runners import Runner, runner_from_env


def create_app(database_url: str | None = None, bus: EventBus | None = None,
               runner: Runner | None = None, mode: str | None = None) -> FastAPI:
    app = build_app(
        service="assistant",
        prefix="/assistant",
        title="Budget Copilot - AI Assistant Service",
        description="Chat with a Claude-powered budgeting agent (Amazon Bedrock / AgentCore) that reads "
                    "your budget through the other services and proposes rebalancing and surplus plans.",
        routers=[router],
        db=Database(database_url or env("DATABASE_URL", "sqlite:///./assistant.db")),
        base=Base,
        bus=bus or bus_from_env(),
    )
    if runner is None:
        mode, runner = runner_from_env()
    app.state.mode = mode or "custom"
    app.state.runner = runner
    return app


app = create_app()
