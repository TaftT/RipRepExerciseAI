"""Query the exercise collection by meaning, with optional simple filters."""

from __future__ import annotations

import argparse
import sys

from exerciseai import store


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("query", nargs="+")
    parser.add_argument("--top-k", type=int, default=5)
    parser.add_argument("--equipment", help="e.g. dumbbell or bodyweight")
    parser.add_argument("--body-part", help="e.g. core or upper_legs")
    return parser.parse_args()


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    args = parse_args()
    conditions = []
    if args.equipment:
        conditions.append({"equipment": args.equipment})
    if args.body_part:
        conditions.append({"body_part": args.body_part})
    where = None if not conditions else conditions[0] if len(conditions) == 1 else {"$and": conditions}
    for row in store.search(" ".join(args.query), args.top_k, where):
        m = row["metadata"]
        print(f"{row['score']:.3f}  {row['id']}  [{m['body_part']} | {m['equipment']} | met {m['met']}]")


if __name__ == "__main__":
    main()
