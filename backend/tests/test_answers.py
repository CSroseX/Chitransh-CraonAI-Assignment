# Chitransh -CraonAI- Assignment
import subprocess
import threading
import time

import httpx2
import pytest
from conftest import FAKE_KEY, make_audio, make_image, make_video
from fake_gemini import Blocked, Fail, Slow, answer_from, step


def test_answer_cites_the_file_and_a_time_inside_it(app):  # U3, U4
    file = app.add("talk.mp4", make_video(5), speech="the code is 4417", picture="a test card")
    app.gemini.agent = answer_from("4417", "The code is 4417")
    reply = app.ask(app.conversation(), "What is the code?", file)
    assert reply["outcome"] == "answer"
    [source] = reply["citations"]
    assert (source["file_id"], source["file_name"]) == (file["id"], "talk.mp4")
    assert 0 <= source["start"] < source["end"] <= file["duration"]
    assert "4417" in source["text"]
    assert "[1]" in reply["text"]


def test_one_answer_can_cite_two_files(app):  # U5
    picture = app.add("sign.png", make_image(), picture="a sign that says Pune")
    sound = app.add("note.mp3", make_audio(3), speech="we meet in Pune")

    def agent(call):
        sign, note = call.evidence("a sign that says")[0], call.evidence("we meet")[0]
        return step("answer", text=f"Both say Pune [{sign}][{note}].")

    app.gemini.agent = agent
    reply = app.ask(app.conversation(), "Which city?", picture, sound)
    assert {c["file_id"] for c in reply["citations"]} == {picture["id"], sound["id"]}


def test_only_the_chosen_files_are_used(app):  # I4
    chosen = app.add("a.png", make_image(), picture="a red kite")
    app.add("b.png", make_image(), picture="a secret letter")
    app.ask(app.conversation(), "What is there?", chosen)
    prompt = app.gemini.of("agent")[0].prompt
    assert "red kite" in prompt
    assert "secret letter" not in prompt and "b.png" not in prompt


@pytest.mark.parametrize("text", ["It is a cat [E99].", "It is a cat [E0].", "It is a cat."])
def test_an_answer_without_a_real_source_is_never_shown(app, boat, text):  # R1, R2, D6
    file = boat
    app.gemini.agent = lambda call: step("answer", text=text)
    reply = app.ask(app.conversation(), "What is it?", file)
    assert reply["outcome"] == "unknown"
    assert "cat" not in reply["text"] and reply["citations"] == []
    assert len(app.gemini.of("agent")) == 2


def test_a_false_source_next_to_a_real_one_is_removed(app, boat):  # R1
    file = boat
    app.gemini.agent = lambda call: step("answer", text="A picture [E1][E50].")
    reply = app.ask(app.conversation(), "What is it?", file)
    assert len(reply["citations"]) == 1
    assert "50" not in reply["text"]


def test_a_broad_question_can_cite_a_whole_file(app, boat):
    file = boat
    app.gemini.agent = lambda call: step("answer", text="One picture [F1]. Not a file [F9].")
    reply = app.ask(app.conversation(), "What is the data about?", file)
    assert reply["outcome"] == "answer"
    [source] = reply["citations"]
    assert source["file_id"] == file["id"] and source["text"]
    assert "F1" not in reply["text"] and "F9" not in reply["text"]


def test_dont_know_and_clarify_are_separate_outcomes(app, boat):  # U6, U7, U8
    file, chat = boat, app.conversation()
    app.gemini.agent = lambda call: step("unknown", text="The price is not shown.")
    reply = app.ask(chat, "What does it cost?", file)
    assert (reply["outcome"], reply["citations"]) == ("unknown", [])

    app.gemini.agent = lambda call: step("clarify", text="Which car do you mean?")
    reply = app.ask(chat, "What about the car?", file)
    assert (reply["outcome"], reply["text"]) == ("clarify", "Which car do you mean?")

    app.ask(chat, "The blue one", file)
    prompt = app.gemini.of("agent")[-1].prompt
    assert "What about the car?" in prompt and "Which car do you mean?" in prompt


def test_history_survives_a_crash_and_a_follow_up_uses_it(app):  # U8, U9
    file, chat = app.add("a.png", make_image(), picture="a tall lighthouse"), app.conversation()
    app.gemini.agent = answer_from("lighthouse", "A lighthouse")
    app.ask(chat, "What is in the picture?", file)
    before = app.messages(chat)
    app.kill("api")
    app.start("api")
    assert app.messages(chat) == before
    assert [m["role"] for m in before] == ["user", "assistant"]
    app.ask(chat, "How tall is it?", file)
    assert "What is in the picture?" in app.gemini.of("agent")[-1].prompt


def test_history_opens_after_a_cited_file_is_deleted(app):  # D14
    file, chat = app.add("a.png", make_image(), picture="a boat"), app.conversation()
    app.gemini.agent = answer_from("boat")
    app.ask(chat, "What is it?", file)
    assert app.http.delete(f"/files/{file['id']}").status_code == 204
    assert app.messages(chat)[1]["citations"][0]["available"] is False


def test_no_files_gives_a_clear_reply_without_a_model_call(app):  # U15
    reply = app.ask(app.conversation(), "What is there?", file_ids=["missing"])
    assert (reply["outcome"], reply["citations"]) == ("unknown", [])
    assert not app.gemini.calls


def test_choosing_no_files_does_not_search_all_of_them(app):  # U15, I4
    app.add("private.png", make_image(), picture="a private letter")
    app.ask(app.conversation(), "What is there?", file_ids=[])
    assert all("private letter" not in call.prompt for call in app.gemini.of("agent"))


@pytest.mark.parametrize("question", ["xylophone", "What is the tune of the xylophone?"])
def test_exact_words_are_found_among_many_notes(app, long_audio, question):  # D5, D16
    app.gemini.agent = answer_from("xylophone")
    reply = app.ask(app.conversation(), question, long_audio)
    assert reply["outcome"] == "answer", "the only note with this word was not sent to the model"
    assert "xylophone" in reply["citations"][0]["text"]
    assert long_audio["moment_count"] > 60
    assert len(app.gemini.of("agent")[0].evidence()) < 40


def test_an_endless_search_loop_stops(app, long_audio):  # D15
    app.gemini.agent = lambda call: step("search", query=f"weather {len(app.gemini.calls)}")
    reply = app.ask(app.conversation(), "What is it?", long_audio)
    assert reply["outcome"] == "unknown"
    assert len(app.gemini.of("agent")) <= 6


def test_silly_times_from_the_model_stay_inside_the_file(app):  # D4
    file = app.add("clip.mp4", make_video(4))

    def agent(call):
        if found := call.evidence("a small detail"):
            return step("answer", text=f"Seen [{found[0]}].")
        return step("look", file="F1", query="detail", start=-50, end=99999)

    app.gemini.agent = agent
    [source] = app.ask(app.conversation(), "What happens?", file)["citations"]
    assert 0 <= source["start"] < source["end"] <= file["duration"]


def test_closer_look_opens_the_right_one_of_two_files_with_the_same_name(app):  # C1
    first = app.add("photo.png", make_image("red"), picture="a red wall")
    second = app.add("photo.png", make_image("blue"), picture="a blue door")

    def agent(call):
        if found := call.evidence("a small detail"):
            return step("answer", text=f"Seen [{found[0]}].")
        return step("unknown", look_at=call.evidence("blue door")[0], missing="the number")

    app.gemini.agent = agent
    reply = app.ask(app.conversation(), "Which number is on the door?", first, second)
    [(_, picture)] = app.gemini.of("look")[0].media
    red, _, blue = subprocess.run(
        ["ffmpeg", "-v", "error", "-i", "-", "-vf", "scale=1:1", "-f", "rawvideo", "-pix_fmt",
         "rgb24", "-"], input=picture, capture_output=True, check=True,
    ).stdout  # fmt: skip
    shown = "second" if blue > red else "first"
    cited = "second" if reply["citations"][0]["file_id"] == second["id"] else "first"
    assert (shown, cited) == ("second", "second"), "the other photo.png was used"


def test_a_stalled_call_does_not_hold_up_the_answer(app, boat):  # D1, D2
    file = boat
    good = answer_from("boat")
    app.gemini.agent = lambda call: (
        Slow(20, good(call)) if call.model == "gemini-3.5-flash-lite" else good(call)
    )
    started = time.monotonic()
    assert app.ask(app.conversation(), "What is it?", file)["outcome"] == "answer"
    assert time.monotonic() - started < 6
    assert [c.model for c in app.gemini.of("agent")][:2] == [
        "gemini-3.5-flash-lite", "gemini-3.1-flash-lite",
    ]  # fmt: skip


@pytest.mark.parametrize(
    "bad", [Fail(503), Fail(429), Fail(400), Blocked(), "not json", '{"action": "explode"}'],
    ids=["down", "rate limit", "refused", "blocked", "garbage", "wrong shape"],
)  # fmt: skip
def test_a_broken_model_gives_a_clear_error_and_the_chat_recovers(app, boat, bad):  # R3, X7
    file, chat = boat, app.conversation()
    app.gemini.agent = lambda call: bad
    started = time.monotonic()
    error = app.ask(chat, "What is it?", file, request_id="request-" + chat)
    assert error["status"] in (502, 503), error
    assert time.monotonic() - started < 15
    for secret in (FAKE_KEY, "Traceback", "/srv", "/work", app.gemini.url):
        assert secret not in error["detail"]

    app.gemini.agent = answer_from("boat")
    assert app.ask(chat, "What is it?", file, request_id="request-" + chat)["outcome"] == "answer"
    assert [m["role"] for m in app.messages(chat)] == ["user", "assistant"]


def test_the_same_request_sent_again_is_answered_once(app, boat):  # I1
    file, chat = boat, app.conversation()
    first = app.ask(chat, "What is it?", file, request_id="same-" + chat)
    calls = len(app.gemini.calls)
    assert app.ask(chat, "What is it?", file, request_id="same-" + chat)["id"] == first["id"]
    assert len(app.gemini.calls) == calls
    assert len(app.messages(chat)) == 2


@pytest.mark.parametrize("where", ["same conversation", "another conversation"])
def test_a_reused_request_id_never_returns_an_answer_to_another_question(app, boat, where):  # C2
    chat = app.conversation()
    first = app.ask(chat, "What is it?", boat, request_id="same-" + chat)
    second_chat = chat if where == "same conversation" else app.conversation()
    reply = app.ask(second_chat, "Who is she?", boat, request_id="same-" + chat)
    assert reply.get("id") != first["id"], "the reply to a different question came back"


def test_two_questions_at_once_and_a_closed_browser(app, boat):  # D11, D18, R9
    file, chat = boat, app.conversation()
    asked = threading.Event()

    def agent(call):
        asked.set()
        return Slow(1.5, answer_from("boat")(call))

    app.gemini.agent = agent

    def ask_and_leave():
        try:
            path = f"/conversations/{chat}/messages"
            app.http.post(path, json={"question": "First?", "file_ids": [file["id"]]}, timeout=0.7)
        except httpx2.TimeoutException:
            pass

    browser = threading.Thread(target=ask_and_leave)
    browser.start()
    assert asked.wait(5)
    assert app.ask(chat, "Second?", file)["status"] == 409
    browser.join()
    time.sleep(2)
    messages = app.messages(chat)
    assert [m["text"] for m in messages if m["role"] == "user"] == ["First?"]
    assert messages[-1]["outcome"] == "answer"
    assert app.ask(chat, "Third?", file)["outcome"] == "answer"
