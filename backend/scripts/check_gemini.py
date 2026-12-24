# Chitransh -CraonAI- Assignment
import asyncio
import subprocess
import sys
import time

from google import genai
from google.genai import types

from app.config import get_settings

settings = get_settings()


def ffmpeg(*args: str) -> bytes:
    command = ["ffmpeg", "-v", "error", *args, "pipe:1"]
    return subprocess.run(command, check=True, capture_output=True, timeout=30).stdout


def make_image() -> bytes:
    return ffmpeg(
        "-f",
        "lavfi",
        "-i",
        "color=red:s=320x240",
        "-vf",
        "drawbox=x=110:y=70:w=100:h=100:color=blue:t=fill",
        "-frames:v",
        "1",
        "-c:v",
        "png",
        "-f",
        "image2pipe",
    )


def make_audio() -> bytes:
    return ffmpeg(
        "-f",
        "lavfi",
        "-i",
        "aevalsrc='if(between(t,2,4)*lt(mod(t,0.5),0.25),0.6*sin(2*PI*1000*t),0)':d=6:s=16000",
        "-f",
        "wav",
    )


async def main() -> int:
    client = genai.Client(api_key=settings.gemini_api_key.get_secret_value()).aio

    async def ask(*parts) -> str:
        response = await client.models.generate_content(
            model=settings.gemini_model,
            contents=list(parts),
            config=types.GenerateContentConfig(
                thinking_config=types.ThinkingConfig(thinking_level="low"),
            ),
        )
        return (response.text or "").strip()

    async def text() -> tuple[bool, str]:
        answer = await ask("Reply with the single word: ready")
        return "ready" in answer.lower(), answer

    async def image() -> tuple[bool, str]:
        part = types.Part.from_bytes(data=make_image(), mime_type="image/png")
        answer = await ask(part, "What shape and what colours are in this image? One sentence.")
        return all(word in answer.lower() for word in ("blue", "red", "square")), answer

    async def sound() -> tuple[bool, str]:
        part = types.Part.from_bytes(data=make_audio(), mime_type="audio/wav")
        answer = await ask(part, "What do you hear, and from when to when? One sentence.")
        return any(word in answer.lower() for word in ("beep", "tone", "alarm")), answer

    async def embedding() -> tuple[bool, str]:
        response = await client.models.embed_content(
            model=settings.embedding_model,
            contents="task: search result | query: hello",
            config=types.EmbedContentConfig(output_dimensionality=settings.embedding_dimensions),
        )
        size = len(response.embeddings[0].values)
        return size == settings.embedding_dimensions, f"{size} dimensions"

    failed = False
    for check in (text, text, text, image, sound, embedding, embedding):
        start = time.perf_counter()
        try:
            async with asyncio.timeout(30):
                ok, detail = await check()
        except Exception as error:
            ok, detail = False, f"{type(error).__name__}: {error}"
        failed |= not ok
        seconds = time.perf_counter() - start
        print(f"{'PASS' if ok else 'FAIL'}  {check.__name__:<10} {seconds:5.2f}s  {detail[:300]}")
    return int(failed)


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
