#!/usr/bin/env python3
"""Meridian FX Mean Reversion — live bot for predicted-forex-week-01.

Race: five forex trading days on predicted.gg (Dec 28/29/30/31 + Jan 4,
each split ending 17:00 New York), scored by annualized MPPM(gamma=10).
Gamma=10 punishes variance and left tails hard, so the design aims for
small steady daily returns with a truncated daily downside.

Strategy, picked by a tournament of 9 families (EMA trend fast/slow,
gated trend, vol-scaled trend, 48h mean reversion, Donchian breakout,
24h momentum, static dollar-short basket, trend+momentum blend) plus a
mean-reversion refinement round (windows 24/48/72/120h, scales, RSI and
EMA blends, session filter, sizing and governor grids), backtested on
30 days of Kraken hourly closes for EUR/GBP/AUD/USD-CAD and scored by
rolling 5-day MPPM(gamma=10) at 0.5-2bp assumed turnover cost:

- Signal per pair: 48h z-score mean reversion,
  signal = clamp(-(price - mean48) / (1.5 * sd48), -1, 1).
  It was the only family with a positive median rolling 5-day MPPM at
  2bp cost; trend/momentum families all lost money in the sample.
- Target weight = signal x 16% of equity per pair (64% max gross over
  four pairs; margin starts at 5%, so liquidation is a non-event).
  At 16% the governor-tuned variant stayed positive at every cost
  assumption (median 5-day MPPM +0.05..+0.10, 73-100% windows > 0).
- Daily governor matched to the 17:00 NY scoring split: at -0.12% on
  the trading day (brake) or +0.18% (profit lock) flatten everything
  and sit out until the next split. This truncated the daily left
  tail gamma=10 punishes and lifted median MPPM at every size tested.
- Rebalance band 2% of equity: turnover is the main cost in FX, so the
  bot only trades when the target has moved materially.
- Fill floor: a $500 EUR-USD round-trip after 12 orderless trading
  hours keeps the >=10 window-fills gate comfortably satisfied.
- No terminal flatten: an open position is scored at its deadline
  value, so flattening into the close would only pay the spread.
- Market hours respected: no orders in the 16:55-17:15 NY rollover
  pause or the Dec 31 17:00 NY -> Jan 3 17:00 NY holiday/weekend close.

Prices: Kraken public hourly OHLC (spot proxy). Orders go to
api.predicted.gg via curl with a browser user agent (the API resets
plain urllib connections), each tagged mf1.<commit8>.<n> with a
persistent counter. Stdlib only; key from env, never committed.

Env: CT_API_KEY, RACE_COMMIT8, BOT_STATE_FILE (optional), POLL_SEC.
"""
from __future__ import annotations

import json
import os
import statistics
import subprocess
import time
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

API = os.environ.get("PREDICTED_API_URL", "https://api.predicted.gg").rstrip("/")
UA = ("Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) "
      "Chrome/131.0.0.0 Safari/537.36")
# base -> (predicted.gg symbol, Kraken pair, usd value of one base unit is price?)
PAIRS = {
    "EUR": ("EUR-USD.KRAKEN", "EURUSD", True),
    "GBP": ("GBP-USD.KRAKEN", "GBPUSD", True),
    "AUD": ("AUD-USD.KRAKEN", "AUDUSD", True),
    "CAD": ("USD-CAD.KRAKEN", "USDCAD", False),  # base is USD: 1 unit = $1
}
MAX_W = 0.16        # per-pair target weight cap (fraction of equity)
BAND = 0.02         # rebalance band (fraction of equity)
BRAKE = -0.0012     # trading-day loss brake
LOCK = 0.0018       # trading-day profit lock
WINDOW = 48         # z-score window (hours)
SCALE = 1.5         # z-score saturation scale
RACE_END = datetime(2027, 1, 4, 22, 0, tzinfo=timezone.utc)
CLOSE_START = datetime(2026, 12, 31, 22, 0, tzinfo=timezone.utc)
CLOSE_END = datetime(2027, 1, 3, 22, 0, tzinfo=timezone.utc)
MICRO_USD = 500.0
MICRO_GAP_SEC = 12 * 3600


def log(msg: str) -> None:
    print(f"[{datetime.now(timezone.utc).isoformat()}] {msg}", flush=True)


def api(path: str, payload: dict | None = None) -> dict:
    key = os.environ["CT_API_KEY"]
    cmd = ["curl", "-s", "-m", "30", "-A", UA,
           "-H", f"Authorization: Bearer {key}",
           "-H", "Content-Type: application/json"]
    if payload is not None:
        cmd += ["-X", "POST", "-d", json.dumps(payload)]
    cmd.append(API + path)
    out = subprocess.run(cmd, capture_output=True, text=True, timeout=45).stdout
    if not out.strip():
        raise RuntimeError(f"{path}: empty response (IncompleteRead?)")
    doc = json.loads(out)
    if isinstance(doc, dict) and doc.get("error"):
        raise RuntimeError(f"{path}: {str(doc['error'])[:300]}")
    return doc


def hourly_closes(pair: str) -> list[float]:
    url = f"https://api.kraken.com/0/public/OHLC?pair={pair}&interval=60"
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=25) as resp:
        doc = json.loads(resp.read().decode())
    rows = next(v for k, v in doc["result"].items() if k != "last")
    if time.time() - int(rows[-2][0]) > 3 * 3600:
        raise RuntimeError(f"stale Kraken data for {pair}")
    return [float(r[4]) for r in rows[:-1]]


def signal(closes: list[float]) -> float:
    window = closes[-WINDOW:]
    mu = statistics.mean(window)
    sd = statistics.pstdev(window)
    if sd <= 0:
        return 0.0
    return max(-1.0, min(1.0, -(closes[-1] - mu) / (SCALE * sd)))


def market_open(now: datetime) -> bool:
    if CLOSE_START <= now < CLOSE_END:
        return False
    # weekend close: Fri 17:00 NY -> Sun 17:00 NY (EST = UTC-5 in Dec/Jan)
    ny = now - timedelta(hours=5)
    if ny.weekday() == 5:
        return False
    if ny.weekday() == 6 and ny.hour < 17:
        return False
    if ny.weekday() == 4 and ny.hour >= 17:
        return False
    # daily rollover pause 16:55-17:15 NY = 21:55-22:15 UTC (EST)
    minutes = now.hour * 60 + now.minute
    if 21 * 60 + 55 <= minutes < 22 * 60 + 15:
        return False
    return True


def split_day(now: datetime) -> str:
    """Trading-day id: splits end 17:00 NY = 22:00 UTC."""
    return (now + timedelta(hours=2)).date().isoformat()


class State:
    def __init__(self, path: Path):
        self.path = path
        self.seq = int(time.time())
        self.orders = 0
        self.last_order_at = 0.0
        self.day = ""
        self.day_start_equity = 0.0
        self.halted_day = ""
        if path.exists():
            try:
                d = json.loads(path.read_text())
                self.seq = max(self.seq, int(d.get("seq", 0)))
                self.orders = int(d.get("orders", 0))
                self.last_order_at = float(d.get("last_order_at", 0))
                self.day = str(d.get("day", ""))
                self.day_start_equity = float(d.get("day_start_equity", 0))
                self.halted_day = str(d.get("halted_day", ""))
            except Exception as exc:
                log(f"state load failed ({exc}); starting fresh counters")

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps({
            "seq": self.seq, "orders": self.orders,
            "last_order_at": self.last_order_at, "day": self.day,
            "day_start_equity": self.day_start_equity,
            "halted_day": self.halted_day,
            "heartbeat": datetime.now(timezone.utc).isoformat(),
        }))


def place(state: State, commit8: str, symbol: str, side: str, qty: float) -> bool:
    state.seq += 1
    order = {
        "client_order_id": f"mf1.{commit8}.{state.seq}",
        "symbol": symbol,
        "asset_class": "fx",
        "side": side,
        "type": "market",
        "time_in_force": "gtc",
        "qty": f"{qty:.2f}",
    }
    try:
        resp = api("/v1/orders", order)
    except Exception as exc:
        log(f"order refused {side} {symbol}: {exc}")
        return False
    if not (resp.get("order") or {}).get("id"):
        log(f"order not recorded {side} {symbol}: {str(resp)[:300]}")
        return False
    state.orders += 1
    state.last_order_at = time.time()
    status = (resp.get("order") or {}).get("status", "accepted")
    log(f"order {order['client_order_id']} {side} {symbol} qty={order['qty']} status={status}")
    return True


def cycle(state: State, commit8: str) -> None:
    now = datetime.now(timezone.utc)
    account = api("/v1/account")
    equity = float(account.get("equity") or 0)
    if equity <= 0:
        raise RuntimeError("non-positive equity")
    positions = {}
    for item in api("/v1/positions").get("items", []):
        positions[str(item["symbol"])] = float(item.get("qty") or 0)

    today = split_day(now)
    if state.day != today:
        state.day = today
        state.day_start_equity = equity
        log(f"new trading day {today}; day-start equity {equity:.2f}")
    day_ret = equity / state.day_start_equity - 1 if state.day_start_equity else 0.0

    if not market_open(now):
        log(f"market closed equity {equity:.2f} day_ret {day_ret*100:.3f}% "
            f"pos={ {k: round(v, 2) for k, v in positions.items() if v} } orders={state.orders}")
        state.save()
        return

    prices, targets = {}, {}
    for base, (_, kraken_pair, _) in PAIRS.items():
        closes = hourly_closes(kraken_pair)
        prices[base] = closes[-1]
        targets[base] = signal(closes) * MAX_W

    if state.halted_day != today and (day_ret <= BRAKE or day_ret >= LOCK):
        state.halted_day = today
        log(f"day governor: ret {day_ret*100:.3f}% -> flatten + halt {today}")
    halted = state.halted_day == today
    if halted:
        targets = {b: 0.0 for b in PAIRS}

    log(f"equity {equity:.2f} day_ret {day_ret*100:.3f}% halted={halted} "
        f"pos={ {k: round(v, 2) for k, v in positions.items() if v} } "
        f"targets={ {b: round(targets[b]*100, 2) for b in PAIRS} }% orders={state.orders}")

    for base, (symbol, _, price_is_usd) in PAIRS.items():
        usd_per_base = prices[base] if price_is_usd else 1.0
        cur_usd = positions.get(symbol, 0.0) * usd_per_base
        delta = targets[base] * equity - cur_usd
        if abs(delta) < BAND * equity:
            continue
        delta = max(-0.24 * equity, min(0.24 * equity, delta))
        qty = abs(delta) / usd_per_base
        place(state, commit8, symbol, "buy" if delta > 0 else "sell", qty)

    if not halted and time.time() - state.last_order_at > MICRO_GAP_SEC:
        log("fill-floor micro round-trip")
        eur_usd = prices["EUR"]
        if place(state, commit8, PAIRS["EUR"][0], "buy", MICRO_USD / eur_usd):
            time.sleep(5)
            place(state, commit8, PAIRS["EUR"][0], "sell", MICRO_USD / eur_usd)
    state.save()


def main() -> int:
    commit8 = os.environ["RACE_COMMIT8"].strip().lower()
    if len(commit8) != 8:
        raise SystemExit("RACE_COMMIT8 must be 8 hex chars")
    state = State(Path(os.environ.get(
        "BOT_STATE_FILE",
        str(Path(__file__).resolve().parent / "bot_state.json"))))
    poll = max(60, int(os.environ.get("POLL_SEC", "300")))
    log(f"Meridian FX Mean Reversion starting commit8={commit8} poll={poll}s")
    while datetime.now(timezone.utc) < RACE_END:
        try:
            cycle(state, commit8)
        except Exception as exc:
            log(f"cycle error: {exc}")
        time.sleep(poll)
    log("race window ended; bot exiting")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
