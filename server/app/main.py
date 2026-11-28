import asyncio
import logging
import os
import signal
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.responses import JSONResponse
from sqlalchemy.dialects.postgresql import insert as pg_insert
from starlette.types import ASGIApp, Receive, Scope, Send

from app.api import admin, device, media, room
from app.config import settings
from app.db import SessionLocal
from app.models import AdminUser
from app.security import hash_password
from app.storage import storage
from app.worker import run_worker

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
logger = logging.getLogger(__name__)


class UploadLimitMiddleware:
    """Reject recordings beyond the per-process limit before reading the body, so devices back off early."""

    def __init__(self, app: ASGIApp, limit: int) -> None:
        self.app = app
        self.limit = limit
        self.active = 0

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or scope["method"] != "POST" or scope["path"] != "/api/recordings":
            await self.app(scope, receive, send)
            return
        if self.active >= self.limit:
            await JSONResponse({"detail": "服务器繁忙，请稍后重试"}, status_code=503)(scope, receive, send)
            return
        self.active += 1
        try:
            await self.app(scope, receive, send)
        finally:
            self.active -= 1


def _exit_on_worker_failure(task: asyncio.Task) -> None:
    """Stop this process when the worker dies, so uvicorn or docker restarts it with a fresh worker."""
    if task.cancelled():
        return
    logger.error("Worker stopped, shutting down this process", exc_info=task.exception())
    os.kill(os.getpid(), signal.SIGTERM)


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    await storage.ensure_bucket()
    async with SessionLocal() as session:
        await session.execute(
            pg_insert(AdminUser)
            .values(username=settings.admin_username, password_hash=hash_password(settings.admin_password))
            .on_conflict_do_nothing(index_elements=["username"])
        )
        await session.commit()
    worker = None
    if settings.task_pull_enabled:
        worker = asyncio.create_task(run_worker())
        worker.add_done_callback(_exit_on_worker_failure)
    yield
    if worker:
        worker.cancel()
        await asyncio.gather(worker, return_exceptions=True)


app = FastAPI(title="Recorder Server", lifespan=lifespan)
app.add_middleware(UploadLimitMiddleware, limit=settings.max_concurrent_uploads)
app.include_router(device.router)
app.include_router(room.router)
app.include_router(media.router)
app.include_router(admin.router)
