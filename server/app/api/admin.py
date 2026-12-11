from datetime import UTC, date, datetime, time, timedelta
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, Form, HTTPException, Query, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy import Select, delete, func, or_, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app import dingtalk
from app.api.media import media_path
from app.db import get_session
from app.models import AdminUser, Device, FirmwareRelease, LogReport, Meeting, MeetingRecipient, Room, RoomMember, User
from app.security import ADMIN_TOKEN_TTL, create_token, require_admin, verify_password
from app.services import BEIJING, ONLINE_WINDOW, VERSION_PATTERN, ChipRev, latest_firmware_version, parse_version, scan_url
from app.storage import storage
from app.transcriber.poco import verify_api_key

router = APIRouter(prefix="/admin/api")
protected = APIRouter(dependencies=[Depends(require_admin)])

# First byte of every ESP32 application image.
_ESP_IMAGE_MAGIC = 0xE9
# Image header bytes up to and including min_chip_rev_full (uint16 at offset 15, e.g. 300 for v3.0).
_ESP_IMAGE_HEADER_SIZE = 17


class Pagination(BaseModel):
    page: int
    page_size: int


def _pagination(
    page: Annotated[int, Query(ge=1)] = 1, page_size: Annotated[int, Query(ge=1, le=100)] = 20
) -> Pagination:
    return Pagination(page=page, page_size=page_size)


async def _paginate(session: AsyncSession, stmt: Select, pagination: Pagination) -> tuple[list, int]:
    total = await session.scalar(select(func.count()).select_from(stmt.order_by(None).subquery()))
    rows = (
        await session.execute(stmt.offset((pagination.page - 1) * pagination.page_size).limit(pagination.page_size))
    ).all()
    return rows, total


def _beijing_midnight(day: date) -> datetime:
    return datetime.combine(day, time.min, tzinfo=BEIJING)


class LoginRequest(BaseModel):
    username: str
    password: str


@router.post("/login")
async def login(body: LoginRequest, session: AsyncSession = Depends(get_session)) -> dict[str, str]:
    admin = await session.scalar(select(AdminUser).where(AdminUser.username == body.username))
    if admin is None or not verify_password(body.password, admin.password_hash):
        raise HTTPException(401, "用户名或密码错误")
    return {
        "access_token": create_token("admin", {"sub": admin.username}, ADMIN_TOKEN_TTL),
        "expires_at": (datetime.now(UTC) + ADMIN_TOKEN_TTL).isoformat(),
        "username": admin.username,
    }


@protected.get("/dashboard")
async def dashboard(session: AsyncSession = Depends(get_session)) -> dict[str, Any]:
    online = Device.last_seen_at >= func.now() - ONLINE_WINDOW
    today_date = datetime.now(BEIJING).date()
    today = _beijing_midnight(today_date)
    days = [today_date - timedelta(days=offset) for offset in range(13, -1, -1)]
    meeting_day = func.date(func.timezone(BEIJING.key, Meeting.started_at))
    daily_rows = await session.execute(
        select(meeting_day, func.count()).where(Meeting.started_at >= _beijing_midnight(days[0])).group_by(meeting_day)
    )
    daily_counts = dict(daily_rows.all())
    status_rows = await session.execute(select(Meeting.status, func.count()).group_by(Meeting.status))
    firmware_rows = await session.execute(
        select(Device.firmware_version, func.count()).group_by(Device.firmware_version)
    )
    return {
        "device_total": await session.scalar(select(func.count()).select_from(Device)),
        "device_online": await session.scalar(select(func.count()).where(online)),
        "device_recording": await session.scalar(
            select(func.count()).where(online, Device.recorder_state.in_(("recording", "paused")))
        ),
        "meeting_today": await session.scalar(select(func.count()).where(Meeting.started_at >= today)),
        "meeting_failed": await session.scalar(select(func.count()).where(Meeting.status == "failed")),
        "daily_meetings": [{"date": day.isoformat(), "count": daily_counts.get(day, 0)} for day in days],
        "status_counts": [{"status": status, "count": count} for status, count in status_rows.all()],
        "firmware_counts": [{"version": version, "count": count} for version, count in firmware_rows.all()],
    }


@protected.get("/devices")
async def list_devices(
    status: Literal["online", "offline"] | None = None,
    keyword: str | None = None,
    pagination: Pagination = Depends(_pagination),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    stmt = select(Device, Room.name).join(Room).order_by(Device.last_seen_at.desc())
    online = Device.last_seen_at >= func.now() - ONLINE_WINDOW
    if status == "online":
        stmt = stmt.where(online)
    elif status == "offline":
        stmt = stmt.where(~online)
    if keyword:
        stmt = stmt.where(or_(Device.device_id.ilike(f"%{keyword}%"), Room.name.ilike(f"%{keyword}%")))
    rows, total = await _paginate(session, stmt, pagination)
    now = datetime.now(UTC)
    return {
        "items": [
            {
                "device_id": d.device_id,
                "room_name": room_name,
                "online": d.last_seen_at >= now - ONLINE_WINDOW,
                "firmware_version": d.firmware_version,
                "ip": d.ip,
                "rssi": d.rssi,
                "uptime_sec": d.uptime_sec,
                "reset_reason": d.reset_reason,
                "recorder_state": d.recorder_state,
                "recording_sec": d.recording_sec,
                "sd_total_mb": d.sd_total_mb,
                "sd_free_mb": d.sd_free_mb,
                "poco_bound": d.poco_api_key is not None,
                "first_seen_at": d.first_seen_at,
                "last_seen_at": d.last_seen_at,
            }
            for d, room_name in rows
        ],
        "total": total,
    }


async def _get_device(session: AsyncSession, device_id: str) -> Device:
    device = await session.get(Device, device_id)
    if device is None:
        raise HTTPException(404, "设备不存在")
    return device


class PocoKeyUpdate(BaseModel):
    api_key: str = Field(min_length=1, max_length=255)


@protected.put("/devices/{device_id}/poco-key")
async def bind_poco_key(
    device_id: str, body: PocoKeyUpdate, session: AsyncSession = Depends(get_session)
) -> dict[str, bool]:
    device = await _get_device(session, device_id)
    api_key = body.api_key.strip()
    if not await verify_api_key(api_key):
        raise HTTPException(400, "API Key 鉴权失败，请检查后重试")
    device.poco_api_key = api_key
    await session.commit()
    return {"ok": True}


@protected.delete("/devices/{device_id}/poco-key")
async def unbind_poco_key(device_id: str, session: AsyncSession = Depends(get_session)) -> dict[str, bool]:
    device = await _get_device(session, device_id)
    device.poco_api_key = None
    await session.commit()
    return {"ok": True}


@protected.get("/rooms")
async def list_rooms(
    keyword: str | None = None,
    pagination: Pagination = Depends(_pagination),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    device_count = select(func.count()).where(Device.room_id == Room.id).scalar_subquery()
    member_count = select(func.count()).where(RoomMember.room_id == Room.id).scalar_subquery()
    stmt = select(Room, device_count, member_count).order_by(Room.name)
    if keyword:
        stmt = stmt.where(Room.name.ilike(f"%{keyword}%"))
    rows, total = await _paginate(session, stmt, pagination)
    return {
        "items": [
            {
                "id": r.id,
                "name": r.name,
                "auto_push": r.auto_push,
                "device_count": devices,
                "member_count": members,
                "created_at": r.created_at,
            }
            for r, devices, members in rows
        ],
        "total": total,
    }


async def _get_room(session: AsyncSession, room_id: int) -> Room:
    room = await session.get(Room, room_id)
    if room is None:
        raise HTTPException(404, "会议室不存在")
    return room


class RoomUpdate(BaseModel):
    auto_push: bool


@protected.patch("/rooms/{room_id}")
async def update_room(room_id: int, body: RoomUpdate, session: AsyncSession = Depends(get_session)) -> dict[str, bool]:
    room = await _get_room(session, room_id)
    room.auto_push = body.auto_push
    await session.commit()
    return {"ok": True}


@protected.get("/rooms/{room_id}/members")
async def list_room_members(
    room_id: int, pagination: Pagination = Depends(_pagination), session: AsyncSession = Depends(get_session)
) -> dict[str, Any]:
    stmt = (
        select(RoomMember, User)
        .join(User, User.id == RoomMember.user_id)
        .where(RoomMember.room_id == room_id)
        .order_by(RoomMember.created_at.desc())
    )
    rows, total = await _paginate(session, stmt, pagination)
    return {
        "items": [
            {
                "user_id": user.id,
                "name": user.name,
                "job_number": user.job_number,
                "source": member.source,
                "created_at": member.created_at,
            }
            for member, user in rows
        ],
        "total": total,
    }


class MemberCreate(BaseModel):
    job_number: str = Field(min_length=1, max_length=64)
    name: str = Field(min_length=1, max_length=64)


@protected.post("/rooms/{room_id}/members")
async def add_room_member(
    room_id: int, body: MemberCreate, session: AsyncSession = Depends(get_session)
) -> dict[str, bool]:
    """People who signed in before are found by employee number; others by name in DingTalk, then employee number."""
    await _get_room(session, room_id)
    job_number = body.job_number.strip()
    name = body.name.strip()
    user_id = await session.scalar(select(User.id).where(User.job_number == job_number))
    if user_id is None:
        try:
            namesakes = await dingtalk.search_members(name)
        except dingtalk.DingtalkError as e:
            raise HTTPException(502, str(e)) from e
        member = next((m for m in namesakes if m.job_number == job_number), None)
        if member is None:
            raise HTTPException(404, f"钉钉里没有找到姓名为 {name}、工号为 {job_number} 的成员")
        user_id = await session.scalar(
            pg_insert(User)
            .values(dingtalk_userid=member.userid, name=member.name, job_number=member.job_number)
            .on_conflict_do_update(
                index_elements=[User.dingtalk_userid], set_={"name": member.name, "job_number": member.job_number}
            )
            .returning(User.id)
        )
    await session.execute(
        pg_insert(RoomMember)
        .values(room_id=room_id, user_id=user_id, source="admin")
        .on_conflict_do_nothing(index_elements=["room_id", "user_id"])
    )
    await session.commit()
    return {"ok": True}


@protected.delete("/rooms/{room_id}/members/{user_id}")
async def remove_room_member(
    room_id: int, user_id: int, session: AsyncSession = Depends(get_session)
) -> dict[str, bool]:
    await session.execute(delete(RoomMember).where(RoomMember.room_id == room_id, RoomMember.user_id == user_id))
    await session.commit()
    return {"ok": True}


@protected.get("/meetings")
async def list_meetings(
    room_id: int | None = None,
    device_id: str | None = None,
    status: str | None = None,
    start_date: date | None = None,
    end_date: date | None = None,
    pagination: Pagination = Depends(_pagination),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    stmt = select(Meeting, Room.name).join(Room).order_by(Meeting.started_at.desc())
    if room_id is not None:
        stmt = stmt.where(Meeting.room_id == room_id)
    if device_id:
        stmt = stmt.where(Meeting.device_id == device_id)
    if status:
        stmt = stmt.where(Meeting.status == status)
    if start_date:
        stmt = stmt.where(Meeting.started_at >= _beijing_midnight(start_date))
    if end_date:
        stmt = stmt.where(Meeting.started_at < _beijing_midnight(end_date + timedelta(days=1)))
    rows, total = await _paginate(session, stmt, pagination)
    return {
        "items": [
            {
                "id": m.id,
                "room_id": m.room_id,
                "room_name": room_name,
                "device_id": m.device_id,
                "file_name": m.file_name,
                "started_at": m.started_at,
                "duration_sec": m.duration_sec,
                "wav_size": m.wav_size,
                "status": m.status,
                "error_message": m.error_message,
                "scan_url": scan_url(m.scan_code),
                "audio_url": media_path(m.audio_key, "audio/mpeg")
                if m.audio_key
                else media_path(m.wav_key, "audio/ogg")
                if m.wav_key
                else None,
            }
            for m, room_name in rows
        ],
        "total": total,
    }


@protected.post("/meetings/{meeting_id}/retry")
async def retry_meeting(meeting_id: int, session: AsyncSession = Depends(get_session)) -> dict[str, bool]:
    meeting = await session.get(Meeting, meeting_id)
    if meeting is None:
        raise HTTPException(404, "会议不存在")
    if meeting.status != "failed":
        raise HTTPException(409, "只有处理失败的会议可以重试")
    meeting.status = "uploaded"
    meeting.attempts = 0
    meeting.next_run_at = func.now()
    meeting.locked_until = None
    meeting.error_message = None
    meeting.transcriber = None
    meeting.transcriber_ref = None
    meeting.poco_api_key = None
    meeting.view_url = None
    # Recipients told about the failure hear again once the retry finishes.
    await session.execute(
        update(MeetingRecipient).where(MeetingRecipient.meeting_id == meeting_id).values(notified_at=None)
    )
    await session.commit()
    return {"ok": True}


@protected.get("/log-reports")
async def list_log_reports(
    device_id: str | None = None,
    pagination: Pagination = Depends(_pagination),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    stmt = select(LogReport).options(selectinload(LogReport.files)).order_by(LogReport.created_at.desc())
    if device_id:
        stmt = stmt.where(LogReport.device_id == device_id)
    rows, total = await _paginate(session, stmt, pagination)
    return {
        "items": [
            {
                "id": r.id,
                "device_id": r.device_id,
                "room_name": r.room_name,
                "firmware_version": r.firmware_version,
                "created_at": r.created_at,
                "files": [
                    {
                        "file_name": f.file_name,
                        "size": f.size,
                        "url": media_path(f.object_key, "text/plain; charset=utf-8"),
                    }
                    for f in r.files
                ],
            }
            for (r,) in rows
        ],
        "total": total,
    }


@protected.get("/firmware")
async def list_firmware(session: AsyncSession = Depends(get_session)) -> list[dict[str, Any]]:
    releases = (await session.scalars(select(FirmwareRelease).order_by(FirmwareRelease.created_at.desc()))).all()
    return [
        {
            "chip_rev": r.chip_rev,
            "version": r.version,
            "size": r.size,
            "note": r.note,
            "created_at": r.created_at,
            "url": f"/firmware/rev{r.chip_rev}/{r.version}.bin",
        }
        for r in releases
    ]


@protected.post("/firmware")
async def upload_firmware(
    version: Annotated[str, Form()],
    file: UploadFile,
    note: Annotated[str, Form()] = "",
    session: AsyncSession = Depends(get_session),
) -> dict[str, int]:
    if not VERSION_PATTERN.match(version):
        raise HTTPException(400, "版本号格式应为 主版本.次版本.修订号，例如 1.2.0")
    header = await file.read(_ESP_IMAGE_HEADER_SIZE)
    if len(header) < _ESP_IMAGE_HEADER_SIZE or header[0] != _ESP_IMAGE_MAGIC:
        raise HTTPException(400, "不是有效的固件文件")
    rev = int.from_bytes(header[15:17], "little") // 100
    if rev not in ChipRev:
        raise HTTPException(400, f"不支持的芯片版本 v{rev}.x")
    chip_rev = ChipRev(rev)
    latest = await latest_firmware_version(session, chip_rev)
    if latest is not None and parse_version(version) <= parse_version(latest):
        raise HTTPException(400, f"版本号必须高于 v{chip_rev}.x 芯片当前最新版本 {latest}")
    await file.seek(0)

    key = f"firmware/rev{chip_rev}/{version}.bin"
    await storage.put_stream(key, file.file, file.size, "application/octet-stream")
    session.add(FirmwareRelease(chip_rev=chip_rev, version=version, object_key=key, size=file.size, note=note))
    await session.commit()
    return {"chip_rev": chip_rev}


router.include_router(protected)
