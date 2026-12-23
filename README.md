![StatRally | The 15 Minute Edge](./statrally-edge.svg)

# StatRally | The 15 Minute Edge

**Bitcoin forecasting · 15-minute markets · Research in development**

Can a model estimate whether Bitcoin will finish a 15-minute round above or below its opening reference price more accurately than the market does? StatRally will track that question one timestamped forecast at a time.

**Project status**  
The Bitcoin dashboard, model, YouTube broadcast and Discord alerts are planned. There are no verified BTC performance results or live signals here yet.

## What viewers will see

| Dashboard feature | What it will show |
| --- | --- |
| 30-second candles | How BTC moved during the round, with the price to beat and time remaining |
| Forecast cone | A range of possible closing prices that updates as the round progresses |
| UP / DOWN estimates | Model probabilities alongside market quotes, with a timestamp for each |
| Rebound tracker | How often a contract offered at 30¢ can later be sold at 60¢ before expiry, including missed exits |
| Scoreboard | Every recorded forecast, its resolution and aggregate performance by time remaining |

## How the research will work

1. **Record the market.** Save the venue, round, reference feed, settlement rules, timestamps and available bids and asks. Flag stale data and missing quotes.
2. **Test the forecast.** Start with a simple baseline. Train on earlier rounds and evaluate on later ones. Keep all observations from each round together.
3. **Publish the evidence.** Compare probability errors against market estimates at the same time using Brier scores. Show sample sizes and check whether outcomes match the forecast probabilities.
4. **Test the strategy separately.** Include fees, spreads, available depth and losing trades in paper results. A correct direction forecast alone does not establish profitability.

## Planned channels

- **YouTube** will show the dashboard, countdown and forecast history.
- **Discord** will carry timestamped updates, round results and weekly summaries.
- **GitHub** will document the methods, evaluation and release history.

## Earlier work

StatRally has moved from sports predictions to Bitcoin research. The [original sports project overview](./docs/sports-research-archive.md) and code remain available for reference. The sports schedules in this repository are paused. Manual workflows remain available.

*The Edge Is in the Data.*
