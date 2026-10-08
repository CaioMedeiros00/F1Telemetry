from typing import Literal

from fastapi import APIRouter, Request
from pydantic import BaseModel

from app.database.connection import is_database_reachable

router = APIRouter(tags=["health"])


class HealthResponse(BaseModel):
    status: Literal["ok", "degraded"]
    version: str
    database: Literal["ok", "unavailable"]


@router.get("/health", response_model=HealthResponse)
def health(request: Request) -> HealthResponse:
    db_ok = is_database_reachable(request.app.state.engine)
    return HealthResponse(
        status="ok" if db_ok else "degraded",
        version=request.app.state.settings.version,
        database="ok" if db_ok else "unavailable",
    )
