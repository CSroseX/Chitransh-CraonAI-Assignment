# Chitransh -CraonAI- Assignment
import os

import pytest
from conftest import FAKE_KEY, make_image
from fake_gemini import answer_from
from pymongo import MongoClient

SECRET = "AIza-user-key-that-must-stay-secret"
WRONG = "AIza-wrong-key-that-must-stay-secret"


@pytest.fixture
def own_key(app):
    app.gemini.good_keys = {SECRET}
    yield app
    app.http.delete("/key")


def everything_stored(app) -> str:
    database = MongoClient(os.environ["MONGODB_URL"])[app.database]
    found = [str(list(database[name].find())) for name in database.list_collection_names()]
    for key in app.redis.scan_iter("*"):
        found += [str(key), str(app.redis.dump(key))]
    for path in app.folder.rglob("*"):
        if path.is_file() and path.parent.name != "memory":
            found += [path.name, path.read_bytes().decode("latin-1")]
    return "\n".join(found)


def test_an_added_key_is_used_everywhere_and_shown_nowhere(own_key):
    app = own_key
    replies = [app.http.put("/key", json={"key": f" {SECRET}\n"})]
    assert replies[0].json() == {"source": "app"}

    file = app.add("boat.png", make_image(), picture="a red boat")
    app.gemini.agent = answer_from("boat")
    chat = app.conversation()
    assert app.ask(chat, "What is it?", file)["outcome"] == "answer"
    assert set(app.gemini.keys) == {SECRET}

    for path in ("/key", "/files", "/health", "/openapi.json", f"/conversations/{chat}"):
        replies.append(app.http.get(path))
    for reply in replies:
        assert SECRET not in reply.text + str(reply.headers)
    assert SECRET not in everything_stored(app)
    assert (app.folder / "memory" / "gemini").stat().st_mode & 0o077 == 0


def test_a_refused_key_changes_nothing_and_is_not_repeated(own_key):
    app = own_key
    app.http.put("/key", json={"key": SECRET})
    bodies = [{"key": WRONG}, {"key": f"{WRONG} x"}, {"key": ""}, {"kee": WRONG}, {"key": [WRONG]}]
    for body in bodies:
        reply = app.http.put("/key", json=body)
        assert reply.status_code in (400, 422), reply.text
        assert WRONG not in reply.text
    assert app.http.get("/key").json() == {"source": "app"}
    assert WRONG not in everything_stored(app)


def test_another_website_cannot_change_the_key(own_key):
    app = own_key
    site = {"Origin": "https://example.com"}
    assert app.http.put("/key", json={"key": SECRET}, headers=site).status_code == 403
    assert app.http.delete("/key", headers=site).status_code == 403
    assert app.http.get("/key").json() == {"source": "env"}


def test_the_app_starts_without_a_key_and_works_once_one_is_added(own_key):
    app = own_key
    app.kill("worker")
    app.kill("api")
    app.env["GEMINI_API_KEY"] = ""
    try:
        app.ensure_running()
        assert app.http.get("/key").json() == {"source": None}
        picture = ("later.png", make_image())
        assert app.http.post("/files", files=[("files", picture)]).status_code == 409
        app.http.put("/key", json={"key": SECRET})
        assert app.add(*picture)["status"] == "ready"
        assert app.http.delete("/key").json() == {"source": None}
    finally:
        app.kill("worker")
        app.kill("api")
        app.env["GEMINI_API_KEY"] = FAKE_KEY
        app.ensure_running()
