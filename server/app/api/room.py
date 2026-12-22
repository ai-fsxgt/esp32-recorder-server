import logging
import math
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import RedirectResponse, Response
from fastapi.templating import Jinja2Templates
from sqlalchemy import delete, exists, func, or_, select, update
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
_RECENT_LIMIT = 3
_PAGE_SIZE = 20


def _message_page(request: Request, message: str, status_code: int) -> Response:
    return templates.TemplateResponse(
        request, "message.html", {"message": message, "error": status_code >= 400}, status_code=status_code
    )


def _login_redirect(path: str) -> RedirectResponse:
    return RedirectResponse(f"/auth/dingtalk/login?next={path}")


async def _is_member(session: AsyncSession, room: Room, user_id: int) -> bool:
    """Only rooms with auto push keep members informed, so members of other rooms do not count."""
    if not room.auto_push:
        return False
    return await session.scalar(select(exists().where(RoomMember.room_id == room.id, RoomMember.user_id == user_id)))


@router.get("/m/history")
async def meeting_history(
    request: Request, page: int = Query(1, ge=1), session: AsyncSession = Depends(get_session)
) -> Response:
    user_id = session_user_id(request)
    if user_id is None:
        return _login_redirect("/m/history")
    total = await session.scalar(select(func.count()).where(MeetingRecipient.user_id == user_id))
    return templates.TemplateResponse(
        request,
        "history.html",
        {
            "meetings": await _list_meetings(session, user_id, _PAGE_SIZE, offset=(page - 1) * _PAGE_SIZE),
            "total": total,
            "page": page,
            "pages": max(1, math.ceil(total / _PAGE_SIZE)),
        },
    )


async def _list_meetings(
    session: AsyncSession, user_id: int, limit: int, offset: int = 0, exclude_id: int | None = None
) -> list[dict[str, str]]:
    """Meetings the user receives minutes of, newest first."""
    query = (
        select(Meeting, Room.name)
        .join(MeetingRecipient, MeetingRecipient.meeting_id == Meeting.id)
        .join(Room, Room.id == Meeting.room_id)
        .where(MeetingRecipient.user_id == user_id)
    )
    if exclude_id is not None:
        query = query.where(Meeting.id != exclude_id)
    rows = await session.execute(
        query.order_by(Meeting.started_at.desc(), Meeting.id.desc()).limit(limit).offset(offset)
    )
    return [
        {
            "code": meeting.scan_code,
            "room": room_name,
            "started_at": format_started_at(meeting.started_at),
            "duration": format_duration(meeting.duration_sec),
            "status": meeting.status,
        }
        for meeting, room_name in rows
    ]


@router.get("/m/{code}")
async def scan_page(code: str, request: Request, session: AsyncSession = Depends(get_session)) -> Response:
    """Landing page of a meeting's QR code: signs the visitor up for the meeting's minutes."""
    meeting = await session.scalar(select(Meeting).where(Meeting.scan_code == code))
    if meeting is None:
        return _message_page(request, "二维码无效，请扫描录音机屏幕上显示的会议二维码", 404)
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
        .values(meeting_id=meeting.id, user_id=user.id, scanned_at=func.now())
        .on_conflict_do_update(
            index_elements=["meeting_id", "user_id"],
            set_={"grant_error": None, "scanned_at": func.coalesce(MeetingRecipient.scanned_at, func.now())},
            where=or_(MeetingRecipient.grant_error.is_not(None), MeetingRecipient.scanned_at.is_(None)),
        )
    )
    if room.auto_push:
        await session.execute(
            pg_insert(RoomMember)
            .values(room_id=room.id, user_id=user.id, source="scan")
            .on_conflict_do_nothing(index_elements=["room_id", "user_id"])
        )
    await session.commit()
    return await _meeting_page(request, session, meeting, user.id)


@router.get("/m/{code}/detail")
async def meeting_detail(code: str, request: Request, session: AsyncSession = Depends(get_session)) -> Response:
    """One of the visitor's meetings; unlike scanning, it does not make them a participant or room member."""
    user_id = session_user_id(request)
    if user_id is None:
        return _login_redirect(f"/m/{code}/detail")
    meeting = await session.scalar(
        select(Meeting)
        .join(MeetingRecipient, MeetingRecipient.meeting_id == Meeting.id)
        .where(Meeting.scan_code == code, MeetingRecipient.user_id == user_id)
    )
    if meeting is None:
        return _message_page(request, "没有找到这场会议，或你不是这场会议的纪要接收人", 404)
    # The page asks people without a Poco account to refresh once they have one, so opening it retries the grant.
    await session.execute(
        update(MeetingRecipient)
        .where(
            MeetingRecipient.meeting_id == meeting.id,
            MeetingRecipient.user_id == user_id,
            MeetingRecipient.grant_error.is_not(None),
        )
        .values(grant_error=None)
    )
    await session.commit()
    return await _meeting_page(request, session, meeting, user_id)


async def _meeting_page(request: Request, session: AsyncSession, meeting: Meeting, user_id: int) -> Response:
    # One extra row tells whether there are more meetings than the page shows.
    recent = await _list_meetings(session, user_id, _RECENT_LIMIT + 1, exclude_id=meeting.id)
    return templates.TemplateResponse(
        request,
        "scan.html",
        {
            "code": meeting.scan_code,
            "room": await session.get(Room, meeting.room_id),
            "started_at": format_started_at(meeting.started_at),
            "duration": format_duration(meeting.duration_sec),
            "debug": settings.debug,
            "recent": recent[:_RECENT_LIMIT],
            "more": len(recent) > _RECENT_LIMIT,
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
            "message": f"你在「{room.name}」的常驻名单中，这里以后的会议纪要都会自动发给你。",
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
async def dingtalk_login(request: Request, next: str = "/") -> Response:
    # Only same-site paths, so the login cannot be used as an open redirect.
    if not next.startswith("/") or next.startswith("//"):
        next = "/"
    state = create_token("state", {"next": next}, _STATE_TTL)
    # The DingTalk client signs members in silently through the JSAPI; OAuth always asks for consent.
    if "DingTalk" in request.headers.get("user-agent", ""):
        return templates.TemplateResponse(
            request, "dingtalk_login.html", {"corp_id": settings.dingtalk_corp_id, "state": state}
        )
    return RedirectResponse(dingtalk.authorize_url(f"{settings.public_base_url}/auth/dingtalk/callback", state))


@router.get("/auth/dingtalk/callback")
async def dingtalk_callback(
    request: Request,
    state: str,
    auth_code: str = Query(alias="authCode"),
    session: AsyncSession = Depends(get_session),
) -> Response:
    return await _sign_in(request, session, state, dingtalk.fetch_user, auth_code)


@router.get("/auth/dingtalk/jsapi")
async def dingtalk_jsapi_callback(
    request: Request, state: str, code: str, session: AsyncSession = Depends(get_session)
) -> Response:
    return await _sign_in(request, session, state, dingtalk.fetch_user_by_auth_code, code)


async def _sign_in(
    request: Request,
    session: AsyncSession,
    state: str,
    fetch_user: Callable[[str], Awaitable[dingtalk.DingtalkUser]],
    code: str,
) -> Response:
    payload = decode_token("state", state)
    if payload is None:
        return _message_page(request, "登录已过期，请重新扫码", 400)
    try:
        member = await fetch_user(code)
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


@router.post("/auth/logout")
async def logout(request: Request) -> Response:
    if not settings.debug:
        raise HTTPException(404)
    response = _message_page(request, "已退出登录，重新扫码即可再次登录", 200)
    response.delete_cookie(SESSION_COOKIE)
    return response
