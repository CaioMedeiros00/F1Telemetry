"""Database engine and session management."""

from collections.abc import Iterator

from fastapi import Request
from sqlalchemy import Engine, create_engine, text
from sqlalchemy.orm import Session, sessionmaker

POSTGRES_CONNECT_TIMEOUT_S = 3


def build_engine(database_url: str) -> Engine:
    connect_args = {}
    if database_url.startswith("postgresql"):
        # Without a timeout an unreachable server can block a request for minutes.
        connect_args["connect_timeout"] = POSTGRES_CONNECT_TIMEOUT_S
    # pool_pre_ping avoids handing out connections that PostgreSQL has already closed.
    return create_engine(database_url, pool_pre_ping=True, connect_args=connect_args)


def build_session_factory(engine: Engine) -> sessionmaker[Session]:
    return sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


def is_database_reachable(engine: Engine) -> bool:
    try:
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
        return True
    except Exception:
        return False


def get_db(request: Request) -> Iterator[Session]:
    """FastAPI dependency yielding a session bound to the app's engine."""
    session = request.app.state.session_factory()
    try:
        yield session
    finally:
        session.close()
