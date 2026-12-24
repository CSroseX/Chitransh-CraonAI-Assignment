# Chitransh -CraonAI- Assignment
import asyncio
import logging
import time
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from uuid import uuid4

from langgraph.checkpoint.mongodb import MongoDBSaver
from langgraph.types import Command
from pymongo import ASCENDING, DESCENDING
from pymongo.asynchronous.database import AsyncDatabase
from pymongo.errors import DuplicateKeyError
from redis.asyncio import Redis
from redis.exceptions import RedisError

from app.database import now
from app.files import clean_name

logger = logging.getLogger(__name__)

ANSWER_TIMEOUT_SECONDS = 90
LOCK_SECONDS = ANSWER_TIMEOUT_SECONDS + 30
HISTORY_MESSAGES = 8

RELEASE_LOCK = """
if redis.call('get', KEYS[1]) == ARGV[1] then return redis.call('del', KEYS[1]) end
return 0
"""

OnStep = Callable[[str], Awaitable[None]]


class ChatError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status


async def _ignore(_: str) -> None:
    pass


@dataclass
class Chat:
    db: AsyncDatabase
    redis: Redis
    graph: object
    saver: MongoDBSaver
    _running: set[asyncio.Task] = field(default_factory=set)

    async def prepare(self) -> None:
        await self.db.messages.create_index(
            [("conversation_id", ASCENDING), ("created_at", ASCENDING)]
        )
        await self.db.messages.create_index(
            "reply_to", unique=True, partialFilterExpression={"reply_to": {"$type": "string"}}
        )
        await self.db.messages.update_many(
            {"approval.status": "running"}, {"$set": {"approval.status": "pending"}}
        )

    async def create(self) -> dict:
        conversation = {
            "_id": uuid4().hex,
            "title": "New conversation",
            "created_at": now(),
            "updated_at": now(),
        }
        await self.db.conversations.insert_one(conversation)
        return conversation

    async def conversations(self) -> list[dict]:
        return await self.db.conversations.find().sort("updated_at", DESCENDING).to_list(200)

    async def messages(self, conversation_id: str) -> list[dict]:
        await self._require(conversation_id)
        messages = (
            await self.db.messages.find({"conversation_id": conversation_id})
            .sort("created_at", ASCENDING)
            .to_list()
        )
        cited = {c["file_id"] for m in messages for c in m.get("citations", [])}
        existing = set(await self.db.files.distinct("_id", {"_id": {"$in": list(cited)}}))
        for message in messages:
            for citation in message.get("citations", []):
                citation["available"] = citation["file_id"] in existing
        return messages

    async def delete(self, conversation_id: str) -> None:
        async with self._one_at_a_time(conversation_id):
            await self._require(conversation_id)
            await self._cancel_approvals(conversation_id)
            await self.db.messages.delete_many({"conversation_id": conversation_id})
            await self.db.conversations.delete_one({"_id": conversation_id})

    async def ask(
        self,
        conversation_id: str,
        question: str,
        file_ids: list[str] | None = None,
        request_id: str | None = None,
        on_step: OnStep = _ignore,
    ) -> dict:
        work = self._ask(conversation_id, question, file_ids, request_id or uuid4().hex, on_step)
        return await self._finish_anyway(work)

    async def decide(
        self, conversation_id: str, message_id: str, approved: bool, on_step: OnStep = _ignore
    ) -> dict:
        return await self._finish_anyway(
            self._decide(conversation_id, message_id, approved, on_step)
        )

    async def _finish_anyway(self, work) -> dict:
        task = asyncio.create_task(work)
        self._running.add(task)
        task.add_done_callback(self._running.discard)
        return await asyncio.shield(task)

    async def _ask(
        self,
        conversation_id: str,
        question: str,
        file_ids: list[str] | None,
        request_id: str,
        on_step: OnStep,
    ) -> dict:
        async with self._one_at_a_time(conversation_id):
            conversation = await self._require(conversation_id)
            earlier = await self.db.messages.find_one({"_id": request_id})
            if earlier and (
                earlier["conversation_id"] != conversation_id or earlier["text"] != question
            ):
                raise ChatError(409, "This request id was already used for something else.")
            if reply := await self.db.messages.find_one({"reply_to": request_id}):
                return reply
            await self._cancel_approvals(conversation_id)
            history = await self._history(conversation_id, before=request_id)
            message = {
                "_id": request_id,
                "conversation_id": conversation_id,
                "role": "user",
                "text": question,
                "file_ids": file_ids,
                "created_at": now(),
            }
            if not earlier:
                try:
                    await self.db.messages.insert_one(message)
                except DuplicateKeyError:
                    raise ChatError(409, "This request id is already in use.") from None
            change = {"updated_at": now()}
            if conversation["title"] == "New conversation":
                change["title"] = clean_name(question.replace("/", " "))[:60]
            await self.db.conversations.update_one({"_id": conversation_id}, {"$set": change})
            state = {"question": question, "file_ids": file_ids, "history": history}
            return await self._run(conversation_id, request_id, request_id, state, on_step)

    async def _decide(
        self, conversation_id: str, message_id: str, approved: bool, on_step: OnStep
    ) -> dict:
        async with self._one_at_a_time(conversation_id):
            message = await self.db.messages.find_one_and_update(
                {
                    "_id": message_id,
                    "conversation_id": conversation_id,
                    "approval.status": "pending",
                },
                {"$set": {"approval.status": "running"}},
            )
            if not message:
                raise ChatError(409, "This request is no longer waiting for a decision.")
            status = "pending"
            try:
                reply = await self._run(
                    conversation_id,
                    message["approval"]["run_id"],
                    message_id,
                    Command(resume=approved),
                    on_step,
                )
                status = "approved" if approved else "declined"
                return reply
            finally:
                await self.db.messages.update_one(
                    {"_id": message_id}, {"$set": {"approval.status": status}}
                )

    async def _run(
        self, conversation_id: str, run_id: str, reply_to: str, start, on_step: OnStep
    ) -> dict:
        config = {"configurable": {"thread_id": run_id}}
        if isinstance(start, dict):
            await self.saver.adelete_thread(run_id)
        started = time.monotonic()
        proposal = None
        try:
            async with asyncio.timeout(ANSWER_TIMEOUT_SECONDS):
                async for update in self.graph.astream(start, config, stream_mode="updates"):
                    if "__interrupt__" in update:
                        proposal = update["__interrupt__"][0].value
                    elif "decide" in update:
                        await on_step(_describe(update["decide"]["step"]))
                state = (await self.graph.aget_state(config)).values
        except TimeoutError as error:
            raise ChatError(504, "This took too long. Please try again.") from error

        reply = {
            "_id": uuid4().hex,
            "conversation_id": conversation_id,
            "role": "assistant",
            "reply_to": reply_to,
            "steps": state["log"],
            "seconds": round(time.monotonic() - started, 2),
            "created_at": now(),
        }
        if proposal:
            reply |= {"outcome": "approval", "text": proposal["text"], "citations": []}
            reply["approval"] = proposal | {"status": "pending", "run_id": run_id}
        else:
            reply |= state["result"]
        await self.db.messages.insert_one(reply)
        if not proposal:
            await self.saver.adelete_thread(run_id)
        return reply

    async def _history(self, conversation_id: str, before: str) -> list[dict]:
        latest = (
            await self.db.messages.find(
                {"conversation_id": conversation_id, "_id": {"$ne": before}}
            )
            .sort("created_at", DESCENDING)
            .to_list(HISTORY_MESSAGES)
        )
        return [{"role": m["role"], "text": _with_sources(m)} for m in reversed(latest)]

    async def _cancel_approvals(self, conversation_id: str) -> None:
        waiting = {"conversation_id": conversation_id, "approval.status": "pending"}
        async for message in self.db.messages.find(waiting):
            await self.saver.adelete_thread(message["approval"]["run_id"])
            await self.db.messages.update_one(
                {"_id": message["_id"]}, {"$set": {"approval.status": "cancelled"}}
            )

    async def _require(self, conversation_id: str) -> dict:
        conversation = await self.db.conversations.find_one({"_id": conversation_id})
        if not conversation:
            raise ChatError(404, "This conversation no longer exists.")
        return conversation

    @asynccontextmanager
    async def _one_at_a_time(self, conversation_id: str) -> AsyncIterator[None]:
        key, token = f"lock:{conversation_id}", uuid4().hex
        try:
            locked = await self.redis.set(key, token, nx=True, ex=LOCK_SECONDS)
        except RedisError as error:
            raise ChatError(503, "The app is not fully running. Please try again.") from error
        if not locked:
            raise ChatError(409, "Wait for the current answer to finish first.")
        try:
            yield
        finally:
            try:
                await self.redis.eval(RELEASE_LOCK, 1, key, token)
            except RedisError:
                logger.warning("Could not release a lock. It will expire", exc_info=True)


def _with_sources(message: dict) -> str:
    sources = []
    for citation in message.get("citations", []):
        when = ""
        if citation["start"] is not None:
            when = f" from {citation['start']:.0f}s to {citation['end']:.0f}s"
        sources.append(f"[{citation['number']}] {citation['file_name']}{when}")
    return message["text"] + (f" (sources: {'; '.join(sources)})" if sources else "")


def _describe(step: dict) -> str:
    return {
        "search": f'Searching for "{step["query"]}"',
        "read": "Reading part of a file",
        "look": "Looking closely at the original file",
    }.get(step["action"], "Writing the answer")
