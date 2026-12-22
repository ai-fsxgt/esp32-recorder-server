from abc import ABC, abstractmethod
from dataclasses import dataclass
from pathlib import Path


@dataclass
class TranscriptionStatus:
    # One of: queued, transcribing, summarizing, completed, failed.
    status: str
    error: str | None = None


@dataclass
class GrantResult:
    # Page where the granted people read the transcript and minutes.
    view_url: str
    # Employee number -> why the provider could not grant that person.
    skipped: dict[str, str]


class Transcriber(ABC):
    name: str

    @abstractmethod
    async def submit(self, audio_path: Path, file_name: str) -> str:
        """Hand an mp3 file to the provider and return its reference."""

    @abstractmethod
    async def get_status(self, ref: str) -> TranscriptionStatus: ...

    @abstractmethod
    async def grant(self, ref: str, people: list[tuple[str, str]]) -> GrantResult:
        """Let people, given as (employee number, name), open the completed notes."""

    @abstractmethod
    async def add_participant(self, ref: str, name: str) -> str | None:
        """List a person who scanned the meeting's QR code in the notes; returns why the provider refused, if it did."""
