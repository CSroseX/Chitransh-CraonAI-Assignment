# Decisions

What we are building, the choices behind it, and what we left out.

Update this file when a decision changes. For how to run the app, see the [README](README.md).

## Goal

A multimedia analysis assistant. A user picks images, videos and audio files on their computer, asks questions within or across them, and gets fast answers that cite the image or timestamp they rely on.

Two priorities settle most trade-offs: the agent must be **measurable** and **safe to ship**. A smaller scope done well beats a broad one half-finished.

## Requirements and how we meet them

| Requirement | Approach | How we show it works |
|---|---|---|
| Local media, no cloud storage | Files stay on a local disk volume. Only short audio pieces and still frames go to the model, inside the request | No file-storage API is used anywhere in the code |
| Questions within or across files | One search index over all files, which a question can narrow to chosen files | Eval questions that need more than one file |
| Fast answers | Slow work happens once, when a file is added. Search runs before the first model call | Median and slowest reply times in the eval |
| Citations on every answer | Code checks each citation against stored evidence | Eval checks file and time range |
| Follow-ups, and history that survives a restart | Messages and agent state are stored in MongoDB | Restart test |
| Search, clarify or say "I don't know" | Three separate outcomes, not just wording | Eval questions for each outcome |
| Human approval | The agent pauses, and code enforces the approval | Tests for approve, reject, reuse and restart |
| MCP | An HTTP MCP server on top of the same services as the web app | Tests that call the tools over HTTP |
| Next.js (TypeScript) UI | File panel, chat, and citations that open the source at the right moment | Demo video |
| Runs with one command | Docker Compose | Check from a fresh clone |

## Architecture

```mermaid
flowchart LR
  web[Next.js web app] --> api[FastAPI]
  client[MCP client] --> api
  api -- jobs --> redis[(Redis)]
  redis --> worker[Worker: ffmpeg + model]
  worker -- moments --> mongo[(MongoDB)]
  api --> agent[LangGraph agent]
  agent -- search, saved state --> mongo
  disk[(Local disk)] --- api
  disk --- worker
```

A **moment** is the unit of evidence: a piece of text, its file, and its start and end time. Images have no time range. Search, answers and citations all use moments.

### Adding a file

1. The API checks the file's real type and size, stores it on local disk, and queues a job.
2. The worker uses ffmpeg to cut audio into short segments and pick video frames.
3. The model transcribes speech, notes other sounds, and describes frames and images.
4. Moments and their embeddings are saved in MongoDB. The UI shows progress.

### Answering a question

1. Evidence is collected before the first model call. Small sets of files are sent whole; larger ones are searched.
2. The agent chooses its next step: answer, search again, look closer at the original media, ask the user to clarify, or say it doesn't know.
3. Code checks the citations before the answer is saved.

## Key decisions

### 1. Gemini for images, audio and video frames
One provider and one key cover all three media types, including sounds that are not speech. The main model is `gemini-3.5-flash-lite` and the fallback is `gemini-3.1-flash-lite`, both set by environment variables. We first chose `gemini-3.8-flash`, but on 24 December 2026 it failed or timed out on every test call because of high demand.

While the user waits, a second call starts if the first has not replied after 2.5 seconds, and the first good reply wins. In a test with a stalled call, this cut the wait from 30 seconds to a few.

**Trade-off:** we depend on one provider. Model calls sit behind a small interface so it can be replaced.

### 2. Media is sent inside the request, not through a file-storage API
Gemini's File API would be simpler for long videos, but it stores the upload. That goes against the requirement to avoid cloud storage.

**Trade-off:** we have to split media into small pieces ourselves.

### 3. Timestamps come from our cuts, not from the model
Models can invent times. In our setup test, beeps played from 2 to 4 seconds, and two models reported 1 to 3 and 0 to 4. We know exactly where each segment starts and ends, so a citation can only point to a real one.

**Trade-off:** a citation is as precise as its segment (4 to 12 seconds of sound, or about 2 seconds of a short video), not the exact word.

### 4. Search stays in MongoDB
We combine search by meaning and search by exact words, which catches names, numbers and on-screen text. The `mongodb-atlas-local` image supports both locally, so we don't need another database. We checked that both indexes still work after the containers are recreated, as long as `/data/mongot` is on a volume.

**Trade-off:** a larger image than plain MongoDB, and one meant for local use rather than production hosting.

### 5. Citations are enforced in code
Citations that don't match retrieved evidence are removed. An answer about what a whole file is about cites that file. An answer left with none is retried once, then becomes "I don't know". Clarifying questions and "I don't know" don't need a citation.

### 6. Approval is tied to one exact action
Deleting media and looking closely at more than one minute of a file for one question, in one look or several, need approval. LangGraph pauses the run and saves it in MongoDB. An approval covers that action and those files only, works once, and survives a restart. Typing "yes" in the chat does not count; the user must use the approval control. Asking something else cancels the request.

### 7. MCP clients cannot approve anything
The server offers four tools: list media, search, read and ask. If a question leads to an action that needs approval, the client is told to use the web app.

### 8. Redis handles short-lived work
Redis wakes the worker, holds live progress, a lock so each conversation has one answer running at a time, and a cache. Anything that must last is stored in MongoDB, including the list of files waiting to be processed, so losing Redis never loses a job.

### 9. The Gemini key can be pasted in the app
Anyone can start without editing a file. The key is checked with Google first, then kept in an in-memory volume that only the API and the worker share. We did not use Redis or MongoDB for this, because both save to disk. The API reports only whether a key is set, never the key.

**Trade-off:** the key may be lost on a restart. A key in `.env` survives one, but sits in a plain file.

## Edge cases to handle

| Area | Cases |
|---|---|
| Files | Corrupt, empty or oversized; wrong extension; duplicates; video with no audio; silent audio; unusual names; deleted after being cited |
| Model | Rate limits, timeouts, invalid output, blocked responses, missing or wrong key |
| Agent | Endless tool loops, unclear references, files still processing, nothing relevant found, instructions hidden inside media |
| System | Worker crash mid-job, database restart, the same question sent twice, browser disconnect mid-answer |

Text found inside media is treated as evidence, never as instructions.

## Testing and evaluation

- **Tests** cover logic such as citation checks, approvals and file validation. They need no API key.
- **The eval** runs 20 fixed steps on a few sample files against the running app. It covers speech, other sounds, images, video, questions across files, follow-ups, missing facts, clarification and approval.
- **Scoring uses fixed rules**, not another model: right outcome, right facts, right citation and time taken.
- **Two of the four sample files were never used while building the app.** Questions about them are reported separately.
- Failures are published with the results.

## Known limits

- **There is no login.** The app only listens on this computer and refuses requests from other websites, but any program on the computer can use its API, including the approval endpoint.
- **Counting repeated sounds is unreliable.** In a test with 8 beeps, repeated calls to both models counted 4, 5 or 6.
- **The Gemini free tier allows 15 requests a minute per model.** Long files and fast questions can hit it. Google also uses free-tier data to improve its products, so private media needs a paid key.

## Out of scope

- **Login and multiple users:** the app runs on one computer, and its ports listen on that computer only.
- **Cloud deployment:** the brief asks for a local run.
- **Speaker identification:** hard to do reliably in this scope.
- **Editing or exporting clips:** not needed to answer questions.
