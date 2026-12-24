# Chitransh -CraonAI- Assignment
import asyncio
import hashlib
import logging
import shutil
from pathlib import Path
from uuid import uuid4

from fastapi import UploadFile
from pymongo.asynchronous.database import AsyncDatabase
from pymongo.errors import DuplicateKeyError
from redis.asyncio import Redis
from redis.exceptions import RedisError

from app import media
from app.config import Settings
from app.database import now

logger = logging.getLogger(__name__)

JOBS = "jobs"


def media_path(settings: Settings, file_id: str) -> Path:
    return settings.data_dir / "media" / file_id


def progress_key(file_id: str) -> str:
    return f"progress:{file_id}"


async def wake_worker(redis: Redis, file_id: str) -> None:
    try:
        await redis.lpush(JOBS, file_id)
    except RedisError:
        logger.warning("Could not wake the worker. It will find the file on its own", exc_info=True)


async def add_file(db: AsyncDatabase, redis: Redis, settings: Settings, upload: UploadFile) -> dict:
    file_id = uuid4().hex
    name = clean_name(upload.filename)
    path = media_path(settings, file_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    keep = False
    try:
        size, digest = await asyncio.to_thread(
            _copy, upload.file, path, settings.max_file_mb * 1024 * 1024
        )
        if existing := await db.files.find_one({"sha256": digest}):
            return await _reuse(db, redis, existing)

        info = await media.probe(path)
        if (info.duration or 0) > settings.max_duration_minutes * 60:
            raise media.MediaError(
                f"The file is longer than {settings.max_duration_minutes} minutes."
            )
        file = {
            "_id": file_id,
            "name": name,
            "kind": info.kind,
            "mime": upload.content_type or "application/octet-stream",
            "size": size,
            "sha256": digest,
            "duration": info.duration,
            "has_audio": info.has_audio,
            "status": "queued",
            "attempts": 0,
            "retry_at": now(),
            "created_at": now(),
            "error": None,
        }
        try:
            await db.files.insert_one(file)
        except DuplicateKeyError:
            return await _reuse(db, redis, await db.files.find_one({"sha256": digest}))
        keep = True
    finally:
        if not keep:
            path.unlink(missing_ok=True)
    await wake_worker(redis, file_id)
    return file


async def _reuse(db: AsyncDatabase, redis: Redis, file: dict) -> dict:
    if file["status"] == "failed":
        change = {"status": "queued", "attempts": 0, "retry_at": now(), "error": None}
        await db.files.update_one({"_id": file["_id"]}, {"$set": change})
        await wake_worker(redis, file["_id"])
        file |= change
    return file | {"duplicate": True}


async def delete_file(db: AsyncDatabase, settings: Settings, file_id: str) -> bool:
    deleted = await db.files.delete_one({"_id": file_id})
    if not deleted.deleted_count:
        return False
    await db.moments.delete_many({"file_id": file_id})
    media_path(settings, file_id).unlink(missing_ok=True)
    return True


def _copy(source, target: Path, limit: int) -> tuple[int, str]:
    digest = hashlib.sha256()
    size = 0
    if shutil.disk_usage(target.parent).free < 2 * limit:
        raise media.MediaError("There is not enough free disk space.")
    with target.open("wb") as output:
        while chunk := source.read(1024 * 1024):
            size += len(chunk)
            if size > limit:
                raise media.MediaError(f"The file is larger than {limit // 1024**2} MB.")
            digest.update(chunk)
            output.write(chunk)
    if size == 0:
        raise media.MediaError("The file is empty.")
    return size, digest.hexdigest()


def clean_name(name: str | None) -> str:
    last_part = (name or "").replace("\\", "/").rsplit("/", 1)[-1]
    printable = "".join(c for c in last_part if c.isprintable()).strip()
    return printable[:200] or "untitled"
