import asyncio
import logging
import tempfile
from datetime import timedelta
from itertools import batched
from pathlib import Path
from typing import Any

from sqlalchemy import and_, func, literal, or_, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app import dingtalk
from app.config import settings
from app.db import SessionLocal
from app.models import Device, Meeting, MeetingRecipient, Room, RoomMember, User
from app.services import BEIJING, format_duration, format_started_at, scan_url, unsubscribe_url
from app.storage import storage
from app.transcriber.base import Transcriber
from app.transcriber.poco import PocoTranscriber

logger = logging.getLogger("worker")

MAX_ATTEMPTS = 5
# A crashed worker's meeting becomes claimable again after this.
PROCESS_LEASE = timedelta(minutes=30)
POLL_INTERVAL = timedelta(seconds=30)
POLLING_STATUSES = ("queued", "transcribing", "summarizing")
FINISHED_STATUSES = ("completed", "failed")
POLL_BATCH = 50
CLEANUP_BATCH = 200
IDLE_SLEEP_SEC = 5
CLEANUP_SLEEP_SEC = 3600
NOTIFY_BATCH = 50
NOTIFY_SLEEP_SEC = 10
PARTICIPANT_SLEEP_SEC = 5
# DingTalk accepts at most this many receivers per work notification.
NOTIFY_RECEIVERS = 100

# Recipients who scanned the QR code but are not listed in the notes yet.
PARTICIPANT_PENDING = (
    MeetingRecipient.scanned_at.is_not(None),
    MeetingRecipient.participant_added_at.is_(None),
    MeetingRecipient.participant_error.is_(None),
)

# One client per Poco account, so each keeps its own access token.
_transcribers: dict[str, Transcriber] = {}


def _transcriber(poco_api_key: str | None) -> Transcriber:
    """Devices and meetings without their own Poco API key use the global one."""
    api_key = poco_api_key or settings.poco_api_key
    if api_key not in _transcribers:
        _transcribers[api_key] = PocoTranscriber(api_key)
    return _transcribers[api_key]


async def _claim_meeting() -> Meeting | None:
    """Take the newest meeting waiting for processing; SKIP LOCKED lets many workers run side by side."""
    async with SessionLocal() as session:
        candidate = (
            select(Meeting.id)
            .where(
                or_(
                    and_(Meeting.status == "uploaded", Meeting.next_run_at <= func.now()),
                    and_(Meeting.status == "processing", Meeting.locked_until < func.now()),
                )
            )
            .order_by(Meeting.started_at.desc())
            .limit(1)
            .with_for_update(skip_locked=True)
            .scalar_subquery()
        )
        meeting = await session.scalar(
            update(Meeting)
            .where(Meeting.id == candidate)
            .values(status="processing", locked_until=func.now() + PROCESS_LEASE, attempts=Meeting.attempts + 1)
            .returning(Meeting)
            .execution_options(synchronize_session=False)
        )
        await session.commit()
        return meeting


async def _transcode(recording: Path, mp3: Path) -> None:
    process = await asyncio.create_subprocess_exec(
        "ffmpeg", "-nostdin", "-loglevel", "error", "-y", "-i", str(recording),
        "-ac", "1", "-ar", "16000", "-b:a", "64k", str(mp3),
        stderr=asyncio.subprocess.PIPE,
    )
    _, stderr = await process.communicate()
    if process.returncode != 0:
        raise RuntimeError(f"ffmpeg failed: {stderr.decode(errors='replace')[-500:]}")


async def _process(meeting: Meeting) -> None:
    async with SessionLocal() as session:
        room_name = await session.scalar(select(Room.name).where(Room.id == meeting.room_id))
        poco_api_key = await session.scalar(select(Device.poco_api_key).where(Device.device_id == meeting.device_id))
    transcriber = _transcriber(poco_api_key)
    title = f"{room_name} {meeting.started_at.astimezone(BEIJING):%Y-%m-%d %H:%M}"

    with tempfile.TemporaryDirectory() as tmp:
        mp3 = Path(tmp) / "audio.mp3"
        if meeting.audio_key is None:
            recording = Path(tmp) / "audio.ogg"
            await storage.download(meeting.wav_key, recording)
            await _transcode(recording, mp3)
            audio_key = f"recordings/{meeting.device_id}/{Path(meeting.file_name).stem}.mp3"
            await storage.put_file(audio_key, mp3, "audio/mpeg")
            # Saved right away so a retry skips transcoding.
            async with SessionLocal() as session:
                await session.execute(update(Meeting).where(Meeting.id == meeting.id).values(audio_key=audio_key))
                await session.commit()
        else:
            await storage.download(meeting.audio_key, mp3)
        ref = await transcriber.submit(mp3, f"{title}.mp3")

    async with SessionLocal() as session:
        await session.execute(
            update(Meeting)
            .where(Meeting.id == meeting.id)
            .values(
                status="queued",
                transcriber=transcriber.name,
                transcriber_ref=ref,
                poco_api_key=poco_api_key,
                error_message=None,
                locked_until=None,
                next_run_at=func.now() + POLL_INTERVAL,
            )
        )
        await session.commit()


async def _add_member_recipients(session: AsyncSession, meeting: Meeting) -> None:
    """When a meeting finishes, the members of a room with auto push receive it too."""
    members = (
        select(literal(meeting.id), RoomMember.user_id)
        .join(Room, Room.id == RoomMember.room_id)
        .where(RoomMember.room_id == meeting.room_id, Room.auto_push)
    )
    await session.execute(
        pg_insert(MeetingRecipient)
        .from_select(["meeting_id", "user_id"], members)
        .on_conflict_do_nothing(index_elements=["meeting_id", "user_id"])
    )


async def _record_failure(meeting: Meeting, error: str) -> None:
    failed = meeting.attempts >= MAX_ATTEMPTS
    if failed:
        values = {"status": "failed"}
    else:
        values = {"status": "uploaded", "next_run_at": func.now() + timedelta(minutes=2**meeting.attempts)}
    async with SessionLocal() as session:
        await session.execute(
            update(Meeting)
            .where(Meeting.id == meeting.id)
            .values(**values, locked_until=None, error_message=error[:2000])
        )
        if failed:
            await _add_member_recipients(session, meeting)
        await session.commit()


async def process_loop() -> None:
    while True:
        meeting = await _claim_meeting()
        if meeting is None:
            await asyncio.sleep(IDLE_SLEEP_SEC)
            continue
        logger.info("Processing meeting %s (attempt %s)", meeting.id, meeting.attempts)
        try:
            await _process(meeting)
        except Exception as e:
            logger.exception("Meeting %s failed", meeting.id)
            await _record_failure(meeting, f"{type(e).__name__}: {e}")


async def poll_loop() -> None:
    while True:
        async with SessionLocal() as session:
            meetings = (
                await session.scalars(
                    select(Meeting)
                    .where(
                        Meeting.transcriber == PocoTranscriber.name,
                        Meeting.status.in_(POLLING_STATUSES),
                        Meeting.next_run_at <= func.now(),
                    )
                    .order_by(Meeting.next_run_at)
                    .limit(POLL_BATCH)
                    .with_for_update(skip_locked=True)
                )
            ).all()
            for meeting in meetings:
                meeting.next_run_at = func.now() + POLL_INTERVAL
                try:
                    result = await _transcriber(meeting.poco_api_key).get_status(meeting.transcriber_ref)
                except Exception:
                    logger.exception("Polling meeting %s failed", meeting.id)
                    continue
                if result.status in FINISHED_STATUSES:
                    await _add_member_recipients(session, meeting)
                meeting.status = result.status
                meeting.error_message = result.error
            await session.commit()
        if len(meetings) < POLL_BATCH:
            await asyncio.sleep(IDLE_SLEEP_SEC)


def _notification(meeting: Meeting, room: Room, member: bool) -> dict[str, Any]:
    completed = meeting.status == "completed"
    title = "会议纪要已生成" if completed else "会议纪要生成失败"
    lines = [
        f"### {title}",
        f"**{room.name}**",
        f"{format_started_at(meeting.started_at)} · {format_duration(meeting.duration_sec)}",
    ]
    if not completed:
        lines.append("请联系管理员处理，处理完成后会再次通知你。")
    buttons = [
        {"title": "查看纪要", "action_url": meeting.view_url}
        if completed
        # Not the scan page itself, which would record the reader as having scanned.
        else {"title": "查看详情", "action_url": f"{scan_url(meeting.scan_code)}/detail"}
    ]
    if member:
        buttons.append({"title": "不再推送本会议室", "action_url": unsubscribe_url(room)})
    return {
        "msgtype": "action_card",
        "action_card": {
            "title": f"{title}：{room.name}",
            "markdown": "\n\n".join(lines),
            "btn_orientation": "1",
            "btn_json_list": buttons,
        },
    }


async def _add_participant(recipient_id: int) -> None:
    """List one person who scanned the meeting's QR code as a participant in its notes."""
    async with SessionLocal() as session:
        recipient = await session.scalar(
            select(MeetingRecipient)
            .where(MeetingRecipient.id == recipient_id, *PARTICIPANT_PENDING)
            .with_for_update(skip_locked=True)
        )
        if recipient is None:
            return
        meeting = await session.get(Meeting, recipient.meeting_id)
        user = await session.get(User, recipient.user_id)
        error = await _transcriber(meeting.poco_api_key).add_participant(meeting.transcriber_ref, user.name)
        if error is None:
            recipient.participant_added_at = func.now()
        else:
            recipient.participant_error = error
            logger.warning("Poco refused recipient %s for meeting %s: %s", recipient.id, meeting.id, error)
        await session.commit()


async def participant_loop() -> None:
    while True:
        async with SessionLocal() as session:
            recipient_ids = (
                await session.scalars(
                    select(MeetingRecipient.id)
                    .join(Meeting, Meeting.id == MeetingRecipient.meeting_id)
                    .where(*PARTICIPANT_PENDING, Meeting.status == "completed")
                    .order_by(MeetingRecipient.scanned_at)
                )
            ).all()
        for recipient_id in recipient_ids:
            try:
                await _add_participant(recipient_id)
            except Exception:
                logger.exception("Adding recipient %s as participant failed", recipient_id)
        await asyncio.sleep(PARTICIPANT_SLEEP_SEC)


async def _notify(meeting_id: int) -> None:
    """Grant the meeting's new recipients access to the minutes, then send them a work notification."""
    async with SessionLocal() as session:
        # A retry may have reopened the meeting since it was listed.
        meeting = await session.scalar(
            select(Meeting)
            .where(Meeting.id == meeting_id, Meeting.status.in_(FINISHED_STATUSES))
            .with_for_update(skip_locked=True)
        )
        if meeting is None:
            return
        room = await session.get(Room, meeting.room_id)
        rows = (
            await session.execute(
                select(MeetingRecipient, User)
                .join(User, User.id == MeetingRecipient.user_id)
                .where(
                    MeetingRecipient.meeting_id == meeting.id,
                    MeetingRecipient.notified_at.is_(None),
                    MeetingRecipient.grant_error.is_(None),
                )
                # People participant_loop is working on wait for the next round instead of holding this one up.
                .with_for_update(skip_locked=True, of=MeetingRecipient)
            )
        ).all()

        if meeting.status == "completed":
            pending = [(recipient, user) for recipient, user in rows if recipient.granted_at is None]
            if pending:
                result = await _transcriber(meeting.poco_api_key).grant(
                    meeting.transcriber_ref, [(user.job_number, user.name) for _, user in pending]
                )
                meeting.view_url = result.view_url
                for recipient, user in pending:
                    recipient.grant_error = result.skipped.get(user.job_number)
                    if recipient.grant_error is None:
                        recipient.granted_at = func.now()
                    else:
                        logger.warning(
                            "Poco skipped %s for meeting %s: %s", user.job_number, meeting.id, recipient.grant_error
                        )
            rows = [(recipient, user) for recipient, user in rows if recipient.grant_error is None]

        member_ids = set()
        if room.auto_push:
            member_ids = set(await session.scalars(select(RoomMember.user_id).where(RoomMember.room_id == room.id)))
        # Each sent batch is marked on its own, so a later failing batch does not make it resend.
        for member in (True, False):
            group = [(recipient, user) for recipient, user in rows if (user.id in member_ids) == member]
            for chunk in batched(group, NOTIFY_RECEIVERS):
                try:
                    await dingtalk.send_work_notification(
                        [user.dingtalk_userid for _, user in chunk], _notification(meeting, room, member)
                    )
                except Exception:
                    logger.exception("Notifying %s recipients of meeting %s failed", len(chunk), meeting.id)
                    continue
                for recipient, _ in chunk:
                    recipient.notified_at = func.now()
        await session.commit()


async def notify_loop() -> None:
    while True:
        async with SessionLocal() as session:
            meeting_ids = (
                await session.scalars(
                    select(MeetingRecipient.meeting_id)
                    .join(Meeting, Meeting.id == MeetingRecipient.meeting_id)
                    .where(
                        MeetingRecipient.notified_at.is_(None),
                        MeetingRecipient.grant_error.is_(None),
                        Meeting.status.in_(FINISHED_STATUSES),
                    )
                    .distinct()
                    .limit(NOTIFY_BATCH)
                )
            ).all()
        for meeting_id in meeting_ids:
            try:
                await _notify(meeting_id)
            except Exception:
                logger.exception("Notifying recipients of meeting %s failed", meeting_id)
        await asyncio.sleep(NOTIFY_SLEEP_SEC)


async def cleanup_loop() -> None:
    """Delete original recordings after the retention period; the mp3 copy is kept."""
    while True:
        async with SessionLocal() as session:
            meetings = (
                await session.scalars(
                    select(Meeting)
                    .where(
                        Meeting.wav_key.is_not(None),
                        Meeting.audio_key.is_not(None),
                        Meeting.created_at < func.now() - timedelta(days=settings.wav_retention_days),
                    )
                    .limit(CLEANUP_BATCH)
                    .with_for_update(skip_locked=True)
                )
            ).all()
            for meeting in meetings:
                await storage.remove(meeting.wav_key)
                meeting.wav_key = None
            await session.commit()
        if meetings:
            logger.info("Deleted %s expired recordings", len(meetings))
        if len(meetings) < CLEANUP_BATCH:
            await asyncio.sleep(CLEANUP_SLEEP_SEC)


async def run_worker() -> None:
    loops = [process_loop() for _ in range(settings.transcode_concurrency)]
    await asyncio.gather(*loops, poll_loop(), participant_loop(), notify_loop(), cleanup_loop())
