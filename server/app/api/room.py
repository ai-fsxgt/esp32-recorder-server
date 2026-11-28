import logging
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import RedirectResponse, Response
from fastapi.templating import Jinja2Templates
from sqlalchemy import delete, exists, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app import dingtalk
from app.config import settings
from app.db import get_session
from app.models import Meeting, MeetingRecipient, Room, RoomMember, User
from app.security import SESSION_COOKIE, SESSION_TTL, create_token, decode_token, session_user_id
from app.services import format_duration, format_started_at

logger = logging.getLogger(__name__)
router = APIRouter()
templates = Jinja2Templates(directory=Path(__file__).parent.parent / "templates")

_STATE_TTL = timedelta(minutes=10)


def _message_page(request: Request, message: str, status_code: int) -> Response:
    return templates.TemplateResponse(request, "message.html", {"message": message}, status_code=status_code)


def _login_redirect(path: str) -> RedirectResponse:
    return RedirectResponse(f"/auth/dingtalk/login?next={path}")


async def _is_member(session: AsyncSession, room: Room, user_id: int) -> bool:
    """Only rooms with auto push keep members informed, so members of other rooms do not count."""
    if not room.auto_push:
        return False
    return await session.scalar(select(exists().where(RoomMember.room_id == room.id, RoomMember.user_id == user_id)))


@router.get("/m/{code}")
async def scan_page(code: str, request: Request, session: AsyncSession = Depends(get_session)) -> Response:
    """Landing page of a meeting's QR code: signs the visitor up for the meeting's minutes."""
    meeting = await session.scalar(select(Meeting).where(Meeting.scan_code == code))
    if meeting is None:
        return _message_page(request, "二维码无效", 404)
    user_id = session_user_id(request)
    if user_id is None:
        return _login_redirect(f"/m/{code}")
    user = await session.get(User, user_id)
    if user.job_number is None:
        return _message_page(request, "你的钉钉账号没有配置工号，无法接收会议纪要，请联系管理员", 403)

    room = await session.get(Room, meeting.room_id)
    # Scanning again retries a refused grant, e.g. once the person's Poco account is ready.
    await session.execute(
        pg_insert(MeetingRecipient)
        .values(meeting_id=meeting.id, user_id=user.id)
        .on_conflict_do_update(
            index_elements=["meeting_id", "user_id"],
            set_={"grant_error": None},
            where=MeetingRecipient.grant_error.is_not(None),
        )
    )
    if room.auto_push:
        await session.execute(
            pg_insert(RoomMember)
            .values(room_id=room.id, user_id=user.id, source="scan")
            .on_conflict_do_nothing(index_elements=["room_id", "user_id"])
        )
    await session.commit()
    return templates.TemplateResponse(
        request,
        "scan.html",
        {
            "code": code,
            "room": room,
            "started_at": format_started_at(meeting.started_at),
            "duration": format_duration(meeting.duration_sec),
        },
    )


@router.get("/m/{code}/data")
async def scan_data(code: str, request: Request, session: AsyncSession = Depends(get_session)) -> dict[str, Any]:
    user_id = session_user_id(request)
    if user_id is None:
        raise HTTPException(401, "请先登录")
    row = (
        await session.execute(
            select(Meeting, MeetingRecipient)
            .join(MeetingRecipient, MeetingRecipient.meeting_id == Meeting.id)
            .where(Meeting.scan_code == code, MeetingRecipient.user_id == user_id)
        )
    ).first()
    if row is None:
        raise HTTPException(404, "会议不存在")
    meeting, recipient = row
    room = await session.get(Room, meeting.room_id)
    return {
        "status": meeting.status,
        "view_url": meeting.view_url if recipient.granted_at else None,
        "grant_error": recipient.grant_error,
        "member": await _is_member(session, room, user_id),
    }


@router.get("/rooms/{code}/unsubscribe")
async def unsubscribe_page(code: str, request: Request, session: AsyncSession = Depends(get_session)) -> Response:
    room = await session.scalar(select(Room).where(Room.code == code))
    if room is None:
        return _message_page(request, "会议室不存在", 404)
    user_id = session_user_id(request)
    if user_id is None:
        return _login_redirect(f"/rooms/{code}/unsubscribe")
    # Members may leave even while auto push is off, or they would be pushed again once it is back on.
    member = await session.scalar(select(exists().where(RoomMember.room_id == room.id, RoomMember.user_id == user_id)))
    if not member:
        return _message_page(request, f"你不在「{room.name}」的常驻名单中，不会收到自动推送", 200)
    return templates.TemplateResponse(
        request,
        "message.html",
        {
            "message": f"你在「{room.name}」的常驻名单中。",
            "action": f"/rooms/{code}/unsubscribe",
            "button": "不再推送",
        },
    )


@router.post("/rooms/{code}/unsubscribe")
async def unsubscribe(code: str, request: Request, session: AsyncSession = Depends(get_session)) -> Response:
    room = await session.scalar(select(Room).where(Room.code == code))
    if room is None:
        return _message_page(request, "会议室不存在", 404)
    user_id = session_user_id(request)
    if user_id is None:
        return _login_redirect(f"/rooms/{code}/unsubscribe")
    await session.execute(delete(RoomMember).where(RoomMember.room_id == room.id, RoomMember.user_id == user_id))
    await session.commit()
    return _message_page(
        request, f"已退出「{room.name}」的常驻名单，以后的会议不再自动推送。再次扫码会重新加入。", 200
    )


@router.get("/auth/dingtalk/login")
async def dingtalk_login(next: str = "/") -> RedirectResponse:
    # Only same-site paths, so the login cannot be used as an open redirect.
    if not next.startswith("/") or next.startswith("//"):
        next = "/"
    state = create_token("state", {"next": next}, _STATE_TTL)
    return RedirectResponse(dingtalk.authorize_url(f"{settings.public_base_url}/auth/dingtalk/callback", state))


@router.get("/auth/dingtalk/callback")
async def dingtalk_callback(
    request: Request,
    state: str,
    auth_code: str = Query(alias="authCode"),
    session: AsyncSession = Depends(get_session),
) -> Response:
    payload = decode_token("state", state)
    if payload is None:
        return _message_page(request, "登录已过期，请重新扫码", 400)
    try:
        member = await dingtalk.fetch_user(auth_code)
    except dingtalk.DingtalkError as e:
        return _message_page(request, str(e), 403)
    except httpx.HTTPError:
        logger.exception("DingTalk login failed")
        return _message_page(request, "钉钉登录失败，请稍后重试", 502)

    now = datetime.now(UTC)
    user_id = await session.scalar(
        pg_insert(User)
        .values(dingtalk_userid=member.userid, name=member.name, job_number=member.job_number, last_login_at=now)
        .on_conflict_do_update(
            index_elements=[User.dingtalk_userid],
            set_={"name": member.name, "job_number": member.job_number, "last_login_at": now},
        )
        .returning(User.id)
    )
    await session.commit()

    response = RedirectResponse(payload["next"], status_code=302)
    response.set_cookie(
        SESSION_COOKIE,
        create_token("session", {"sub": str(user_id)}, SESSION_TTL),
        max_age=int(SESSION_TTL.total_seconds()),
        httponly=True,
        samesite="lax",
        secure=settings.public_base_url.startswith("https://"),
    )
    return response
