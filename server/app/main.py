import asyncio
import logging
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
    worker = asyncio.create_task(run_worker()) if settings.task_pull_enabled else None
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
