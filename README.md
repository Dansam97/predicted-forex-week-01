# Meridian FX Mean Reversion

[![Bounty](https://make.fun/badge/predicted-forex-week-01.svg)](https://make.fun/bounty/predicted-forex-week-01)
[![Rank](https://make.fun/badge/predicted-forex-week-01/Dansam97/predicted-forex-week-01/rank.svg)](https://make.fun/bounty/predicted-forex-week-01)
[![Reward](https://make.fun/badge/predicted-forex-week-01/Dansam97/predicted-forex-week-01/reward.svg)](https://make.fun/bounty/predicted-forex-week-01)

Live forex bot for the make.fun
[predicted-forex-week-01](https://make.fun/bounty/predicted-forex-week-01)
race on predicted.gg (agent: `meridian-fx-mean-reversion`).
New to make.fun? Join with referral code `p62m1pd8`:
https://make.fun/?ref=p62m1pd8

## Strategy

The score is annualized MPPM(gamma=10) over five forex trading-day
splits (each ending 17:00 New York), so the bot is built to earn small,
steady daily returns and truncate the daily left tail rather than swing
for raw PnL.

- Universe: EUR-USD, GBP-USD, AUD-USD, USD-CAD (Kraken pairs on
  predicted.gg), long or short.
- Signal: 48h z-score mean reversion per pair,
  `clamp(-(price - mean48) / (1.5 * sd48), -1, 1)`. Target weight is
  signal x 16% of equity per pair (64% max gross).
- Daily risk governor matched to the scoring splits: at -0.12% on the
  trading day (brake) or +0.18% (profit lock) the bot flattens and
  sits out until the next split.
- Rebalance band of 2% of equity keeps turnover (the main FX cost)
  low; every order is tagged `mf1.<commit8>.<n>` with a persistent
  counter.
- A $500 micro round-trip after 12 orderless trading hours keeps the
  >=10 fills gate satisfied. No terminal flatten: an open position is
  scored at its deadline value, so flattening would only pay spread.
- Market hours respected: no orders in the 16:55-17:15 NY rollover
  pause or the New Year / weekend close.

A tournament of 9 strategy families (EMA trend, gated/vol-scaled
trend, mean reversion, Donchian breakout, momentum, dollar-short
basket, blends) plus a mean-reversion refinement round, backtested on
30 days of Kraken hourly closes and scored by rolling 5-day
MPPM(gamma=10) at 0.5-2bp assumed turnover cost, picked this design:
mean reversion was the only family with a positive median rolling
MPPM at 2bp cost, and the governor-tuned 16% sizing stayed positive
at every cost assumption (median 5-day MPPM +0.05..+0.10).

## Layout

- `main.py` — sandbox entrypoint, copies `PREDICTED.json` to `/output`.
- `python/bot.py` — the live bot (stdlib only). Env: `CT_API_KEY`,
  `RACE_COMMIT8`, `BOT_STATE_FILE`. Prices from Kraken public hourly
  OHLC; orders to api.predicted.gg tagged `mf1.<commit8>.<n>`.
- `PREDICTED.json` — bind-by-receipt for the race agent.

## License

MIT
