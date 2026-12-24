# Chitransh -CraonAI- Assignment
import pytest
from conftest import make_audio, make_image, wait_for
from fake_gemini import answer_from, step


def test_mcp_client_can_find_read_and_ask(app):  # R6
    file = app.add("note.mp3", make_audio(3), speech="the password is marigold")
    names = {tool["name"] for tool in app.mcp("tools/list").json()["result"]["tools"]}
    assert names == {"list_media", "search_media", "read_media", "ask"}

    listed = app.tool_reply("list_media")
    assert file["id"] in [f["id"] for f in listed]
    for found in (
        app.tool_reply("search_media", query="marigold", file_ids=[file["id"]]),
        app.tool_reply("read_media", file_id=file["id"]),
    ):
        assert "marigold" in found[0]["text"]

    app.gemini.agent = answer_from("marigold", "It is marigold")

    def answered():
        reply = app.tool_reply("ask", question="What is the password?")
        return reply if reply["outcome"] == "answer" else None

    reply = wait_for(answered, 5, "an answer through MCP")
    assert reply["sources"][0]["file_name"] == "note.mp3"
    assert 0 <= reply["sources"][0]["start_seconds"] < reply["sources"][0]["end_seconds"] <= 4

    app.tool_reply("ask", question="Who said it?", conversation_id=reply["conversation_id"])
    assert "What is the password?" in app.gemini.of("agent")[-1].prompt


def test_mcp_cannot_delete_or_approve(app):  # R7, D10
    file = app.add("a.png", make_image())
    app.gemini.agent = lambda call: step("delete", files=["a.png"])
    reply = app.tool_reply("ask", question="Delete a.png")
    assert reply["outcome"] == "approval" and "web app" in reply["answer"]
    again = app.tool_reply("ask", question="yes", conversation_id=reply["conversation_id"])
    assert again["outcome"] == "approval"
    assert app.file(file["id"])


@pytest.mark.parametrize(
    "tool, arguments",
    [
        ("read_media", {"file_id": "missing"}),
        ("ask", {"question": "Hi?", "conversation_id": "missing"}),
        ("ask", {"question": " "}),
        ("search_media", {"query": ""}),
        ("delete_media", {"file_id": "x"}),
    ],
)
def test_mcp_bad_input_is_a_clear_tool_error(app, tool, arguments):  # I9
    response = app.mcp("tools/call", {"name": tool, "arguments": arguments})
    body = response.json()
    assert "error" in body or body["result"]["isError"]
    assert "Traceback" not in response.text and response.status_code < 500


def test_bad_ids_and_questions_are_refused(app):  # I2, I3, X8
    chat = app.conversation()
    for odd in ("missing", "%00", "$ne", "a" * 3000):
        assert app.http.get(f"/conversations/{odd}").status_code in (404, 422)
        assert app.http.delete(f"/conversations/{odd}").status_code in (404, 422)
        assert app.http.get(f"/files/{odd}/content").status_code in (404, 422)
        assert app.http.delete(f"/files/{odd}").status_code in (404, 422)
    assert app.ask("missing", "Hi?")["status"] == 404
    for question in ("", "   ", "a" * 4001):
        assert app.ask(chat, question)["status"] == 422
    assert app.ask(chat, "Hi?", request_id="1234567")["status"] == 422
    assert app.messages(chat) == []


def test_deleting_a_conversation_leaves_the_others(app, boat):  # I7
    gone, kept = app.conversation(), app.conversation()
    app.ask(gone, "One?", boat)
    app.ask(kept, "Two?", boat)
    assert app.http.delete(f"/conversations/{gone}").status_code == 204
    assert app.http.get(f"/conversations/{gone}").status_code == 404
    assert [c["id"] for c in app.http.get("/conversations").json()] == [kept]
    assert len(app.messages(kept)) == 2


def test_other_websites_are_refused(app):  # X9, D17
    evil = {"Origin": "https://evil.example"}
    file, chat = app.add("a.png", make_image()), app.conversation()
    assert app.http.delete(f"/files/{file['id']}", headers=evil).status_code == 403
    assert app.http.post("/conversations", headers=evil).status_code == 403
    body = {"approved": True}
    path = f"/conversations/{chat}/approvals/x"
    assert app.http.post(path, json=body, headers=evil).status_code == 403
    assert app.mcp("tools/list", **evil).status_code == 403
    assert "access-control-allow-origin" not in app.http.get("/files", headers=evil).headers
    for path in ("/files", "/mcp"):
        reply = app.http.get(path, headers={"Host": "evil.example"})
        assert reply.status_code in (400, 403, 421)
    assert app.file(file["id"])

    web_app = {"Origin": "http://localhost:3000"}
    allowed = app.http.get("/files", headers=web_app).headers["access-control-allow-origin"]
    assert allowed == "http://localhost:3000"
