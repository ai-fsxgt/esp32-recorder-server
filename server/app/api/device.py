import re
import secrets
from datetime import datetime
from pathlib import Path
from typing import Annotated, Any, BinaryIO

from fastapi import APIRouter, Depends, Form, HTTPException, Request, UploadFile
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_session
from app.models import Device, FirmwareRelease, LogFile, LogReport, Meeting, Room
from app.services import BEIJING, ChipRev, get_or_create_room, latest_firmware_version, scan_url
from app.storage import storage

router = APIRouter()

_RECORDING_NAME = re.compile(r"^REC_(\d{8}_\d{6})\.ogg$")
# An Ogg page is at most 65307 bytes, so the last page lies within this many bytes of the end.
_OGG_MAX_PAGE_SIZE = 65536

DeviceId = Annotated[str, Form(min_length=1, max_length=32)]
RoomName = Annotated[str, Form(max_length=100)]
FirmwareVersion = Annotated[str, Form(max_length=32)]


class Announcement(BaseModel):
    device_id: str = Field(min_length=1, max_length=32)
    room_name: str = Field(max_length=100)
    firmware_version: str = Field(max_length=32)
    file_name: str = Field(max_length=64)
    duration_sec: int = Field(ge=0)


class Heartbeat(BaseModel):
    device_id: str = Field(min_length=1, max_length=32)
    room_name: str = Field(max_length=100)
    firmware_version: str = Field(max_length=32)
    ip: str = Field(max_length=64)
    rssi: int | None
    uptime_sec: int
    reset_reason: str = Field(max_length=32)
    recorder_state: str = Field(max_length=16)
    recording_sec: int
    sd_total_mb: int
    sd_free_mb: int


async def _register_device(
    session: AsyncSession, device_id: str, room_name: str, firmware_version: str, status: dict[str, Any]
) -> Room:
    """Upsert the device and return its room. Devices without a room name get a room of their own."""
    room = await get_or_create_room(session, room_name.strip() or device_id)
    values = {"room_id": room.id, "firmware_version": firmware_version, "last_seen_at": func.now(), **status}
    await session.execute(
        pg_insert(Device)
        .values(device_id=device_id, **values)
        .on_conflict_do_update(index_elements=[Device.device_id], set_=values)
    )
    return room


def _started_at(file_name: str) -> datetime:
    match = _RECORDING_NAME.match(file_name)
    if match is None:
        raise HTTPException(400, "录音文件名格式错误")
    return datetime.strptime(match[1], "%Y%m%d_%H%M%S").replace(tzinfo=BEIJING)


def _ogg_duration_sec(data: BinaryIO, size: int) -> int:
    """Opus counts samples at 48 kHz, and the last page's granule position is the total."""
    data.seek(max(size - _OGG_MAX_PAGE_SIZE, 0))
    tail = data.read()
    data.seek(0)
    page = tail.rfind(b"OggS")
    if page < 0:
        raise HTTPException(400, "录音文件格式错误")
    return int.from_bytes(tail[page + 6 : page + 14], "little") // 48000


@router.post("/api/recordings/announce")
async def announce_recording(body: Announcement, session: AsyncSession = Depends(get_session)) -> dict[str, str]:
    """Called when a meeting ends, before its upload, to get the meeting's QR code URL."""
    started_at = _started_at(body.file_name)
    room = await _register_device(session, body.device_id, body.room_name, body.firmware_version, {})
    await session.execute(
        pg_insert(Meeting)
        .values(
            room_id=room.id,
            device_id=body.device_id,
            firmware_version=body.firmware_version,
            file_name=body.file_name,
            scan_code=secrets.token_urlsafe(8),
            started_at=started_at,
            duration_sec=body.duration_sec,
            status="announced",
        )
        .on_conflict_do_nothing(index_elements=["device_id", "file_name"])
    )
    scan_code = await session.scalar(
        select(Meeting.scan_code).where(Meeting.device_id == body.device_id, Meeting.file_name == body.file_name)
    )
    await session.commit()
    return {"qr_url": scan_url(scan_code)}


@router.post("/api/recordings")
async def upload_recording(
    device_id: DeviceId,
    firmware_version: FirmwareVersion,
    file: UploadFile,
    room_name: RoomName = "",
    session: AsyncSession = Depends(get_session),
) -> dict[str, bool]:
    started_at = _started_at(file.filename or "")
    status = await session.scalar(
        select(Meeting.status).where(Meeting.device_id == device_id, Meeting.file_name == file.filename)
    )
    # No row locks or pooled connection are held while the file streams to storage.
    await session.commit()
    # Devices resend a file when the response got lost; keep the first copy.
    received = status not in (None, "announced")
    key = f"recordings/{device_id}/{file.filename}"
    if not received:
        duration_sec = _ogg_duration_sec(file.file, file.size)
        await storage.put_stream(key, file.file, file.size, "audio/ogg")

    room = await _register_device(session, device_id, room_name, firmware_version, {})
    if not received:
        recording = {
            "duration_sec": duration_sec,
            "wav_size": file.size,
            "wav_key": key,
            "status": "uploaded",
            "next_run_at": func.now(),
        }
        await session.execute(
            pg_insert(Meeting)
            .values(
                room_id=room.id,
                device_id=device_id,
                firmware_version=firmware_version,
                file_name=file.filename,
                scan_code=secrets.token_urlsafe(8),
                started_at=started_at,
                **recording,
            )
            .on_conflict_do_update(
                index_elements=["device_id", "file_name"], set_=recording, where=Meeting.status == "announced"
            )
        )
    await session.commit()
    return {"ok": True}


@router.post("/api/heartbeat")
async def heartbeat(body: Heartbeat, session: AsyncSession = Depends(get_session)) -> dict[str, bool]:
    status = body.model_dump(exclude={"device_id", "room_name", "firmware_version"})
    await _register_device(session, body.device_id, body.room_name, body.firmware_version, status)
    await session.commit()
    return {"ok": True}


@router.post("/api/logs")
async def upload_logs(
    device_id: DeviceId,
    firmware_version: FirmwareVersion,
    files: list[UploadFile],
    room_name: RoomName = "",
    session: AsyncSession = Depends(get_session),
) -> dict[str, bool]:
    await _register_device(session, device_id, room_name, firmware_version, {})
    report = LogReport(device_id=device_id, room_name=room_name, firmware_version=firmware_version)
    session.add(report)
    await session.flush()
    for file in files:
        file_name = Path(file.filename or "log.txt").name
        key = f"logs/{device_id}/{report.id}/{file_name}"
        await storage.put_stream(key, file.file, file.size, "text/plain; charset=utf-8")
        session.add(LogFile(report_id=report.id, file_name=file_name, size=file.size, object_key=key))
    await session.commit()
    return {"ok": True}


@router.get("/api/firmware/latest")
async def latest_firmware(
    request: Request, chip_rev: ChipRev = ChipRev.V3, session: AsyncSession = Depends(get_session)
) -> dict[str, str]:
    # 0.0.0 is below every device version, so devices show "up to date" while no firmware is uploaded.
    version = await latest_firmware_version(session, chip_rev) or "0.0.0"
    # Served from the host the device already reaches, whatever the public domain is.
    return {"version": version, "url": f"{str(request.base_url).rstrip('/')}/firmware/rev{chip_rev}/{version}.bin"}


@router.get("/firmware/rev{chip_rev}/{version}.bin")
async def download_firmware(
    chip_rev: ChipRev, version: str, session: AsyncSession = Depends(get_session)
) -> StreamingResponse:
    release = await session.scalar(
        select(FirmwareRelease).where(FirmwareRelease.chip_rev == chip_rev, FirmwareRelease.version == version)
    )
    if release is None:
        raise HTTPException(404, "固件不存在")
    return StreamingResponse(
        storage.iter_range(release.object_key, 0, release.size),
        media_type="application/octet-stream",
        headers={"Content-Length": str(release.size)},
    )
