import re
from datetime import datetime
from pathlib import Path
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Form, HTTPException, Request, UploadFile
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_session
from app.models import Device, FirmwareRelease, LogFile, LogReport, Meeting, Room
from app.services import BEIJING, get_or_create_room, latest_firmware_version, room_url
from app.storage import storage

router = APIRouter()

_RECORDING_NAME = re.compile(r"^REC_(\d{8}_\d{6})\.wav$")
# Recordings are 16 kHz, 16-bit mono PCM after a 44-byte WAV header.
_WAV_HEADER_SIZE = 44
_WAV_BYTES_PER_SEC = 32000

DeviceId = Annotated[str, Form(min_length=1, max_length=32)]
RoomName = Annotated[str, Form(max_length=100)]
FirmwareVersion = Annotated[str, Form(max_length=32)]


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
    pending_uploads: int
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


@router.post("/api/recordings")
async def upload_recording(
    device_id: DeviceId,
    firmware_version: FirmwareVersion,
    file: UploadFile,
    room_name: RoomName = "",
    session: AsyncSession = Depends(get_session),
) -> dict[str, str]:
    match = _RECORDING_NAME.match(file.filename or "")
    if match is None:
        raise HTTPException(400, "录音文件名格式错误")
    # Devices resend a file when the response got lost; keep the first copy.
    exists = await session.scalar(
        select(Meeting.id).where(Meeting.device_id == device_id, Meeting.file_name == file.filename)
    )
    # No row locks or pooled connection are held while the file streams to storage.
    await session.commit()
    key = f"recordings/{device_id}/{file.filename}"
    if exists is None:
        await storage.put_stream(key, file.file, file.size, "audio/wav")

    room = await _register_device(session, device_id, room_name, firmware_version, {})
    if exists is None:
        await session.execute(
            pg_insert(Meeting)
            .values(
                room_id=room.id,
                device_id=device_id,
                firmware_version=firmware_version,
                file_name=file.filename,
                started_at=datetime.strptime(match[1], "%Y%m%d_%H%M%S").replace(tzinfo=BEIJING),
                duration_sec=max(file.size - _WAV_HEADER_SIZE, 0) // _WAV_BYTES_PER_SEC,
                wav_size=file.size,
                wav_key=key,
                status="uploaded",
            )
            .on_conflict_do_nothing(index_elements=["device_id", "file_name"])
        )
    await session.commit()
    return {"url": room_url(room)}


@router.post("/api/heartbeat")
async def heartbeat(body: Heartbeat, session: AsyncSession = Depends(get_session)) -> dict[str, str]:
    status = body.model_dump(exclude={"device_id", "room_name", "firmware_version"})
    room = await _register_device(session, body.device_id, body.room_name, body.firmware_version, status)
    await session.commit()
    return {"qr_url": room_url(room)}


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
async def latest_firmware(request: Request, session: AsyncSession = Depends(get_session)) -> dict[str, str]:
    version = await latest_firmware_version(session)
    if version is None:
        raise HTTPException(404, "暂无固件")
    # Served from the host the device already reaches, whatever the public domain is.
    return {"version": version, "url": f"{str(request.base_url).rstrip('/')}/firmware/{version}.bin"}


@router.get("/firmware/{version}.bin")
async def download_firmware(version: str, session: AsyncSession = Depends(get_session)) -> StreamingResponse:
    release = await session.scalar(select(FirmwareRelease).where(FirmwareRelease.version == version))
    if release is None:
        raise HTTPException(404, "固件不存在")
    return StreamingResponse(
        storage.iter_range(release.object_key, 0, release.size),
        media_type="application/octet-stream",
        headers={"Content-Length": str(release.size)},
    )
