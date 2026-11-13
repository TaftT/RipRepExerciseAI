# Architecture

Dashed boxes are planned for Assignment 2 or later. Everything else is the Assignment 1 proof of concept. The model never makes a safety decision: it reads the request and picks exercises, and code applies the limits.

## 1. Agent workflow (LangGraph)

```mermaid
flowchart TD
    start([User message and profile]) --> understand
    understand["understand<br/>LLM extracts intent, duration, equipment,<br/>injuries and level, difficulty, asked harder"]
    understand -->|"out of scope: timer, medical, nutrition"| refuse
    understand -->|"age not 18 to 64"| refuse
    understand -->|"workout request"| constraints
    understand -->|"exercise question"| answer
    answer["answer (not built yet)<br/>search exercises, explain only from<br/>retrieved text, cite IDs"]:::later --> finish
    constraints["build constraints<br/>CODE: equipment, body area,<br/>injury filter, difficulty guard"]
    constraints --> plan
    plan["plan<br/>LLM chooses exercises, levels,<br/>reps or seconds, tempo, rests"]
    plan -->|"tool call"| tools
    tools["tools<br/>search_exercises<br/>get_exercise_details<br/>estimate_duration<br/>calculate_calories<br/>check_plan"]
    tools --> plan
    plan -->|"plan drafted"| validate
    plan -->|"tool-round limit reached"| safefail
    validate["validate<br/>CODE: bands, constraints on every exercise,<br/>real IDs, duration window, a main block,<br/>full-body coverage"]
    validate -->|"pass"| respond
    validate -->|"fail, retries left: send errors back"| plan
    validate -->|"fail, retries used up"| safefail
    respond["respond<br/>workout JSON and readable table,<br/>calories, disclaimer"]
    refuse["refuse<br/>polite decline, no workout"]
    safefail["safe failure<br/>explain, never return an unchecked plan"]
    respond --> finish([End and save trace])
    refuse --> finish
    safefail --> finish

    history["load history and feedback"]:::later -.-> constraints
    clock["get_current_datetime"]:::later -.-> tools
    respond -.-> save["save workout and feedback"]:::later

    classDef later stroke-dasharray: 5 5
```

**Why this shape**
- The LLM appears twice, first to understand the request and then to plan, and code sits between and after them. A prompt-injected or mistaken model still cannot recommend equipment the user lacks, a move that violates the injury level, or an advanced exercise for a beginner.
- Validation failures go back to the planner with the exact error text. A retry limit and a tool-round limit guarantee the run ends.
- Every path ends in a saved trace.

## 2. Components and trust boundaries

```mermaid
flowchart LR
    user["User<br/>UNTRUSTED text"]
    subgraph ours ["Our code: trusted"]
        direction TB
        entry["run_agent<br/>CLI now, API later"]
        agent["LangGraph agent"]
        code["filters, prescription,<br/>validators, tools"]
        profiles["profile store<br/>synthetic profiles only"]
        traces["traces folder<br/>gitignored"]
    end
    subgraph local ["Local data: gitignored, never committed"]
        raw["data/raw<br/>RepDB exercises"]
        chroma[".chroma<br/>vector store"]
    end
    subgraph golem ["Golem gateway: shared course server"]
        llm["chat model<br/>Gemma-4-26B-A4B<br/>UNTRUSTED output"]
        emb["embedding model<br/>EmbeddingGemma-2"]
    end
    repdb["RepDB GitHub<br/>pinned commit, hash checked"]

    user --> entry --> agent
    agent <--> code
    agent <-->|"prompts and tool calls"| llm
    code -->|"query text"| emb
    code <--> chroma
    code --> profiles
    agent --> traces
    repdb -->|"download_corpus.py"| raw
    raw -->|"ingest.py"| chroma
    raw -->|"exercise facts"| code
```

**Boundaries**
- **User text and model output are untrusted.** Both are checked by code before anything is shown or acted on.
- **The Golem server is shared.** Only synthetic profiles and public exercise text go to it. No real health data.
- **RepDB data and the vector store stay local** and out of Git (license term 3).
- **The API key** lives only in `.env`, which is gitignored.

## 3. Ingestion pipeline (already built)

```mermaid
flowchart LR
    a["download_corpus.py<br/>pinned commit, SHA-256 check"] --> b["data/raw/exercises.json<br/>701 exercises"]
    b --> c["corpus.py<br/>one text per exercise,<br/>metadata for filters"]
    c --> d["embeddings.py<br/>EmbeddingGemma-2, 768 dimensions"]
    d --> e["ingest.py<br/>build and swap collection"]
    e --> f[".chroma<br/>cosine, corpus hash checked on open"]
```

## 4. Agent state (planned)
`messages`, `profile`, `request` (parsed intent), `constraints`, `retrieved_ids`, `plan`, `errors`, `retries`, `tool_rounds`, `trace`.

## 5. Output contract (for the workout app)
`run_agent` returns an `AgentResult`; `to_json()` gives the machine-readable result. An answered run returns `{"workouts": [...], "meta": {...}}`. Each workout has a title, description, short paragraphs, and `items`: a move item (`id`, `move`, `type` of reps or seconds, `value`, optional `note`, optional `section` of warmup or cooldown) or a rest item (`rest` in seconds, optional `section`). One-sided moves appear as a left and a right item per set. A refused or failed run returns `{"workouts": [], "meta": {"outcome": ..., "message": ...}}`. The shape is defined by `WorkoutDocument` in `exerciseai/workout_json.py` and committed as `docs/workout.schema.json`; a test fails if they drift apart. The model writes only the text fields (title, description, paragraphs, cues), which are stripped of markup and length-capped; every number comes from the validated plan, and the exported work and rest add up exactly to the duration the checker computed.
