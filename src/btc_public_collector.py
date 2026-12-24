"""Read-only public Polymarket BTC order-book snapshot collector.

No credentials, signing, wallet access, or trading endpoints.
Produces a timestamped JSON file for each run.
"""
import argparse
import datetime as dt
import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request

GAMMA = "https://gamma-api.polymarket.com"
CLOB = "https://clob.polymarket.com"
USER_AGENT = "BTC-Research-Collector/0.1"

def get_json(url):
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=18) as response:
        return json.load(response)

def parse_array(value):
    if isinstance(value, list):
        return value
    if isinstance(value, str):
        try:
            parsed = json.loads(value)
            return parsed if isinstance(parsed, list) else []
        except ValueError:
            return []
    return []

def candidate_slugs(seconds, now):
    aligned = now - now % seconds
    # Include the current and immediately previous rounds for boundary checks.
    return [f"btc-updown-{seconds // 60}m-{aligned + offset * seconds}" for offset in (0, -1)]

def collect(now=None):
    now = int(time.time()) if now is None else int(now)
    record = {
        "observed_at": dt.datetime.fromtimestamp(now, dt.timezone.utc).isoformat(),
        "observed_epoch": now,
        "source": "public Gamma and CLOB HTTP GET",
        "markets": [],
        "errors": [],
    }
    for seconds in (300, 900):
        found = False
        for slug in candidate_slugs(seconds, now):
            url = GAMMA + "/events/slug/" + urllib.parse.quote(slug, safe="")
            try:
                event = get_json(url)
                markets = event.get("markets", []) if isinstance(event, dict) else []
                if not markets:
                    continue
                found = True
                for market in markets:
                    outcomes = parse_array(market.get("outcomes"))
                    tokens = parse_array(market.get("clobTokenIds"))
                    entry = {
                        "duration_seconds": seconds,
                        "event_slug": slug,
                        "event_id": event.get("id"),
                        "market_id": market.get("id"),
                        "condition_id": market.get("conditionId"),
                        "question": market.get("question"),
                        "end_date": market.get("endDate"),
                        "outcomes": [],
                    }
                    for outcome, token in zip(outcomes, tokens):
                        book_url = CLOB + "/book?token_id=" + urllib.parse.quote(str(token), safe="")
                        try:
                            book = get_json(book_url)
                            bids = book.get("bids", [])
                            asks = book.get("asks", [])
                            def best(levels, reverse):
                                prices = [float(x["price"]) for x in levels if float(x.get("size", 0)) > 0]
                                return (max(prices) if reverse else min(prices)) if prices else None
                            entry["outcomes"].append({
                                "name": outcome, "token_id": token,
                                "best_bid": best(bids, True),
                                "best_ask": best(asks, False),
                                "bids": bids, "asks": asks,
                                "book_timestamp": book.get("timestamp"),
                                "tick_size": book.get("tick_size"),
                            })
                        except (urllib.error.URLError, ValueError, KeyError, TypeError) as exc:
                            record["errors"].append({"slug": slug, "outcome": outcome, "error": str(exc)})
                    record["markets"].append(entry)
                break
            except urllib.error.HTTPError as exc:
                if exc.code != 404:
                    record["errors"].append({"slug": slug, "error": str(exc)})
            except (urllib.error.URLError, ValueError, TypeError) as exc:
                record["errors"].append({"slug": slug, "error": str(exc)})
        if not found:
            record["errors"].append({"duration_seconds": seconds, "error": "No matching active/recent event found; verify slug conventions."})
    return record

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--output-dir", default="snapshots")
    args = parser.parse_args()
    os.makedirs(args.output_dir, exist_ok=True)
    data = collect()
    filename = "btc_" + str(data["observed_epoch"]) + ".json"
    path = os.path.join(args.output_dir, filename)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2)
    print(f"Saved {path}; markets={len(data['markets'])}; errors={len(data['errors'])}")

if __name__ == "__main__":
    main()
