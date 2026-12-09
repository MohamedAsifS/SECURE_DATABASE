"""Application assembly. Run with: uvicorn app.main:app"""

from fastapi import FastAPI

from app.api import connections, health, web
from app.errors import register_error_handlers
from app.lifecycle import create_lifespan, create_services
from app.mcp.server import create_mcp


def create_app(settings=None, store=None, auth=None) -> FastAPI:
    services = create_services(settings, store, auth)
    mcp = create_mcp(
        services.settings, services.store, services.auth, services.run_database_operation
    )
    mcp_app = mcp.http_app(path="/mcp", stateless_http=True)

    app = FastAPI(title="Secure Database", lifespan=create_lifespan(services, mcp_app))
    app.state.services = services
    register_error_handlers(app)
    app.include_router(health.router)
    app.include_router(connections.router)
    web.register_web_routes(app)

    # Keep this last: FastMCP handles /mcp and OAuth discovery after FastAPI routes.
    app.mount("/", mcp_app)
    return app


app = create_app()
