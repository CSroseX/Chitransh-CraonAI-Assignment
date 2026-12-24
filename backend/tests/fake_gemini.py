# Chitransh -CraonAI- Assignment
import base64
import hashlib
import json
import random
import re
import threading
import time
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

ALLOWED_MODELS = {"gemini-3.5-flash-lite", "gemini-3.1-flash-lite", "gemini-embedding-2"}


@dataclass
class Fail:
    status: int


@dataclass
class Slow:
    seconds: float
    reply: object


class Blocked:
    pass


@dataclass
class Call:
    path: str
    body: dict
    kind: str
    model: str
    texts: list[str] = field(default_factory=list)
    media: list[tuple[str, bytes]] = field(default_factory=list)
    fields: set[str] = field(default_factory=set)

    @property
    def prompt(self) -> str:
        return "\n".join(self.texts)

    def evidence(self, containing: str = "") -> list[str]:
        lines = re.findall(r"^(E\d+) (\[.*)$", self.prompt, re.MULTILINE)
        return [label for label, line in lines if containing.lower() in line.lower()]


def step(action: str, **values) -> dict:
    empty = {"missing": "", "look_at": "", "text": "", "query": "", "file": "", "files": []}
    return empty | {"start": 0, "end": 0, "action": action} | values


def answer_from(containing: str, text: str = "It is there"):

    def reply(call: Call) -> dict:
        found = call.evidence(containing)
        return step("answer", text=f"{text} [{found[0]}].") if found else step("unknown")

    return reply


class FakeGemini:
    def __init__(self):
        self.all_calls: list[Call] = []
        self.good_keys: set[str] = set()
        self.reset()
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), self._handler())
        self.server.daemon_threads = True
        self.url = f"http://127.0.0.1:{self.server.server_port}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def reset(self) -> None:
        self.calls: list[Call] = []
        self.agent = lambda call: step("unknown", text="Not in the files.")
        self.look = lambda call: {"items": [{"number": 1, "observation": "a small detail"}]}
        self.speech = "people talk about the weather"
        self.picture = "a plain coloured picture"
        self.media = None
        self.keys: list[str] = []

    def of(self, kind: str) -> list[Call]:
        return [call for call in self.calls if call.kind == kind]

    def _reply(self, call: Call):
        if call.kind == "agent":
            return self.agent(call)
        if call.kind == "look":
            return self.look(call)
        if self.media:
            reply = self.media(call)
            if reply is not None:
                return reply
        numbers = [int(n) for n in re.findall(r"^Number (\d+):$", call.prompt, re.MULTILINE)]
        if call.kind == "audio":
            return {"items": [{"number": n, "speech": self.speech, "sounds": ""} for n in numbers]}
        if call.kind == "picture":
            return {
                "items": [
                    {"number": n, "description": self.picture, "visible_text": ""} for n in numbers
                ]
            }
        return {"summary": "A short test file."}

    def _handler(fake):  # noqa: N805
        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *_):
                pass

            def do_GET(self):
                key = self.headers["x-goog-api-key"]
                if key in fake.good_keys:
                    self._send(200, {"name": self.path.split("/v1beta/")[-1]})
                else:
                    error = {"code": 400, "message": f"bad key {key}", "status": "INVALID"}
                    self._send(400, {"error": error})

            def do_POST(self):
                fake.keys.append(self.headers["x-goog-api-key"])
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                call = _read_call(self.path, body)
                fake.calls.append(call)
                fake.all_calls.append(call)
                try:
                    if call.kind == "embed":
                        self._send(200, _embeddings(body))
                        return
                    reply = fake._reply(call)
                    if isinstance(reply, Slow):
                        time.sleep(reply.seconds)
                        reply = reply.reply
                    if isinstance(reply, Fail):
                        error = {"code": reply.status, "message": "fake error", "status": "FAKE"}
                        self._send(reply.status, {"error": error})
                    elif isinstance(reply, Blocked):
                        self._send(200, {"promptFeedback": {"blockReason": "SAFETY"}})
                    else:
                        text = reply if isinstance(reply, str) else json.dumps(reply)
                        content = {"role": "model", "parts": [{"text": text}]}
                        self._send(
                            200, {"candidates": [{"content": content, "finishReason": "STOP"}]}
                        )
                except (BrokenPipeError, ConnectionResetError):
                    pass

            def _send(self, status: int, body: dict) -> None:
                data = json.dumps(body).encode()
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

        return Handler


def _read_call(path: str, body: dict) -> Call:
    model = re.search(r"models/([^:/]+)", path)
    schema = json.dumps(body.get("generationConfig", {}))
    marks = {"action": "agent", "observation": "look", "speech": "audio", "visible_text": "picture"}
    kind = next((kind for mark, kind in marks.items() if f'"{mark}"' in schema), "summary")
    if "mbed" in path.rsplit(":", 1)[-1]:
        kind = "embed"
    call = Call(path, body, kind, model[1] if model else "")
    for content in body.get("contents", []):
        for part in content.get("parts", []):
            if "text" in part:
                call.texts.append(part["text"])
            call.fields |= set(part)
            if data := part.get("inlineData") or part.get("inline_data"):
                raw = base64.b64decode(data["data"].replace("-", "+").replace("_", "/"))
                call.media.append((data.get("mimeType") or data["mime_type"], raw))
    return call


def _embeddings(body: dict) -> dict:

    def vector(content: dict) -> dict:
        seed = hashlib.sha256(json.dumps(content.get("content", content)).encode()).digest()
        source = random.Random(seed)
        return {"values": [source.gauss(0, 1) for _ in range(768)]}

    if "requests" in body:
        return {"embeddings": [vector(request) for request in body["requests"]]}
    return {"embedding": vector(body), "embeddings": [vector(body)]}
