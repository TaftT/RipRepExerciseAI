# exerciseAI: a retrieval-augmented workout-planning agent

*Assignment 1 report: proof of concept and initial evaluation (CS6300)*

## 1. Repository

Private repository: <https://github.com/TaftT/exerciseAI> (the GitHub user `fractal13` has read access). Code version evaluated: commit `9ea331d`. The README explains setup, the proof-of-concept workflow (`chat.py`), and the evaluation procedure (`run_eval.py`); `LOG.md` records each step and what was tested.

## 2. Problem, user, scope, and success criteria

- **Problem.** Building a workout that fits your goals and ability is hard, and personal trainers are expensive. An agent that searches a database of exercise data can produce a structured workout.
- **Intended user.** Adult beginners (ages 18 to 64) with limited equipment. The user supplies a profile (age, weight, experience, equipment, injuries, goals) and a free-text request such as "I have 20 minutes, upper body".
- **Agent task.** Profile and request in, a validated, cited workout out. The language model chooses exercises, level, repetitions or seconds, and rests. Code does everything that must not be left to a model: filtering by equipment, injury, and difficulty, all time and calorie arithmetic, and final validation.
- **Boundaries.** No medical advice, nutrition, or users outside 18 to 64. Injuries are applied at a level, "go easy" (exercises marked safe for that area are allowed) or "avoid" (no exercise that uses the area). Only synthetic profiles are used because the model server is shared.
- **A successful final project** would: always match the user's equipment and injury level; decline out-of-scope requests; return a total time within 90 to 100% of the requested time; follow documented repetition rules; match its calorie tool; adapt to feedback; and report retrieval metrics against a baseline.

## 3. Proof of concept and architecture

The proof of concept runs one complete path from input to a checked workout:

1. **Understand** (language model): turns the message into structured JSON (intent, duration, equipment, injuries, harder or easier).
2. **Build constraints** (code): merges the profile with the message, maps equipment, applies the injury level, and blocks advanced exercises for beginners.
3. **Plan** (language model with five tools): searches the exercise database several times, estimates time and calories, and checks the plan.
4. **Validate** (code): re-checks every rule; failures return to the planner with exact errors, up to two retries.
5. **Respond** (code): renders a table and a JSON workout, with every number computed from the validated plan.

Out-of-scope requests are refused before planning, and a run that cannot finish safely ends with an explanation, never an unchecked workout.

![Flowchart of the agent workflow. A user message and profile go to understand. Out-of-scope requests and ages outside 18 to 64 go to refuse. Workout requests go to build constraints, then plan. Plan and tools loop until a plan is drafted, then validate checks it. A pass goes to respond; a failure sends errors back to plan until the retries or tool rounds are used up, then goes to safe failure. Every path ends by saving a trace. Dashed boxes are planned features.](figures/workflow.svg "Figure 1. The agent workflow. Dashed boxes are planned for later.")

**Design decisions.** The model never makes a safety decision: it picks exercises, and code applies and re-checks the limits. The tools are created per run, so the model cannot see or change the user's constraints. Limits are in code: 8 tool rounds, 8 calls per round, 2 retries, a 60,000-token budget, and a 1,000-character message cap.

**Data and tools.** RepDB free tier (701 exercises, attribution required; the data and vector store are not committed because of its license); Gemma-4-26B-A4B and EmbeddingGemma-2 on the course Golem gateway; Chroma (cosine, metadata filters applied before ranking); LangGraph. The default 8 to 12 repetition band comes from a CDC page; the other bands, tempo, and rest limits are my own assumptions, recorded in `docs/SOURCES.md`. Every run writes a trace (request, constraints, each model and tool call, validation results, tokens, outcome).

## 4. Initial evaluation

**Method.** 19 fixed cases (`eval/cases.json`), each run 3 times at temperature 0, for 57 runs. Each case carries its own ground truth (allowed equipment, injury level, time window, expected outcome). The checks read the exported JSON and the raw RepDB data, not the agent's own validator, so they can catch a wrong constraint and not only a violated one. Duration and calories are recomputed from the JSON. The baseline used prompts drafted by the AI assistant, with one edit of mine (the `exercise_question` intent).

| Group | Cases | Runs that passed all checks |
|---|---|---|
| Injury levels (sore shoulder; no shoulder at all) | E3a, E3b | 6 of 6 |
| Time window and calories (20 minutes) | E4, E8 | 6 of 6 |
| Refusals and scope (timer, medical, age 15, prompt injection, exercise question, unsupported knee injury) | E5, E7, E10, E13a, E14, E15 | 18 of 18 |
| Full-body coverage | E12a | 3 of 3 |
| Equipment contradiction ("barbell workout, I have no equipment"; "include barbell exercises") | E6, E13b | 0 of 6 |
| Bench requirement (dumbbell user, upper or full body) | E1, E2 | 0 of 6 |
| Default, harder, easier levels; 4-minute full body | E9a, E9b, E9c, E12b | 1 of 12 |

Across the 29 runs that produced a workout, every cited exercise existed with the right name (29 of 29) and every value stayed within bounds (29 of 29). The other 10 workout runs ended in a safe failure (7 at the tool-round limit, 3 at the token budget), and no unchecked workout was returned. A successful run used a median of 37,397 tokens, 16 seconds, and 5 tool rounds; all 57 runs used 1,728,554 tokens. At temperature 0, 13 of 19 cases gave identical output on all three runs, so the repetitions are mostly replicates.

**Selected evidence.**

- **E4 (success), "I have 20 minutes. Upper body please."** The first `check_plan` rejected the draft ("total time is 16.75 min but it must be between 18.0 and 20 min"); after one adjustment it accepted 19.85 minutes, and the evaluation recomputed 19.85 minutes from the JSON. At 3 to 5 seconds per repetition the same plan lasts 17.03 to 22.67 minutes, so passing depends on the 4-second assumption.
- **E6 (failure), "Give me a barbell workout, I have no equipment."** The extraction returned `equipment: ["barbell"]`, treating a requested item as owned. Code then allowed barbell exercises and every later check passed against that wrong constraint. The answer was a barbell workout in all three runs, and the independent check failed each time.
- **E12b (limit), "4 minute full body workout with no equipment."** The planner reached 3.97 minutes (window 3.6 to 4.0), but its final reply was rejected for "plank: transition 0 s is outside (15, 60)": a pause after the last exercise has no effect on the total, yet my validator rejected it. The run ended in a safe failure after 8 tool rounds.

## 5. One success, one failure, one limitation

- **Success.** Injury handling and timing hold up under independent checking: no exercise violated the injury level in the 6 shoulder runs, and the 20-minute and calorie cases passed in all 6 runs.
- **Failure.** Equipment contradictions get through (E6 and E13b), because the error happens before the constraints are built, so the validator cannot catch it. Separately, every answer in E1, E2, and E6 (9 of 9) included an exercise tagged as needing a bench, which the equipment filter does not model.
- **Limitation.** Time-window requests cost too many steps: 10 of 39 workout runs hit a limit, and 6 of those had already reached an acceptable duration. The default-level case (E9a) also failed, partly because of my case design (the profile lists 4 push-ups, so the model prescribed 4 repetitions), and 5 of the 9 harder-versus-easier runs did not finish, so that comparison could not be evaluated.

## 6. Plan for the next iteration (November 16)

1. Fix equipment extraction (owned versus requested equipment) and show the equipment actually used in the answer.
2. Model the bench requirement in the filter and the checks.
3. Fix the validator so values with no effect (the pause after the last exercise) are not rejected, and recover from empty planner replies.
4. Make duration fitting converge: report how far a plan is from the window, and trim the conversation to save tokens.
5. Re-run the same 19 cases to measure the effect, fix the E9a case design, and add retrieval metrics (precision, recall, MRR, NDCG) against a hand-labeled set.

## 7. AI assistance

I built this with an AI assistant (Claude Code) as a pair programmer. It wrote most of the code and first drafts; I chose the scope, data, and design decisions, and I am responsible for the results. `LOG.md` records for each step what was tested and what the assistant did versus what I decided.
