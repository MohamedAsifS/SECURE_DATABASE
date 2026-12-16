"""Redirect older browser URLs to the React frontend."""

from urllib.parse import urlencode

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import RedirectResponse

from app.dependencies import Services

router = APIRouter()

@router.get("/")
@router.get("/connect")
@router.get("/oauth/consent")
async def page(request: Request, services: Services):
    frontend = services.settings.frontend_url
    if frontend is None:
        raise HTTPException(404, "Frontend is not configured")
    path = request.url.path
    target = str(frontend).rstrip("/") + path
    if path == "/oauth/consent" and (authorization := request.query_params.get("authorization_id")):
        target += "?" + urlencode({"authorization_id": authorization})
    return RedirectResponse(
        target,
        headers={"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"},
    )
