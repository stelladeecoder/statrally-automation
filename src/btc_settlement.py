"""Read official contract payouts; never infer settlement from spot prices."""
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
import json
from pathlib import Path
import time
from btc_public_collector import get_json, utc, DURATIONS

def read_settlement(item):
    seconds, start = item
    slug = f"cpc-btc-updown-{seconds // 60}m-" + utc(start).strftime("%Y-%m-%d-%H%Mz")
    row = {"market_slug": slug, "duration_seconds": seconds,
           "window_start": utc(start).isoformat(),
           "window_end": utc(start + seconds).isoformat(),
           "contract_settlement": None, "winning_outcome": None}
    try:
        data = get_json(f"/markets/{slug}/settlement")
        if data["slug"] != slug:
            raise ValueError("Settlement slug mismatch")
        payout = Decimal(str(data["settlement"]))
        if not payout.is_finite() or not 0 <= payout <= 1:
            raise ValueError("Invalid contract settlement")
        row["contract_settlement"] = str(payout)
        row["status"] = "payout_received"
        # Preserve official payout without assuming the outcome orientation.
        row["raw_response"] = data
        market = get_json(f"/market/slug/{slug}")["market"]
        row["market_metadata"] = {k: market.get(k) for k in ("slug", "status", "closed", "marketSides", "outcomes", "outcomePrices", "assetPriceTerms")}
        print("Settlement verification:", json.dumps(row), flush=True)
    except (OSError, ValueError, TypeError, KeyError, ArithmeticError) as exc:
        row["status"] = "unavailable"
        row["error"] = str(exc)
    row["retrieved_at"] = utc(time.time()).isoformat()
    return row

def main():
    now = int(time.time())
    # Recheck the previous hour of expired windows on each run.
    items = [(s, now - now % s - s * i)
             for s in DURATIONS for i in range(1, 3600 // s + 1)]
    with ThreadPoolExecutor(max_workers=4) as pool:
        rows = list(pool.map(read_settlement, items))
    output = Path("snapshots")
    output.mkdir(exist_ok=True)
    (output / f"settlements_{now}.json").write_text(json.dumps(rows, indent=2) + "\n")
    print("Official payouts received:", sum(r["status"] == "payout_received" for r in rows), "/", len(rows))
    if not any(r["status"] == "payout_received" for r in rows):
        raise SystemExit("No official payouts retrieved")

if __name__ == "__main__":
    main()
