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

## Ingestion / Running / Evaluation
TODO (added as each step is completed).
