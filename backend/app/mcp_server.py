# Chitransh -CraonAI- Assignment
from mcp.server import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.server.transport_security import TransportSecuritySettings
from mcp.types import ToolAnnotations

from app.chat import Chat, ChatError
from app.gemini import Gemini, ModelRejected, ModelUnavailable
from app.search import read_moments, search_moments

READ_ONLY = ToolAnnotations(read_only_hint=True, open_world_hint=False)
MAX_READ_SECONDS = 600


def create_mcp(services: dict) -> MCPServer:
    server = MCPServer(
        "media-assistant",
        instructions=(
            "Answers questions about the user's own images, videos and audio, with sources. "
            "Use `ask` for a finished answer, or the other tools to find the evidence yourself."
        ),
    )

    async def ready_file(file_id: str) -> dict:
        file = await services["db"].files.find_one({"_id": file_id, "status": "ready"})
        if not file:
            raise ToolError("There is no ready file with this id. Use list_media to see them.")
        return file

    @server.tool(annotations=READ_ONLY)
    async def list_media() -> list[dict]:
        """List the user's files, with their id, name, kind, length, status and a summary."""
        files = await services["db"].files.find().sort("created_at", 1).to_list()
        return [
            {
                "id": file["_id"],
                "name": file["name"],
                "kind": file["kind"],
                "duration_seconds": file["duration"],
                "status": file["status"],
                "summary": file.get("summary"),
            }
            for file in files
        ]

    @server.tool(annotations=READ_ONLY)
    async def search_media(
        query: str, file_ids: list[str] | None = None, limit: int = 8
    ) -> list[dict]:
        """Find moments by meaning or exact words. Searches all files unless file_ids is given."""
        if not query.strip():
            raise ToolError("The query is empty.")
        gemini: Gemini = services["gemini"]
        chosen = {"status": "ready"} | ({} if file_ids is None else {"_id": {"$in": file_ids}})
        ids = await services["db"].files.distinct("_id", chosen)
        try:
            found = await search_moments(
                services["db"], gemini, query, ids, limit=min(max(limit, 1), 20)
            )
        except (ModelUnavailable, ModelRejected) as error:
            raise ToolError("Search is not available right now. Please try again.") from error
        return [_moment(moment) for moment in found]

    @server.tool(annotations=READ_ONLY)
    async def read_media(
        file_id: str, start_seconds: float = 0, end_seconds: float = MAX_READ_SECONDS
    ) -> list[dict]:
        """Read everything said and shown in part of a file, in order, up to 10 minutes at once."""
        file = await ready_file(file_id)
        end = min(end_seconds, start_seconds + MAX_READ_SECONDS)
        found = await read_moments(services["db"], file["_id"], start_seconds, end, limit=400)
        return [_moment(moment) for moment in found]

    @server.tool(annotations=ToolAnnotations(destructive_hint=False, open_world_hint=False))
    async def ask(question: str, conversation_id: str | None = None) -> dict:
        """Ask a question and get an answer with sources. Pass conversation_id to follow up.

        If the answer needs approval, only the user can give it, in the web app.
        """
        if not question.strip() or len(question) > 4000:
            raise ToolError("The question must have between 1 and 4000 characters.")
        chat: Chat = services["chat"]
        try:
            conversation_id = conversation_id or (await chat.create())["_id"]
            reply = await chat.ask(conversation_id, question.strip())
        except (ChatError, ModelUnavailable, ModelRejected) as error:
            message = (
                str(error) if isinstance(error, ChatError) else "The AI model is not available."
            )
            raise ToolError(message) from error
        text = reply["text"]
        if reply["outcome"] == "approval":
            text = f"The user must approve this in the web app: {text}"
        return {
            "conversation_id": conversation_id,
            "outcome": reply["outcome"],
            "answer": text,
            "sources": [_moment(c) | {"number": c["number"]} for c in reply["citations"]],
        }

    return server


def mcp_app(server: MCPServer):
    security = TransportSecuritySettings(
        enable_dns_rebinding_protection=True,
        allowed_hosts=["localhost:*", "127.0.0.1:*", "api:*"],
        allowed_origins=["http://localhost:*", "http://127.0.0.1:*"],
    )
    return server.streamable_http_app(
        stateless_http=True, json_response=True, transport_security=security
    )


def _moment(moment: dict) -> dict:
    return {
        "file_id": moment["file_id"],
        "file_name": moment["file_name"],
        "kind": moment["kind"],
        "start_seconds": moment["start"],
        "end_seconds": moment["end"],
        "text": moment["text"],
    }
