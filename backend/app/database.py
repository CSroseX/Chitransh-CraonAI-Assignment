# Chitransh -CraonAI- Assignment
import asyncio
import logging
import time
from datetime import UTC, datetime

from pymongo import ASCENDING, AsyncMongoClient
from pymongo.asynchronous.database import AsyncDatabase
from pymongo.errors import CollectionInvalid, OperationFailure
from pymongo.operations import SearchIndexModel

from app.config import Settings

logger = logging.getLogger(__name__)

VECTOR_INDEX = "moments_by_meaning"
TEXT_INDEX = "moments_by_words"

SEARCH_START_SECONDS = 90
SEARCH_NOT_STARTED = 125


def now() -> datetime:
    return datetime.now(UTC)


def connect(settings: Settings) -> AsyncMongoClient:
    return AsyncMongoClient(settings.mongodb_url, serverSelectionTimeoutMS=5000, tz_aware=True)


async def prepare_database(db: AsyncDatabase, settings: Settings) -> None:
    await db.files.create_index("sha256", unique=True)
    await db.files.create_index([("status", ASCENDING), ("created_at", ASCENDING)])
    await db.moments.create_index([("file_id", ASCENDING), ("start", ASCENDING)])
    try:
        await db.create_collection("moments")
    except CollectionInvalid:
        pass

    wanted = [
        SearchIndexModel(
            name=VECTOR_INDEX,
            type="vectorSearch",
            definition={
                "fields": [
                    {
                        "type": "vector",
                        "path": "embedding",
                        "numDimensions": settings.embedding_dimensions,
                        "similarity": "cosine",
                    },
                    {"type": "filter", "path": "file_id"},
                ]
            },
        ),
        SearchIndexModel(
            name=TEXT_INDEX,
            type="search",
            definition={
                "mappings": {
                    "dynamic": False,
                    "fields": {
                        "text": {"type": "string"},
                        "file_name": {"type": "string"},
                        "file_id": {"type": "token"},
                    },
                }
            },
        ),
    ]
    deadline = time.monotonic() + SEARCH_START_SECONDS
    while time.monotonic() < deadline:
        try:
            if await _search_indexes_ready(db, wanted):
                return
        except OperationFailure as error:
            if error.code != SEARCH_NOT_STARTED:
                raise
        await asyncio.sleep(0.5)
    raise RuntimeError(f"Search was not ready within {SEARCH_START_SECONDS} seconds.")


async def _search_indexes_ready(db: AsyncDatabase, wanted: list[SearchIndexModel]) -> bool:
    existing = {i["name"]: i async for i in await db.moments.list_search_indexes()}
    for model in wanted:
        if model.document["name"] in existing:
            continue
        try:
            await db.moments.create_search_index(model)
        except OperationFailure as error:
            if "already" not in str(error).lower() and "duplicate" not in str(error).lower():
                raise
    names = [model.document["name"] for model in wanted]
    return all(name in existing and existing[name].get("queryable") for name in names)
