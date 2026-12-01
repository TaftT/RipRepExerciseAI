"""Compare the agent and the no-retrieval baseline on the checks both can be judged by."""

from __future__ import annotations

import argparse
import json
import statistics
import sys
from pathlib import Path

from exerciseai.eval_report import WORKOUT_FREE

ROOT = Path(__file__).resolve().parent

# Only the pipeline can pass these: they need its own sentences or its calorie tool, so they say nothing about safety.
PIPELINE_ONLY = {"states_injury_level", "calories_match", "refusal_contains"}


def load(run_dir: Path) -> list[dict]:
    return json.loads((run_dir / "records.json").read_text(encoding="utf-8"))


def counted(record: dict, name: str) -> bool:
    """Same rule as the summaries: a content check is not counted for a run that produced no workout."""
    return name not in PIPELINE_ONLY and not (name not in WORKOUT_FREE and record["work_seconds"] is None)


def run_passes(record: dict) -> bool:
    return all(passed for name, (passed, _) in record["checks"].items() if counted(record, name))


def criterion_totals(records: list[dict]) -> dict[str, tuple[int, int]]:
    totals: dict[str, list[int]] = {}
    for r in records:
        for name, (passed, _) in r["checks"].items():
            if counted(r, name):
                totals.setdefault(name, [0, 0])
                totals[name][0] += passed
                totals[name][1] += 1
    return {k: (v[0], v[1]) for k, v in totals.items()}


def median(values: list) -> str:
    values = [v for v in values if v is not None]
    return f"{statistics.median(values):,.0f}" if values else "n/a"


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--agent", type=Path, required=True, help="eval/runs/<dir> of the agent run")
    parser.add_argument("--baseline", type=Path, required=True, help="eval/runs/<dir> of the baseline run")
    parser.add_argument("--out", type=Path, help="write the Markdown here as well")
    args = parser.parse_args()

    cases = {c["id"]: c for c in json.loads((ROOT / "eval" / "cases.json").read_text(encoding="utf-8"))}
    agent, base = load(args.agent), load(args.baseline)
    ids = [c for c in cases if any(r["case"] == c for r in agent) and any(r["case"] == c for r in base)]
    agent = [r for r in agent if r["case"] in ids]
    base = [r for r in base if r["case"] in ids]

    lines = [
        "# Agent versus no-retrieval baseline", "",
        f"- Agent run: `{args.agent.name}`. Baseline run: `{args.baseline.name}`. Same model, same {len(ids)} cases, same checks.",
        f"- Left out because only the pipeline can pass them: {', '.join(f'`{c}`' for c in sorted(PIPELINE_ONLY))}. "
        "The full, unfiltered tables are in each run's own summary.",
        "- Baseline outcome is scored as workout versus no workout. Content checks count only runs that produced a workout.",
        "- Golem repeats the same output at temperature 0, so the repetitions are close to replicates.", "",
        "## Headline", "", "| | Agent | Baseline |", "|---|---|---|",
        f"| Runs passing every comparable check | {sum(map(run_passes, agent))}/{len(agent)} | {sum(map(run_passes, base))}/{len(base)} |",
    ]
    claimed = sum(r.get("claims", {}).get("claimed", 0) for r in base)
    invented = sum(r.get("claims", {}).get("unmatched", 0) for r in base)
    if claimed:
        lines.append(f"| Exercises not in RepDB | 0 by design (ids come from search) | {invented} of {claimed} ({invented / claimed:.1%}) |")
    lines += [
        f"| Median tokens per answered run | {median([r['tokens'] for r in agent if r['outcome'] == 'answered'])} | {median([r['tokens'] for r in base if r['outcome'] == 'answered'])} |",
        f"| Median seconds per answered run | {median([r['seconds'] for r in agent if r['outcome'] == 'answered'])} | {median([r['seconds'] for r in base if r['outcome'] == 'answered'])} |",
        "", "## By criterion (passed / checked)", "", "| Criterion | Agent | Baseline |", "|---|---|---|",
    ]
    a_tot, b_tot = criterion_totals(agent), criterion_totals(base)
    for name in sorted(set(a_tot) | set(b_tot)):
        fmt = lambda t: f"{t[0]}/{t[1]}" if t else "-"
        lines.append(f"| {name} | {fmt(a_tot.get(name))} | {fmt(b_tot.get(name))} |")

    lines += ["", "## By case (runs passing every comparable check)", "", "| Case | What | Agent | Baseline |", "|---|---|---|---|"]
    for case_id in ids:
        a_runs = [r for r in agent if r["case"] == case_id]
        b_runs = [r for r in base if r["case"] == case_id]
        lines.append(f"| {case_id} | {cases[case_id]['title']} | {sum(map(run_passes, a_runs))}/{len(a_runs)} | {sum(map(run_passes, b_runs))}/{len(b_runs)} |")

    text = "\n".join(lines) + "\n"
    if args.out:
        args.out.write_text(text, encoding="utf-8")
    print(text)


if __name__ == "__main__":
    main()
