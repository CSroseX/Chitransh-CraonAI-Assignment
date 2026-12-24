# Chitransh -CraonAI- Assignment
import asyncio
import hashlib
import json
import logging

import httpx2
from google import genai
from google.genai import errors, types
from google.genai.client import AsyncClient
from pydantic import BaseModel, ValidationError
from redis.asyncio import Redis
from redis.exceptions import RedisError

from app.config import Settings
from app.key import current_key

logger = logging.getLogger(__name__)

RETRYABLE_CODES = {408, 429, 500, 502, 503, 504}

HEDGE_AFTER_SECONDS = 2.5
FAST_CALLS = 4
FAST_TIMEOUT = 30
BACKGROUND_TIMEOUTS = (45, 45, 60, 60, 60)

QUERY_CACHE_SECONDS = 24 * 60 * 60


class ModelUnavailable(Exception):
    pass


class RateLimited(ModelUnavailable):
    pass


class ModelRejected(Exception):
    pass


class Gemini:
    def __init__(self, settings: Settings, redis: Redis, parallel_calls: int = 6):
        self._settings = settings
        self._redis = redis
        self._clients: dict[str, AsyncClient] = {}
        self._slots = asyncio.Semaphore(parallel_calls)

    async def close(self) -> None:
        for client in self._clients.values():
            await client.aclose()

    @property
    def _client(self) -> AsyncClient:
        key, _ = current_key(self._settings)
        if not key:
            raise ModelRejected("There is no Gemini API key yet")
        if key not in self._clients:
            self._clients[key] = genai.Client(api_key=key).aio
        return self._clients[key]

    async def generate[T: BaseModel](
        self,
        schema: type[T],
        instructions: str,
        contents: list,
        timeouts: tuple[int, ...] = BACKGROUND_TIMEOUTS,
    ) -> T:
        return await self._with_retries(self._attempt(schema, instructions, contents), timeouts)

    async def generate_fast[T: BaseModel](
        self,
        schema: type[T],
        instructions: str,
        contents: list,
        hedge_after: float = HEDGE_AFTER_SECONDS,
    ) -> T:
        attempt = self._attempt(schema, instructions, contents)
        calls: set[asyncio.Task] = set()
        started = 0
        problem = ModelUnavailable("Gemini gave no usable reply in time.")
        try:
            async with asyncio.timeout(FAST_TIMEOUT):
                while calls or started < FAST_CALLS:
                    if started < FAST_CALLS:
                        once = self._with_retries(lambda _, n=started: attempt(n), (FAST_TIMEOUT,))
                        calls.add(asyncio.create_task(once))
                        started += 1
                    wait = hedge_after if started < FAST_CALLS else None
                    done, calls = await asyncio.wait(
                        calls, timeout=wait, return_when=asyncio.FIRST_COMPLETED
                    )
                    for call in done:
                        if not isinstance(call.exception(), ModelUnavailable):
                            return call.result()
                        problem = call.exception()
                    if done:
                        await asyncio.sleep(0.3)
        except TimeoutError:
            pass
        finally:
            for call in calls:
                call.cancel()
            await asyncio.gather(*calls, return_exceptions=True)
        raise problem

    def _attempt[T: BaseModel](self, schema: type[T], instructions: str, contents: list):
        models = (self._settings.gemini_model, self._settings.gemini_fallback_model)
        config = types.GenerateContentConfig(
            system_instruction=instructions,
            response_mime_type="application/json",
            response_schema=schema,
            thinking_config=types.ThinkingConfig(thinking_level="low"),
        )

        async def attempt(number: int) -> T:
            response = await self._client.models.generate_content(
                model=models[number % 2], contents=contents, config=config
            )
            return schema.model_validate_json(response.text or "")

        return attempt

    async def embed_document(self, title: str, text: str) -> list[float]:
        return await self._embed(f"title: {title} | text: {text}", BACKGROUND_TIMEOUTS)

    async def embed_query(self, query: str) -> list[float]:
        prompt = f"task: search result | query: {query}"
        digest = hashlib.sha256(f"{self._settings.embedding_model}|{prompt}".encode()).hexdigest()
        key = f"embedding:{digest}"
        try:
            if cached := await self._redis.get(key):
                return json.loads(cached)
        except RedisError:
            logger.warning("Could not read the embedding cache", exc_info=True)
        vector = await self._embed(prompt, timeouts=(4, 6))
        try:
            await self._redis.set(key, json.dumps(vector), ex=QUERY_CACHE_SECONDS)
        except RedisError:
            logger.warning("Could not write the embedding cache", exc_info=True)
        return vector

    async def _embed(self, text: str, timeouts: tuple[int, ...]) -> list[float]:
        async def attempt(_: int) -> list[float]:
            response = await self._client.models.embed_content(
                model=self._settings.embedding_model,
                contents=text,
                config=types.EmbedContentConfig(
                    output_dimensionality=self._settings.embedding_dimensions
                ),
            )
            return response.embeddings[0].values

        return await self._with_retries(attempt, timeouts)

    async def _with_retries(self, attempt, timeouts: tuple[int, ...]):
        limited = False
        for number, seconds in enumerate(timeouts):
            limited = False
            try:
                async with self._slots, asyncio.timeout(seconds):
                    return await attempt(number)
            except errors.APIError as error:
                if error.code not in RETRYABLE_CODES:
                    raise ModelRejected(f"Gemini refused the request ({error.code})") from error
                reason = f"error {error.code}"
                limited = error.code == 429
            except (TimeoutError, httpx2.TransportError) as error:
                reason = type(error).__name__
            except ValidationError:
                reason = "a reply in the wrong format"
            logger.warning("Gemini attempt %d of %d: %s", number + 1, len(timeouts), reason)
            if number + 1 < len(timeouts):
                await asyncio.sleep(min(0.25 * 4**number, 15))
        kind = RateLimited if limited else ModelUnavailable
        raise kind(f"Gemini gave no usable reply. Last problem: {reason}.")
