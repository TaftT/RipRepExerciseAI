# exerciseAI

A RAG-based personal-trainer agent: given equipment, target body area, goal, and injuries, it retrieves exercises from a bounded knowledge base and drafts a cited workout. Course project for CS6300.

> **Not medical advice.** Exercise content is informational. Consult a physician before starting any exercise program.

## Status
Assignment 1 proof of concept: an agent that turns a synthetic profile and a free-text request into a validated, cited workout, with a trace for every run. See [docs/SCOPE.md](docs/SCOPE.md) (problem, scope, success criteria), [docs/SOURCES.md](docs/SOURCES.md) (sources and the design decisions built on them), [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) (diagrams), and [LOG.md](LOG.md) (step-by-step progress).

## Data and attribution
[Exercise data by RepDB (repdb.co)](https://repdb.co), used under the RepDB Free Tier License v1.0 (attribution required, no redistribution of the dataset or derived datasets, no generative-AI use of images).

The dataset and the vector database built from it are **not** committed to this repo. `download_corpus.py` fetches the data locally and `.chroma/` is built locally.

## Setup
```sh
uv sync
cp .env.example .env   # then fill in the Golem gateway URL, model, and key; connect to the Utah Tech Tailnet
uv run python download_corpus.py   # fetch the RepDB data into data/raw/
uv run python check_golem.py       # verify the chat and embedding services
```

## Ingestion
```sh
uv run python ingest.py
uv run python query_chroma.py --equipment dumbbells --body-area upper "press and pull strength"
uv run python query_chroma.py --equipment dumbbells --body-area upper --injury shoulder:avoid "pressing exercise"
```
`ingest.py` embeds each exercise (English name, description, instructions, tips, muscles, equipment) with `EmbeddingGemma-2` and stores it in a local Chroma collection (`.chroma/`, cosine distance). Filterable fields (equipment, body part, difficulty, muscles, tags, MET) are stored as metadata.

**Telling the agent what you can do.** Say it in a message, for example `uv run python chat.py --user morgan "6 push-ups was too easy"` or "I managed 4 push-ups". The report is saved per user in `state/feedback/<user>.json` (gitignored) and applies to every later request: the agent prescribes a range for that exercise and the validator rejects plans outside it. A message that only reports gets a short reply and no workout; a workout request can include a report. The profile's `test_results` (`pushups`, `plank_seconds`) count as the oldest reports.

## Running the agent
```sh
uv run python chat.py --user alex --trace "I have 15 minutes and want an upper body workout with my dumbbells"
uv run python chat.py --user alex --json "I have 12 minutes, full body, my shoulder is sore so go easy"
```
`--user` is a synthetic profile in `data/profiles/` (alex, sam, kai, riley, jordan, morgan). Injury areas that can be filtered: shoulder, knee, lower back (wrist, elbow, ankle, hip, and neck fail safely). Each run writes a trace to `traces/` (gitignored). `--json` prints the workout in the workout app's format (see `docs/workout.schema.json`): one item per move and per set, rests as their own items, the RepDB exercise id on every move, and a `meta` block with the total time, calories, notes, and attribution. The calories, requested time, applied limits (such as a shoulder injury level), disclaimer, and attribution are also added as the last `paragraphs`, written by code, so the app can show them without reading `meta`. Runs that are refused or fail safely print an empty `workouts` list and the reason in `meta`.

## Evaluation
```sh
uv run pytest -q                                       # 97+ tests, no network needed
uv run python run_eval.py --only E5,E7 --reps 1        # a quick, cheap check
uv run python run_eval.py --reps 3 --label baseline    # the full fixed set (about 57 runs)
```
`eval/cases.json` holds the fixed cases (E1 to E15): each has a synthetic profile, a message, and a ground truth written in the case itself (allowed equipment, injury level, time window, expected outcome). `run_eval.py` runs every case through the agent and checks the exported workout JSON **independently of the agent's own validator**: equipment and bench requirements and injury levels are checked against the raw RepDB data, and duration and calories are recomputed from the JSON. It writes a summary table to `eval/results/` (committed) and per-run files to `eval/runs/` (gitignored). The checks themselves are unit-tested in `tests/test_evaluation.py`. A full run uses roughly 1.5 to 2 million tokens on the shared Golem server, so run it deliberately.

## Report
```sh
uv run python report/render_diagrams.py                # only if docs/ARCHITECTURE.md changes (needs Chrome and internet)
uv run python report/build_report.py report/assignment11-report.md report/assignment11-report.pdf
```
Builds the Assignment 1 PDF from Markdown with headless Chrome, then checks that it is tagged and has a title, a language, headings, table tags, and alt text for figures.

## Exporting the moves for the workout app
```sh
uv run python export_moves.py
```
Writes `data/export/moves.json` (all 701 moves in the app's format). This file is a derived dataset under the RepDB license: it is gitignored, for in-app use only, and must not be republished or served as a dataset or API. The app must show "Exercise data by RepDB (repdb.co)". Image URLs point at RepDB's GitHub at the pinned commit; use `--image-base` to point at your own host in production.
