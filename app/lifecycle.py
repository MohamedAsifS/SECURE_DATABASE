"""Shared services, bounded database work, and startup/shutdown steps."""

import logging
from collections.abc import Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass
from typing import Any, TypeVar

import anyio
from fastmcp.server.auth.providers.supabase import SupabaseProvider
from starlette.applications import Starlette

from app.auth import VerifiedAccountProvider
from app.config import Settings, get_settings
from app.services.browser_auth import BrowserAuth
from app.services.connections import ConnectionStore
from app.services.migrations import upgrade_database

logger = logging.getLogger("uvicorn.error")
T = TypeVar("T")


@dataclass
class AppServices:
    settings: Settings
    store: ConnectionStore
    auth: SupabaseProvider
    browser_auth: BrowserAuth
    database_limiter: anyio.CapacityLimiter

    async def run_database_operation(self, operation: Callable[..., T], *args: Any) -> T:
        """Run blocking database work in a thread, within the per-process limit."""
        return await anyio.to_thread.run_sync(operation, *args, limiter=self.database_limiter)


def create_services(settings=None, store=None, auth=None) -> AppServices:
    logger.info("Startup 1/5: validating configuration")
    settings = settings if settings is not None else get_settings()
    limiter = anyio.CapacityLimiter(settings.max_concurrent_queries)
    try:
        store = store if store is not None else ConnectionStore(settings)
    except Exception as error:
        logger.error("Storage setup failed (%s)", type(error).__name__)
        raise RuntimeError(
            "Storage setup failed. Check SESSION_DATABASE_URL and SESSION_ENCRYPTION_SECRET."
        ) from None

    async def account_is_verified(user_id: str) -> bool:
        return await anyio.to_thread.run_sync(store.account_is_verified, user_id, limiter=limiter)

    logger.info("Startup 2/5: configuring Supabase authentication")
    try:
        auth = auth if auth is not None else VerifiedAccountProvider(settings, account_is_verified)
    except Exception as error:
        store.close()
        logger.error("Authentication setup failed (%s)", type(error).__name__)
        raise RuntimeError(
            "Authentication setup failed. Check SUPABASE_PROJECT_URL, BASE_URL "
            "and SUPABASE_JWT_ALGORITHM."
        ) from None
    return AppServices(settings, store, auth, BrowserAuth(settings, store), limiter)


def create_lifespan(services: AppServices, mcp_app: Starlette):
    @asynccontextmanager
    async def lifespan(app):
        try:
            if services.settings.run_startup_migrations:
                logger.info("Startup 3/5: applying pending Alembic migrations")
                try:
                    await services.run_database_operation(upgrade_database, services.settings)
                except Exception as error:
                    code = getattr(getattr(error, "orig", None), "sqlstate", None)
                    logger.error("Migration failed (%s, SQLSTATE=%s)", type(error).__name__, code)
                    raise RuntimeError(
                        "Alembic migration failed. Check MIGRATION_DATABASE_URL uses the Supabase "
                        "database owner with permission to create schemas, tables and roles."
                    ) from None
            else:
                logger.info("Startup 3/5: skipping startup migrations")
            logger.info("Startup 4/5: checking connection storage")
            try:
                await services.run_database_operation(services.store.ping)
            except Exception as error:
                logger.error("Storage check failed (%s)", type(error).__name__)
                raise RuntimeError(
                    "Connection storage is unavailable. Check SESSION_DATABASE_URL, "
                    "database access and the Alembic migration status."
                ) from None
            async with mcp_app.lifespan(app):
                logger.info("Startup 5/5: ready; MCP endpoint is /mcp")
                yield
        finally:
            logger.info("Shutdown: closing connection storage")
            await services.run_database_operation(services.store.close)

    return lifespan
