"""/api/health: liveness and database status for uptime checks."""
import time

from fastapi import APIRouter
from fastapi.responses import JSONResponse
from sqlalchemy import text

from app.core import db

router = APIRouter()
STARTED_AT = time.monotonic()


@router.get("")
async def health() -> JSONResponse:
    """200 `{ status, db, uptime }` when the database answers, 503 otherwise (uptime in seconds)."""
    try:
        async with db.engine.connect() as connection:
            await connection.execute(text("SELECT 1"))
        connected = True
    except Exception:
        connected = False
    return JSONResponse(
        {"status": "ok" if connected else "degraded", "db": "connected" if connected else "disconnected",
         "uptime": round(time.monotonic() - STARTED_AT)},
        status_code=200 if connected else 503,
    )
