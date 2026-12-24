# Chitransh -CraonAI- Assignment
import asyncio
import json
import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Request, UploadFile
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from langgraph.checkpoint.mongodb import MongoDBSaver
from pydantic import BaseModel, Field, SecretStr
from pymongo import MongoClient
from redis.asyncio import Redis
from redis.exceptions import RedisError
from starlette.middleware.trustedhost import TrustedHostMiddleware

from app.agent import Agent
from app.chat import Chat, ChatError
from app.config import get_settings
from app.database import connect, prepare_database
from app.files import add_file, delete_file, media_path, progress_key
from app.gemini import Gemini, ModelRejected, ModelUnavailable, RateLimited
from app.key import KeyProblem, current_key, remove_key, save_key
from app.mcp_server import create_mcp, mcp_app
from app.media import MediaError

logger = logging.getLogger(__name__)

HEALTH_TIMEOUT_SECONDS = 2
WEB_ORIGINS = ["http://localhost:3000", "http://127.0.0.1:3000"]

services: dict = {}
mcp = create_mcp(services)
mcp_routes = mcp_app(mcp)


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = get_settings()
    mongo = connect(settings)
    redis = Redis.from_url(settings.redis_url, decode_responses=True)
    gemini = Gemini(settings, redis)
    checkpoint_client = MongoClient(settings.mongodb_url, serverSelectionTimeoutMS=5000)
    try:
        db = mongo[settings.mongodb_database]
        await prepare_database(db, settings)
        app.state.settings = settings
        app.state.mongo = mongo
        app.state.db = db
        app.state.redis = redis
        saver = MongoDBSaver(checkpoint_client, db_name=settings.mongodb_database)
        chat = Chat(db, redis, Agent(db, gemini, settings).build(saver), saver)
        await chat.prepare()
        app.state.chat = chat
        services.update(db=db, gemini=gemini, chat=chat)
        async with mcp.session_manager.run():
            yield
    finally:
        await gemini.close()
        await redis.aclose()
        await mongo.close()
        checkpoint_client.close()


app = FastAPI(
    title="Media assistant", description="Chitransh -CraonAI- Assignment", lifespan=lifespan
)
app.add_middleware(
    CORSMiddleware, allow_origins=WEB_ORIGINS, allow_methods=["*"], allow_headers=["*"]
)


@app.middleware("http")
async def refuse_other_websites(request: Request, call_next):
    origin = request.headers.get("origin")
    if origin and origin not in WEB_ORIGINS and request.method not in ("GET", "HEAD", "OPTIONS"):
        return JSONResponse({"detail": "Requests from other websites are refused."}, 403)
    return await call_next(request)


app.add_middleware(TrustedHostMiddleware, allowed_hosts=["localhost", "127.0.0.1", "api"])


def _explain(error: Exception) -> tuple[int, str]:
    if isinstance(error, ChatError):
        return error.status, str(error)
    if isinstance(error, RateLimited):
        return 503, "The Gemini key has reached its request limit. Please try again in a minute."
    if isinstance(error, ModelUnavailable):
        return 503, "The AI model is not responding right now. Please try again in a moment."
    if isinstance(error, ModelRejected):
        return 502, f"{error}. Check the API key."
    return 500, "Something went wrong. Please try again."


@app.exception_handler(ChatError)
async def chat_error(_: Request, error: ChatError) -> JSONResponse:
    status, message = _explain(error)
    return JSONResponse({"detail": message}, status_code=status)


@app.exception_handler(RequestValidationError)
async def invalid_request(_: Request, error: RequestValidationError) -> JSONResponse:
    details = [{"loc": item["loc"], "msg": item["msg"]} for item in error.errors()]
    return JSONResponse(jsonable_encoder({"detail": details}), status_code=422)


async def _is_up(name: str, ping) -> bool:
    try:
        async with asyncio.timeout(HEALTH_TIMEOUT_SECONDS):
            await ping
        return True
    except Exception:
        logger.warning("Health check failed for %s", name, exc_info=True)
        return False


@app.get("/health")
async def health(request: Request) -> JSONResponse:
    state = request.app.state
    mongo, redis = await asyncio.gather(
        _is_up("mongo", state.mongo.admin.command("ping")),
        _is_up("redis", state.redis.ping()),
    )
    ok = mongo and redis
    return JSONResponse(
        {"status": "ok" if ok else "unavailable", "mongo": mongo, "redis": redis},
        status_code=200 if ok else 503,
    )


class NewKey(BaseModel):
    key: SecretStr


@app.get("/key")
async def key_status(request: Request) -> dict:
    return {"source": current_key(request.app.state.settings)[1]}


@app.put("/key")
async def set_key(request: Request, body: NewKey) -> dict:
    try:
        await save_key(request.app.state.settings, body.key.get_secret_value())
    except KeyProblem as problem:
        raise HTTPException(problem.status, str(problem)) from None
    return await key_status(request)


@app.delete("/key")
async def forget_key(request: Request) -> dict:
    remove_key(request.app.state.settings)
    return await key_status(request)


def _public(file: dict, progress: str | None = None) -> dict:
    fields = (
        "name", "kind", "size", "duration", "status", "error", "summary", "warnings",
        "moment_count", "processing_seconds", "created_at", "duplicate",
    )  # fmt: skip
    shown = {"id": file["_id"]} | {field: file[field] for field in fields if field in file}
    if file["status"] == "processing":
        shown["progress"] = float(progress or 0)
    return shown


@app.post("/files")
async def upload_files(request: Request, files: list[UploadFile]) -> list[dict]:
    state = request.app.state
    if not current_key(state.settings)[0]:
        raise HTTPException(409, "Add your Gemini API key first.")
    results = []
    for upload in files:
        try:
            results.append(_public(await add_file(state.db, state.redis, state.settings, upload)))
        except MediaError as error:
            results.append({"name": upload.filename, "status": "rejected", "error": str(error)})
    return results


@app.get("/files")
async def list_files(request: Request) -> list[dict]:
    state = request.app.state
    files = await state.db.files.find().sort("created_at", 1).to_list()
    progress: list = [None] * len(files)
    if files:
        try:
            progress = await state.redis.mget([progress_key(file["_id"]) for file in files])
        except RedisError:
            logger.warning("Could not read progress", exc_info=True)
    return [_public(file, share) for file, share in zip(files, progress, strict=True)]


@app.get("/files/{file_id}/content")
async def file_content(request: Request, file_id: str) -> FileResponse:
    state = request.app.state
    file = await state.db.files.find_one({"_id": file_id})
    path = media_path(state.settings, file_id)
    if not file or not path.exists():
        raise HTTPException(404, "This file no longer exists.")
    mime = file["mime"] if file["mime"].startswith(("image/", "video/", "audio/")) else None
    if mime is None or "svg" in mime:
        mime = "application/octet-stream"
    return FileResponse(path, media_type=mime, headers={"X-Content-Type-Options": "nosniff"})


@app.delete("/files/{file_id}", status_code=204)
async def remove_file(request: Request, file_id: str) -> None:
    state = request.app.state
    if not await delete_file(state.db, state.settings, file_id):
        raise HTTPException(404, "This file no longer exists.")


class Question(BaseModel):
    question: str = Field(min_length=1, max_length=4000)
    file_ids: list[str] | None = Field(default=None, max_length=500)
    request_id: str | None = Field(default=None, min_length=8, max_length=64)


class Decision(BaseModel):
    approved: bool


def _message(message: dict) -> dict:
    shown = {key: value for key, value in message.items() if key not in ("_id", "reply_to")}
    if "approval" in shown:
        shown["approval"] = {k: v for k, v in shown["approval"].items() if k != "run_id"}
    return jsonable_encoder({"id": message["_id"]} | shown)


def _conversation(conversation: dict) -> dict:
    return {"id": conversation["_id"]} | {k: v for k, v in conversation.items() if k != "_id"}


@app.post("/conversations", status_code=201)
async def create_conversation(request: Request) -> dict:
    return _conversation(await request.app.state.chat.create())


@app.get("/conversations")
async def list_conversations(request: Request) -> list[dict]:
    return [_conversation(c) for c in await request.app.state.chat.conversations()]


@app.get("/conversations/{conversation_id}")
async def get_messages(request: Request, conversation_id: str) -> list[dict]:
    return [_message(m) for m in await request.app.state.chat.messages(conversation_id)]


@app.delete("/conversations/{conversation_id}", status_code=204)
async def delete_conversation(request: Request, conversation_id: str) -> None:
    await request.app.state.chat.delete(conversation_id)


@app.post("/conversations/{conversation_id}/messages")
async def ask(request: Request, conversation_id: str, body: Question) -> StreamingResponse:
    question = body.question.strip()
    if not question:
        raise HTTPException(422, "Type a question first.")
    chat: Chat = request.app.state.chat
    return _stream(
        lambda on_step: chat.ask(conversation_id, question, body.file_ids, body.request_id, on_step)
    )


@app.post("/conversations/{conversation_id}/approvals/{message_id}")
async def decide(
    request: Request, conversation_id: str, message_id: str, body: Decision
) -> StreamingResponse:
    chat: Chat = request.app.state.chat
    return _stream(lambda on_step: chat.decide(conversation_id, message_id, body.approved, on_step))


def _stream(work) -> StreamingResponse:
    events: asyncio.Queue[tuple[str, dict]] = asyncio.Queue()

    async def on_step(text: str) -> None:
        events.put_nowait(("step", {"text": text}))

    async def run() -> None:
        try:
            events.put_nowait(("reply", _message(await work(on_step))))
        except Exception as error:
            status, message = _explain(error)
            if status == 500:
                logger.exception("Could not answer")
            events.put_nowait(("error", {"status": status, "detail": message}))

    async def body():
        task = asyncio.create_task(run())
        while True:
            try:
                name, data = await asyncio.wait_for(events.get(), timeout=10)
            except TimeoutError:
                yield ": still working\n\n"
                continue
            yield f"event: {name}\ndata: {json.dumps(data)}\n\n"
            if name != "step":
                break
        await task

    return StreamingResponse(
        body(), media_type="text/event-stream", headers={"Cache-Control": "no-cache"}
    )


app.mount("/", mcp_routes)
