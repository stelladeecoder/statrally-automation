"""Read public Polymarket US BTC books. No account, signing or trading calls."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from decimal import Decimal
import json
from pathlib import Path
import time
import urllib.request

BASE = "https://gateway.polymarket.us/v1"
DURATIONS = (300, 900)


def utc(epoch):
    return datetime.fromtimestamp(epoch, timezone.utc)


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise ValueError("Unexpected redirect from US market API")


def get_json(path):
    req = urllib.request.Request(BASE + path, method="GET", headers={
        "User-Agent": "BTC-Research-Collector/1.0", "Accept": "application/json"
    })
    with urllib.request.build_opener(NoRedirect()).open(req, timeout=12) as response:
        return json.load(response)


def levels(rows, complement=False, reverse=False):
    result = []
    for row in rows or []:
        px, qty = Decimal(row["px"]["value"]), Decimal(row["qty"])
        if row["px"]["currency"] != "USD" or not 0 < px < 1 or qty <= 0:
            raise ValueError("Invalid USD book level")
        result.append({"price": str(1 - px if complement else px), "size": str(qty)})
    return sorted(result, key=lambda level: Decimal(level["price"]), reverse=reverse)


def snapshot(seconds, now):
    start = now - now % seconds
    slug = f"cpc-btc-updown-{seconds // 60}m-" + utc(start).strftime("%Y-%m-%d-%H%Mz")
    market = get_json(f"/market/slug/{slug}")["market"]
    terms = market["assetPriceTerms"]
    if (market["slug"] != slug or market["closed"] or not market["active"]
            or terms["indexSymbol"] != "BRTI" or terms["asset"]["symbol"] != "btc"
            or terms["horizon"] != f"{seconds // 60}m"
            or datetime.fromisoformat(terms["windowStart"]) != utc(start)
            or datetime.fromisoformat(terms["windowEnd"]) != utc(start + seconds)):
        raise ValueError(f"Inactive or mismatched US BTC market for {slug}")
    book = get_json(f"/markets/{slug}/book")["marketData"]
    if book["marketSlug"] != slug or book["state"] != "MARKET_STATE_OPEN":
        raise ValueError(f"No matching open book for {slug}")
    bids, offers = book.get("bids") or [], book.get("offers") or []
    if not bids and not offers:
        raise ValueError(f"Empty order book for {slug}")
    if bids and offers and max(Decimal(x["px"]["value"]) for x in bids) >= min(
            Decimal(x["px"]["value"]) for x in offers):
        raise ValueError(f"Locked or crossed book for {slug}")

    # US binary markets have one book. The opposite bid is one minus the ask.
    outcomes = []
    for name, inverse in (("Up", False), ("Down", True)):
        buys = levels(offers if inverse else bids, inverse, reverse=True)
        sells = levels(bids if inverse else offers, inverse)
        outcomes.append({
            "name": name, "derived": inverse,
            "best_bid": float(buys[0]["price"]) if buys else None,
            "best_ask": float(sells[0]["price"]) if sells else None,
            "bids": buys, "asks": sells, "book_timestamp": book["transactTime"],
        })
    return {
        "duration_seconds": seconds, "market_slug": slug, "market_id": market["id"],
        "question": market["question"], "window_start": terms["windowStart"],
        "end_date": terms["windowEnd"], "index": terms["indexSymbol"],
        "price_to_beat": terms.get("priceToBeat"), "stats": book.get("stats"),
        "book_timestamp": book["transactTime"], "two_sided": bool(bids and offers),
        "outcomes": outcomes,
    }


def collect(now=None):
    live = now is None
    now = int(time.time()) if live else int(now)
    record = {
        "schema_version": 2, "venue": "Polymarket US", "source": BASE,
        "observed_at": utc(now).isoformat(), "observed_epoch": now,
        "markets": [], "errors": [],
    }

    def read_duration(seconds):
        for attempt in range(3):
            try:
                entry = snapshot(seconds, now)
                if live and int(time.time()) >= now - now % seconds + seconds:
                    raise ValueError("Window ended during collection")
                return entry, None
            except (OSError, ValueError, TypeError, KeyError, ArithmeticError) as exc:
                if not live or attempt == 2:
                    return None, {"duration_seconds": seconds, "error": str(exc)}
                time.sleep(2 ** attempt)

    with ThreadPoolExecutor(max_workers=2) as pool:
        for entry, error in pool.map(read_duration, DURATIONS):
            if error:
                record["errors"].append(error)
            else:
                record["markets"].append(entry)
    return record


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--output-dir", type=Path, default=Path("snapshots"))
    args = parser.parse_args()
    data = collect()
    if data["errors"] and any("Window ended" in err["error"] for err in data["errors"]):
        data = collect()
    if data["errors"] or len(data["markets"]) != len(DURATIONS):
        raise SystemExit("Incomplete US snapshot: " + json.dumps(data["errors"]))
    args.output_dir.mkdir(parents=True, exist_ok=True)
    path = args.output_dir / f"btc_us_{data['observed_epoch']}.json"
    path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    print(f"Polymarket US saved {path} markets={len(data['markets'])} errors=0")
    for market in data["markets"]:
        print(market["market_slug"], market["book_timestamp"],
              "two-sided" if market["two_sided"] else "one-sided")


if __name__ == "__main__":
    main()
