from abc import ABC, abstractmethod
from dataclasses import dataclass
from pathlib import Path


@dataclass
class SubmitResult:
    ref: str
    # Page where people read the transcript and minutes.
    view_url: str


@dataclass
class TranscriptionStatus:
    # One of: queued, transcribing, summarizing, completed, failed.
    status: str
    error: str | None = None


class Transcriber(ABC):
    name: str

    @abstractmethod
    async def submit(self, audio_path: Path, file_name: str) -> SubmitResult:
        """Hand an mp3 file to the provider and return its reference."""

    @abstractmethod
    async def get_status(self, ref: str) -> TranscriptionStatus: ...
