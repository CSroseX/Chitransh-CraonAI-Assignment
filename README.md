# Media assistant

Pick images, videos and audio files on your computer, ask questions about them, and get fast answers that link to the picture or the exact moment they came from.

- Asks within one file or across all of them, and handles follow-up questions
- Every answer cites its sources. Click one to open the image or play that moment
- Asks you to clarify, or says it isn't in your files, instead of guessing
- Asks for your approval before it deletes a file or examines more than a minute of one
- Files and chats stay on your computer and survive a restart
- Other AI tools can use it through MCP

**[Evals](#evals-accuracy-and-speed): 20 of 20 passed, median reply 1.1 seconds** | [Architecture](#how-it-works) | [Tests](#tests) | [Decisions](DECISIONS.md)

## Run it

You need Docker and a [Gemini API key](https://aistudio.google.com/apikey).

```sh
docker compose up --build
```

Open http://localhost:3000, paste your key and add some files. The first start downloads a few images, so it takes some minutes.

**What happens to your key:** it is checked with Google, then kept in an in-memory volume shared by the API and the worker. The app never writes it to disk or logs, never sends it back to the browser, and sends it only to Google. You may need to paste it again after a restart. To keep a key across restarts, copy `.env.example` to `.env` and put it there instead. Git ignores that file.

## Evals: accuracy and speed

The evals ask the running app real questions about sample files and score every answer. **Latest run: 20 of 20 passed, median reply time 1.1 seconds.**

Four small sample files are in [`eval/samples`](eval/samples):

| File | What is in it |
|---|---|
| `meeting.mp3` | 37 seconds: a short project meeting, interrupted by a fire alarm test |
| `product-demo.mp4` | 24 seconds: three slides about a lamp, with a narrator who says things the slides don't |
| `receipt.png` | A cafe receipt |
| `checklist.png` | A launch checklist, partly done |

With the app running, this command adds the files, asks the questions with real model calls and scores the replies:

```sh
docker compose run --rm eval
```

It takes under a minute and costs a few cents. A step passes only if the outcome is right, the expected facts are in the reply, and the citation points to the right file and time. The scoring uses fixed rules, not another model.

| Latest run | Result |
|---|---|
| Steps passed | **20 of 20** |
| Reply time | **median 1.1s**, slowest 2.8s |

| Question | What it checks | Result | Time |
|---|---|---|---|
| Why was the Orion launch moved, and to which date? | speech | pass | 1.1s |
| Was there any alarm in the meeting, and what was it for? | other sounds | pass | 0.8s |
| How much did the bagel cost, and what was the total on the receipt? | text in an image | pass | 1.4s |
| What is the lamp's order code and price? | video, on screen | pass | 0.8s |
| What was on screen just before that? | follow-up | pass | 1.4s |
| How much does the lamp weigh, and is it waterproof? | video, spoken | pass | 0.8s |
| Does the launch checklist agree with what the meeting said about the battery? | across files | pass | 0.8s |
| what is the data about | all files at once | pass | 2.8s |
| How long is the lamp's warranty? | not in the files | pass | 1.1s |

[All 20 steps are here](eval/RESULTS.md). In the first run, all four files were ready to ask about 11 seconds after upload.

**How far to trust this:** the first run scored 16 of 19. Two misses were mistakes in the eval, now corrected: it rejected "March the 14th", and one question asked about something the picture doesn't say. The third was a real partial answer that reported only half of the narrator's words. It passed the second time without a change, so it can vary. Later, a broad question about all the files was sometimes wrongly answered with "not found". That is fixed, and the question is now part of the evals. The files are also short and simple, so this doesn't show how accurate the app is on long or messy recordings.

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

## Tests

78 tests use a fake model, so they need no key. They cover files, answers, approval, access from other websites and the key, including a search for it in replies, logs, the database, Redis and stored files. With the app running:

```sh
docker compose -f backend/tests/compose.yml run --rm tests
```

## Known limits

- **There is no login.** The app only listens on this computer and refuses requests from other websites, but other programs on the computer can use its API, and so your key, while it runs. They cannot read the key through it.
- **Counting repeated sounds is unreliable.** The model counted 4 to 6 beeps where there were 8.
- **A citation is as exact as its moment:** 4 to 12 seconds for sound, about 2 seconds for a short video.
- **Limits:** 500 MB and 2 hours per file.
- **On Gemini's free tier,** long files can hit the rate limit, and Google may use the data to improve its products. Use a paid key for private media.
