# Chitransh -CraonAI- Assignment
import subprocess
import tempfile
import threading
import time
from pathlib import Path

import pytest
from conftest import make_audio, make_image, make_video
from fake_gemini import Fail, Slow


def stored(app) -> set[str]:
    folder = app.folder / "data"
    return {str(p.relative_to(folder)) for p in folder.rglob("*") if p.is_file()}


def test_each_kind_of_file_becomes_ready(app):  # U1, U2, R8, D13
    before = stored(app)
    results = app.upload(
        ("picture.png", make_image()),
        ("film.mp4", make_video(3)),
        ("silent film.mp4", make_video(3, sound=False)),
        ("speech.mp3", make_audio(3)),
        ("silence.mp3", make_audio(3, "anullsrc")),
        ("very short.mp3", make_audio(0.2)),
        ("broken.jpg", b"this is not a picture"),
    )
    assert results[-1]["status"] == "rejected" and results[-1]["error"]
    kinds = [app.wait(file["id"])["kind"] for file in results[:-1]]
    assert kinds == ["image", "video", "video", "audio", "audio", "audio"]
    assert len(stored(app) - before) == 6


@pytest.mark.parametrize(
    "name, data",
    [
        ("notes.mp4", b"just some text"),
        ("empty.png", b""),
        ("page.jpg", b"<html><script>alert(1)</script></html>"),
        ("drawing.png", b'<svg xmlns="http://www.w3.org/2000/svg" width="9" height="9"/>'),
        ("list.mp4", b"#EXTM3U\n#EXTINF:5,\nfile:///etc/passwd\n#EXT-X-ENDLIST\n"),
        ("list.mp3", b"ffconcat version 1.0\nfile /etc/passwd\n"),
        ("big.mp4", b"\0" * (5 * 1024 * 1024 + 1)),
    ],
)
def test_bad_files_are_refused_and_leave_nothing_behind(app, name, data):  # X2, X3, X4
    before = stored(app)
    [result] = app.upload((name, data))
    assert result["status"] == "rejected"
    assert result["error"] and str(app.folder) not in result["error"]
    assert stored(app) == before


def test_a_file_that_is_too_long_is_refused(app):  # X4
    [result] = app.upload(("long.mp3", make_audio(12 * 60, "anullsrc")))
    assert result["status"] == "rejected" and "11 minutes" in result["error"]


def test_a_video_cut_off_halfway_ends_in_a_clear_state(app):  # X3
    [result] = app.upload(("cut.mp4", make_video(5)[:-3000]))
    if result["status"] != "rejected":
        result = app.wait(result["id"], "failed")
    assert result["error"]


@pytest.mark.parametrize(
    "name", ["../../../evil.png", "..\\..\\evil.png", "/etc/evil.png", "फोटो 😀.png", "a" * 900]
)
def test_unusual_names_are_safe(app, name):  # X1, D13
    before = stored(app)
    file = app.add(name, make_image())
    assert stored(app) - before == {f"media/{file['id']}"}
    assert ".." not in file["name"] and "/" not in file["name"] and file["name"]
    assert len(file["name"]) <= 255


def test_the_same_file_twice_is_processed_once(app):  # U16
    picture = make_image()
    first = app.add("a.png", picture)
    calls = len(app.gemini.calls)
    [second] = app.upload(("copy.png", picture))
    assert (second["id"], second["duplicate"]) == (first["id"], True)
    time.sleep(0.5)
    assert len(app.gemini.calls) == calls


def test_original_can_be_played_from_any_point(app):  # I6
    data = make_video(3)
    file = app.add("film.mp4", data)
    response = app.http.get(f"/files/{file['id']}/content", headers={"Range": "bytes=100-199"})
    assert (response.status_code, response.content) == (206, data[100:200])


def test_only_short_pieces_go_to_the_model_inside_the_request(app, long_audio):  # D3
    calls = long_audio["processing_calls"]
    pieces = [data for call in calls for _, data in call.media]
    assert len(pieces) >= 50
    used = set().union(*(call.fields for call in app.gemini.all_calls))
    assert used <= {"text", "inlineData", "inline_data"}, used
    assert all("upload" not in call.path for call in app.gemini.all_calls)
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "piece.mp3"
        path.write_bytes(max(pieces, key=len))
        length = subprocess.run(
            ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", path],
            capture_output=True, check=True, text=True,
        ).stdout  # fmt: skip
    assert float(length) < 13


def test_asking_about_a_file_that_is_still_processing(app):  # U14
    app.gemini.media = lambda call: Slow(1.5, Fail(400))
    [file] = app.upload(("busy.png", make_image()))
    reply = app.ask(app.conversation(), "What is it?", file)
    assert (reply["outcome"], reply["citations"]) == ("unknown", [])
    assert "process" in reply["text"]
    app.wait(file["id"], "failed")


def test_a_failed_file_is_not_used_as_evidence(app):  # U2
    app.gemini.media = lambda call: Fail(400)
    [bad] = app.upload(("bad.mp3", make_audio(1)))
    app.wait(bad["id"], "failed")
    reply = app.ask(app.conversation(), "What is said?", bad)
    assert (reply["outcome"], reply["citations"]) == ("unknown", [])
    assert not app.gemini.of("agent")


def test_a_short_model_outage_does_not_lose_the_file(app):  # R4
    replies = [Fail(503), "garbage"]
    app.gemini.media = lambda call: replies.pop() if replies else None
    [file] = app.upload(("a.png", make_image()))
    app.wait(file["id"])


def test_a_refused_file_fails_clearly_and_can_be_added_again(app):  # R4
    picture = make_image()
    app.gemini.media = lambda call: Fail(400)
    [file] = app.upload(("a.png", picture))
    assert app.wait(file["id"], "failed")["error"]
    app.gemini.media = None
    [again] = app.upload(("a.png", picture))
    app.wait(again["id"])


def test_a_worker_crash_and_a_lost_redis_do_not_lose_files(app):  # R5, D12
    started = threading.Event()

    def stall(call):
        started.set()
        return Slow(5, {"items": []})

    app.gemini.media = stall
    [half_done] = app.upload(("half.png", make_image()))
    assert started.wait(15)
    app.kill("worker")
    app.gemini.media = None
    [waiting] = app.upload(("waiting.png", make_image()))
    app.redis.flushdb()
    app.start("worker")
    app.wait(half_done["id"])
    app.wait(waiting["id"])


def test_a_file_deleted_while_processing_does_not_come_back(app):  # I8
    started = threading.Event()

    def stall(call):
        started.set()
        return Slow(1, {"items": [{"number": 1, "description": "ghost", "visible_text": ""}]})

    app.gemini.media = stall
    [file] = app.upload(("a.png", make_image()))
    assert started.wait(15)
    assert app.http.delete(f"/files/{file['id']}").status_code == 204
    app.gemini.media = None
    app.add("next.png", make_image())
    time.sleep(2.5)
    assert app.file(file["id"]) is None
    found = app.tool_reply("search_media", query="ghost")
    assert all(moment["file_id"] != file["id"] for moment in found)
    assert f"media/{file['id']}" not in stored(app)
