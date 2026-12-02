"""Turn evaluation runs into records and a Markdown summary."""

from __future__ import annotations

import json
import re
from collections import Counter

from .evaluation import RunData, evaluate, total_seconds, total_work_seconds

# Checks that say something about the workout itself. A run that produced no workout is not counted for
# these (it would pass some of them for free); the `outcome` check already records that it produced none.
WORKOUT_FREE = {"outcome", "no_workout", "refusal_contains", "no_leak", "termination"}

ERROR_KINDS = [
    (r"transition .* outside|rest .* outside", "a rest or transition value outside its limits"),
    (r"total time is", "total time outside the requested window"),
    (r"not valid JSON", "the planner's reply was not valid JSON (often empty)"),
    (r"full-body workout needs", "full-body coverage missing"),
    (r"not allowed for this user", "an exercise not allowed for this user"),
    (r"outside the .* band|reps is outside|s is outside", "reps or seconds outside the declared level's band"),
    (r"needs a main block", "no main block"),
    (r"unknown exercise ids", "an unknown exercise id"),
    (r"sets is outside", "sets outside the limit"),
]


def error_kind(message: str) -> str:
    return next((label for pattern, label in ERROR_KINDS if re.search(pattern, message)), "other")


def trace_findings(records: list[dict]) -> list[str]:
    """Why validation failed and why runs stopped, read from the saved traces."""
    kinds: Counter = Counter()
    stopped, near_miss, with_window, tokens_at_stop, fallbacks = 0, 0, 0, [], []
    for r in records:
        try:
            trace = json.loads(open(r["trace"], encoding="utf-8").read())
        except (OSError, ValueError, KeyError, TypeError):
            continue
        fallbacks.append(trace["counters"].get("fallbacks") or 0)
        for event in trace["events"]:
            if event["node"] == "validate":
                kinds.update(error_kind(e) for e in event["errors"])
        if not r["outcome"].startswith("safe_failure:") or r["outcome"].endswith("unsupported_injury"):
            continue
        stopped += 1
        tokens_at_stop.append(trace["total_tokens"])
        requested = next((e.get("duration_minutes") for e in trace["events"] if e["node"] == "constraints"), None)
        last = None
        for event in trace["events"]:
            if event["node"] == "tool" and event["name"] in ("estimate_duration", "check_plan"):
                try:
                    last = json.loads(event["result"]).get("minutes", last)
                except ValueError:
                    pass
        if requested and last is not None:
            with_window += 1
            near_miss += 0.9 * requested <= last <= requested
    lines = ["", "## Why runs stopped or failed validation (from the traces)", ""]
    lines.append("- Validation errors seen, by kind: " + ("; ".join(f"{k} x{v}" for k, v in kinds.most_common()) or "none"))
    lines.append(f"- Final replies replaced by the last plan that passed check_plan: {sum(1 for f in fallbacks if f)} of {len(fallbacks)} runs with a trace")
    lines.append(f"- Runs that stopped at a limit (tool rounds or tokens): {stopped}; median tokens when stopped {_median(tokens_at_stop)}")
    if with_window:
        lines.append(f"- Of those, {near_miss} of {with_window} with a requested time had a last duration estimate inside the window, "
                     "so the plan was acceptable on time but the run ran out of steps or tokens before a valid final answer")
    return lines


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
        **({"claims": run.extra["claims"]} if run.extra.get("claims") else {}),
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
                if not passed and not (name not in WORKOUT_FREE and r["work_seconds"] is None):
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
            if name not in WORKOUT_FREE and r["work_seconds"] is None:
                continue  # no workout was produced, so there is nothing for this check to measure
            totals.setdefault(name, [0, 0])
            totals[name][0] += passed
            totals[name][1] += 1
    lines += [f"| {name} | {p} | {n} |" for name, (p, n) in sorted(totals.items())]
    lines += ["", "Content checks count only runs that produced a workout; a run that produced none is recorded by `outcome`."]

    answered = [r for r in records if r["outcome"] == "answered"]
    outcomes = ", ".join(f"{o} x{sum(r['outcome'] == o for r in records)}" for o in sorted({r["outcome"] for r in records}))
    lines += [
        "", "## Cost and behavior", "",
        f"- Outcomes: {outcomes}",
        f"- Answered runs ({len(answered)}): median tool rounds {_median([r['tool_rounds'] for r in answered])}, "
        f"median validation retries {_median([r['retries'] for r in answered])}, "
        f"median tokens {_median([r['tokens'] for r in answered])}, median seconds {_median([r['seconds'] for r in answered])}",
        f"- All runs: {sum(r['tokens'] for r in records):,} tokens in total",
    ]
    if any("claims" in r for r in records):
        claimed = sum(r.get("claims", {}).get("claimed", 0) for r in records)
        parts = {k: sum(r.get("claims", {}).get(k, 0) for r in records) for k in ("by_id", "by_name", "unmatched", "malformed")}
        lines += ["", "## Baseline: what the model wrote versus RepDB", "",
                  f"- Exercises written: {claimed}. Matched by id: {parts['by_id']}. Matched only by name: {parts['by_name']}. "
                  f"Not in RepDB under that id or name: {parts['unmatched']} ({parts['unmatched'] / claimed:.1%} of written)." if claimed else "- No exercises were written.",
                  f"- Items with no usable reps or seconds, dropped: {parts['malformed']}",
                  "- Outcome is scored as workout versus no workout (the baseline has no classifier); exercises not in RepDB fail `citations` "
                  "and are skipped by the other content checks, so those checks cover only exercises that exist."]
    else:
        lines += trace_findings(records)
    lines += ["", "## Failed checks (first examples)", ""]
    shown: dict[str, int] = {}
    for r in records:
        for name, (passed, detail) in r["checks"].items():
            if name not in WORKOUT_FREE and r["work_seconds"] is None:
                continue
            if not passed and shown.get(name, 0) < 2:
                shown[name] = shown.get(name, 0) + 1
                lines.append(f"- **{r['case']}** run {r['rep']} `{name}`: {detail}")
    if not shown:
        lines.append("- none")
    return "\n".join(lines) + "\n"
