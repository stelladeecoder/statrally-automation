"""Read-only audit of BTC snapshot files."""
import argparse
from collections import Counter
from datetime import datetime
import json
from pathlib import Path

def audit(directory):
    counts, durations, seen = Counter(), Counter(), set()
    for path in sorted(directory.glob("btc_us_*.json")):
        counts["files"] += 1
        try:
            data = json.loads(path.read_text())
            if data["venue"] != "Polymarket US" or data["schema_version"] not in (3, 4, 5):
                raise ValueError("Unexpected schema or venue")
            observed = datetime.fromisoformat(data["observed_at"])
            completed = datetime.fromisoformat(data["completed_at"])
            if data["schema_version"] == 5:
                spot = data.get("btc_spot")
                counts["missing_spot"] += spot is None
                if spot:
                    counts["spot_observations"] += 1
                    counts["spot_age_over_30s"] += spot["trade_age_seconds"] > 30
                    counts["spot_future_timestamp"] += spot["trade_age_seconds"] < 0
                    counts["spot_invalid"] += not (spot["price"] > 0 and 0 < spot["bid"] <= spot["ask"] and spot["settlement_index"] is False)
            counts["partial_slots"] += len(data["markets"]) != 2
            counts["reported_errors"] += len(data["errors"])
            for market in data["markets"]:
                counts["observations"] += 1
                duration = market["duration_seconds"]
                durations[duration] += 1
                stamp = datetime.fromisoformat(market["book_timestamp"])
                start = datetime.fromisoformat(market["window_start"])
                end = datetime.fromisoformat(market["end_date"])
                key = (market["market_slug"], stamp)
                counts["repeated_book_timestamps"] += key in seen
                seen.add(key)
                counts["outside_window"] += not (start <= observed < end)
                counts["one_sided"] += not market["two_sided"]
                counts["missing_price_to_beat"] += market.get("price_to_beat") is None
                age = (completed - stamp).total_seconds()
                counts["book_age_over_30s"] += age > 30
                counts["future_book_timestamp"] += age < 0
                up = market["outcomes"][0]
                bid, ask = up["best_bid"], up["best_ask"]
                counts["invalid_quotes"] += any(x is not None and not 0 < x < 1 for x in (bid, ask)) or (bid is not None and ask is not None and bid >= ask)
        except (ValueError, KeyError, TypeError, OSError, IndexError) as exc:
            counts["invalid_files"] += 1
            print(f"{path.name}: {exc}")
    return {"counts": dict(counts), "observations_by_duration": dict(durations), "unique_market_timestamp_pairs": len(seen)}

if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--input-dir", type=Path, default=Path("snapshots"))
    parser.add_argument("--output", type=Path, default=Path("snapshots/quality-report.json"))
    args = parser.parse_args()
    report = audit(args.input_dir)
    args.output.write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps(report, indent=2))
    if not report["counts"].get("observations") or any(report["counts"].get(k) for k in ("invalid_files", "invalid_quotes", "outside_window", "spot_invalid")):
        raise SystemExit("Snapshot quality audit failed")
