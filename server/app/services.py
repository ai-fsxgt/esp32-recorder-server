import re
import secrets
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.models import FirmwareRelease, Room

BEIJING = ZoneInfo("Asia/Shanghai")

# Devices send a heartbeat every 60 s; three missed ones mean offline.
ONLINE_WINDOW = timedelta(seconds=180)

VERSION_PATTERN = re.compile(r"^\d+\.\d+\.\d+$")


def scan_url(scan_code: str) -> str:
    return f"{settings.public_base_url}/m/{scan_code}"


def unsubscribe_url(room: Room) -> str:
    return f"{settings.public_base_url}/rooms/{room.code}/unsubscribe"


def format_started_at(started_at: datetime) -> str:
    local = started_at.astimezone(BEIJING)
    return f"{local.month}月{local.day}日 {local:%H:%M}"


def format_duration(sec: int) -> str:
    h, m = sec // 3600, sec % 3600 // 60
    return f"{h}小时{m}分钟" if h else f"{m}分钟" if m else f"{sec}秒"


async def get_or_create_room(session: AsyncSession, name: str) -> Room:
    room = await session.scalar(select(Room).where(Room.name == name))
    if room is not None:
        return room
    await session.execute(
        pg_insert(Room).values(name=name, code=secrets.token_urlsafe(6)).on_conflict_do_nothing(index_elements=["name"])
    )
    return await session.scalar(select(Room).where(Room.name == name))


def parse_version(version: str) -> tuple[int, ...]:
    return tuple(int(part) for part in version.split("."))


async def latest_firmware_version(session: AsyncSession) -> str | None:
    versions = (await session.scalars(select(FirmwareRelease.version))).all()
    return max(versions, key=parse_version, default=None)
