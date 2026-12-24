"""Join archived snapshots to verified settlements without using future features."""
import argparse
import json
from datetime import datetime
from pathlib import Path

def build(root):
    labels, conflicts, observations = {}, set(), {}
    for path in sorted(root.rglob("settlements_*.json")):
        for row in json.loads(path.read_text()):
            if row.get("status") != "verified_label":
                continue
            slug, target = row["market_slug"], row["target_up"]
            if target not in (0, 1):
                continue
            if slug in labels and labels[slug] != target:
                conflicts.add(slug)
            labels[slug] = target
    for path in sorted(root.rglob("btc_us_*.json")):
        snap = json.loads(path.read_text())
        for market in snap.get("markets", []):
            slug = market.get("market_slug")
            stamp = market.get("book_timestamp")
            if slug not in labels or slug in conflicts or not stamp:
                continue
            try:
                start, end, book, observed, ready = map(datetime.fromisoformat, (
                    market["window_start"], market["end_date"], stamp,
                    snap["observed_at"], snap["completed_at"]))
                if not start <= observed <= ready < end or not start <= book <= ready:
                    continue
                spot = snap.get("btc_spot")
                if spot and not (datetime.fromisoformat(spot["trade_timestamp"]) <=
                                 datetime.fromisoformat(spot["received_at"]) <= ready):
                    spot = None
            except (KeyError, ValueError, TypeError):
                continue
            key = (slug, book.isoformat())
            row = {"market_slug": slug, "book_timestamp": stamp,
                   "observed_at": ready.isoformat(),
                   "market": {k: market.get(k) for k in ("duration_seconds", "window_start", "end_date", "price_to_beat", "two_sided", "outcomes", "metrics")}, "btc_spot": spot,
                   "target_up": labels[slug]}
            if key not in observations or str(row["observed_at"]) < str(observations[key]["observed_at"]):
                observations[key] = row
    return list(observations.values()), len(labels), len(conflicts)

if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("archive", type=Path)
    p.add_argument("--output", type=Path, default=Path("dataset.jsonl"))
    args = p.parse_args()
    rows, labels, conflicts = build(args.archive)
    args.output.write_text("".join(json.dumps(r)+"\n" for r in rows))
    print(f"Rows={len(rows)} unique_settlements={labels} conflicting_settlements={conflicts}")
    if not rows:
        raise SystemExit("No matched observations")
