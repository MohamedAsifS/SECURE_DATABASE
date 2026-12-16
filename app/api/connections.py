"""Show, save, or remove the signed-in user's database connection."""

import logging
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException
from starlette.datastructures import MutableHeaders
from starlette.middleware.cors import CORSMiddleware
from starlette.types import ASGIApp, Receive, Scope, Send

from app.auth import api_user
from app.dependencies import Services
from app.schemas.connections import ConnectionInput

logger = logging.getLogger("uvicorn.error")
router = APIRouter(prefix="/api/connection")
CurrentUser = Annotated[str, Depends(api_user)]


class BrowserApiMiddleware:
    """Scope credentialed CORS and cache controls to browser endpoints."""

    def __init__(self, app: ASGIApp, origin: str | None) -> None:
        self.app = app
        self.connection_app = CORSMiddleware(
            app,
            allow_origins=[origin] if origin else [],
            allow_credentials=True,
            allow_methods=["GET", "POST", "PUT", "DELETE"],
            allow_headers=["Authorization", "Content-Type"],
        )

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http" and (
            scope["path"] == "/api/connection" or scope["path"].startswith("/api/auth/")
        ):
            async def send_no_store(message):
                if message["type"] == "http.response.start":
                    MutableHeaders(scope=message)["Cache-Control"] = "no-store"
                await send(message)

            await self.connection_app(scope, receive, send_no_store)
            return
        await self.app(scope, receive, send)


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
