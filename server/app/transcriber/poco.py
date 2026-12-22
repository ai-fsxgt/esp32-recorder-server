import asyncio
import time
from pathlib import Path
from typing import Any

import httpx

from app.config import settings
from app.transcriber.base import GrantResult, TranscriptionStatus, Transcriber

_CONTENT_TYPE = "audio/mpeg"
# Most people Poco grants in one request.
_GRANT_BATCH = 100
# Adding a participant fails for good: note not editable, note deleted, invalid name.
_PARTICIPANT_REFUSED = (403, 404, 422)
# Poco AI note status -> our status.
_STATUS_MAP = {
    "uploading": "queued",
    "queued": "queued",
    "transcribing": "transcribing",
    "summarizing": "summarizing",
    "completed": "completed",
    "failed": "failed",
    "cancelled": "failed",
}


async def _request_token(client: httpx.AsyncClient, api_key: str) -> httpx.Response:
    return await client.post(
        "/openapi/v1/auth/token", json={"grant_type": "api_key"}, headers={"Authorization": f"Bearer {api_key}"}
    )


async def verify_api_key(api_key: str) -> bool:
    """Whether Poco accepts the API key."""
    async with httpx.AsyncClient(base_url=settings.poco_base_url, timeout=15) as client:
        response = await _request_token(client, api_key)
    return response.is_success


class PocoTranscriber(Transcriber):
    """Poco AI notes, owned by the API key's Poco account and shared with recipients by employee number."""

    name = "poco"

    def __init__(self, api_key: str) -> None:
        self._api_key = api_key
        self._client = httpx.AsyncClient(base_url=settings.poco_base_url, timeout=60)
        self._token: str | None = None
        self._token_refresh_at = 0.0

    async def _auth_headers(self) -> dict[str, str]:
        if self._token is None or time.monotonic() >= self._token_refresh_at:
            response = await _request_token(self._client, self._api_key)
            response.raise_for_status()
            data = response.json()
            self._token = data["access_token"]
            self._token_refresh_at = time.monotonic() + data["expires_in"] * 0.8
        return {"Authorization": f"Bearer {self._token}"}

    async def _call(self, method: str, path: str, json: dict[str, Any] | None = None) -> dict[str, Any]:
        response = await self._client.request(method, path, json=json, headers=await self._auth_headers())
        if response.status_code == 401:
            self._token = None
        response.raise_for_status()
        return response.json()["data"]

    async def submit(self, audio_path: Path, file_name: str) -> str:
        content = await asyncio.to_thread(audio_path.read_bytes)
        note = await self._call(
            "POST", "/api/v1/ai-notes", {"file_name": file_name, "file_size": len(content), "content_type": _CONTENT_TYPE}
        )
        # The presigned URL is signed with the content type, so it must match.
        upload = await self._client.put(note["upload_url"], content=content, headers={"Content-Type": _CONTENT_TYPE})
        upload.raise_for_status()
        await self._call("POST", f"/api/v1/ai-notes/{note['note_id']}/complete-upload", {})
        return str(note["note_id"])

    async def get_status(self, ref: str) -> TranscriptionStatus:
        try:
            note = await self._call("GET", f"/api/v1/ai-notes/{ref}")
        except httpx.HTTPStatusError as e:
            if e.response.status_code == 404:
                return TranscriptionStatus("failed", "听记已在 Poco 中被删除")
            raise
        status = _STATUS_MAP[note["status"]]
        return TranscriptionStatus(status, note.get("error_message") if status == "failed" else None)

    async def grant(self, ref: str, people: list[tuple[str, str]]) -> GrantResult:
        skipped: dict[str, str] = {}
        for start in range(0, len(people), _GRANT_BATCH):
            batch = people[start : start + _GRANT_BATCH]
            data = await self._call(
                "POST",
                f"/api/v1/ai-notes/{ref}/share-grants",
                {
                    "users": [{"employee_no": number, "name": name} for number, name in batch],
                    "edit_enabled": True,
                },
            )
            skipped.update({item["employee_no"]: item["reason"] for item in data["skipped"]})
        return GrantResult(view_url=f"{settings.poco_web_url}/zh/share/s/{data['share_code']}", skipped=skipped)

    async def add_participant(self, ref: str, name: str) -> str | None:
        # Fetched outside the try: a refused API key can be fixed, so it must not count as refusing the person.
        await self._auth_headers()
        try:
            await self._call("POST", f"/api/v1/ai-notes/{ref}/scanned-participants", {"name": name})
        except httpx.HTTPStatusError as e:
            if e.response.status_code in _PARTICIPANT_REFUSED:
                return f"HTTP {e.response.status_code}"
            raise
        return None
