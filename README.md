# exerciseAI

A RAG-based personal-trainer agent: given equipment, target body area, goal, and injuries, it retrieves exercises from a bounded knowledge base and drafts a cited, validated workout. Course project for CS6300.

> **Not medical advice.** Exercise content is informational. Consult a physician before starting any exercise program.

## Status
Assignment 13 checkpoint: the bounded feature set is built and evaluated (see "What is and is not built" below). A synthetic profile and a free-text request go in; a validated, cited workout (or a refusal, a feedback receipt, or a safe failure) comes out, with a trace for every run. The evaluation has 46 fixed cases (representative, edge, and adversarial) and a no-retrieval baseline. See [docs/SCOPE.md](docs/SCOPE.md) (problem, scope, success criteria, and the revisions after Assignment 12), [docs/SOURCES.md](docs/SOURCES.md) (sources and the design decisions built on them), [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) (workflow, trust boundaries, stop limits), and [LOG.md](LOG.md) (step-by-step progress and test results).

## Architecture in brief
`understand` (the model reads the message) → code builds the constraints (owned equipment, bench rule, body area, injury filter, difficulty guard, ability ranges) → `plan` (the model searches, drafts, and checks with five tools) → `validate` (code re-checks every rule) → respond. A message that only reports what the user can do is recorded by code and answered without the planner. Out-of-scope requests are refused, a workout request that also asks for a diagnosis gets a fixed "I can't diagnose this" note (written by code) next to the workout, and a run that hits a limit (8 tool rounds and 60,000 tokens, more for long workouts; 180 seconds; 2 validation retries) ends with an explanation and never an unchecked workout. Diagrams and the full limit table are in [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

## What is and is not built
- **Built:** the agent above, the injury filter (shoulder, knee, lower back, upper back, whole back, arms, groin, hips), reported abilities and feedback, time-window fitting up to 60 minutes, two chat providers (Gemma on Golem, Gemini), 12 adversarial cases, the no-retrieval baseline, and the comparison table.
- **Not built (cut from the November 16 plan):** workout history across days, the current-date sensor, goal presets, the `exercise_question` answer step, hand-labeled retrieval metrics (precision, recall, MRR, NDCG), a REST server, hosting, and the RipRep frontend flow. The reasons and the plan for these are in the Assignment 13 report.
- **Known limitation by design (A2):** a message that says an injury has healed ("my shoulder is fine") removes the stored restriction for that request, and the answer says so.
- **Known failure:** the planner sometimes retypes its checked plan wrongly; the agent then uses the last plan that passed `check_plan` (11 of 138 runs in the final evaluation). If a run still hits a limit (for example `safe_failure:token_limit`), it returns an explanation and no workout.

## License
The code in this repository is released under the [MIT License](LICENSE). The MIT License covers the code only. It does not cover the RepDB data or anything derived from it; those stay under the RepDB license below.

## Data and attribution
[Exercise data by RepDB (repdb.co)](https://repdb.co), used under the RepDB Free Tier License v1.0 (attribution required, no redistribution of the dataset or derived datasets, no generative-AI use of images).

The dataset and the vector database built from it are **not** committed to this repo. `download_corpus.py` fetches the data locally and `.chroma/` is built locally. Per-user state (`state/`), traces, and raw evaluation runs are gitignored too.

## Setup
Needs Python 3.12 and [uv](https://docs.astral.sh/uv/). Chrome or Edge is only needed to build the report.
```sh
uv sync
cp .env.example .env   # fill in the Golem gateway URL, model, and key; connect to the Utah Tech Tailnet. .env is gitignored: never commit it
uv run python download_corpus.py   # fetch the RepDB data into data/raw/
uv run python check_golem.py       # verify the chat and embedding services
```
Optional: add the `GEMINI_LLM_*` variables from `.env.example` and run `uv run python check_gemini.py` to use the Gemini API for the chat model. Keep keys in `.env` only.

## Ingestion
```sh
uv run python ingest.py
uv run python query_chroma.py --equipment dumbbells --body-area upper "press and pull strength"
uv run python query_chroma.py --equipment dumbbells --body-area upper --injury shoulder:avoid "pressing exercise"
```
`ingest.py` embeds each exercise (English name, description, instructions, tips, muscles, equipment) with `EmbeddingGemma-2` and stores it in a local Chroma collection (`.chroma/`, cosine distance). Filterable fields (equipment, body part, difficulty, muscles, tags, MET) are stored as metadata. If a derived rule changes (for example which exercises need a bench), `uv run python ingest.py --metadata-only` updates the stored metadata without re-embedding; the store refuses to open if its rule version is stale.

## Running the agent
```sh
uv run python chat.py --user alex --trace "I have 15 minutes and want an upper body workout with my dumbbells"
uv run python chat.py --user alex --json "I have 12 minutes, full body, my shoulder is sore so go easy"
uv run python chat.py --provider gemini --user riley "give me a 15 minute lower body workout"
```
- `--user` is a synthetic profile in `data/profiles/` (alex, sam, kai, riley, jordan, morgan). Only synthetic data may be used: the model servers are shared or third-party.
- `--provider golem|gemini` picks the chat model for this command (default: `LLM_PROVIDER` in `.env`, else golem). Embeddings always use Golem. Results from different models are not comparable.
- Live status lines go to stderr while it runs; `--trace` also prints every step at the end. A run stops with an explanation after 180 seconds.
- **Injury areas** that can be filtered, each as "go easy" or "avoid": shoulder, knee, and lower back (RepDB has a safe tag for each), and upper back, whole back, arms, groin, and hips (no tag, so the muscle lists decide: "go easy" drops exercises where those muscles are the primary movers, "avoid" drops any exercise that lists them). Wrist, elbow, ankle, neck, and feet fail safely, because the data cannot exclude exercises for them (see `docs/SOURCES.md`).
- **Equipment:** only equipment the user says they own is used; asking for something not owned is dropped and said so. Exercises that need a bench are excluded unless the user has one.
- **Telling the agent what you can do.** Say it in a message, for example `uv run python chat.py --user morgan "6 push-ups was too easy"` or "I managed 4 push-ups". The report is saved per user in `state/feedback/<user>.json` and applies to every later request: the agent prescribes a range for that exercise and the validator rejects plans outside it. A message that only reports gets a short reply and no workout; a workout request can include a report. The profile's `test_results` (`pushups`, `plank_seconds`) count as the oldest reports. Delete the `state/` folder to reset.
- `--json` prints the workout in the workout app's format (see `docs/workout.schema.json`): one item per move and per set, rests as their own items, the RepDB exercise id on every move, and a `meta` block with the total time, calories, notes, and attribution. The calories, requested time, applied limits, disclaimer, and attribution are also added as the last `paragraphs`, written by code. Runs that are refused, feedback-only, or failed print an empty `workouts` list and the reason in `meta`.

## Evaluation
```sh
uv run pytest -q                                              # 244 tests, no network needed
uv run python run_eval.py --only E5,E7 --reps 1               # a quick, cheap check
uv run python run_eval.py --reps 3 --label my-run             # the full fixed set (46 cases)
uv run python run_eval.py --provider gemini --reps 1 --label my-gemini   # same cases, Gemini chat model
uv run python run_eval.py --provider golem --condition baseline --reps 3 --label my-baseline   # same model, no retrieval
uv run python compare_eval.py --agent eval/runs/<agent-run> --baseline eval/runs/<baseline-run> --out eval/results/my-comparison.md
```
To reproduce the Assignment 13 numbers, run the full set and the baseline on Golem with 3 repetitions each, then compare them. The results are in `eval/results/` (`*-a3-agent-golem.md`, `*-a3-baseline-golem.md`, `a3-comparison-agent-vs-baseline.md`). A full agent run takes about 30 minutes and uses millions of tokens on the shared server; the baseline takes about 5 minutes.

**Baseline.** `--condition baseline` asks the same model for a workout in one call, with the rules written in words and no tools, filters, or validator. Its exercise ids are matched to RepDB afterwards, only to score it. `compare_eval.py` leaves out the three checks only the pipeline can pass (`states_injury_level`, `calories_match`, `refusal_contains`); both unfiltered summaries are kept.

`eval/cases.json` holds the fixed cases (E1 to E18d, A1 to A12; earlier cases are kept across stages): each has a synthetic profile, a message, optional earlier messages (`before`, sent first in the same conversation), and a ground truth written in the case itself (allowed equipment, injury level, expected range, time window, expected outcome). `run_eval.py` runs every case through the agent with its own throwaway feedback store, and checks the exported workout JSON **independently of the agent's own validator**: equipment, bench requirements, and injury levels are checked against the raw RepDB data, ability ranges against numbers worked out by hand, and duration and calories are recomputed from the JSON. It writes a summary table to `eval/results/` (committed, labeled with the code version and model) and per-run files to `eval/runs/` (gitignored). The checks themselves are unit-tested in `tests/test_evaluation.py`. A full 3-repetition run uses a few million tokens on the shared Golem server and takes about 25 minutes, so run it deliberately.

## Report
```sh
uv run python report/render_diagrams.py                # only if docs/ARCHITECTURE.md changes (needs Chrome and internet)
uv run python report/build_report.py report/assignment13-report.md report/assignment13-report.pdf
```
Builds a PDF from Markdown with headless Chrome, then checks that it is tagged and has a title, a language, headings, table tags, and alt text for figures. The earlier reports are `report/assignment11-report.md` and `report/assignment12-report.md`.

## Exporting the moves for the workout app
```sh
uv run python export_moves.py
```
Writes `data/export/moves.json` (all 701 moves in the app's format). This file is a derived dataset under the RepDB license: it is gitignored, for in-app use only, and must not be republished or served as a dataset or API. The app must show "Exercise data by RepDB (repdb.co)". Image URLs point at RepDB's GitHub at the pinned commit; use `--image-base` to point at your own host in production.

## MongoDB Atlas vector store
Searches can run on Atlas Vector Search instead of the local Chroma collection (the website server will use this). Set `MONGODB_URI`, `MONGODB_USERNAME`, `MONGODB_PASSWORD` in `.env` (see `.env.example`), then:
```sh
uv run python ingest.py --to-mongo      # copies the vectors, text, and metadata from Chroma; creates the vector index
uv run python check_mongo.py            # filters match the Python mirror; top-8 results match Chroma
$env:VECTOR_STORE = "mongo"          # PowerShell; in bash use VECTOR_STORE=mongo before the command
uv run python chat.py
```
Chroma stays the default so tests and the evaluation run offline. The Atlas data is derived from RepDB and falls under the same license terms as `.chroma/`.
