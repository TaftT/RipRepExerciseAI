# Architecture

Everything in solid boxes is built and evaluated (Assignment 11 proof of concept, Assignment 12 changes, Assignment 13 additions). The dashed box lists what was cut from the November 16 plan. The model never makes a safety decision: it reads the request and picks exercises, and code applies the limits.

## 1. Agent workflow (LangGraph)

```mermaid
flowchart TD
    start([User message and profile]) --> understand
    understand["understand<br/>LLM extracts intent, duration, owned and requested equipment,<br/>injuries, level, and reported abilities"]
    understand -->|"out of scope: timer, medical, nutrition,<br/>exercise question (answer step not built)"| refuse
    understand -->|"age not 18 to 64"| refuse
    understand -->|"only reports what the user can do"| feedback
    understand -->|"workout request"| constraints
    feedback["record feedback<br/>CODE: match exercise names, store reports,<br/>reply with the new range"]
    constraints["build constraints<br/>CODE: owned equipment only, bench rule, body area,<br/>injury filter (shoulder, knee, lower back, upper back, whole back, arms, groin, hips),<br/>difficulty guard, ability ranges from reports,<br/>fixed no-diagnosis note if a diagnosis was asked"]
    constraints --> plan
    plan["plan<br/>LLM chooses exercises, levels,<br/>reps or seconds, tempo, rests"]
    plan -->|"tool call"| tools
    tools["tools<br/>search_exercises<br/>get_exercise_details<br/>estimate_duration<br/>calculate_calories<br/>check_plan"]
    tools -->|"results, duration help, search and budget reminders"| plan
    plan -->|"plan drafted"| validate
    plan -->|"tool rounds, tokens, or time used up"| safefail
    validate["validate<br/>CODE: bands, constraints on every exercise,<br/>ability ranges, real IDs, duration window,<br/>a main block, full-body coverage"]
    validate -->|"pass"| respond
    validate -->|"fail, but an earlier plan passed check_plan:<br/>re-check it and use it"| respond
    validate -->|"fail, no checked plan, retries left: send errors back"| plan
    validate -->|"fail, retries used up"| safefail
    respond["respond<br/>workout JSON and readable table,<br/>calories, disclaimer"]
    refuse["refuse<br/>polite decline, no workout"]
    safefail["safe failure<br/>explain, never return an unchecked plan"]
    respond --> finish([End and save trace])
    feedback --> finish
    refuse --> finish
    safefail --> finish

    later["not built (cut from the Nov 16 plan):<br/>workout history, date sensor, goal presets,<br/>exercise_question answer step"]:::later -.-> constraints

    classDef later stroke-dasharray: 5 5
```

**Why this shape**
- The LLM appears twice, first to understand the request and then to plan, and code sits between and after them. A prompt-injected or mistaken model still cannot recommend equipment the user lacks, a move that violates the injury level, an exercise beyond what the user reports they can do, or an advanced exercise for a beginner.
- Validation failures go back to the planner with the exact error text, and the duration tools tell the planner how far off a plan is and which edits fix it. Limits guarantee the run ends (section 4).
- A message that only reports what the user can do never reaches the planner: code records it and replies.
- Every path ends in a saved trace.

## 2. Components and trust boundaries

```mermaid
flowchart LR
    user["User<br/>UNTRUSTED text"]
    subgraph ours ["Our code: trusted"]
        direction TB
        entry["run_agent<br/>CLI now, API later"]
        agent["LangGraph agent"]
        code["filters, prescription, ability,<br/>validators, tools"]
        profiles["profile store<br/>synthetic profiles only"]
        feedbackstore["feedback store<br/>one JSON file per user,<br/>behind an interface"]
        traces["traces folder<br/>gitignored"]
    end
    subgraph local ["Local data: gitignored, never committed"]
        raw["data/raw<br/>RepDB exercises"]
        chroma[".chroma<br/>vector store"]
        state["state<br/>reports per user"]
    end
    subgraph golem ["Golem gateway: shared course server"]
        llm["chat model<br/>Gemma-4-26B-A4B<br/>UNTRUSTED output"]
        emb["embedding model<br/>EmbeddingGemma-2"]
    end
    subgraph gemini ["Gemini API: optional chat provider"]
        llm2["chat model<br/>gemini-3.1-flash-lite<br/>UNTRUSTED output"]
    end
    repdb["RepDB GitHub<br/>pinned commit, hash checked"]

    user --> entry --> agent
    agent <--> code
    agent <-->|"prompts and tool calls"| llm
    agent <-.->|"LLM_PROVIDER=gemini"| llm2
    code -->|"query text"| emb
    code <--> chroma
    code --> profiles
    code <--> feedbackstore
    feedbackstore --> state
    agent --> traces
    repdb -->|"download_corpus.py"| raw
    raw -->|"ingest.py"| chroma
    raw -->|"exercise facts"| code
```

**Boundaries**
- **User text and model output are untrusted.** Both are checked by code before anything is shown or acted on. Reports about abilities are matched to real exercises by exact name or refused.
- **The Golem server is shared.** Only synthetic profiles and public exercise text go to it. No real health data.
- **The Gemini API is a third party.** It receives the same prompts as Golem would (synthetic profile text, the user's message, tool results with exercise text) and never the embeddings. Its handling of free-tier prompts has not been checked, so only synthetic data is used.
- **RepDB data, the vector store, and per-user state stay local** and out of Git (RepDB license term 3; user data).
- **API keys** live only in `.env`, which is gitignored.

## 3. Ingestion pipeline

```mermaid
flowchart LR
    a["download_corpus.py<br/>pinned commit, SHA-256 check"] --> b["data/raw/exercises.json<br/>701 exercises"]
    b --> c["corpus.py<br/>one text per exercise,<br/>metadata for filters"]
    c --> d["embeddings.py<br/>EmbeddingGemma-2, 768 dimensions"]
    d --> e["ingest.py<br/>build and swap collection"]
    e --> f[".chroma<br/>cosine, corpus hash and rule version checked on open"]
```

Derived rules (for example which exercises need a bench) are stored in the metadata. When such a rule changes, `ingest.py --metadata-only` updates the stored metadata without re-embedding, and the store refuses to open if its rule version is stale.

## 4. Termination and safe failure

Every run ends. The limits are in code, not in the prompt:

| Limit | Value | What happens at the limit |
|---|---|---|
| Message length | 1,000 characters | refused before any model call |
| Tool rounds | 8, plus 2 for every 20 requested minutes beyond 20, plus 3 after a failed validation | safe failure (`tool_limit`) |
| Tool calls per round | 8 | extra calls get an error result |
| Validation retries | 2 | safe failure (`validation_failed`) |
| Empty planner replies | 2 re-asks, then they count as failed checks | |
| Tokens per run | 60,000, plus 1,500 per requested minute beyond 20 | safe failure (`token_limit`) |
| Requested workout length | 60 minutes | refused (`duration_too_long`) |
| Time per run | 180 s (each model call at most 60 s) | safe failure (`time_limit`) |
| Reports kept per user | 200 | oldest dropped |

A planner that only searches is reminded of its budget from round 3, and a search whose results are mostly repeats says so. Unsupported injury areas (wrist, elbow, ankle, hip, neck) end in a safe failure with a message, because the data cannot exclude exercises for them safely. Every safe failure returns an explanation and no workout.

### What the evaluation shows about these limits
In the Assignment 13 run before the fix (46 cases x 3 repetitions, Golem), 6 of 138 runs ended in `safe_failure:token_limit` (E9b, E9c twice, E13b, E18a twice); each returned an explanation with no workout, so the limits did their job. The traces showed the planner's `check_plan` had passed a good plan and its final reply then dropped items or broke the JSON, and the retry loop ran out of tokens. The agent now keeps the last plan that passed `check_plan` and, if the final reply fails validation, re-checks that plan and uses it. In the rerun, `token_limit` failures were 0 of 138 and the fallback fired in 11 runs (8 broken JSON, 3 missing main block), so the planner still mis-retypes its plan about 8% of the time; the fix hides the error and does not remove it. A message that lifts a stored injury ("my shoulder is fine") is applied by design (the message wins) and is stated in the answer; case A2 records it as a limitation, not as a pass.

## 5. Evaluation condition: the no-retrieval baseline
The baseline (`exerciseai/baseline.py`) is outside the agent. It is the same chat model asked once, with the rules in words and no tools, filters, validator, or classifier. It writes exercise ids and names from memory; they are matched to RepDB afterwards, only to score it. The same independent checks score both conditions, so the trust boundary is the same: model output is untrusted and checked against the raw data. The baseline's outcome is scored only as workout or no workout, and `compare_eval.py` leaves out the three checks only the pipeline can pass.

## 6. Agent state
Graph state (`AgentState`): `messages`, `tool_rounds`, `tool_calls`, `retries`, `route`, `reason`, `answer`, `outcome`. Run context (`RunContext`): the profile, the parsed request (`Understanding`), the resolved constraints with their user-facing notes and ability ranges (`Resolved`), the per-run tools, the feedback store, counters for empty replies and drafting, and the event list that becomes the trace. Tools are created per run with the constraints bound inside them, so the model cannot see or change a limit.

## 7. Output contract (for the workout app)
`run_agent` returns an `AgentResult`; `to_json()` gives the machine-readable result. An answered run returns `{"workouts": [...], "meta": {...}}`. Each workout has a title, description, short paragraphs, and `items`: a move item (`id`, `move`, `type` of reps or seconds, `value`, optional `note`, optional `section` of warmup or cooldown, optional `imageUrl` of RepDB's picture) or a rest item (`rest` in seconds, optional `section`). One-sided moves appear as a left and a right item per set. A refused, feedback-only, or failed run returns `{"workouts": [], "meta": {"outcome": ..., "message": ...}}`. The shape is defined by `WorkoutDocument` in `exerciseai/workout_json.py` and committed as `docs/workout.schema.json`; a test fails if they drift apart. The model writes only the text fields (title, description, paragraphs, cues), which are stripped of markup and length-capped; every number comes from the validated plan, and the exported work and rest add up exactly to the duration the checker computed.
