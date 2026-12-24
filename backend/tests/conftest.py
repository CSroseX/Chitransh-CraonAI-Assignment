# Chitransh -CraonAI- Assignment
import itertools
import json
import os
import signal
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from uuid import uuid4

import httpx2
import pytest
from fake_gemini import ALLOWED_MODELS, FakeGemini
from pymongo import MongoClient
from redis import Redis

PORT = 8765
DATABASE_PREFIX = f"media_assistant_test_{os.environ['REDIS_URL'].rsplit('/', 1)[-1]}_"
FAKE_KEY = "fake-key-that-must-never-be-shown"


class App:
    def __init__(self, gemini: FakeGemini, folder: Path):
        self.gemini = gemini
        self.folder = folder
        self.database = DATABASE_PREFIX + uuid4().hex[:8]
        self.env = os.environ | {
            "GEMINI_API_KEY": FAKE_KEY,
            "GOOGLE_GEMINI_BASE_URL": gemini.url,
            "GEMINI_MODEL": "gemini-3.5-flash-lite",
            "GEMINI_FALLBACK_MODEL": "gemini-3.1-flash-lite",
            "MONGODB_DATABASE": self.database,
            "DATA_DIR": str(folder / "data"),
            "KEY_FILE": str(folder / "memory" / "gemini"),
            "MAX_FILE_MB": "5",
            "MAX_DURATION_MINUTES": "11",
        }
        self.http = httpx2.Client(base_url=f"http://localhost:{PORT}", timeout=60)
        self.processes: dict[str, subprocess.Popen] = {}

    def start(self, name: str) -> None:
        command = {
            "api": ["-m", "uvicorn", "app.main:app", "--port", str(PORT)],
            "worker": ["-m", "app.worker"],
        }[name]
        with (self.folder / f"{name}.log").open("ab") as log:
            self.processes[name] = subprocess.Popen(
                [sys.executable, *command], env=self.env, stdout=log, stderr=log
            )
        if name == "api":
            wait_for(self._healthy, 100, "the API to start")

    def _healthy(self) -> bool:
        assert self.processes["api"].poll() is None, (self.folder / "api.log").read_text()[-3000:]
        try:
            return self.http.get("/health").status_code == 200
        except httpx2.TransportError:
            return False

    def kill(self, name: str) -> None:
        process = self.processes.pop(name, None)
        if process:
            process.send_signal(signal.SIGKILL)
            process.wait()

    def ensure_running(self) -> None:
        for name in ("api", "worker"):
            if name not in self.processes or self.processes[name].poll() is not None:
                self.start(name)

    def upload(self, *files: tuple[str, bytes]) -> list[dict]:
        response = self.http.post("/files", files=[("files", file) for file in files])
        assert response.status_code == 200, response.text
        return response.json()

    def file(self, file_id: str) -> dict | None:
        return next((f for f in self.http.get("/files").json() if f["id"] == file_id), None)

    def wait(self, file_id: str, status: str = "ready", seconds: float = 40) -> dict:
        def done():
            file = self.file(file_id)
            assert file, "the file disappeared"
            if file["status"] in ("ready", "failed"):
                assert file["status"] == status, file
                return file

        return wait_for(done, seconds, f"the file to be {status}")

    def add(self, name: str, data: bytes, speech: str = "", picture: str = "") -> dict:
        if speech:
            self.gemini.speech = speech
        if picture:
            self.gemini.picture = picture
        [file] = self.upload((name, data))
        assert "id" in file, file
        return self.wait(file["id"])

    def conversation(self) -> str:
        return self.http.post("/conversations").json()["id"]

    def messages(self, conversation: str) -> list[dict]:
        response = self.http.get(f"/conversations/{conversation}")
        assert response.status_code == 200, response.text
        return response.json()

    def ask(self, conversation: str, question: str, *files: dict, **extra) -> dict:
        body = {"question": question} | extra
        if files:
            body["file_ids"] = [file["id"] for file in files]
        return self.stream(f"/conversations/{conversation}/messages", body)

    def decide(self, conversation: str, message: dict | str, approved: bool) -> dict:
        message_id = message if isinstance(message, str) else message["id"]
        path = f"/conversations/{conversation}/approvals/{message_id}"
        return self.stream(path, {"approved": approved})

    def stream(self, path: str, body: dict) -> dict:
        response = self.http.post(path, json=body)
        if response.status_code != 200:
            return {"status": response.status_code, "detail": response.text}
        blocks = [b for b in response.text.strip().split("\n\n") if b.startswith("event:")]
        last = dict(line.split(": ", 1) for line in blocks[-1].splitlines())
        assert last["event"] in ("reply", "error"), response.text
        return json.loads(last["data"])

    def mcp(self, method: str, params: dict | None = None, **headers) -> httpx2.Response:
        return self.http.post(
            "/mcp",
            json={"jsonrpc": "2.0", "id": 1, "method": method, "params": params or {}},
            headers={
                "Accept": "application/json, text/event-stream",
                "MCP-Protocol-Version": "2025-03-26",
            }
            | headers,
        )

    def tool(self, name: str, **arguments) -> dict:
        response = self.mcp("tools/call", {"name": name, "arguments": arguments})
        assert response.status_code == 200, response.text
        return response.json()["result"]

    def tool_reply(self, name: str, **arguments):
        result = self.tool(name, **arguments)
        assert not result.get("isError"), result
        if "structuredContent" in result:
            return result["structuredContent"]["result"]
        return json.loads(result["content"][0]["text"])


def wait_for(check, seconds: float, what: str):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if result := check():
            return result
        time.sleep(0.1)
    pytest.fail(f"Waited {seconds} seconds for {what}")


@pytest.fixture(scope="session")
def running():
    gemini = FakeGemini()
    mongo = MongoClient(os.environ["MONGODB_URL"])
    redis = Redis.from_url(os.environ["REDIS_URL"])
    assert redis.connection_pool.connection_kwargs["db"] != 0, "Redis 0 belongs to the real app"
    for name in mongo.list_database_names():
        if name.startswith(DATABASE_PREFIX):
            mongo.drop_database(name)
    redis.flushdb()
    with tempfile.TemporaryDirectory() as folder:
        app = App(gemini, Path(folder))
        app.redis = redis
        try:
            app.start("api")
            app.start("worker")
            yield app
        finally:
            app.kill("worker")
            app.kill("api")
            mongo.drop_database(app.database)
            redis.flushdb()
    used = {call.model for call in gemini.all_calls}
    assert used <= ALLOWED_MODELS, f"models that are not allowed were called: {used}"


@pytest.fixture
def app(running):
    running.gemini.reset()
    running.ensure_running()
    before = {file["id"] for file in running.http.get("/files").json()}
    yield running
    running.gemini.reset()
    running.ensure_running()
    for file in running.http.get("/files").json():
        if file["id"] not in before:
            running.http.delete(f"/files/{file['id']}")
    for conversation in running.http.get("/conversations").json():
        running.http.delete(f"/conversations/{conversation['id']}")


@pytest.fixture
def gemini(app) -> FakeGemini:
    return app.gemini


def ffmpeg(suffix: str, *args: str) -> bytes:
    with tempfile.TemporaryDirectory() as folder:
        target = Path(folder) / f"out{suffix}"
        subprocess.run(["ffmpeg", "-v", "error", *args, str(target)], check=True)
        return target.read_bytes()


def make_image(colour: str = "red") -> bytes:
    size = f"{64 + uuid4().int % 200 * 2}x{64 + uuid4().int % 200 * 2}"
    return ffmpeg(".png", "-f", "lavfi", "-i", f"color={colour}:s={size}", "-frames:v", "1")


def make_audio(seconds: float, source: str = "sine=f={tone}") -> bytes:
    tone = 200 + uuid4().int % 2000
    return ffmpeg(
        ".mp3", "-f", "lavfi", "-i", source.format(tone=tone), "-t", str(seconds),
        "-ar", "16000", "-b:a", "24k", "-metadata", f"title={uuid4().hex}",
    )  # fmt: skip


def make_video(seconds: float, sound: bool = True) -> bytes:
    tone = 200 + uuid4().int % 2000
    audio = ["-f", "lavfi", "-i", f"sine=f={tone}"] if sound else []
    return ffmpeg(
        ".mp4", "-f", "lavfi", "-i", "testsrc=s=160x120:r=10", *audio, "-t", str(seconds),
        "-pix_fmt", "yuv420p", "-metadata", f"title={uuid4().hex}",
    )  # fmt: skip


@pytest.fixture(scope="session")
def boat(running) -> dict:
    running.gemini.reset()
    return running.add("boat.png", make_image(), picture="a boat")


@pytest.fixture(scope="session")
def long_audio(running) -> dict:
    running.gemini.reset()

    count = itertools.count(1)

    def notes(call):
        if call.kind != "audio":
            return None
        items = []
        for text in call.texts:
            place = next(count)
            words = f"the weather report for town {place}" if place != 5 else "a xylophone solo"
            number = int(text.split()[1].strip(":"))
            items.append({"number": number, "speech": words, "sounds": f"the hum of fan {place}"})
        return {"items": items}

    running.gemini.media = notes
    [file] = running.upload(("long.mp3", make_audio(600)))
    ready = running.wait(file["id"], seconds=60)
    ready["processing_calls"] = running.gemini.of("audio")
    running.gemini.reset()
    return ready
