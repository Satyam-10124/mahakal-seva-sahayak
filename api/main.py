from __future__ import annotations

from contextlib import asynccontextmanager

from fastapi import FastAPI

from api.routes import admin, notify, tools, webhooks
from core.logging import setup_logging
from core.queue_db import get_queue_db
from scheduler.jobs import start_scheduler, stop_scheduler
from sheets.catalog import get_catalog_service

logger = setup_logging("api.main")


@asynccontextmanager
async def lifespan(_app: FastAPI):
    await get_queue_db().init()
    await get_catalog_service().refresh()
    start_scheduler()
    logger.info("Mahakal Seva Sahayak API started")
    try:
        yield
    finally:
        stop_scheduler()
        logger.info("Mahakal Seva Sahayak API stopped")


app = FastAPI(
    title="Mahakal Seva Sahayak API",
    version="1.0.0",
    lifespan=lifespan,
)

app.include_router(tools.router)
app.include_router(webhooks.router)
app.include_router(notify.router)
app.include_router(admin.router)
