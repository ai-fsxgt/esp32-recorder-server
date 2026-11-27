import asyncio
from collections.abc import Iterator
from pathlib import Path
from typing import BinaryIO

from minio import Minio
from minio.error import S3Error

from app.config import settings

_CHUNK_SIZE = 64 * 1024
_PART_SIZE = 16 * 1024 * 1024


class Storage:
    def __init__(self) -> None:
        self._client = Minio(
            settings.s3_endpoint,
            access_key=settings.s3_access_key,
            secret_key=settings.s3_secret_key,
            secure=settings.s3_secure,
        )
        self._bucket = settings.s3_bucket

    async def ensure_bucket(self) -> None:
        if await asyncio.to_thread(self._client.bucket_exists, self._bucket):
            return
        try:
            await asyncio.to_thread(self._client.make_bucket, self._bucket)
        except S3Error as e:
            # Another process created it at the same time.
            if e.code != "BucketAlreadyOwnedByYou":
                raise

    async def put_stream(self, key: str, data: BinaryIO, size: int, content_type: str) -> None:
        await asyncio.to_thread(
            self._client.put_object, self._bucket, key, data, size, content_type=content_type, part_size=_PART_SIZE
        )

    async def put_file(self, key: str, path: Path, content_type: str) -> None:
        await asyncio.to_thread(self._client.fput_object, self._bucket, key, str(path), content_type=content_type)

    async def download(self, key: str, path: Path) -> None:
        await asyncio.to_thread(self._client.fget_object, self._bucket, key, str(path))

    async def size(self, key: str) -> int:
        stat = await asyncio.to_thread(self._client.stat_object, self._bucket, key)
        return stat.size

    async def remove(self, key: str) -> None:
        await asyncio.to_thread(self._client.remove_object, self._bucket, key)

    def iter_range(self, key: str, offset: int, length: int) -> Iterator[bytes]:
        """Blocking generator; StreamingResponse runs it in a thread pool."""
        response = self._client.get_object(self._bucket, key, offset=offset, length=length)
        try:
            yield from response.stream(_CHUNK_SIZE)
        finally:
            response.close()
            response.release_conn()


storage = Storage()
