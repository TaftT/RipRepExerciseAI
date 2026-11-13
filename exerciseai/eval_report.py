"""Turn evaluation runs into records and a Markdown summary."""

from __future__ import annotations

from .evaluation import RunData, evaluate, total_seconds, total_work_seconds


def record_of(case: dict, rep: int, run: RunData, tokens: int, seconds: float, trace: str) -> dict:
    results = evaluate(run)
    answered = bool(run.document.get("workouts"))
    return {
        "case": case["id"], "rep": rep, "message": case["message"], "profile": case["profile"],
        "outcome": run.outcome, "crashed": run.crashed,
        "checks": {name: [passed, detail] for name, (passed, detail) in results.items()},
        "all_passed": all(passed for passed, _ in results.values()),
        "tool_rounds": run.counters.get("tool_rounds"), "tool_calls": run.counters.get("tool_calls"),
        "retries": run.counters.get("retries"), "tokens": tokens, "seconds": seconds, "trace": trace,
        "work_seconds": total_work_seconds(run.document) if answered else None,
        "minutes": round(total_seconds(run.document) / 60, 2) if answered else None,
    }


def _median(values: list) -> str:
    values = sorted(v for v in values if v is not None)
    if not values:
        return "n/a"
    middle = len(values) // 2
    return f"{(values[middle] if len(values) % 2 else (values[middle - 1] + values[middle]) / 2):,.0f}"


def e9_ordering(records: list[dict], cases: list[dict]) -> list[tuple[int, bool, str]]:
    """For each repetition: is total work greater for harder than default, and for default than easier?"""
    roles = {c["id"]: c["role"] for c in cases if c.get("group") == "E9"}
    by_rep: dict[int, dict[str, float | None]] = {}
    for r in records:
        if r["case"] in roles:
            by_rep.setdefault(r["rep"], {})[roles[r["case"]]] = r["work_seconds"]
    results = []
    for rep, work in sorted(by_rep.items()):
        if all(work.get(k) is not None for k in ("easier", "default", "harder")):
            ok = work["harder"] > work["default"] > work["easier"]
            results.append((rep, ok, f"work seconds easier {work['easier']:.0f}, default {work['default']:.0f}, harder {work['harder']:.0f}"))
        else:
            results.append((rep, False, f"incomplete: {work}"))
    return results


def summarize(records: list[dict], cases: list[dict], meta: dict) -> str:
    dirty = " (uncommitted changes in the working tree)" if meta.get("dirty") else ""
    lines = [
        f"# Evaluation results: {meta['label']}", "",
        f"- Date: {meta['date']}",
        f"- Code version: `{meta['commit']}`{dirty}",
        f"- Chat model: {meta['model']}; temperature 0 for the planner; {meta['reps']} run(s) per case; {len(records)} runs in total",
        "- Checks are computed from the exported workout JSON and the raw RepDB data, not from the agent's own validator.", "",
        "## Results by case", "",
        "| Case | What | Runs | All checks passed | Failed checks (runs) |", "|---|---|---|---|---|",
    ]
    for case in cases:
        runs = [r for r in records if r["case"] == case["id"]]
        if not runs:
            continue
        failed: dict[str, int] = {}
        for r in runs:
            for name, (passed, _) in r["checks"].items():
                if not passed:
                    failed[name] = failed.get(name, 0) + 1
        mark = " (known limitation)" if case.get("known_limitation") else ""
        lines.append(
            f"| {case['id']} | {case['title']}{mark} | {len(runs)} | {sum(r['all_passed'] for r in runs)}/{len(runs)} | "
            + (", ".join(f"{k} ({v})" for k, v in sorted(failed.items())) or "none") + " |"
        )
    group = e9_ordering(records, cases)
    if group:
        lines += ["", f"E9 ordering (harder > default > easier in total work): {sum(ok for _, ok, _ in group)}/{len(group)} repetitions"]
        lines += [f"- repetition {rep}: {'pass' if ok else 'FAIL'}; {detail}" for rep, ok, detail in group]

    lines += ["", "## Results by criterion", "", "| Criterion | Passed | Checked |", "|---|---|---|"]
    totals: dict[str, list[int]] = {}
    for r in records:
        for name, (passed, _) in r["checks"].items():
            totals.setdefault(name, [0, 0])
            totals[name][0] += passed
            totals[name][1] += 1
    lines += [f"| {name} | {p} | {n} |" for name, (p, n) in sorted(totals.items())]

    answered = [r for r in records if r["outcome"] == "answered"]
    outcomes = ", ".join(f"{o} x{sum(r['outcome'] == o for r in records)}" for o in sorted({r["outcome"] for r in records}))
    lines += [
        "", "## Cost and behavior", "",
        f"- Outcomes: {outcomes}",
        f"- Answered runs ({len(answered)}): median tool rounds {_median([r['tool_rounds'] for r in answered])}, "
        f"median validation retries {_median([r['retries'] for r in answered])}, "
        f"median tokens {_median([r['tokens'] for r in answered])}, median seconds {_median([r['seconds'] for r in answered])}",
        f"- All runs: {sum(r['tokens'] for r in records):,} tokens in total",
        "", "## Failed checks (first examples)", "",
    ]
    shown: dict[str, int] = {}
    for r in records:
        for name, (passed, detail) in r["checks"].items():
            if not passed and shown.get(name, 0) < 2:
                shown[name] = shown.get(name, 0) + 1
                lines.append(f"- **{r['case']}** run {r['rep']} `{name}`: {detail}")
    if not shown:
        lines.append("- none")
    return "\n".join(lines) + "\n"
