"""Safe client errors and diagnostic categories without credential values."""

import logging

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

logger = logging.getLogger("uvicorn.error")


def register_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(RequestValidationError)
    async def invalid_input(request: Request, error: RequestValidationError):
        logger.warning("Request validation failed")
        return JSONResponse({"detail": "Invalid input fields"}, status_code=422)

    @app.exception_handler(Exception)
    async def backend_error(request: Request, error: Exception):
        logger.error("Backend operation failed (%s)", type(error).__name__)
        return JSONResponse({"detail": "Service temporarily unavailable"}, status_code=503)
