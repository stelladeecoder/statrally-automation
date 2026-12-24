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
        terms = market["assetPriceTerms"]
        if (market["slug"] != slug or market["status"] != "MARKET_STATUS_RESOLVED"
                or market["closed"] is not True or terms["indexSymbol"] != "BRTI"
                or terms["asset"]["symbol"] != "btc"
                or terms["marketType"] != "ASSET_PRICE_MARKET_TYPE_UP_DOWN"
                or terms["horizon"] != f"{seconds // 60}m"):
            raise ValueError("Unresolved or mismatched market")
        sides = market["marketSides"]
        longs = [s for s in sides if s["long"] is True]
        shorts = [s for s in sides if s["long"] is False]
        if len(sides) != 2 or len(longs) != 1 or len(shorts) != 1:
            raise ValueError("Ambiguous market sides")
        if longs[0]["description"] != "Yes" or shorts[0]["description"] != "No":
            raise ValueError("Unexpected outcome orientation")
        if payout not in (0, 1) or Decimal(longs[0]["price"]) != payout or Decimal(shorts[0]["price"]) != 1-payout:
            raise ValueError("Nonbinary or inconsistent payout")
        threshold, final = terms["priceToBeat"], terms["settlementPrice"]
        if threshold["currency"] != "USD" or final["currency"] != "USD":
            raise ValueError("Unexpected settlement currency")
        a, b = Decimal(threshold["value"]), Decimal(final["value"])
        if not all(x.is_finite() and x > 0 for x in (a,b)) or a == b or (b > a) != (payout == 1):
            raise ValueError("Tie or inconsistent official index prices")
        row["winning_outcome"] = "Up" if payout == 1 else "Down"
        row["target_up"] = int(payout)
        row["status"] = "verified_label"
        print("Verified settlement:", slug, row["winning_outcome"], flush=True)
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
    print("Verified labels:", sum(r["status"] == "verified_label" for r in rows), "/", len(rows))
    if not any(r["status"] == "verified_label" for r in rows):
        raise SystemExit("No verified labels retrieved")

if __name__ == "__main__":
    main()
