import logging
import os
from typing import Literal

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

router = APIRouter()
logger = logging.getLogger("uvicorn.error")


class Health(BaseModel):
    status: Literal["ok"] = "ok"


class RuntimeHealth(Health):
    ai_mode: Literal["scripted", "live"]


@router.get("/health")
async def health(request: Request) -> RuntimeHealth:
    return RuntimeHealth(ai_mode=request.app.state.settings.ai_mode)


@router.get("/ready")
async def ready(request: Request) -> Health:
    sessions = request.app.state.sessions

    if sessions is None:
        logger.error("DATABASE_URL is not configured")
    else:
        try:
            async with sessions() as session:
                await session.execute(
                    text("SELECT 1 FROM dealpilot.workspaces LIMIT 1")
                )
                return Health()

        except (SQLAlchemyError, OSError) as exc:
            cause = getattr(exc, "orig", exc)
            error = str(cause).lower()

            categories = {
                "permission denied": "Permission denied",
                "certificate verify failed": "TLS verification failed",
                "certificate file": "Certificate file error",
                "password authentication failed": "Authentication failed",
                "tenant or user not found": "Invalid pooler username",
                "network is unreachable": "Network unreachable",
                "timeout": "Connection timeout",
                "could not translate host": "DNS resolution failed",
                "connection refused": "Connection refused",
                "does not exist": "Missing database object",
            }

            reason = next(
                (
                    value for key, value in categories.items()
                    if key in error
                ),
                "Unclassified database error"
            )

            logger.error(
                "Database readiness failed: %s; "
                "exception=%s; certificate_readable=%s",
                reason,
                type(cause).__name__,
                os.access(
                    "/etc/secrets/prod-ca-2021.crt",
                    os.R_OK
                ),
            )

    raise HTTPException(503, "Database unavailable")