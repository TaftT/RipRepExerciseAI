"""Query the exercise collection by meaning, using the same constraints the agent uses."""

from __future__ import annotations

import argparse
import sys

from exerciseai import corpus, store
from exerciseai.filters import BODY_AREAS, INJURY_AREAS, UnsupportedInjury, make_constraints, make_injury


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("query", nargs="+")
    parser.add_argument("--top-k", type=int, default=5)
    parser.add_argument("--equipment", help="comma-separated, e.g. dumbbells,bands (bodyweight is always allowed)")
    parser.add_argument("--body-area", choices=list(BODY_AREAS), default="full")
    parser.add_argument("--difficulty", help="comma-separated, e.g. beginner,intermediate")
    parser.add_argument("--injury", action="append", default=[], metavar="AREA:LEVEL",
                        help="e.g. shoulder:avoid or shoulder:go_easy (repeatable)")
    return parser.parse_args()


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    args = parse_args()
    try:
        injuries = [make_injury(*item.split(":", 1)) for item in args.injury]
    except (UnsupportedInjury, ValueError) as error:
        sys.exit(f"error: {error}")
    known = {corpus.equipment(e) for e in corpus.load_exercises()}
    constraints, unknown = make_constraints(
        equipment=args.equipment.split(",") if args.equipment else None,
        body_area=args.body_area,
        difficulties=tuple(args.difficulty.split(",")) if args.difficulty else None,
        injuries=injuries,
        known_equipment=known,
    )
    if unknown:
        print(f"warning: unrecognized equipment ignored: {unknown}", file=sys.stderr)
    rows = store.search(" ".join(args.query), args.top_k, constraints.where())
    if not rows:
        print("no exercises match those constraints")
    for row in rows:
        m = row["metadata"]
        line = f"{row['score']:.3f}  {row['id']}  [{m['body_part']} | {m['equipment']} | met {m['met']}]"
        for injury in injuries:
            area = INJURY_AREAS[injury.area]
            uses = any(muscle in m["muscles"] for muscle in area["muscles"])
            line += f"  ({injury.area}: uses={uses} tag={area['tag'] in m['tags']})"
        print(line)


if __name__ == "__main__":
    main()
