# Chitransh -CraonAI- Assignment
import asyncio
import os
from typing import Literal

import httpx2
from google import genai
from google.genai import errors

from app.config import Settings

CHECK_TIMEOUT_SECONDS = 10

Source = Literal["app", "env"] | None


class KeyProblem(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status


def current_key(settings: Settings) -> tuple[str, Source]:
    try:
        saved = settings.key_file.read_text().strip()
    except OSError:
        saved = ""
    if saved:
        return saved, "app"
    from_env = settings.gemini_api_key.get_secret_value().strip()
    return from_env, "env" if from_env else None


async def save_key(settings: Settings, key: str) -> None:
    key = key.strip()
    if not key or not key.isascii() or not key.isprintable() or " " in key:
        raise KeyProblem(400, "That does not look like a Gemini API key.")
    await _check(settings, key)
    settings.key_file.parent.mkdir(parents=True, exist_ok=True)
    draft = settings.key_file.with_suffix(".new")
    with open(os.open(draft, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w") as file:
        file.write(key)
    draft.replace(settings.key_file)


def remove_key(settings: Settings) -> None:
    settings.key_file.unlink(missing_ok=True)


async def _check(settings: Settings, key: str) -> None:
    client = genai.Client(api_key=key).aio
    try:
        async with asyncio.timeout(CHECK_TIMEOUT_SECONDS):
            await client.models.get(model=settings.gemini_model)
    except errors.APIError as error:
        if error.code in (400, 401, 403):
            raise KeyProblem(
                400, "Google did not accept this key. Check it and try again."
            ) from None
        if error.code == 404:
            raise KeyProblem(400, f"This key cannot use {settings.gemini_model}.") from None
        raise KeyProblem(503, "Google could not check the key right now. Try again.") from None
    except (TimeoutError, httpx2.HTTPError):
        raise KeyProblem(503, "Could not reach Google to check the key. Try again.") from None
    finally:
        await client.aclose()
