from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.core.config import Settings, get_settings
from app.core.logging import setup_logging
from app.db.pool import Database
from app.routes import health, loans
from app.services.loans import LoanService


@asynccontextmanager
async def lifespan(app: FastAPI):
    setup_logging()
    database = Database(app.state.settings)
    app.state.db = database
    app.state.loan_service = LoanService(database)
    await database.open()
    try:
        yield
    finally:
        await database.close()


def create_app(settings: Settings | None = None) -> FastAPI:
    app_settings = settings or get_settings()
    app = FastAPI(title=app_settings.app_name, lifespan=lifespan)
    app.state.settings = app_settings
    app.include_router(health.router)
    app.include_router(loans.router)
    return app


app = create_app()
