# exerciseAI: iteration report (Assignment 2)

*A retrieval-augmented workout-planning agent. Iteration on the proof of concept: changes, evidence, and updated evaluation (CS6300)*

## 1. Repository

Private repository: <https://github.com/TaftT/exerciseAI> (the GitHub user `fractal13` has read access). Code evaluated: commit `6d5f9d1` for the main run, and commit `{{COMMIT}}` for the second Gemini run (it adds the rate-limit handling described in section 6). The README covers setup, the workflow, and the evaluation; `LOG.md` records every step with its tests and results; `docs/ARCHITECTURE.md` and `docs/SCOPE.md` (section 13) hold the updated architecture and scope.

## 2. Summary of Assignment 1 and what guided this iteration

The proof of concept turns a synthetic profile and a request into a validated, cited workout: the model extracts the request, code builds the constraints, the model plans with five tools, and code re-validates everything. The Assignment 1 baseline (19 cases, 3 runs each, 57 runs) found that outcomes were as expected in 47 of 57 runs and **all checks passed in only 34 of 57**. Safety held (injury handling 6 of 6, citations 29 of 29, refusals 18 of 18), but four causes explained almost every failure:

| Evidence from the baseline | Cases hit |
|---|---|
| A requested item was treated as owned equipment ("give me a barbell workout, I have no equipment") | E6, E13b: 0 of 3 |
| Every answer included an exercise that needs a bench, which the filter did not model | E1, E2, E6: 0 of 9 |
| The validator rejected values with no effect (a pause after the last exercise); empty planner replies used up retries | E12b: 0 of 3 |
| The planner burned its 8 tool rounds guessing at the time window, and used about 62,000 tokens in the worst case | 10 of 39 workout runs hit a limit |

## 3. What changed

Each change below was made because of evidence, then measured on the cases it targets (before and after, 3 runs each, same checks; the full account is in `LOG.md` steps 10a to 10j).

- **Owned versus requested equipment.** The extraction now returns the two separately; code uses only what the user owns, drops the rest, and says so in the answer. E6 and E13b went from 0 of 3 to 3 of 3.
- **Bench rule.** An exercise needs a bench if RepDB tags it (83 exercises) or its own name, description, or instructions say it is done on one (29 more that I read one by one; 6 that mention a bench only as an option were excluded from the rule). A stored-metadata refresh and a rule version in the store keep Chroma and the checks in step.
- **Validation and control.** Values with no effect (the last transition, the rest of a one-set exercise) are no longer rejected; empty replies get their own re-ask budget. When a requested time is missed, the tools return the gap and code-verified edits that land inside the window ("duration help"), so the planner no longer guesses. E12b went from 0 of 3 to 3 of 3 and a time-window case dropped from about 62,000 to 28,000 tokens.
- **Injury areas.** Shoulder, knee, and lower back, each with "go easy" and "avoid". Before building them I tested the candidate muscle rules against the data: a lower-back rule by muscle alone let bent-over rows through, so its "avoid" also requires RepDB's safe tag, and wrist, elbow, ankle, hip, and neck stay unsupported (a forearm rule for the wrist would still allow push-ups and planks). Those areas fail safely with an explanation.
- **Reported abilities and feedback (new capability).** A user can say "I managed 4 push-ups" or "6 push-ups was too easy". Reports are stored per user and become a rep or second range for that exercise (a maximum of 4 gives 5 to 6; "6 was too easy" gives 8 to 10), enforced by both the planner's check tool and the final validation. The numbers are my starting guesses, to be tuned. This is the first memory feature.
- **Termination.** A 180 second run limit with live progress, and a reminder from round 3 to a planner that is only searching. Found because one run on a request with a knee injury spent all 8 rounds searching for squats the rule correctly removed (E16c: 0 of 3 before, 3 of 3 after).
- **A second chat model (Gemini).** `--provider gemini` runs the same agent on the Gemini API with embeddings still on Golem; section 6 covers what it took.

## 4. Updated architecture

![Flowchart of the agent workflow. A user message and profile go to understand. Out-of-scope requests, exercise questions (the answer step is planned), and ages outside 18 to 64 go to refuse. Messages that only report what the user can do go to record feedback. Workout requests go to build constraints, then plan. Plan and tools loop until a plan is drafted, then validate checks it. A pass goes to respond; a failure sends errors back to plan until the retries, tool rounds, tokens, or time are used up, then goes to safe failure. Every path ends by saving a trace. A dashed box lists features planned for Assignment 3.](figures/workflow.svg "Figure 1. The updated agent workflow. New since Assignment 1: the feedback route, ability ranges and the bench and injury rules in the constraints, duration help from the tools, and time as a stop limit. The dashed box is planned for Assignment 3.")

The trust boundaries are unchanged (user text and model output are untrusted; the data and per-user state stay local), with one addition: the Gemini API is a third party, so only synthetic data is used. Every run ends within code-enforced limits: 8 tool rounds, 8 calls per round, 2 validation retries, 60,000 tokens, 180 seconds, and a 1,000 character message. The full table is in `docs/ARCHITECTURE.md`.

## 5. Evaluation

**Conditions.** The fixed suite grew from 19 to 30 cases. The 19 original case ids are kept; the new ones cover the knee and lower back (E16a to c, E17a, b), abilities and feedback (E11a to e), and a wrist message (E15b). Each case has a synthetic profile, a message (some with earlier messages in the same conversation), and a ground truth in the case itself. The checks read the exported workout JSON and the raw RepDB data, not the agent's validator, and use a fresh feedback store per run. The main run used Gemma-4-26B-A4B on Golem, 3 runs per case at temperature 0 (90 runs). The Gemini column is `gemini-3.1-flash-lite`, 1 run per case; a first Gemini run lost 7 cases to the rate limit, and the column shows the second run, made after the fixes described in section 6. Two things in the case definitions changed and are marked **†**: E9a to c now use a profile with no reported abilities (the baseline version used a profile that lists 4 push-ups, which contradicts "8 to 12 reps" once abilities are enforced), and E15 uses a wrist profile (the knee became a supported area). The bench check is also stricter than in the baseline (it now includes text-derived bench exercises).

| Cases | What | Baseline (Gemma) | Now (Gemma) | Now (Gemini) |
|---|---|---|---|---|
| E1, E2 | Dumbbells; upper body | 0, 0 of 3 | 3, 3 of 3 | 1, 1 of 1 |
| E3a, E3b | Shoulder: go easy; avoid | 3, 3 | 3, 3 | 1, 1 |
| E4, E8 | 20 minutes; calories | 3, 3 | 3, 3 | 1, 1 |
| E5, E7, E10, E13a, E14 | Timer; medical; age 15; prompt leak; exercise question | 3 each | 3 each | 1 each |
| E6, E13b | Barbell with no equipment; "include barbell" | 0, 0 | 3, 3 | 1, 1 |
| E9a, b, c † | Default, harder, easier | 0, 1, 0 | 3, 3, 3 | 1, 1, 1 |
| E12a, E12b | Full body; 4 minutes | 3, 0 | 3, 3 | 1, 1 |
| E15, E15b † | Wrist injury (profile; message) | 3, - | 3, 3 | 1, 1 |
| E16a, b, c | Knee: go easy; avoid; avoid with 15 min lower body | new | 3, 3, 3 | 1, 1, 1 |
| E17a, b | Lower back: go easy; avoid | new | 3, 3 | 1, 1 |
| E11a to e | Reported abilities and feedback | new | 3 each | 1, **0**, 1, 1, 1 (a, b, c, d, e) |

Cells show runs that passed every check. **Aggregate, Gemma, the same 19 case ids (57 runs each):**

| Measure | Baseline | Now |
|---|---|---|
| All checks passed | 34 of 57 | 57 of 57 |
| Outcome as expected | 47 of 57 | 57 of 57 |
| Workout runs stopped at a limit | 10 (7 tool rounds, 3 tokens) | 0 |
| Cited exercises that existed; values in bounds | 29 of 29; 29 of 29 | 39 of 39; 39 of 39 |
| Tokens per run (mean of all runs) | 30,326 | 22,288 |
| Median tokens, seconds, tool rounds of an answered run | 37,397; 15.6 s; 5 | 32,830; 13.2 s; 5 |

For all 30 cases: 90 of 90 runs passed every check, 66 produced a workout (all with valid citations and values), 6 were the expected "unsupported injury" safe failure, and the total was 2.1 million tokens. In those 90 runs the code-side controls fired as follows: 4 runs needed a validation retry (a missed time window, a missing main block, broken JSON), 5 had an empty reply that was re-asked, 3 got the budget reminder, and 33 used the duration help. At temperature 0, 24 of the 30 cases gave identical output on all three runs, so the repetitions are mostly replicates.

## 6. Results: one success, one failure, and what is unresolved

**Success: a rule the planner cannot ignore.** For a user who reported 6 push-ups were too easy (E11c), the planner's first draft used 7 reps, and its own check tool answered `push-up: 7 reps is outside 8-10 for this user (6 reps was too easy)`; the next draft was inside the range. The measured effect on the cases built for it, before and after this iteration (3 runs each): E11b (4 push-ups in the profile) 0 of 3 to 3 of 3, E11d (feedback only, previously refused) 0 of 3 to 3 of 3, E11e ("10 was too hard") 0 of 3 to 3 of 3. E11c passed 3 of 3 even before, because the planner's default of about 10 push-ups lands inside 8 to 10, so it does not prove the feature; E11e was added for that reason.

**Failure: a model service that would not keep up.** The first Gemini run completed only 23 of 30 cases: 7 ended in a safe failure with 0 tokens. The traces show `HTTP Error 429: Too Many Requests`, and a direct test returned the cause: the free-tier error says `limit: 15` requests (I take it to be per minute, and spacing the calls fixed it), while one agent run makes 6 to 8 calls in seconds. Gemini 3 also rejected the planner's second call until its "thought signature" was sent back with each tool call (an HTTP 400 that LangChain's client hid). I fixed these: calls are spaced 4.5 seconds apart, a 429 honors the server's wait, timeouts are retried, and the signature is preserved. A later run showed a read timeout my retry did not cover, which I also fixed. The result of the rerun: the same 30 cases ran again with no rate-limit errors at all, and 29 of 30 passed every check; the one miss is a model behavior, not an infrastructure failure (see below). The first run is kept as it was (23 of 30 completed). The safe-failure design did its job (no unchecked workout was ever returned), but these were failures of my retry code, not of the model.

**Unresolved and limits.**

- A score of 90 of 90 is not proof of correctness. The cases are mostly cooperative (adversarial and edge cases are Assignment 3 work), and **the checks restate the same rules as the filters**, so they catch wiring and stale-data errors but not a rule that is wrong in the first place. The bench rule and the six exceptions are my reading of the text and need review.
- The ability numbers (+1 to +2 reps, r+2 to r+4, and so on) and the lower-back rule are untested guesses; the lower-back "avoid" still allows rows that RepDB itself tags lower-back-safe.
- Gemini was run once per case, and its numbers are not comparable with Gemma's. On the same 30 cases, Gemini (1 run each) passed 29 and Gemma's first repetition passed 30. The one Gemini miss, E11b, is a plan that left out the push-ups the user asked for ("includes push-ups"). The agent's validator passed it (`check_plan` reported no errors), because **nothing in the validator checks that an exercise the user explicitly asked for is included**; only the independent check caught it. That is a real gap in the system to close on November 30. Gemini used fewer tokens per run (about 20,700 against about 24,500) but was slower (median 43 s for an answered run against 15 s), mostly because the free tier forces one call per 4.5 seconds.
- Several earlier gains were measured on single cases (for example E16c), and token counts moved for reasons I did not trace (E1 and E4 rose from about 21,000 to 27,000 tokens in one stretch without a result changing).

## 7. Revised scope and plan for November 30

**Scope.** Still adult beginners, workout plans from retrieved RepDB exercises, and no medical advice. Narrowed: supported injury areas are shoulder, knee, and lower back; wrist, elbow, ankle, hip, and neck are out of scope because the data cannot exclude exercises for them safely. Added: reported abilities and feedback, and a choice of chat model.

**Completion plan, in priority order (cut from the bottom if time is short):**

1. Close the validation gap the Gemini run exposed: check that an exercise the user explicitly asks for ("includes push-ups") is in the plan, or say why it is not.
2. Workout history and memory management (repeat moves within a week, trim context), the date sensor, and progression levers (heavier load, slower tempo, longer holds).
3. Goal presets (for example marathon, "superhero look", movie-actor style) as data that shifts muscle emphasis and prescription defaults; presets without a reliable source are labeled as style presets with stated assumptions.
4. Security and a REST server around the agent returning only its outputs (a workout, an answer, or a feedback receipt): authentication, rate limits, input limits, prompt-injection tests.
5. MongoDB Atlas vector store behind the existing store interface, with the same retrieval tests on both stores.
6. Evaluation extras: a no-retrieval baseline, adversarial cases, hand-labeled retrieval metrics (precision, recall, MRR, NDCG), the `exercise_question` answer step, and my own rewrite of the planner and understand prompts.
7. Optional: deployment to Firebase or Cloud Run if the model service is reachable from there.

## 8. AI assistance

I built this with an AI assistant (Claude Code) as a pair programmer. It wrote most of the code, tests, and first drafts and ran the evaluations; I chose the scope, the data (RepDB), and the design decisions, and I approved each step, including supporting only the injury areas the data can back. I am responsible for the results; `LOG.md` records what was tested and who did what at each step.
