# Test report, 24 December 2026

> **Update, 24 December 2026:** the five faults below are fixed, and all 73 tests now pass. The web app, eval and README
> have been added since. The rest of this report is unchanged from the first run.

## Run the tests
With the app running (`docker compose up`), from the project folder:

    docker compose -f backend/tests/compose.yml run --rm tests

**73 tests: 68 passed, 5 failed, 0 skipped.** One command takes about 95 seconds, which is over the one-minute target.

The final totals come from the same 73 tests run as three parallel parts. The last single-command run, before
one MCP test was made stable, gave 67 passed, 6 failed (the sixth is fault 5 below).
No real AI model was called: a local fake replaces Gemini. MongoDB, Redis and ffmpeg are real, with a separate
database, Redis number and data folder.

**Can the tests fail?** Eight behaviours were broken one at a time in a temporary copy: approval, source checks,
history, single-use approval, the conversation lock, the second model call, crash recovery and the block on other
websites. Tests caught all eight.

## Faults found
| # | Severity | Fault | Failing tests |
|---|---|---|---|
| 1 | High | Closer look uses the wrong file when two share a name | 1 |
| 2 | Medium | Short looks add up to more than a minute without approval | 1 |
| 3 | Medium | Choosing no files searches all files | 1 |
| 4 | Low | A reused `request_id` returns the answer to another question | 2 |
| 5 | Medium | "Ready" is shown before word search can find the file | none, timing-dependent |

**1. Wrong file.** Add two different pictures named `photo.png`. Ask about a detail of the second, so that the model
replies `unknown` and points at the second file's note in `look_at`.
Expected: the second picture is examined and cited. Actual: the first one is examined and cited.
Cause: `_look_before_giving_up` in `agent.py` passes the file's name, not its id.

**2. Approval limit.** Ask about a ten-minute recording while the model requests 0:00-1:00, 1:00-2:00 and so on.
Expected: approval before more than one minute of a file is examined (DECISIONS.md, section 6).
Actual: four minutes are examined without asking. If the limit is meant per look, DECISIONS.md should say so.

**3. No files chosen.** Send a question with `"file_ids": []`.
Expected: nothing is searched. Actual: notes from every file go to the model. `null` already means "all files".

**4. Reused `request_id`.** Ask a question with a `request_id`, then ask a different one with the same id, in the same
or another conversation. Expected: refused. Actual: the first question's reply comes back, even across conversations.
Low, because a client that makes a new id each time never meets it.

**5. Ready too early.** Add and delete several files, add one more, and ask for an exact word in it as soon as it is
ready. Expected: found. Actual: word search missed it in 2 of 3 trials, for up to about 0.6 seconds, and one trial
answered "I don't know". Cause: `_wait_until_searchable` in `ingest.py` checks only the meaning index.
There is no failing test because the result varies. The MCP test waits up to 5 seconds so this does not disturb it.

### Smaller observations
- **Search ranking:** a note found by both searches always outranks the best match of only one. With 50 identical
  notes, the only note with the exact word was dropped. With varied notes it was found. Not checked with real embeddings.
- **Misleading message:** asking only about a file that failed gives "There are no files to search yet."

## Not tested
- **Accuracy and real speed.** The fake model shows that the code handles replies correctly, not that answers are right.
- **All model calls hanging, and three failed processing attempts.** The waits (30 seconds and about 2 minutes) are too long
  for this suite.
- **MongoDB or Redis going down.** They are shared with the running app. Clearing the test's own Redis data was tested.
- **Large files.** Tests use limits of 5 MB and 11 minutes, not the real 500 MB and 2 hours.
- **A fresh clone started with one command,** and a real third-party MCP client. MCP was tested over HTTP.

## In the brief, but not there yet
- Next.js web app. Until it exists, approvals are only possible through the API.
- Evaluation of accuracy and speed with sample files.
- README, Git repository and demo video.

DECISIONS.md lists the UI, evaluation and README as planned.
