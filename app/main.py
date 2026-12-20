from fastapi import FastAPI
from contextlib import asynccontextmanager
from app.core.logging import setup_logging
from app.routers import healthcheck

@asynccontextmanager
async def lifespan(app: FastAPI):
    setup_logging()
    yield

app = FastAPI(title='mortgage-agent-pipeline', lifespan=lifespan)

app.include_router(healthcheck.router)
