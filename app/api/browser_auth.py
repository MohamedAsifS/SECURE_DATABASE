"""Cookie-authenticated endpoints used by the React frontend."""

from typing import Annotated, Literal

from fastapi import APIRouter, Depends, FastAPI, HTTPException, Path, Request, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from app.dependencies import Services
from app.services.browser_auth import ACCOUNT_AGE, RECOVERY_AGE, BrowserSession, auth_error


def allowed_browser_origin(request: Request, services: Services):
    origin = request.headers.get("origin")
    allowed = {str(services.settings.base_url).rstrip("/")}
    if services.settings.frontend_url:
        allowed.add(str(services.settings.frontend_url).rstrip("/"))
    if origin is not None:
        if origin in allowed:
            return
    elif (
        request.method in ("GET", "HEAD")
        and request.headers.get("sec-fetch-site") != "cross-site"
    ):
        return
    raise auth_error(403, "invalid_origin")


router = APIRouter(prefix="/api/auth", dependencies=[Depends(allowed_browser_origin)])


class Email(BaseModel):
    email: str = Field(min_length=3, max_length=254, pattern=r"^[^\s@]+@[^\s@]+$")


class Credentials(Email):
    password: str = Field(min_length=1, max_length=1024)


class Verification(Email):
    token: str = Field(pattern=r"^[0-9]{6,10}$")
    purpose: Literal["signup", "recovery"]


class Password(BaseModel):
    password: str = Field(min_length=8, max_length=1024)


class Consent(BaseModel):
    action: Literal["approve", "deny"]


class Refresh(BaseModel):
    rejected_expiry: int | None = None


class SessionEnded(HTTPException):
    def __init__(self, purpose="account"):
        self.purpose = purpose
        super().__init__(401, detail={"code": "session_ended"})


def cookie_settings(services, purpose):
    base_url = services.settings.base_url
    secure = base_url.scheme == "https" or base_url.host not in ("127.0.0.1", "localhost")
    if purpose == "recovery":
        return (
            "__Host-sdb_recovery" if secure else "sdb_recovery", "/", secure, RECOVERY_AGE,
        )
    return ("__Host-sdb_session" if secure else "sdb_session", "/", secure, ACCOUNT_AGE)


def cookie_id(request, services, purpose="account"):
    return request.cookies.get(cookie_settings(services, purpose)[0])


def clear_cookie(response, services, purpose):
    name, path, secure, _ = cookie_settings(services, purpose)
    response.delete_cookie(name, path=path, secure=secure, httponly=True, samesite="lax")


async def current_session(request, services, rejected_expiry=None):
    session = await services.run_database_operation(
        services.browser_auth.session, cookie_id(request, services), rejected_expiry
    )
    if session is None:
        raise SessionEnded()
    if not await services.run_database_operation(
        services.store.account_is_verified, session.user_id
    ):
        await services.run_database_operation(
            services.browser_auth.revoke, cookie_id(request, services)
        )
        raise SessionEnded()
    return session


async def authenticated_browser(request: Request, services: Services) -> BrowserSession:
    return await current_session(request, services)


Account = Annotated[BrowserSession, Depends(authenticated_browser)]
AuthorizationId = Annotated[str, Path(pattern=r"^[A-Za-z0-9_-]{1,128}$")]


async def upstream(services, method, path, body=None, access_token=None):
    return await services.run_database_operation(
        services.browser_auth.request, method, path, body, access_token
    )


async def issue(request, response, services, result, purpose="account"):
    session_id, session = await services.run_database_operation(
        services.browser_auth.issue, result, purpose, cookie_id(request, services, purpose)
    )
    name, path, secure, lifetime = cookie_settings(services, purpose)
    response.set_cookie(
        name, session_id, max_age=lifetime, path=path, secure=secure, httponly=True, samesite="lax"
    )
    return session.public() if purpose == "account" else {"recovery": True}


@router.post("/login")
async def login(body: Credentials, request: Request, response: Response, services: Services):
    result = await upstream(services, "POST", "/token?grant_type=password", body.model_dump())
    return await issue(request, response, services, result)


@router.post("/signup", status_code=202)
async def signup(body: Credentials, services: Services):
    if len(body.password) < 8:
        raise auth_error(422, "weak_password")
    try:
        result = await upstream(services, "POST", "/signup", body.model_dump())
    except HTTPException as error:
        if error.detail["code"] != "user_already_exists":
            raise
    else:
        if result.get("access_token"):
            await upstream(services, "POST", "/logout?scope=local",
                           access_token=result["access_token"])
            raise auth_error(503, "verification_unavailable")
    return {"accepted": True}


@router.post("/resend", status_code=202)
async def resend(body: Email, services: Services):
    try:
        await upstream(services, "POST", "/resend", body.model_dump() | {"type": "signup"})
    except HTTPException as error:
        if error.detail["code"] not in ("user_not_found", "user_already_exists"):
            raise
    return {"accepted": True}


@router.post("/recover", status_code=202)
async def recover(body: Email, services: Services):
    try:
        await upstream(services, "POST", "/recover", body.model_dump())
    except HTTPException as error:
        if error.detail["code"] != "user_not_found":
            raise
    return {"accepted": True}


@router.post("/verify")
async def verify(body: Verification, request: Request, response: Response, services: Services):
    result = await upstream(
        services, "POST", "/verify",
        {"email": body.email, "token": body.token, "type": body.purpose},
    )
    purpose = "recovery" if body.purpose == "recovery" else "account"
    return await issue(request, response, services, result, purpose)


@router.get("/session")
async def session(account: Account):
    return account.public()


@router.post("/refresh")
async def refresh(body: Refresh, request: Request, services: Services):
    account = await current_session(request, services, rejected_expiry=body.rejected_expiry)
    return account.public()


@router.post("/logout", status_code=204)
async def logout(request: Request, response: Response, services: Services):
    await services.run_database_operation(
        services.browser_auth.revoke, cookie_id(request, services)
    )
    clear_cookie(response, services, "account")


@router.post("/recovery/password", status_code=204)
async def reset_password(body: Password, request: Request, response: Response, services: Services):
    changed = await services.run_database_operation(
        services.browser_auth.reset_password,
        cookie_id(request, services, "recovery"),
        body.password,
    )
    if not changed:
        raise SessionEnded("recovery")
    clear_cookie(response, services, "recovery")


async def consent_request(services, method, path, account, body=None):
    try:
        return await upstream(services, method, path, body, account.access_token)
    except HTTPException as error:
        if error.status_code == 401 and error.detail["code"] in ("bad_jwt", "session_expired"):
            raise HTTPException(
                401, {"code": "session_expired", "expires_at": account.expires_at}
            ) from None
        raise


@router.get("/consent/{authorization_id}")
async def consent_details(authorization_id: AuthorizationId, account: Account, services: Services):
    path = f"/oauth/authorizations/{authorization_id}"
    result = await consent_request(services, "GET", path, account)
    if "redirect_url" in result:
        return {"redirect_url": result["redirect_url"]}
    return {
        "client_name": (result.get("client") or {}).get("name") or "MCP client",
        "scope": result.get("scope") or "",
        "redirect_uri": result.get("redirect_uri") or "",
    }


@router.post("/consent/{authorization_id}")
async def consent_decide(
    authorization_id: AuthorizationId, body: Consent, account: Account, services: Services,
):
    path = f"/oauth/authorizations/{authorization_id}/consent"
    result = await consent_request(services, "POST", path, account, body.model_dump())
    return {"redirect_url": result["redirect_url"]}


def register_routes(app: FastAPI):
    app.include_router(router)

    @app.exception_handler(SessionEnded)
    async def end_session(request: Request, error: SessionEnded):
        response = JSONResponse({"detail": error.detail}, status_code=401)
        clear_cookie(response, request.app.state.services, error.purpose)
        return response
