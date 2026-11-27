import asyncio
import logging
import tempfile
from datetime import timedelta
from pathlib import Path

from sqlalchemy import and_, func, or_, select, update

from app.config import settings
from app.db import SessionLocal
from app.models import Meeting, Room
from app.services import BEIJING
from app.storage import storage
from app.transcriber.base import Transcriber
from app.transcriber.poco import PocoTranscriber

logger = logging.getLogger("worker")

MAX_ATTEMPTS = 5
# A crashed worker's meeting becomes claimable again after this.
PROCESS_LEASE = timedelta(minutes=30)
POLL_INTERVAL = timedelta(seconds=30)
POLLING_STATUSES = ("queued", "transcribing", "summarizing")
POLL_BATCH = 50
CLEANUP_BATCH = 200
IDLE_SLEEP_SEC = 5
CLEANUP_SLEEP_SEC = 3600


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


async def _transcode(wav: Path, mp3: Path) -> None:
    process = await asyncio.create_subprocess_exec(
        "ffmpeg", "-nostdin", "-loglevel", "error", "-y", "-i", str(wav), "-ac", "1", "-b:a", "32k", str(mp3),
        stderr=asyncio.subprocess.PIPE,
    )
    _, stderr = await process.communicate()
    if process.returncode != 0:
        raise RuntimeError(f"ffmpeg failed: {stderr.decode(errors='replace')[-500:]}")


async def _process(meeting: Meeting, transcriber: Transcriber) -> None:
    async with SessionLocal() as session:
        room_name = await session.scalar(select(Room.name).where(Room.id == meeting.room_id))
    title = f"{room_name} {meeting.started_at.astimezone(BEIJING):%Y-%m-%d %H:%M}"

    with tempfile.TemporaryDirectory() as tmp:
        mp3 = Path(tmp) / "audio.mp3"
        if meeting.audio_key is None:
            wav = Path(tmp) / "audio.wav"
            await storage.download(meeting.wav_key, wav)
            await _transcode(wav, mp3)
            audio_key = f"recordings/{meeting.device_id}/{Path(meeting.file_name).stem}.mp3"
            await storage.put_file(audio_key, mp3, "audio/mpeg")
            # Saved right away so a retry skips transcoding.
            async with SessionLocal() as session:
                await session.execute(update(Meeting).where(Meeting.id == meeting.id).values(audio_key=audio_key))
                await session.commit()
        else:
            await storage.download(meeting.audio_key, mp3)
        result = await transcriber.submit(mp3, f"{title}.mp3")

    async with SessionLocal() as session:
        await session.execute(
            update(Meeting)
            .where(Meeting.id == meeting.id)
            .values(
                status="queued",
                transcriber=transcriber.name,
                transcriber_ref=result.ref,
                view_url=result.view_url,
                error_message=None,
                locked_until=None,
                next_run_at=func.now() + POLL_INTERVAL,
            )
        )
        await session.commit()


async def _record_failure(meeting: Meeting, error: str) -> None:
    if meeting.attempts >= MAX_ATTEMPTS:
        values = {"status": "failed"}
    else:
        values = {"status": "uploaded", "next_run_at": func.now() + timedelta(minutes=2**meeting.attempts)}
    async with SessionLocal() as session:
        await session.execute(
            update(Meeting)
            .where(Meeting.id == meeting.id)
            .values(**values, locked_until=None, error_message=error[:2000])
        )
        await session.commit()


async def process_loop(transcriber: Transcriber) -> None:
    while True:
        meeting = await _claim_meeting()
        if meeting is None:
            await asyncio.sleep(IDLE_SLEEP_SEC)
            continue
        logger.info("Processing meeting %s (attempt %s)", meeting.id, meeting.attempts)
        try:
            await _process(meeting, transcriber)
        except Exception as e:
            logger.exception("Meeting %s failed", meeting.id)
            await _record_failure(meeting, f"{type(e).__name__}: {e}")


async def poll_loop(transcriber: Transcriber) -> None:
    while True:
        async with SessionLocal() as session:
            meetings = (
                await session.scalars(
                    select(Meeting)
                    .where(
                        Meeting.transcriber == transcriber.name,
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
                    result = await transcriber.get_status(meeting.transcriber_ref)
                except Exception:
                    logger.exception("Polling meeting %s failed", meeting.id)
                    continue
                meeting.status = result.status
                meeting.error_message = result.error
            await session.commit()
        if len(meetings) < POLL_BATCH:
            await asyncio.sleep(IDLE_SLEEP_SEC)


async def cleanup_loop() -> None:
    """Delete original WAV files after the retention period; the mp3 copy is kept."""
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
            logger.info("Deleted %s expired WAV files", len(meetings))
        if len(meetings) < CLEANUP_BATCH:
            await asyncio.sleep(CLEANUP_SLEEP_SEC)


async def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    await storage.ensure_bucket()
    transcriber = PocoTranscriber()
    loops = [process_loop(transcriber) for _ in range(settings.transcode_concurrency)]
    await asyncio.gather(*loops, poll_loop(transcriber), cleanup_loop())


if __name__ == "__main__":
    asyncio.run(main())
