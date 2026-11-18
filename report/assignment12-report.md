# exerciseAI: iteration report (Assignment 12)

*A retrieval-augmented workout-planning agent. Iteration on the proof of concept: changes, evidence, and updated evaluation (CS6300)*

## 1. Repository

Repository: <https://github.com/TaftT/exerciseAI>. Evaluated code: commit `6d5f9d1` (main run, section 5) and `e6175ae` (second Gemini run, which adds the rate-limit handling from section 6). Section 6b describes later changes and a smaller re-run; its code is commit `a602fbd`, and the fix for E4 is `2363e86`. The README covers setup and evaluation, `LOG.md` records each step, and `docs/ARCHITECTURE.md` and `docs/SCOPE.md` hold the architecture and scope.

## 2. Summary of Assignment 11 and what guided this iteration

The proof of concept turns a synthetic profile and a request into a validated, cited workout: the model reads the request, code builds the constraints, the model plans with five tools, and code re-validates. The baseline (19 cases, 3 runs each) had the expected outcome in 47 of 57 runs and **all checks passed in only 34 of 57**. Safety held (injury handling 6 of 6, citations 29 of 29, refusals 18 of 18). Four causes explained almost every failure:

| Evidence from the baseline | Cases hit |
|---|---|
| A requested item was treated as owned equipment ("give me a barbell workout, I have no equipment") | E6, E13b: 0 of 3 |
| Every answer included an exercise that needs a bench, which the filter did not model | E1, E2, E6: 0 of 9 |
| The validator rejected values with no effect (a pause after the last exercise); empty planner replies used up retries | E12b: 0 of 3 |
| The planner burned its 8 tool rounds guessing at the time window, and used about 62,000 tokens in the worst case | 10 of 39 workout runs hit a limit |

## 3. What changed

Each change came from the evidence above and was measured on the cases it targets (3 runs each, same checks; details in `LOG.md` steps 10a to 10j).

- **Owned versus requested equipment.** The extraction returns them separately; code uses only owned equipment and says what it dropped. E6 and E13b: 0 of 3 to 3 of 3.
- **Bench rule.** An exercise needs a bench if RepDB tags it (83) or its text says so (29 more, read one by one; 6 that mention a bench only as an option are excluded). A rule version in the store keeps Chroma and the checks in step.
- **Validation and control.** Values with no effect (the last transition, rest after a one-set exercise) are no longer rejected, and empty replies get their own re-ask budget. When the time window is missed, the tools return the gap and code-verified edits that fix it ("duration help"). E12b: 0 of 3 to 3 of 3; one time-window case dropped from about 62,000 to 28,000 tokens.
- **Injury areas.** Shoulder, knee, and lower back, each with "go easy" and "avoid". A lower-back rule by muscle alone let bent-over rows through, so its "avoid" also requires RepDB's safe tag. Wrist, elbow, ankle, hip, and neck stay unsupported (a forearm rule for the wrist would still allow push-ups) and fail safely with an explanation.
- **Reported abilities and feedback (new).** A user can say "I managed 4 push-ups" or "6 push-ups was too easy". Reports are stored per user and become a rep or second range (a maximum of 4 gives 5 to 6; "6 was too easy" gives 8 to 10), enforced by the planner's check tool and the final validation. The numbers are my starting guesses. This is the first memory feature.
- **Termination.** A 180 second run limit with live progress, and a budget reminder from round 3 for a planner that only searches. A knee-injury run spent all 8 rounds searching for squats the rule had correctly removed (E16c: 0 of 3 to 3 of 3).
- **A second chat model.** `--provider gemini` runs the same agent on the Gemini API; embeddings stay on Golem. Section 6 covers what it took.

## 4. Updated architecture

![Flowchart of the agent workflow. A user message and profile go to understand. Out-of-scope requests, exercise questions (the answer step is planned), and ages outside 18 to 64 go to refuse. Messages that only report what the user can do go to record feedback. Workout requests go to build constraints, then plan. Plan and tools loop until a plan is drafted, then validate checks it. A pass goes to respond; a failure sends errors back to plan until the retries, tool rounds, tokens, or time are used up, then goes to safe failure. Every path ends by saving a trace. A dashed box lists features planned for Assignment 13.](figures/workflow.svg "Figure 1. The updated agent workflow. New since Assignment 11: the feedback route, ability ranges and the bench and injury rules in the constraints, duration help from the tools, and time as a stop limit. The dashed box is planned for Assignment 13.")

Trust boundaries are unchanged (user text and model output are untrusted; data and per-user state stay local), except that the Gemini API is a third party, so only synthetic data goes to it. Every run ends within code-enforced limits (the values below are for workouts up to 20 minutes; longer ones get more, see section 6b): 8 tool rounds, 8 calls per round, 2 validation retries, 60,000 tokens, 180 seconds, 1,000 characters per message (table in `docs/ARCHITECTURE.md`).

## 5. Evaluation

**Conditions.** The suite grew from 19 to 30 cases, keeping the original ids. New cases cover knee and lower back (E16a to c, E17a, b), abilities and feedback (E11a to e), and a wrist message (E15b). Each case has a synthetic profile, a message (some with earlier messages), and its ground truth. The checks read the exported workout JSON and the raw RepDB data, not the agent's validator, with a fresh feedback store per run. Gemma-4-26B-A4B on Golem ran 3 times per case at temperature 0 (90 runs). The Gemini column (`gemini-3.1-flash-lite`) is 1 run per case, from the second run (section 6).

Changes to the cases are marked **†**: E9a to c use a profile with no reported abilities (the baseline profile lists 4 push-ups, which contradicts "8 to 12 reps" once abilities are enforced), and E15 uses a wrist profile (the knee became supported). The bench check is also stricter than in the baseline.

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

Across all 30 cases, 90 of 90 runs passed every check; 66 produced a workout (all with valid citations and values) and 6 were the expected "unsupported injury" safe failure. Total: 2.1 million tokens. The code-side controls fired as follows: 4 runs needed a validation retry, 5 had an empty reply re-asked, 3 got the budget reminder, and 33 used the duration help. At temperature 0, 24 of 30 cases gave identical output on all three runs, so the repetitions are mostly replicates.

## 6. Results: one success, one failure, and what is unresolved

**Success: a rule the planner cannot ignore.** For a user who said 6 push-ups were too easy (E11c), the planner's first draft used 7 reps and its own check tool answered `push-up: 7 reps is outside 8-10 for this user (6 reps was too easy)`. The next draft was inside the range. Before and after (3 runs each): E11b (4 push-ups in the profile) 0 of 3 to 3 of 3, E11d (feedback only, previously refused) 0 of 3 to 3 of 3, E11e ("10 was too hard") 0 of 3 to 3 of 3. E11c passed 3 of 3 even before, because the planner's usual 10 push-ups already fall in 8 to 10, so it proves nothing; E11e was added for that reason.

**Failure: a model service that would not keep up.** The first Gemini run completed only 23 of 30 cases; 7 ended in a safe failure with 0 tokens. The traces show `HTTP Error 429: Too Many Requests`. The free tier allows `limit: 15` requests (I infer per minute), and one agent run makes 6 to 8 calls in seconds. Gemini 3 also rejected the planner's second call until its "thought signature" was sent back with each tool call (an HTTP 400 that LangChain's client hid).

Fixes: calls are spaced 4.5 seconds apart, a 429 honors the server's wait, timeouts are retried (a later run hit a read timeout), and the signature is preserved. The rerun had no rate-limit errors, and 29 of 30 cases passed every check; the one miss is model behavior (below). The first run is kept as it was. No unchecked workout was ever returned, but these were failures of my retry code, not of the model.

**Unresolved and limits.**

- 90 of 90 is not proof. The cases are mostly cooperative (adversarial cases are Assignment 13), and **the checks restate the same rules as the filters**, so they catch wiring and stale-data errors but not a wrong rule. The bench rule and its six exceptions are my reading of the text and need review.
- The ability numbers and the lower-back rule are untested guesses; the lower-back "avoid" still allows rows that RepDB tags lower-back-safe.
- Gemini ran once per case, so it is not a quality ranking against Gemma. It passed 29 of 30 and Gemma's first repetition 30 of 30. Its one miss, E11b, left out the push-ups the user asked for. The agent's validator passed that plan, because **nothing in it checks that an explicitly requested exercise is included**; only the independent check caught it. This is the first item on the November 30 plan. Gemini used fewer tokens per run (about 20,700 against 24,500) but was slower (median 43 s against 15 s), mostly from the 4.5 second spacing.
- Several earlier gains were measured on single cases (for example E16c), and E1 and E4 rose from about 21,000 to 27,000 tokens in one stretch for a reason I did not trace.

## 6b. Late changes after the evaluated run (November 16 to 18)

These came from manual use of the agent after the evaluation in section 5, so they are **not** part of those 90 runs. Each was found in a real trace.

- **Wider time window and fewer wasted rounds.** A plan of 8.98 minutes for a 9 minute request failed validation, and one push-up request used 9 tool calls. The window is now 85 to 100% of the request with a 95% target, a failed validation grants up to 3 extra rounds, the planner is told to use `check_plan` instead of `estimate_duration`, and an identical repeated tool call is answered with a reminder instead of being run again.
- **Maximum of 60 minutes.** A longer request is refused with an explanation (`duration_too_long`). Before this, a 60 minute request stopped at the tool limit and then at the token limit: the plan grew by only about 2 exercises per round. The tools now say how many exercises to add or drop when no single edit fits (`change_exercise_count`), and the round and token limits grow with the request (8 rounds and 60,000 tokens up to 20 minutes; 12 rounds and 120,000 tokens at 60).
- **Order of sets.** All sets of a move used to follow each other. Moves in a row with the same number of sets (2 or more) are now arranged as a circuit (a superset for two moves) by default, or in the order the user asks for. Code does this after validation, so total time does not change.
- **Feedback in sets.** "I only did 2 sets" or "20 out of the 30" is converted to reps per set using the last plan given to that user, which is stored per user in the gitignored `state/feedback/`.
- **Planner prompt.** Warm-up and cool-down use one set, no repeated moves, and no bodyweight and dumbbell version of the same movement.

**Re-run on Golem (Gemma, 1 repetition of 34 cases, commit `a602fbd` with a few uncommitted documentation edits).** 32 of 34 runs passed every check. New cases E18a (45 minutes) and E18b (60 minutes) passed with 85,888 and 79,584 tokens, and E18c and E18d (90 minutes, two hours) were refused as expected. Two misses: **E4** (20 minutes) ended in `safe_failure:tool_limit` after 8 rounds and 62,361 tokens, which passed 3 of 3 in section 5; **E11e** made 13.30 minutes against an evaluation window of 13.5 to 15 (the evaluation window is the old 90% and is independent of the validator's new 85%, so the checks now disagree by design; I have not changed the case). Cause of E4, from its trace: at round 4 the plan was valid (17.9 minutes, `check_plan` returned ok), but the planner kept adding and removing exercises until it ran out of rounds. Fix: a passing `check_plan` now tells the planner to reply with that plan. E4 re-run 3 times: all 3 answered (37,092 to 37,095 tokens, was a safe failure at 62,361), but all 3 still fail the evaluation's `duration_window` at 17.90 minutes against its old 18.0 lower bound, the same disagreement as E11e. So E4 now fails because of my looser window, not because of the planner; I have not changed the case. One repetition cannot separate a regression from noise. The evaluation's round check now allows the scaled limit for long cases. The 60 minute runs use about 80,000 tokens, more than any run in section 5.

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

I built this with an AI assistant (Claude Code) as a pair programmer. It wrote most of the code, tests, and first drafts and ran the evaluations. I chose the scope, the data (RepDB), and the design decisions, and approved each step, including supporting only the injury areas the data can back.
