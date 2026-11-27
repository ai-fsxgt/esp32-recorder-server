import logging
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import RedirectResponse, Response
from fastapi.templating import Jinja2Templates
from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app import dingtalk
from app.config import settings
from app.db import get_session
from app.models import Device, Meeting, Room, User
from app.security import SESSION_COOKIE, SESSION_TTL, create_token, decode_token, session_user_id
from app.services import ONLINE_WINDOW

logger = logging.getLogger(__name__)
router = APIRouter()
templates = Jinja2Templates(directory=Path(__file__).parent.parent / "templates")

_PAGE_SIZE = 20
_STATE_TTL = timedelta(minutes=10)


def _message_page(request: Request, message: str, status_code: int) -> Response:
    return templates.TemplateResponse(request, "message.html", {"message": message}, status_code=status_code)


@router.get("/rooms/{code}")
async def room_page(code: str, request: Request, session: AsyncSession = Depends(get_session)) -> Response:
    room = await session.scalar(select(Room).where(Room.code == code))
    if room is None:
        return _message_page(request, "会议室不存在", 404)
    if session_user_id(request) is None:
        return RedirectResponse(f"/auth/dingtalk/login?next=/rooms/{code}")
    return templates.TemplateResponse(request, "room.html", {"room": room})


@router.get("/rooms/{code}/data")
async def room_data(
    code: str, request: Request, page: int = Query(1, ge=1), session: AsyncSession = Depends(get_session)
) -> dict[str, Any]:
    if session_user_id(request) is None:
        raise HTTPException(401, "请先登录")
    room = await session.scalar(select(Room).where(Room.code == code))
    if room is None:
        raise HTTPException(404, "会议室不存在")

    devices = (
        await session.scalars(
            select(Device).where(Device.room_id == room.id, Device.last_seen_at >= func.now() - ONLINE_WINDOW)
        )
    ).all()
    recording = [d for d in devices if d.recorder_state in ("recording", "paused")]
    if recording:
        live = {"state": "recording", "recording_sec": max(d.recording_sec or 0 for d in recording)}
    elif any(d.pending_uploads for d in devices):
        live = {"state": "uploading"}
    else:
        live = {"state": "idle"}

    meetings = (
        await session.scalars(
            select(Meeting)
            .where(Meeting.room_id == room.id)
            .order_by(Meeting.started_at.desc())
            .offset((page - 1) * _PAGE_SIZE)
            .limit(_PAGE_SIZE + 1)
        )
    ).all()
    return {
        "live": live,
        "meetings": [
            {
                "id": m.id,
                "started_at": m.started_at.isoformat(),
                "duration_sec": m.duration_sec,
                "status": m.status,
                "view_url": m.view_url if m.status == "completed" else None,
            }
            for m in meetings[:_PAGE_SIZE]
        ],
        "has_more": len(meetings) > _PAGE_SIZE,
    }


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
