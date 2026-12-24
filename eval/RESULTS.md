# Eval results

Run on 2026-12-24 16:21 UTC with `docker compose run --rm eval`.
Real model calls, four conversations at a time, scored by rule: the outcome, the facts in the reply,
and whether the citation points to the right file and time.

- **All questions:** 19/19
- **About files never used while building the app:** 12/12
- **Reply time:** median 1.1s, slowest 1.5s

| Check | Question | Result | Time |
|---|---|---|---|
| audio fact | Why was the Orion launch moved, and to which date? | pass | 1.1s |
| audio fact | Who owns that supplier contract? | pass | 1.1s |
| audio detail | What budget was approved in the meeting? | pass | 1.2s |
| audio detail | And who sends the test report, and when? | pass | 0.8s |
| sound that is not speech | Was there any alarm in the meeting, and what was it for? | pass | 1.1s |
| image text | How much did the bagel cost, and what was the total on the receipt? | pass | 1.2s |
| on screen in a video | What is the lamp's order code and price? | pass | 1.1s |
| on screen in a video | What was on screen just before that? | pass | 1.5s |
| spoken in a video | How much does the lamp weigh, and is it waterproof? | pass | 1.1s |
| spoken in a video | How can I get free shipping? | pass | 1.0s |
| both seen and heard | At the moment the battery life is shown, what is the narrator saying? | pass | 1.2s |
| image reasoning | Which launch checklist items are not done yet, and who owns the press release? | pass | 0.9s |
| across files | Does the launch checklist agree with what the meeting said about the battery? | pass | 1.3s |
| not in the files: weather | What was the weather during the meeting? | pass | 0.8s |
| not in the files: warranty | How long is the lamp's warranty? | pass | 1.1s |
| not in the files: general knowledge | Who is the president of France? | pass | 0.8s |
| too vague | What about the other one? | pass | 0.8s |
| approval, then declined | Delete checklist.png | pass | 0.8s |
| approval, then declined | (decline) | pass | 0.0s |
