# Media assistant

Pick images, videos and audio files on your computer, ask questions about them, and get fast answers that link to the picture or the exact moment they came from.

- Asks within one file or across all of them, and handles follow-up questions
- Every answer cites its sources. Click one to open the image or play that moment
- Asks you to clarify, or says it isn't in your files, instead of guessing
- Asks for your approval before it deletes a file or examines more than a minute of one
- Files and chats stay on your computer and survive a restart
- Other AI tools can use it through MCP

## Run it

You need Docker and a [Gemini API key](https://aistudio.google.com/apikey).

```sh
cp .env.example .env      # then put your key in .env
docker compose up --build
```

Open http://localhost:3000. The first start downloads a few images, so it takes some minutes. Sample files to try are in `eval/samples`.

## How it works

```mermaid
flowchart LR
  web[Next.js web app] --> api[FastAPI]
  client[MCP client] --> api
  api -- jobs --> redis[(Redis)]
  redis --> worker[Worker: ffmpeg + Gemini]
  worker -- moments --> mongo[(MongoDB)]
  api --> agent[LangGraph agent]
  agent -- search, saved state --> mongo
  disk[(Local disk)] --- api
  disk --- worker
```

**When you add a file,** a worker cuts it into short **moments**: a few seconds of sound, a video frame or an image. The model writes down what is said, heard and shown in each one. The file itself stays on local disk. Only small pieces go to the model, inside the request, and no file-storage service is used.

**When you ask,** the agent gets the evidence before its first model call, so most questions need only one. It then picks one step: answer, search, read a part of a file, look at the original again, ask you to clarify, say it doesn't know, or propose a delete.

**What code enforces, not the model:**

- **Citations.** Times come from our own cuts, never from the model. A citation that matches no evidence is removed, and an answer with none left is retried once, then becomes "I don't know".
- **Approval.** The agent pauses and its state is saved in MongoDB. An approval covers one exact action, works once, and still works after a restart.
- **Limits.** At most 4 steps per question. A second model call starts if the first is slow, and a fallback model takes over if the main one fails.

[DECISIONS.md](DECISIONS.md) explains each choice, its trade-off and what was left out.

| Folder | Contents |
|---|---|
| `backend/app` | API, worker, search, agent and MCP server |
| `backend/tests` | Tests, which use a fake model and need no key |
| `frontend` | Next.js web app |
| `eval` | Sample files, questions, scoring and results |

## Use it from an MCP client

Connect to `http://localhost:8000/mcp` (streamable HTTP). The tools are `list_media`, `search_media`, `read_media` and `ask`. For example, in Claude Code:

```sh
claude mcp add --transport http media http://localhost:8000/mcp
```

MCP clients can't approve anything. They are told to send the user to the web app.

## Tests and evaluation

Both run while the app is running:

```sh
docker compose -f backend/tests/compose.yml run --rm tests   # 73 tests, about 2 minutes, no model calls
docker compose run --rm eval                                 # real model calls, a few cents
```

The latest [eval run](eval/RESULTS.md) passed **19 of 19** steps, with a **median reply time of 1.1 seconds**. They cover speech, other sounds, images, video, questions across files, follow-ups, missing facts, a vague question and approval. Scoring uses fixed rules: the outcome, the facts, and whether the citation points to the right file and time.

The first run scored 16 of 19. Two misses were mistakes in the eval itself: it rejected "March the 14th", and one question asked about something the picture doesn't say. The third was a real partial answer, where the narrator's words were only half reported. It passed in the second run without a change, so expect that question to vary. The sample files are short and simple, so this shows that the parts work together, not how accurate the app is on long or messy recordings.

## Known limits

- **There is no login.** The app only listens on this computer and refuses requests from other websites, but other programs on the computer can use its API.
- **Counting repeated sounds is unreliable.** The model counted 4 to 6 beeps where there were 8.
- **A citation is as exact as its moment:** 4 to 12 seconds for sound, about 2 seconds for a short video.
- **Limits:** 500 MB and 2 hours per file.
- **On Gemini's free tier,** long files can hit the rate limit, and Google may use the data to improve its products. Use a paid key for private media.
