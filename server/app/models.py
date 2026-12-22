from datetime import datetime

from sqlalchemy import (
    BigInteger,
    Boolean,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    SmallInteger,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
    true,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


class Base(DeclarativeBase):
    pass


class Room(Base):
    __tablename__ = "rooms"

    id: Mapped[int] = mapped_column(primary_key=True)
    # Random code used in the public room page URL so rooms cannot be enumerated.
    code: Mapped[str] = mapped_column(String(16), unique=True)
    name: Mapped[str] = mapped_column(String(100), unique=True)
    # When on, people who scan any meeting here join the room members, who receive every later meeting.
    auto_push: Mapped[bool] = mapped_column(Boolean, server_default=true())
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class Device(Base):
    __tablename__ = "devices"

    # Natural key: heartbeats upsert this row every minute, so no serial id is burned per request.
    device_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    room_id: Mapped[int] = mapped_column(ForeignKey("rooms.id"), index=True)
    firmware_version: Mapped[str] = mapped_column(String(32))
    ip: Mapped[str | None] = mapped_column(String(64))
    rssi: Mapped[int | None] = mapped_column(Integer)
    uptime_sec: Mapped[int | None] = mapped_column(Integer)
    reset_reason: Mapped[str | None] = mapped_column(String(32))
    recorder_state: Mapped[str | None] = mapped_column(String(16))
    recording_sec: Mapped[int | None] = mapped_column(Integer)
    sd_total_mb: Mapped[int | None] = mapped_column(Integer)
    sd_free_mb: Mapped[int | None] = mapped_column(Integer)
    # Poco account this device's meetings go to; empty means the global POCO_API_KEY.
    poco_api_key: Mapped[str | None] = mapped_column(String(255))
    first_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    last_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), index=True)


class Meeting(Base):
    __tablename__ = "meetings"
    __table_args__ = (
        UniqueConstraint("device_id", "file_name"),
        Index("ix_meetings_room_started", "room_id", "started_at"),
        Index("ix_meetings_status_next_run", "status", "next_run_at"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    room_id: Mapped[int] = mapped_column(ForeignKey("rooms.id"))
    device_id: Mapped[str] = mapped_column(String(32), index=True)
    firmware_version: Mapped[str] = mapped_column(String(32))
    file_name: Mapped[str] = mapped_column(String(64))
    # Random code in the meeting's QR code URL, so meetings cannot be enumerated.
    scan_code: Mapped[str] = mapped_column(String(16), unique=True)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    duration_sec: Mapped[int] = mapped_column(Integer)
    # Empty while the meeting is announced but its recording has not arrived.
    wav_size: Mapped[int | None] = mapped_column(BigInteger)
    # Cleared when the original recording is deleted after the retention period.
    wav_key: Mapped[str | None] = mapped_column(String(255))
    audio_key: Mapped[str | None] = mapped_column(String(255))
    status: Mapped[str] = mapped_column(String(16))
    transcriber: Mapped[str | None] = mapped_column(String(32))
    transcriber_ref: Mapped[str | None] = mapped_column(String(64))
    # Device's Poco API key when submitted; polling and granting must use the account that owns the note.
    poco_api_key: Mapped[str | None] = mapped_column(String(255))
    view_url: Mapped[str | None] = mapped_column(String(500))
    error_message: Mapped[str | None] = mapped_column(Text)
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    next_run_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    locked_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class LogReport(Base):
    __tablename__ = "log_reports"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    device_id: Mapped[str] = mapped_column(String(32), index=True)
    room_name: Mapped[str] = mapped_column(String(100))
    firmware_version: Mapped[str] = mapped_column(String(32))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), index=True)

    files: Mapped[list["LogFile"]] = relationship(order_by="LogFile.id")


class LogFile(Base):
    __tablename__ = "log_files"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    report_id: Mapped[int] = mapped_column(ForeignKey("log_reports.id"), index=True)
    file_name: Mapped[str] = mapped_column(String(64))
    size: Mapped[int] = mapped_column(Integer)
    object_key: Mapped[str] = mapped_column(String(255))


class FirmwareRelease(Base):
    __tablename__ = "firmware_releases"
    __table_args__ = (UniqueConstraint("chip_rev", "version"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    # ESP32-P4 chip major revision (1 or 3); builds for one do not run on the other.
    chip_rev: Mapped[int] = mapped_column(SmallInteger)
    version: Mapped[str] = mapped_column(String(32))
    object_key: Mapped[str] = mapped_column(String(255))
    size: Mapped[int] = mapped_column(Integer)
    note: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(primary_key=True)
    dingtalk_userid: Mapped[str] = mapped_column(String(64), unique=True)
    name: Mapped[str] = mapped_column(String(64))
    # Employee number shared with Poco; kept as text because it may start with zeros.
    job_number: Mapped[str | None] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    # Empty for people an admin added who have never signed in.
    last_login_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class RoomMember(Base):
    __tablename__ = "room_members"
    __table_args__ = (UniqueConstraint("room_id", "user_id"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    room_id: Mapped[int] = mapped_column(ForeignKey("rooms.id"))
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    # scan or admin.
    source: Mapped[str] = mapped_column(String(8))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class MeetingRecipient(Base):
    __tablename__ = "meeting_recipients"
    __table_args__ = (
        UniqueConstraint("meeting_id", "user_id"),
        Index(
            "ix_meeting_recipients_pending",
            "meeting_id",
            postgresql_where=text("notified_at IS NULL AND grant_error IS NULL"),
        ),
        Index(
            "ix_meeting_recipients_participants",
            "meeting_id",
            postgresql_where=text(
                "scanned_at IS NOT NULL AND participant_added_at IS NULL AND participant_error IS NULL"
            ),
        ),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    meeting_id: Mapped[int] = mapped_column(ForeignKey("meetings.id"))
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    granted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Why the transcriber refused access; such recipients get no notification.
    grant_error: Mapped[str | None] = mapped_column(String(32))
    notified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # First scan of this meeting's QR code; empty for room members who only receive the minutes.
    scanned_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Set once, so people later removed from the notes by hand are not added back.
    participant_added_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Why the transcriber refused to list the person as a participant; not retried.
    participant_error: Mapped[str | None] = mapped_column(String(32))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class AdminUser(Base):
    __tablename__ = "admin_users"

    id: Mapped[int] = mapped_column(primary_key=True)
    username: Mapped[str] = mapped_column(String(64), unique=True)
    password_hash: Mapped[str] = mapped_column(String(100))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
