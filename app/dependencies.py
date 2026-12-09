"""Typed access to the services shared by FastAPI routes."""

from typing import Annotated

from fastapi import Depends, Request

from app.lifecycle import AppServices


def get_services(request: Request) -> AppServices:
    return request.app.state.services


Services = Annotated[AppServices, Depends(get_services)]
