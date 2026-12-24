# Chitransh -CraonAI- Assignment
import asyncio
import logging
from datetime import timedelta

from pymongo import ASCENDING, ReturnDocument
from pymongo.asynchronous.database import AsyncDatabase
from redis.asyncio import Redis
from redis.exceptions import RedisError

from app.config import Settings, get_settings
from app.database import connect, now, prepare_database
from app.files import JOBS, media_path, progress_key
from app.gemini import Gemini, ModelRejected, ModelUnavailable
from app.ingest import process_file
from app.media import MediaError

logger = logging.getLogger("worker")

FILES_AT_ONCE = 2
MAX_ATTEMPTS = 3
LOOK_EVERY_SECONDS = 5


async def claim(db: AsyncDatabase) -> dict | None:
    return await db.files.find_one_and_update(
        {"status": "queued", "retry_at": {"$lte": now()}},
        {"$set": {"status": "processing"}, "$inc": {"attempts": 1}},
        sort=[("created_at", ASCENDING)],
        return_document=ReturnDocument.AFTER,
    )


async def fail(db: AsyncDatabase, file: dict, message: str) -> None:
    await db.files.update_one(
        {"_id": file["_id"]}, {"$set": {"status": "failed", "error": message}}
    )


async def handle(
    db: AsyncDatabase, redis: Redis, gemini: Gemini, settings: Settings, file: dict
) -> None:
    async def on_progress(share: float) -> None:
        try:
            await redis.set(progress_key(file["_id"]), round(share, 2), ex=3600)
        except RedisError:
            pass

    if file["attempts"] > MAX_ATTEMPTS:
        await fail(db, file, "Processing stopped unexpectedly several times.")
        return
    logger.info("Processing %s (attempt %d)", file["_id"], file["attempts"])
    try:
        await process_file(db, gemini, media_path(settings, file["_id"]), file, on_progress)
        logger.info("Finished %s", file["_id"])
    except* MediaError as group:
        await fail(db, file, str(_first(group)))
    except* ModelRejected as group:
        logger.error("Gemini refused %s", file["_id"], exc_info=group)
        await fail(db, file, f"{_first(group)}. Check the API key.")
    except* ModelUnavailable:
        if file["attempts"] < MAX_ATTEMPTS:
            wait = timedelta(seconds=20 * file["attempts"])
            await db.files.update_one(
                {"_id": file["_id"]},
                {"$set": {"status": "queued", "retry_at": now() + wait}},
            )
        else:
            await fail(db, file, "The AI model is not responding. Add the file again to retry.")
    except* Exception:
        logger.exception("Could not process %s", file["_id"])
        await fail(db, file, "Something went wrong while processing this file.")


def _first(group: BaseExceptionGroup) -> BaseException:
    error: BaseException = group
    while isinstance(error, BaseExceptionGroup):
        error = error.exceptions[0]
    return error


async def work(db: AsyncDatabase, redis: Redis, gemini: Gemini, settings: Settings) -> None:
    while True:
        try:
            if file := await claim(db):
                await handle(db, redis, gemini, settings, file)
                continue
            await redis.blpop(JOBS, timeout=LOOK_EVERY_SECONDS)
        except Exception:
            logger.exception("The worker hit a problem and will try again")
            await asyncio.sleep(LOOK_EVERY_SECONDS)


async def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    for noisy in ("httpx2", "google_genai.models"):
        logging.getLogger(noisy).setLevel(logging.WARNING)
    settings = get_settings()
    mongo = connect(settings)
    db = mongo[settings.mongodb_database]
    redis = Redis.from_url(
        settings.redis_url, decode_responses=True, socket_timeout=LOOK_EVERY_SECONDS + 10
    )
    await prepare_database(db, settings)
    await db.files.update_many({"status": "processing"}, {"$set": {"status": "queued"}})
    gemini = Gemini(settings, redis)
    logger.info("Ready")
    async with asyncio.TaskGroup() as group:
        for _ in range(FILES_AT_ONCE):
            group.create_task(work(db, redis, gemini, settings))


if __name__ == "__main__":
    asyncio.run(main())
