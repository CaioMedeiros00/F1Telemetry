"""FastAPI application factory.

Run locally with:  uv run uvicorn app.main:app --app-dir backend --reload
"""

from fastapi import FastAPI

from app.api.routes import health, sessions, telemetry
from app.config import Settings, get_settings
from app.database.connection import build_engine, build_session_factory
from app.storage.telemetry_store import TelemetryStore


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    app = FastAPI(title=settings.app_name, version=settings.version)

    engine = build_engine(settings.database_url)
    app.state.settings = settings
    app.state.engine = engine
    app.state.session_factory = build_session_factory(engine)
    app.state.store = TelemetryStore(settings.data_dir)

    app.include_router(health.router)
    app.include_router(sessions.router)
    app.include_router(telemetry.router)
    return app


app = create_app()
