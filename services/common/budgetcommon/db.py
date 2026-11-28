"""SQLAlchemy engine/session helpers. Each service owns its own database."""
import logging
import time
from collections.abc import Iterator

from fastapi import Request
from sqlalchemy import create_engine
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker
from sqlalchemy.pool import StaticPool

log = logging.getLogger("budgetcommon.db")
_SCHEMA_LOCK_ID = 727_274_001  # arbitrary constant shared by all replicas


class Database:
    def __init__(self, url: str) -> None:
        if url.startswith("sqlite"):
            kwargs = {"connect_args": {"check_same_thread": False}}
            if ":memory:" in url or url == "sqlite://":
                kwargs["poolclass"] = StaticPool  # share one in-memory DB across threads
        else:
            # pool_recycle instead of pool_pre_ping: pre-ping costs a DB round trip on every request.
            kwargs = {"pool_size": 10, "max_overflow": 20, "pool_recycle": 300}
        self.engine = create_engine(url, **kwargs)
        self.SessionLocal = sessionmaker(self.engine, expire_on_commit=False)

    def create_all(self, base: type[DeclarativeBase], wait_seconds: float = 90) -> None:
        """Create tables, tolerating two realities of a cluster:
        - the database may not be accepting connections yet (pods start in any order), and
        - several replicas of a service start at once and would race on CREATE TABLE.
        A transaction-scoped Postgres advisory lock makes replicas take turns; the first
        creates the tables, the rest find them already there."""
        deadline = time.monotonic() + wait_seconds
        while True:
            try:
                with self.engine.begin() as conn:
                    if conn.dialect.name == "postgresql":
                        conn.exec_driver_sql("SELECT pg_advisory_xact_lock(%s)", (_SCHEMA_LOCK_ID,))
                    base.metadata.create_all(conn)
                return
            except OperationalError:
                if time.monotonic() > deadline:
                    raise
                log.warning("database not ready; retrying in 2s")
                time.sleep(2)


def get_session(request: Request) -> Iterator[Session]:
    """FastAPI dependency: a session bound to the app's Database."""
    session: Session = request.app.state.db.SessionLocal()
    try:
        yield session
    finally:
        session.close()
