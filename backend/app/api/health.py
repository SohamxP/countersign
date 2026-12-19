from typing import Literal

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

router = APIRouter()


class Health(BaseModel):
    status: Literal["ok"] = "ok"


@router.get("/health")
async def health() -> Health:
    return Health()


@router.get("/ready")
async def ready(request: Request) -> Health:
    sessions = request.app.state.sessions
    if sessions is not None:
        try:
            async with sessions() as session:
                await session.execute(
                    text("SELECT 1 FROM dealpilot.workspaces LIMIT 1")
                )
                return Health()
        except (SQLAlchemyError, OSError):
            pass
    raise HTTPException(503, "Database unavailable")
