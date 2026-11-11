# exerciseAI

A RAG-based personal-trainer agent: given equipment, target body area, goal, and injuries, it retrieves exercises from a bounded knowledge base and drafts a cited workout. Course project for CS6300.

> **Not medical advice.** Exercise content is informational. Consult a physician before starting any exercise program.

## Status
Work in progress. See [LOG.md](LOG.md) for step-by-step progress.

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

## Running / Evaluation
TODO (added as each step is completed).

## Running the agent
```sh
uv run python chat.py --user alex --trace "I have 15 minutes and want an upper body workout with my dumbbells"
uv run python chat.py --user alex --json "I have 12 minutes, full body, my shoulder is sore so go easy"
```
`--user` is a synthetic profile in `data/profiles/` (alex, sam, kai, riley). Each run writes a trace to `traces/` (gitignored). `--json` prints the workout in the workout app's format (see `docs/workout.schema.json`): one item per move and per set, rests as their own items, the RepDB exercise id on every move, and a `meta` block with the total time, calories, notes, and attribution. The calories, requested time, applied limits (such as a shoulder injury level), disclaimer, and attribution are also added as the last `paragraphs`, written by code, so the app can show them without reading `meta`. Runs that are refused or fail safely print an empty `workouts` list and the reason in `meta`.

## Exporting the moves for the workout app
```sh
uv run python export_moves.py
```
Writes `data/export/moves.json` (all 701 moves in the app's format). This file is a derived dataset under the RepDB license: it is gitignored, for in-app use only, and must not be republished or served as a dataset or API. The app must show "Exercise data by RepDB (repdb.co)". Image URLs point at RepDB's GitHub at the pinned commit; use `--image-base` to point at your own host in production.
