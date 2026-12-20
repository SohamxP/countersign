from pathlib import Path

from fastapi import FastAPI

from app.api.health import router
from app.api.ui import install_ui
from app.api.workflow import router as workflow
from app.config import Settings
from app.database import lifespan
from app.schemas import shared_components


def create_app(settings: Settings | None = None) -> FastAPI:
    app = FastAPI(title="Countersign", version="0.1.0", lifespan=lifespan)
    app.state.settings = settings or Settings()
    app.include_router(router, prefix="/api")
    app.include_router(workflow, prefix="/api")
    install_ui(app, Path(__file__).resolve().parents[2] / "static")
    app.openapi()["components"]["schemas"].update(shared_components())
    return app


app = create_app()
