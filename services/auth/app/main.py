import logging

from fastapi import FastAPI
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from budgetcommon.app import build_app
from budgetcommon.db import Database
from budgetcommon.events import EventBus, bus_from_env
from budgetcommon.security import hash_password
from budgetcommon.settings import env

from .models import Base, User
from .routes import router

log = logging.getLogger("auth")


def seed_admin(app: FastAPI) -> None:
    email, password = env("ADMIN_EMAIL"), env("ADMIN_PASSWORD")
    if not email or not password:
        return
    with app.state.db.SessionLocal() as db:
        if db.scalar(select(User).where(User.email == email.lower())) is None:
            db.add(User(email=email.lower(), password_hash=hash_password(password), role="admin",
                        display_name="Administrator"))
            try:
                db.commit()
                log.info("seeded admin account %s", email)
            except IntegrityError:
                db.rollback()  # another replica seeded it at the same moment; that's fine


def create_app(database_url: str | None = None, bus: EventBus | None = None) -> FastAPI:
    return build_app(
        service="auth",
        prefix="/auth",
        title="Budget Copilot - Auth Service",
        description="Registration, login (JWT issuance) and user profiles.",
        routers=[router],
        db=Database(database_url or env("DATABASE_URL", "sqlite:///./auth.db")),
        base=Base,
        bus=bus or bus_from_env(),
        on_startup=seed_admin,
    )


app = create_app()
