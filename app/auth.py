"""Identity derived only from verified Supabase tokens."""

import logging
from collections.abc import Awaitable, Callable
from uuid import UUID

from fastapi import HTTPException, Request
from fastmcp.exceptions import ToolError
from fastmcp.server.auth import AccessToken
from fastmcp.server.auth.providers.supabase import SupabaseProvider
from fastmcp.server.dependencies import get_access_token


class VerifiedAccountProvider(SupabaseProvider):
    """Verify JWTs, then check the account's confirmation status with Supabase Auth."""

    def __init__(self, settings, account_is_verified: Callable[[str], Awaitable[bool]]):
        project_url = str(settings.supabase_project_url).rstrip("/")
        super().__init__(
            project_url=project_url,
            base_url=str(settings.base_url).rstrip("/"),
            algorithm=settings.supabase_jwt_algorithm,
        )
        self.account_is_verified = account_is_verified

    async def verify_token(self, token: str) -> AccessToken | None:
        access_token = await super().verify_token(token)
        if access_token is None or access_token.claims.get("is_anonymous") is True:
            return None
        try:
            if await self.account_is_verified(subject(access_token)):
                return access_token
        except Exception as error:
            logging.getLogger("uvicorn.error").warning(
                "Supabase account verification failed (%s)", type(error).__name__
            )
        return None


def subject(token):
    if token is None:
        raise ValueError("Authentication required")
    return str(UUID(token.claims.get("sub", "")))


def mcp_user():
    try:
        return subject(get_access_token())
    except (ValueError, AttributeError, TypeError):
        raise ToolError("Authentication required") from None


async def api_user(request: Request):
    from app.dependencies import get_services

    services = get_services(request)
    authorization = request.headers.get("authorization")
    if authorization is None:
        from app.api.browser_auth import allowed_browser_origin, cookie_id, current_session

        if cookie_id(request, services):
            allowed_browser_origin(request, services)
        return (await current_session(request, services)).user_id
    scheme, _, value = authorization.partition(" ")
    if scheme.lower() != "bearer" or not value:
        raise HTTPException(401, "Authentication required")
    try:
        token = await services.auth.verify_token(value)
        return subject(token)
    except Exception as error:
        logging.getLogger("uvicorn.error").warning(
            "Authentication verification failed (%s)", type(error).__name__
        )
        raise HTTPException(401, "Invalid or expired authentication") from None
