"""Read public Polymarket US BTC books. No account, signing or trading calls."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from decimal import Decimal
import json
import os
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
    with urllib.request.build_opener(NoRedirect()).open(req, timeout=6) as response:
        return json.load(response)


def spot_snapshot():
    """Independent Coinbase spot proxy, not the BRTI settlement index."""
    started = time.time()
    req = urllib.request.Request(
        "https://api.exchange.coinbase.com/products/BTC-USD/ticker",
        method="GET", headers={"User-Agent": "BTC-Research-Collector/1.0",
                               "Accept": "application/json"})
    with urllib.request.build_opener(NoRedirect()).open(req, timeout=4) as response:
        ticker = json.load(response)
    received = time.time()
    price, bid, ask = (Decimal(ticker[k]) for k in ("price", "bid", "ask"))
    stamp = datetime.fromisoformat(ticker["time"])
    if not all(x.is_finite() and x > 0 for x in (price, bid, ask)) or bid > ask:
        raise ValueError("Invalid Coinbase ticker")
    return {"source": "Coinbase Exchange BTC-USD", "settlement_index": False,
            "price": float(price), "bid": float(bid), "ask": float(ask),
            "trade_timestamp": stamp.isoformat(),
            "requested_at": utc(started).isoformat(),
            "received_at": utc(received).isoformat(),
            "trade_age_seconds": (utc(received) - stamp).total_seconds()}


def safe_spot():
    try:
        return spot_snapshot(), None
    except (OSError, ValueError, TypeError, KeyError, ArithmeticError) as exc:
        return None, str(exc)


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
        "schema_version": 5, "venue": "Polymarket US", "source": BASE,
        "observed_at": utc(now).isoformat(), "observed_epoch": now,
        "markets": [], "errors": [],
    }

    def read_duration(seconds):
        for attempt in range(2):
            try:
                entry = snapshot(seconds, now)
                if live and int(time.time()) >= now - now % seconds + seconds:
                    raise ValueError("Window ended during collection")
                return entry, None
            except (OSError, ValueError, TypeError, KeyError, ArithmeticError) as exc:
                if not live or attempt == 1 or "Window ended" in str(exc):
                    return None, {"duration_seconds": seconds, "error": str(exc)}
                time.sleep(2 ** attempt)

    with ThreadPoolExecutor(max_workers=3) as pool:
        spot_future = pool.submit(safe_spot)
        for entry, error in pool.map(read_duration, DURATIONS):
            if error:
                record["errors"].append(error)
            else:
                record["markets"].append(entry)
        record["btc_spot"], record["btc_spot_error"] = spot_future.result()
    return record


def metrics(market, previous):
    """Measure displayed liquidity in Up contracts. Down mirrors this same book."""
    up = market["outcomes"][0]
    bid, ask = up["best_bid"], up["best_ask"]
    buy, sell = (sum(Decimal(row["size"]) for row in up[side][:5])
                 for side in ("bids", "asks"))
    midpoint = (bid + ask) / 2 if market["two_sided"] else None
    stamp = datetime.fromisoformat(market["book_timestamp"])
    result = {
        "newer_in_window": None,
        "bid_depth_5": float(buy), "ask_depth_5": float(sell),
        "imbalance_5": round(float((buy - sell) / (buy + sell)), 6) if buy + sell else None,
        "spread_cents": round(100 * (ask - bid), 6) if midpoint is not None else None,
        "up_midpoint": midpoint, "change_cents": None, "elapsed_seconds": None,
    }
    if previous and previous["market_slug"] == market["market_slug"]:
        elapsed = (stamp - datetime.fromisoformat(previous["book_timestamp"])).total_seconds()
        result["newer_in_window"] = elapsed > 0
        last = previous["metrics"]["up_midpoint"]
        if elapsed > 0 and last is not None and midpoint is not None:
            result["change_cents"] = round(100 * (midpoint - last), 6)
            result["elapsed_seconds"] = elapsed
    return result


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--output-dir", type=Path, default=Path("snapshots"))
    parser.add_argument("--samples", type=int, choices=range(1, 13),
                        default=12 if os.getenv("GITHUB_ACTIONS") == "true" else 1)
    parser.add_argument("--interval", type=int, default=15, choices=range(5, 16))
    args = parser.parse_args()
    args.output_dir.mkdir(parents=True, exist_ok=True)
    start = time.monotonic()
    previous = {}
    saved = 0
    complete = 0
    counts = {duration: 0 for duration in DURATIONS}
    for index in range(args.samples):
        wait = start + index * args.interval - time.monotonic()
        if index and wait < -1:
            print("Skipping missed sampling slot", index + 1)
            continue
        time.sleep(max(0, wait))
        data = collect()
        if data["errors"]:
            print("Incomplete US snapshot", data["errors"], flush=True)
            for error in data["errors"]:
                previous.pop(error["duration_seconds"], None)
        if not data["markets"]:
            continue
        if len(data["markets"]) == len(DURATIONS):
            complete += 1
        for market in data["markets"]:
            duration = market["duration_seconds"]
            market["metrics"] = metrics(market, previous.get(duration))
            previous[duration] = market
            counts[duration] += 1
            print(market["market_slug"], market["book_timestamp"], market["metrics"])
        data["completed_at"] = utc(time.time()).isoformat()
        path = args.output_dir / f"btc_us_{data['observed_epoch']}.json"
        path.write_text(json.dumps(data, separators=(",", ":")) + "\n", encoding="utf-8")
        saved += 1
        print(f"Polymarket US saved {path} markets={len(data['markets'])} errors={len(data['errors'])}", flush=True)
    print(f"Complete US snapshot pairs: {complete}/{args.samples}; saved slots: {saved}; market counts: {counts}")
    if not saved:
        raise SystemExit("No US market snapshots available")


if __name__ == "__main__":
    main()
