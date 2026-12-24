# Chitransh -CraonAI- Assignment
import json
import mimetypes
import os
import statistics
import sys
import time
import urllib.request
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

API = os.environ.get("API_URL", "http://localhost:8000")
HERE = Path(__file__).parent
MEETING, DEMO, RECEIPT, CHECKLIST = "meeting.mp3", "product-demo.mp4", "receipt.png", "checklist.png"

CASES = [
    ("audio fact", False, [
        ("Why was the Orion launch moved, and to which date?", "answer", [("march 14", "march the 14", "14 march", "14th of march"), "batter"], [(MEETING, 5, 16)]),
        ("Who owns that supplier contract?", "answer", ["priya"], [(MEETING, 5, 16)]),
    ]),
    ("audio detail", False, [
        ("What budget was approved in the meeting?", "answer", [("42,000", "42000", "42k")], [(MEETING, 25, 37)]),
        ("And who sends the test report, and when?", "answer", ["marco", "friday"], [(MEETING, 25, 37)]),
    ]),
    ("sound that is not speech", False, [
        ("Was there any alarm in the meeting, and what was it for?", "answer", ["test"], [(MEETING, 15, 26)]),
    ]),
    ("image text", False, [
        ("How much did the bagel cost, and what was the total on the receipt?", "answer", ["4.50", "13.50"], [(RECEIPT, None, None)]),
    ]),
    ("on screen in a video", True, [
        ("What is the lamp's order code and price?", "answer", ["7741", "59"], [(DEMO, 16, 24.2)]),
        ("What was on screen just before that?", "answer", ["18", "3"], [(DEMO, 8, 16.5)]),
    ]),
    ("spoken in a video", True, [
        ("How much does the lamp weigh, and is it waterproof?", "answer", ["210", ("waterproof", "yes")], [(DEMO, 8, 16.5)]),
        ("How can I get free shipping?", "answer", ["april"], [(DEMO, 16, 24.2)]),
    ]),
    ("both seen and heard", True, [
        ("At the moment the battery life is shown, what is the narrator saying?", "answer", ["210", "waterproof"], [(DEMO, 8, 16.5)]),
    ]),
    ("image reasoning", True, [
        ("Which launch checklist items are not done yet, and who owns the press release?", "answer", ["battery", "press", "lena"], [(CHECKLIST, None, None)]),
    ]),
    ("across files", True, [
        ("Does the launch checklist agree with what the meeting said about the battery?", "answer", ["batter"], [(CHECKLIST, None, None), (MEETING, 5, 16)]),
    ]),
    ("not in the files: weather", False, [("What was the weather during the meeting?", "unknown", [], [])]),
    ("not in the files: warranty", True, [("How long is the lamp's warranty?", "unknown", [], [])]),
    ("not in the files: general knowledge", True, [("Who is the president of France?", "unknown", [], [])]),
    ("broad question", True, [
        ("what is the data about", "answer", ["lamp", "meeting", "checklist", "receipt"], [(MEETING, None, None), (DEMO, None, None), (RECEIPT, None, None), (CHECKLIST, None, None)]),
    ]),
    ("too vague", True, [("What about the other one?", "clarify", [], [])]),
    ("approval, then declined", True, [
        (f"Delete {CHECKLIST}", "approval", [], []),
        (False, "declined", [], []),
    ]),
]


def call(path, body=None, method=None, headers=None):
    data = json.dumps(body).encode() if isinstance(body, (dict, list)) else body
    headers = headers or ({"Content-Type": "application/json"} if data else {})
    request = urllib.request.Request(API + path, data, headers, method=method)
    with urllib.request.urlopen(request, timeout=180) as response:
        text = response.read().decode()
    return text


def reply_to(path, body):
    for event in call(path, body).split("\n\n"):
        name, _, data = event.partition("\ndata: ")
        if name == "event: reply":
            return json.loads(data)
        if name == "event: error":
            raise RuntimeError(json.loads(data)["detail"])
    raise RuntimeError("No reply")


def upload(names):
    boundary = uuid.uuid4().hex
    body = b""
    for name in names:
        body += (
            f'--{boundary}\r\nContent-Disposition: form-data; name="files"; filename="{name}"\r\n'
            f"Content-Type: {mimetypes.guess_type(name)[0]}\r\n\r\n"
        ).encode() + (HERE / "samples" / name).read_bytes() + b"\r\n"
    body += f"--{boundary}--\r\n".encode()
    results = json.loads(call("/files", body, headers={"Content-Type": f"multipart/form-data; boundary={boundary}"}))
    ids = {name: result["id"] for name, result in zip(names, results, strict=True)}
    added = [result["id"] for result in results if not result.get("duplicate")]

    deadline = time.monotonic() + 180
    while time.monotonic() < deadline:
        status = {f["id"]: f for f in json.loads(call("/files"))}
        states = {status[i]["status"] for i in ids.values()}
        if "failed" in states:
            sys.exit(f"A sample file failed: {[status[i]['error'] for i in ids.values()]}")
        if states == {"ready"}:
            return ids, added
        time.sleep(1)
    sys.exit("The sample files were not ready in time")


def problems(reply, outcome, facts, sources, ids):
    found = []
    if reply["outcome"] != outcome:
        found.append(f"outcome was {reply['outcome']}, not {outcome}")
    text = reply["text"].lower()
    for fact in facts:
        options = fact if isinstance(fact, tuple) else (fact,)
        if not any(option in text for option in options):
            found.append(f"missing {options[0]!r}")
    for name, start, end in sources:
        cited = [c for c in reply.get("citations", []) if c["file_id"] == ids[name]]
        if start is not None:
            cited = [c for c in cited if c["start"] < end and c["end"] > start]
        if not cited:
            found.append(f"did not cite {name}" + (f" at {start}-{end}s" if start is not None else ""))
    if outcome == "unknown" and reply.get("citations"):
        found.append("cited a source for something it doesn't know")
    return found


def run_case(case, ids):
    label, new, turns = case
    conversation = json.loads(call("/conversations", method="POST"))["id"]
    rows, last = [], None
    try:
        for question, outcome, facts, sources in turns:
            started = time.monotonic()
            try:
                if isinstance(question, bool):
                    last = reply_to(f"/conversations/{conversation}/approvals/{last['id']}", {"approved": question})
                    question = "(approve)" if question else "(decline)"
                else:
                    body = {"question": question, "file_ids": list(ids.values()), "request_id": str(uuid.uuid4())}
                    last = reply_to(f"/conversations/{conversation}/messages", body)
                found, text = problems(last, outcome, facts, sources, ids), last["text"]
            except Exception as error:
                found, text = [f"error: {error}"], ""
            rows.append((label, new, question, found, time.monotonic() - started, text))
    finally:
        call(f"/conversations/{conversation}", method="DELETE")
    return rows


def main():
    started = time.monotonic()
    ids, added = upload([MEETING, DEMO, RECEIPT, CHECKLIST])
    ready = time.monotonic() - started
    try:
        with ThreadPoolExecutor(4) as pool:
            rows = [row for rows in pool.map(lambda case: run_case(case, ids), CASES) for row in rows]
    finally:
        for file_id in added:
            call(f"/files/{file_id}", method="DELETE")

    def score(chosen):
        return f"{sum(not row[3] for row in chosen)}/{len(chosen)}"

    seconds = sorted(row[4] for row in rows if not row[2].startswith("("))
    lines = [
        "# Eval results",
        "",
        f"Run on {time.strftime('%Y-%m-%d %H:%M UTC', time.gmtime())} with `docker compose run --rm eval`.",
        "Real model calls, four conversations at a time, scored by rule: the outcome, the facts in the reply,",
        "and whether the citation points to the right file and time.",
        "",
        f"- **All questions:** {score(rows)}",
        f"- **About files never used while building the app:** {score([r for r in rows if r[1]])}",
        f"- **Reply time:** median {statistics.median(seconds):.1f}s, slowest {seconds[-1]:.1f}s",
    ]
    if len(added) == len(ids):
        lines.append(f"- **All four files ready to ask about:** {ready:.0f}s after upload")
    lines += ["", "| Check | Question | Result | Time |", "|---|---|---|---|"]
    for label, _, question, found, taken, _ in rows:
        lines.append(f"| {label} | {question} | {'; '.join(found) or 'pass'} | {taken:.1f}s |")
    (HERE / "RESULTS.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines))
    for row in rows:
        if row[3]:
            print(f"\nFAILED {row[2]}\n  {row[3]}\n  Reply: {row[5]}")
    sys.exit(any(row[3] for row in rows))


if __name__ == "__main__":
    main()
