"""Show, save, or remove the signed-in user's database connection."""

import logging
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException

from app.auth import api_user
from app.dependencies import Services
from app.schemas.connections import ConnectionInput

logger = logging.getLogger("uvicorn.error")
router = APIRouter(prefix="/api/connection")
CurrentUser = Annotated[str, Depends(api_user)]


@router.get("")
async def status(services: Services, user: CurrentUser):
    return await services.run_database_operation(services.store.status, user)


@router.put("")
async def connect(body: ConnectionInput, services: Services, user: CurrentUser):
    try:
        return await services.run_database_operation(services.store.connect, user, body)
    except Exception as error:
        logger.warning("Connection save failed (%s)", type(error).__name__)
        raise HTTPException(
            400, "Unable to save connection. Check public host, credentials and TLS."
        ) from None


@router.delete("")
async def disconnect(services: Services, user: CurrentUser):
    return await services.run_database_operation(services.store.disconnect, user)
