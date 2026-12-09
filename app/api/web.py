"""Browser pages, public configuration, and static assets."""

from pathlib import Path

from fastapi import APIRouter, FastAPI
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from app.dependencies import Services

WEB_DIRECTORY = Path(__file__).resolve().parents[1] / "web"
router = APIRouter()


@router.get("/config")
async def public_config(services: Services):
    return {
        "url": str(services.settings.supabase_project_url).rstrip("/"),
        "key": services.settings.supabase_publishable_key,
        "local_postgres_enabled": services.settings.local_postgres_enabled,
    }


@router.get("/")
@router.get("/connect")
@router.get("/oauth/consent")
async def page():
    return FileResponse(
        WEB_DIRECTORY / "templates" / "index.html",
        headers={"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"},
    )


def register_web_routes(app: FastAPI) -> None:
    app.include_router(router)
    app.mount("/static", StaticFiles(directory=WEB_DIRECTORY / "static"), name="static")
