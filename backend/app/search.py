# Chitransh -CraonAI- Assignment
import asyncio
import logging

from pymongo.asynchronous.database import AsyncDatabase
from pymongo.errors import PyMongoError

from app.database import TEXT_INDEX, VECTOR_INDEX
from app.gemini import Gemini, ModelUnavailable

logger = logging.getLogger(__name__)

CANDIDATES = 24
RANK_OFFSET = 60

FIELDS = {"embedding": 0}


async def search_moments(
    db: AsyncDatabase, gemini: Gemini, query: str, file_ids: list[str], limit: int = 12
) -> list[dict]:
    if not query.strip() or not file_ids:
        return []
    lists = await asyncio.gather(
        _by_meaning(db, gemini, query, file_ids),
        _by_words(db, query, file_ids),
        return_exceptions=True,
    )
    working = []
    for result in lists:
        if isinstance(result, (ModelUnavailable, PyMongoError)):
            logger.warning("Half of the search failed: %s", result)
        elif isinstance(result, BaseException):
            raise result
        else:
            working.append(result)
    if not working:
        raise next(r for r in lists if isinstance(r, BaseException))
    return merge(working, limit)


def merge(lists: list[list[dict]], limit: int) -> list[dict]:
    scores: dict[str, float] = {}
    moments: dict[str, dict] = {}
    for results in lists:
        for rank, moment in enumerate(results):
            moments[moment["_id"]] = moment
            scores[moment["_id"]] = scores.get(moment["_id"], 0) + 1 / (RANK_OFFSET + rank)
    best = sorted(scores, key=scores.__getitem__, reverse=True)[:limit]
    return [moments[moment_id] for moment_id in best]


async def _by_meaning(
    db: AsyncDatabase, gemini: Gemini, query: str, file_ids: list[str]
) -> list[dict]:
    vector = await gemini.embed_query(query)
    cursor = await db.moments.aggregate(
        [
            {
                "$vectorSearch": {
                    "index": VECTOR_INDEX,
                    "path": "embedding",
                    "queryVector": vector,
                    "filter": {"file_id": {"$in": file_ids}},
                    "numCandidates": CANDIDATES * 10,
                    "limit": CANDIDATES,
                }
            },
            {"$project": FIELDS},
        ]
    )
    return await cursor.to_list()


async def _by_words(db: AsyncDatabase, query: str, file_ids: list[str]) -> list[dict]:
    cursor = await db.moments.aggregate(
        [
            {
                "$search": {
                    "index": TEXT_INDEX,
                    "compound": {
                        "must": [{"text": {"query": query, "path": ["text", "file_name"]}}],
                        "filter": [{"in": {"path": "file_id", "value": file_ids}}],
                    },
                }
            },
            {"$limit": CANDIDATES},
            {"$project": FIELDS},
        ]
    )
    return await cursor.to_list()


async def read_moments(
    db: AsyncDatabase, file_id: str, start: float, end: float, limit: int = 40
) -> list[dict]:
    overlaps = {"start": {"$lt": end}, "end": {"$gt": start}}
    query = {"file_id": file_id, "$or": [{"start": None}, overlaps]}
    return await db.moments.find(query, FIELDS).sort("start").limit(limit).to_list()


async def all_moments(db: AsyncDatabase, file_ids: list[str], limit: int) -> list[dict]:
    query = {"file_id": {"$in": file_ids}}
    return (
        await db.moments.find(query, FIELDS)
        .sort([("file_id", 1), ("start", 1)])
        .limit(limit)
        .to_list()
    )
