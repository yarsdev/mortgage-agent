from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.core.config import Settings, get_settings
from app.core.logging import setup_logging
from app.repositories.pool import Database
from app.routes import applications, health, loans
from app.temporal.client import TemporalGateway, TemporalWorkflowClient


@asynccontextmanager
async def lifespan(app: FastAPI):
    setup_logging()
    database = Database(app.state.settings)
    app.state.db = database
    temporal = app.state.temporal_override or TemporalWorkflowClient(app.state.settings)
    app.state.temporal = temporal
    await database.open()
    try:
        yield
    finally:
        await temporal.close()
        await database.close()


def create_app(
    settings: Settings | None = None,
    temporal: TemporalGateway | None = None,
) -> FastAPI:
    app_settings = settings or get_settings()
    app = FastAPI(title=app_settings.app_name, lifespan=lifespan)
    app.state.settings = app_settings
    app.state.temporal_override = temporal
    app.include_router(health.router)
    app.include_router(loans.router)
    app.include_router(applications.router)
    return app


app = create_app()
