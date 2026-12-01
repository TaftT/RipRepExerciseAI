"""Run the fixed evaluation cases through the agent and write per-run records and a summary."""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

if "--provider" in sys.argv[:-1]:  # must be set before exerciseai.config is first imported
    os.environ["LLM_PROVIDER"] = sys.argv[sys.argv.index("--provider") + 1]

from exerciseai import config
from exerciseai.agent import run_agent
from exerciseai.baseline import run_baseline
from exerciseai.feedback import MemoryFeedbackStore
from exerciseai.eval_report import record_of, summarize
from exerciseai.evaluation import RunData

ROOT = Path(__file__).resolve().parent


def git(*args: str) -> str:
    return subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True).stdout.strip()


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cases", type=Path, default=ROOT / "eval" / "cases.json")
    parser.add_argument("--reps", type=int, default=3)
    parser.add_argument("--only", help="comma-separated case ids, e.g. E1,E5")
    parser.add_argument("--provider", choices=["golem", "gemini"], help="chat model provider (default: LLM_PROVIDER in .env, else golem)")
    parser.add_argument("--condition", choices=["agent", "baseline"], default="agent", help="baseline: same model, no retrieval, tools, filters, or validator")
    parser.add_argument("--label", default="baseline")
    parser.add_argument("--resummarize", type=Path, help="rebuild the summary from an existing eval/runs/<dir>/records.json without running anything")
    parser.add_argument("--commit", help="with --resummarize: the code version the runs used")
    args = parser.parse_args()

    cases = json.loads(args.cases.read_text(encoding="utf-8"))
    if args.resummarize:
        records = json.loads((args.resummarize / "records.json").read_text(encoding="utf-8"))
        date_part, time_part, label = args.resummarize.name.split("-", 2)
        stamp = f"{date_part}-{time_part}"
        meta = {"label": label, "date": f"{stamp[:4]}-{stamp[4:6]}-{stamp[6:8]} {stamp[9:11]}:{stamp[11:13]}", "commit": args.commit or git("rev-parse", "--short", "HEAD"),
                "dirty": False, "model": config.LLM_MODEL, "reps": max(r["rep"] for r in records)}
        target = ROOT / "eval" / "results" / f"{args.resummarize.name}.md"
        target.write_text(summarize(records, cases, meta), encoding="utf-8")
        print(f"summary: {target}")
        return
    if args.only:
        wanted = set(args.only.split(","))
        cases = [c for c in cases if c["id"] in wanted]
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    run_dir = ROOT / "eval" / "runs" / f"{stamp}-{args.label}"
    run_dir.mkdir(parents=True, exist_ok=True)
    records: list[dict] = []
    started = time.monotonic()

    for rep in range(1, args.reps + 1):
        for case in cases:
            try:
                if args.condition == "baseline":
                    result = run_baseline(case["profile"], case["message"], case.get("before", []))
                    run = RunData(case, result.outcome, result.answer, result.to_json(), {"tool_rounds": 0, "tool_calls": 0, "retries": 0},
                                  profile_id=case["profile"], extra={"condition": "baseline", "claims": result.claims})
                    record = record_of(case, rep, run, result.total_tokens, result.seconds, "")
                else:
                    store = MemoryFeedbackStore()  # one per run: reports never leak between runs or into a real user's file
                    for earlier in case.get("before", []):  # messages sent first in the same conversation (not evaluated)
                        run_agent(case["profile"], earlier, feedback_store=store)
                    result = run_agent(case["profile"], case["message"], feedback_store=store)
                    trace = json.loads(result.trace_path.read_text(encoding="utf-8"))
                    run = RunData(case, result.outcome, result.answer, result.to_json(), trace["counters"], profile_id=case["profile"])
                    record = record_of(case, rep, run, result.total_tokens, result.seconds, str(result.trace_path))
                (run_dir / f"{case['id']}-rep{rep}.json").write_text(
                    json.dumps({"record": record, "document": run.document, "answer": result.answer}, ensure_ascii=False, indent=1),
                    encoding="utf-8",
                )
            except Exception as error:
                run = RunData(case, "crash", "", {"workouts": []}, {}, crashed=f"{type(error).__name__}: {error}", profile_id=case["profile"])
                record = record_of(case, rep, run, 0, 0.0, "")
            records.append(record)
            print(
                f"[{time.monotonic() - started:6.0f}s] rep {rep} {case['id']:<5} {record['outcome']:<36} "
                f"{'PASS' if record['all_passed'] else 'FAIL'} tokens {record['tokens']}",
                flush=True,
            )

    meta = {
        "label": args.label, "date": datetime.now().strftime("%Y-%m-%d %H:%M"), "commit": git("rev-parse", "--short", "HEAD"),
        "dirty": bool(git("status", "--porcelain")), "model": config.LLM_MODEL, "reps": args.reps,
    }
    (run_dir / "records.json").write_text(json.dumps(records, ensure_ascii=False, indent=1), encoding="utf-8")
    results_dir = ROOT / "eval" / "results"
    results_dir.mkdir(parents=True, exist_ok=True)
    summary_path = results_dir / f"{stamp}-{args.label}.md"
    summary_path.write_text(summarize(records, cases, meta), encoding="utf-8")
    print(f"\nsummary: {summary_path}\nrecords: {run_dir}")


if __name__ == "__main__":
    main()
