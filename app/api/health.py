"""Hosting probes: process availability and connection-storage readiness."""

import logging

from fastapi import APIRouter
from fastapi.responses import JSONResponse

from app.dependencies import Services

logger = logging.getLogger("uvicorn.error")
router = APIRouter()


@router.get("/health")
async def health():
    return {"status": "ok"}


@router.get("/ready")
async def ready(services: Services):
    try:
        await services.run_database_operation(services.store.ping)
    except Exception as error:
        logger.warning("Readiness storage check failed (%s)", type(error).__name__)
        return JSONResponse({"status": "unavailable"}, status_code=503)
    return {"status": "ready"}
