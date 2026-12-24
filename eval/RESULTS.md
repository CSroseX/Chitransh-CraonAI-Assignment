# Eval results

Run on 2026-12-24 16:50 UTC with `docker compose run --rm eval`.
Real model calls, four conversations at a time, scored by rule: the outcome, the facts in the reply,
and whether the citation points to the right file and time.

- **All questions:** 20/20
- **About files never used while building the app:** 13/13
- **Reply time:** median 1.1s, slowest 2.8s

| Check | Question | Result | Time |
|---|---|---|---|
| audio fact | Why was the Orion launch moved, and to which date? | pass | 1.1s |
| audio fact | Who owns that supplier contract? | pass | 1.0s |
| audio detail | What budget was approved in the meeting? | pass | 1.1s |
| audio detail | And who sends the test report, and when? | pass | 1.3s |
| sound that is not speech | Was there any alarm in the meeting, and what was it for? | pass | 0.8s |
| image text | How much did the bagel cost, and what was the total on the receipt? | pass | 1.4s |
| on screen in a video | What is the lamp's order code and price? | pass | 0.8s |
| on screen in a video | What was on screen just before that? | pass | 1.4s |
| spoken in a video | How much does the lamp weigh, and is it waterproof? | pass | 0.8s |
| spoken in a video | How can I get free shipping? | pass | 1.2s |
| both seen and heard | At the moment the battery life is shown, what is the narrator saying? | pass | 1.3s |
| image reasoning | Which launch checklist items are not done yet, and who owns the press release? | pass | 1.1s |
| across files | Does the launch checklist agree with what the meeting said about the battery? | pass | 0.8s |
| not in the files: weather | What was the weather during the meeting? | pass | 1.2s |
| not in the files: warranty | How long is the lamp's warranty? | pass | 1.1s |
| not in the files: general knowledge | Who is the president of France? | pass | 1.4s |
| broad question | what is the data about | pass | 2.8s |
| too vague | What about the other one? | pass | 1.6s |
| approval, then declined | Delete checklist.png | pass | 1.1s |
| approval, then declined | (decline) | pass | 0.1s |
