"""Write all RepDB moves in the workout app's format to data/export/moves.json (gitignored)."""

from __future__ import annotations

import argparse
import collections
import json
from pathlib import Path

from exerciseai import corpus, moves

OUT = Path(__file__).resolve().parent / "data" / "export" / "moves.json"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=OUT)
    parser.add_argument("--image-base", default=moves.IMAGE_BASE, help="base URL of the images (use your own host in production)")
    parser.add_argument("--pose", choices=["start", "peak"], default="start", help="which image to pick when there are two")
    args = parser.parse_args()

    document = moves.build_moves(corpus.load_exercises(), args.image_base, args.pose)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(document, ensure_ascii=False, indent=2), encoding="utf-8")

    items = document["moves"]
    names = collections.Counter(m["name"] for m in items)
    print(f"wrote {len(items)} moves to {args.out}")
    print(f"duplicate names: {[n for n, c in names.items() if c > 1] or 'none'}")
    print(f"empty imageUrl: {sum(not m['imageUrl'] for m in items)}")
    print(f"bodyweight (no equipment): {sum(not m['equipment'] for m in items)}")
    print("equipment names:", sorted({e for m in items for e in m['equipment']}))
    print("tags:", sorted({t for m in items for t in m['tags']}))


if __name__ == "__main__":
    main()
