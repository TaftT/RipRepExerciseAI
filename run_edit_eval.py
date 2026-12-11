"""Run the edit evaluation cases (eval/edit_cases.json) through run_edit and write a summary of real results."""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

from exerciseai import config
from exerciseai.edit_agent import run_edit
from exerciseai.edit_eval import build_workout, evaluate
from exerciseai.evaluation import RunData

ROOT = Path(__file__).resolve().parent


def git(*args: str) -> str:
    return subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True).stdout.strip()


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--reps", type=int, default=3)
    parser.add_argument("--only", help="comma-separated case ids")
    parser.add_argument("--label", default="edit")
    args = parser.parse_args()
    cases = json.loads((ROOT / "eval" / "edit_cases.json").read_text(encoding="utf-8"))
    if args.only:
        cases = [c for c in cases if c["id"] in set(args.only.split(","))]
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    run_dir = ROOT / "eval" / "runs" / f"{stamp}-{args.label}"
    run_dir.mkdir(parents=True, exist_ok=True)
    records, started = [], time.monotonic()
    for rep in range(1, args.reps + 1):
        for case in cases:
            case["workout"] = build_workout(case)
            tokens, seconds = 0, 0.0
            try:
                result = run_edit(case["profile"], case["message"], case["workout"], trace_dir=None)
                tokens, seconds = result.total_tokens, result.seconds
                run = RunData(case, result.outcome, result.answer, result.to_json(), {}, profile_id=case["profile"])
                (run_dir / f"{case['id']}-rep{rep}.json").write_text(
                    json.dumps({"document": run.document, "answer": result.answer}, ensure_ascii=False, indent=1), encoding="utf-8")
            except Exception as error:
                run = RunData(case, "crash", "", {"workouts": []}, {}, crashed=f"{type(error).__name__}: {error}")
            checks = evaluate(run)
            records.append({"case": case["id"], "rep": rep, "outcome": run.outcome, "crashed": run.crashed, "tokens": tokens,
                            "seconds": round(seconds, 1), "all_passed": all(p for p, _ in checks.values()),
                            "checks": {n: [p, d] for n, (p, d) in checks.items()}})
            print(f"[{time.monotonic() - started:5.0f}s] rep {rep} {case['id']:<4} {run.outcome:<28} "
                  f"{'PASS' if records[-1]['all_passed'] else 'FAIL'} tokens {tokens}", flush=True)
    (run_dir / "records.json").write_text(json.dumps(records, ensure_ascii=False, indent=1), encoding="utf-8")
    lines = [f"# Edit evaluation results: {args.label}", "", f"- Date: {datetime.now():%Y-%m-%d %H:%M}",
             f"- Code version: `{git('rev-parse', '--short', 'HEAD')}`" + (" (uncommitted changes in the working tree)" if git("status", "--porcelain", "--", "exerciseai", "server", "run_edit_eval.py") else ""),
             f"- Chat model: {config.LLM_MODEL}; {args.reps} run(s) per case; {len(records)} runs in total", "",
             "| Case | What | Runs | All checks passed | Failed checks (runs) |", "|---|---|---|---|---|"]
    for case in cases:
        runs = [r for r in records if r["case"] == case["id"]]
        failed: dict[str, int] = {}
        for r in runs:
            for name, (passed, _) in r["checks"].items():
                failed[name] = failed.get(name, 0) + (not passed)
        lines.append(f"| {case['id']} | {case['title']} | {len(runs)} | {sum(r['all_passed'] for r in runs)}/{len(runs)} | "
                     + (", ".join(f"{k} ({v})" for k, v in sorted(failed.items()) if v) or "none") + " |")
    failures = [(r["case"], r["rep"], n, d) for r in records for n, (p, d) in r["checks"].items() if not p]
    if failures:
        lines += ["", "## Failed checks", ""] + [f"- {c} rep {rep}: {n}: {d}" for c, rep, n, d in failures]
    path = ROOT / "eval" / "results" / f"{stamp}-{args.label}.md"
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"\nsummary: {path}")


if __name__ == "__main__":
    main()
