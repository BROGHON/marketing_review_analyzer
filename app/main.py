import logging
import sqlite3

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from app.config import get_settings
from app.llm.client import ProviderError, ProviderTimeout
from app.request_limits import RequestLimits
from app.services.database import ReviewConflict
from app.routers.analysis import router

settings = get_settings()
app = FastAPI(title=settings.app_name, version="0.1.0", description="Batch customer feedback ingestion and analysis API")
app.include_router(router)
app.add_middleware(RequestLimits)


@app.exception_handler(ProviderError)
async def provider_error(request: Request, exc: ProviderError) -> JSONResponse:
    status = 504 if isinstance(exc, ProviderTimeout) else 502
    logging.getLogger(__name__).warning("Classification failed on %s (%s)", request.url.path, status)
    return JSONResponse({"detail": str(exc)}, status_code=status)


@app.exception_handler(ReviewConflict)
async def review_conflict(request: Request, exc: ReviewConflict) -> JSONResponse:
    return JSONResponse({"detail": str(exc)}, status_code=409)


@app.exception_handler(sqlite3.OperationalError)
async def storage_error(request: Request, exc: sqlite3.OperationalError) -> JSONResponse:
    name = getattr(exc, "sqlite_errorname", "UNKNOWN")
    logging.getLogger(__name__).error("SQLite failure on %s (%s)", request.url.path, name)
    if name.startswith(("SQLITE_BUSY", "SQLITE_LOCKED")):
        return JSONResponse({"detail": "Storage busy"}, status_code=503, headers={"Retry-After": "1"})
    return JSONResponse({"detail": "Storage unavailable"}, status_code=500)


@app.get("/", tags=["meta"])
def root() -> dict[str, str]:
    return {"name": settings.app_name, "docs": "/docs", "health": "/health"}
