import re
from datetime import timedelta

from fastapi import APIRouter, Header, HTTPException
from fastapi.responses import Response, StreamingResponse

from app.security import create_token, decode_token
from app.storage import storage

router = APIRouter()

_MEDIA_TOKEN_TTL = timedelta(hours=6)
_RANGE_PATTERN = re.compile(r"bytes=(\d*)-(\d*)")


def media_path(key: str, content_type: str) -> str:
    """Signed, time-limited path for <audio> and <a> tags, which cannot send an Authorization header."""
    return "/media/" + create_token("media", {"key": key, "type": content_type}, _MEDIA_TOKEN_TTL)


@router.get("/media/{token}")
async def get_media(token: str, range_header: str | None = Header(None, alias="range")) -> Response:
    payload = decode_token("media", token)
    if payload is None:
        raise HTTPException(404, "链接已失效")
    size = await storage.size(payload["key"])

    start, end, status_code = 0, size - 1, 200
    if range_header:
        match = _RANGE_PATTERN.fullmatch(range_header)
        if match is None or not (match[1] or match[2]):
            return Response(status_code=416, headers={"Content-Range": f"bytes */{size}"})
        if match[1]:
            start = int(match[1])
            end = min(int(match[2]), size - 1) if match[2] else size - 1
        else:
            start = max(size - int(match[2]), 0)
        if start > end:
            return Response(status_code=416, headers={"Content-Range": f"bytes */{size}"})
        status_code = 206

    headers = {"Accept-Ranges": "bytes", "Content-Length": str(end - start + 1)}
    if status_code == 206:
        headers["Content-Range"] = f"bytes {start}-{end}/{size}"
    return StreamingResponse(
        storage.iter_range(payload["key"], start, end - start + 1),
        status_code=status_code,
        media_type=payload["type"],
        headers=headers,
    )
