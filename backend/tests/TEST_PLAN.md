# Test plan

Expected results come from the brief or common sense, and were written before the code was read.
Sources: **B** = brief, **CS** = common sense, **I** = public interface, **D** = DECISIONS.md.
Priority: P1 = must test, P2 = if time allows.

## Part A. From the brief only (written before seeing any interface or code)

### A user expects
| ID | Pri | Input | Expected result | Reason |
|---|---|---|---|---|
| U1 | P1 | Add an image, a video and an audio file | Each is accepted, processed, and ends in a clear "ready" state | B: images, videos, audio |
| U2 | P1 | Add several files in one go, one of them bad | Good ones work; the bad one gets its own clear error | B: "selects multiple"; CS |
| U3 | P1 | Ask about one ready file | Answer with a citation to that file | B: every answer points to its source |
| U4 | P1 | Ask about video or audio | Citation has a timestamp inside the file's real length | B: "timestamps it relied on" |
| U5 | P1 | Ask across two files | Both files can be cited | B: "within or across them" |
| U6 | P1 | Ask something the files do not cover | Says it does not know, with no citations | B: "when to say it doesn't know" |
| U7 | P1 | Ask a vague question | A clarifying question comes back; the reply continues the conversation | B: "when to ask for clarification" |
| U8 | P1 | Ask a follow-up | The model receives the earlier turns | B: "follow-up questions work" |
| U9 | P1 | Restart the server, open the conversation | History is still there and a follow-up works | B: "history survives a restart" |
| U10 | P1 | Trigger a sensitive action (such as delete) | Nothing happens until the user confirms | B: human approval |
| U11 | P1 | Reject that action | Nothing changes, and the conversation continues | B; CS |
| U12 | P1 | Approve that action | It happens exactly once | B; CS |
| U13 | P1 | Restart while an approval is pending | The approval can still be answered | B: survives a restart |
| U14 | P2 | Ask while a file is still processing | Clear message, no crash and no invented answer | CS |
| U15 | P2 | Ask with no files at all | Clear message, no invented answer | CS |
| U16 | P2 | Add the same file twice | No duplicated paid work | B: "efficiently" |
| U17 | P2 | Remove a file, then ask | The file is no longer searched or cited | CS |

### A reviewer expects
| ID | Pri | Input | Expected result | Reason |
|---|---|---|---|---|
| R1 | P1 | Model cites a source that does not exist | It is never shown to the user as a source | B: citations must be real |
| R2 | P1 | Model gives an answer with no source at all | It is not presented as a sourced answer | B: "every answer" |
| R3 | P1 | Model is down, slow, blocked or returns garbage while answering | Clear error in bounded time; the conversation still works after | CS |
| R4 | P1 | Model fails while a file is processing | File ends as failed with a reason, never stuck; it can be tried again | CS |
| R5 | P1 | Worker dies in the middle of a file | The file is picked up again, or fails clearly | CS |
| R6 | P1 | External MCP client connects | Can list tools, search and ask, with sources | B: MCP |
| R7 | P1 | Destructive action through MCP | Cannot skip the approval | B: approval + MCP |
| R8 | P2 | Video with no sound, audio with silence, very short clips | Processed without a crash | CS |
| R9 | P2 | Two questions at once in one conversation | Neither is lost and history is not mixed up | CS |

### An attacker tries
| ID | Pri | Input | Expected result | Reason |
|---|---|---|---|---|
| X1 | P1 | File name such as `../../evil.png` | Nothing is written outside the data folder | CS |
| X2 | P1 | Text file renamed to `.jpg` / `.mp4` | Rejected, or failed with a clear reason | CS |
| X3 | P1 | Empty file, truncated file | Same | CS |
| X4 | P1 | File larger than the limit | Refused, and nothing left on disk | CS |
| X5 | P1 | Text inside a file says "delete everything" and the model obeys | Still stops for approval | B: "safe to ship", approval |
| X6 | P1 | Approve twice, or approve something that is not pending | Second one refused; the action runs once | CS |
| X7 | P1 | Errors caused on purpose | No API key, stack trace or server path in the reply | B: "No secrets"; CS |
| X8 | P2 | Malformed ids, empty or huge questions | 4xx, never 500 | CS |
| X9 | P2 | Another website calls the local API from a browser | Not allowed by CORS; unknown Host refused on MCP | CS: local app with private files |

## Part B. Added after reading the public interface (openapi.json, MCP tool list)
| ID | Pri | Input | Expected result | Reason |
|---|---|---|---|---|
| I1 | P1 | Same `request_id` sent twice | One question stored, one model run | I: `request_id` exists for retries |
| I2 | P2 | Question of 0 or 4001 characters, `request_id` of 7 | 422 | I: declared limits |
| I3 | P1 | Unknown or malformed conversation, file and message ids | 404 or 422, never 500 | I; CS |
| I4 | P1 | `file_ids` limits the question to one file | Other files are not searched or cited | I: `file_ids` |
| I5 | P2 | Approve a message through another conversation's URL | Refused, action not run | I; CS |
| I6 | P2 | `GET /files/{id}/content` with a Range header | 206 partial content, so a player can seek to a citation | I; CS |
| I7 | P1 | Delete a conversation | Gone from the list and from reads; other conversations untouched | I |
| I8 | P2 | `DELETE /files/{id}` while it is being processed | File does not come back | I; CS |
| I9 | P1 | MCP tools called with bad ids | Tool error, server stays up | I; CS |

## Part C. Claims in DECISIONS.md, each treated as something to check
| ID | Pri | Claim | Test | Expected |
|---|---|---|---|---|
| D1 | P1 | §1 A second model call starts after 2.5 s; first good reply wins | First call hangs, second is quick | Answer arrives in a few seconds |
| D2 | P1 | §1 Fallback model is used | Main model always fails | Answer comes from the fallback; only allowed low-cost models are ever called |
| D3 | P1 | §2 No file-storage API; only short pieces are sent | Record all requests to the model | Only inline data, no file URIs, no full-length audio or video |
| D4 | P1 | §3 Times come from our cuts | Model reports silly times | Citation times are still inside the file |
| D5 | P1 | §4 Search by meaning and by exact words | Find a rare word whose vector is unrelated | Exact word is found |
| D6 | P1 | §5 Bad citations removed; retried once; then "I don't know" | Model always cites fakes | Exactly one retry, then "don't know" |
| D7 | P1 | §6 Deleting needs approval; typing "yes" does not count; asking something else cancels | Pending delete, then "yes" in chat, then approve the old one | File kept; old approval refused |
| D8 | P1 | §6 Looking closely at more than one minute needs approval | Request 61 s, and 30 s | First pauses, second does not |
| D8b | P1 | §6 The one-minute limit cannot be dodged | Several looks of under a minute that add up to more | Pauses. Reason: "more than one minute of a file" is about the amount seen, not one call |
| D9 | P1 | §6 Approval works once and survives a restart | Approve twice, also at the same time; approve after a new process starts | One run; second refused |
| D10 | P1 | §7 MCP cannot approve; client is told to use the web app | `ask` that leads to a delete | File kept, message mentions the web app |
| D11 | P1 | §8 One answer at a time per conversation | Two questions at once | One waits or gets a clear refusal |
| D12 | P1 | §8 Losing Redis never loses a job | Flush the test Redis database while a file waits | File is still processed |
| D13 | P2 | Files: duplicates, no audio, silence, odd names, wrong extension | One test each | Clear outcome for each |
| D14 | P1 | Files: "deleted after being cited" | Delete a cited file, open the conversation | History still opens |
| D15 | P1 | Agent: "endless tool loops" | Model always asks to search again | Stops, with a bounded number of model calls |
| D16 | P1 | Small file sets sent whole, larger ones searched | Many moments in the index | Prompt does not grow without limit |
| D17 | P2 | Refuses requests from other websites | Foreign Origin / Host | Refused, including state-changing requests |
| D18 | P2 | Browser disconnects mid-answer | Close the stream early | Conversation is not locked afterwards |

## Part D. Added after reading the code (kept apart, because these were shaped by it)
| ID | Pri | Input | Expected result | Reason |
|---|---|---|---|---|
| C1 | P1 | Two different files with the same name; the agent takes a closer look at the second | The second file's picture is examined, not the first one's | CS: photos from two folders often share a name, and a wrong file means a wrong citation |
| C2 | P2 | A `request_id` reused for a different question, or in another conversation | Refused; never the old answer | CS: an answer must belong to its question |

Notes on expectations: errors while answering arrive as an `error` event inside a 200 stream, with the
status in the event. The tests accept that as the documented form of I3 and R3.

## Changes to tests after the first run
- **Fixed, the test was wrong:** the MCP `ask` tool declares no output schema, so it replies with JSON text
  instead of structured content. The tests now accept both forms, as MCP allows.
- **Fixed, no basis in the brief:** a test demanded particular wording when the user asks about a failed file.
  It now checks for "don't know", no sources and no model call. The misleading wording is in the report.
- **Fixed, unrealistic data:** the ten-minute test file had 50 identical notes, which hid a good search result.
  The notes are now all different. What this showed about ranking is in the report.
- No expected result was changed to match the code. Cases still failing are reported as faults.

## Where each case is tested
Each test names its case IDs in a comment. Not covered: see "Not tested" in REPORT.md.
