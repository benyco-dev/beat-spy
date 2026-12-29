"""Pure portfolio ledger simulation using weight-based dividend-adjusted replay."""

from __future__ import annotations

import math

import pandas as pd

CAPITAL = 10_000.0
FEE = 0.001  # 0.1% one-way (0.2% round-trip)


def _clean(val: float | None, digits: int = 2) -> float | None:
    if val is None or (isinstance(val, float) and (math.isnan(val) or math.isinf(val))):
        return None
    return round(float(val), digits)


def simulate_weights(
    events: list[tuple[str, dict[str, float]]],
    adj: pd.DataFrame,
    capital: float = CAPITAL,
    fee: float = FEE,
) -> tuple[pd.Series, dict[str, float]]:
    """Simulate daily equity curve and ending weights from (date, target_weights) events.

    Uses dividend/split-adjusted prices so replays remain accurate across corporate actions.
    """
    if not events:
        raise ValueError("events must not be empty")
    plan = dict(events)
    start_day = min(plan)
    prices = adj.sort_index().ffill().loc[start_day:]
    available_days = {d.date().isoformat() for d in prices.index}
    missing = set(plan) - available_days
    if missing:
        raise ValueError(f"Missing prices for ledger dates: {sorted(missing)}")

    equity = capital
    weights: dict[str, float] = {}
    prev: pd.Series | None = None
    curve: dict[pd.Timestamp, float] = {}

    for day, px in prices.iterrows():
        if prev is not None and weights:
            grown = {t: w * float(px[t]) / float(prev[t]) for t, w in weights.items()}
            total = sum(grown.values()) + (1.0 - sum(weights.values()))
            equity *= total
            weights = {t: g / total for t, g in grown.items()}

        target = plan.get(day.date().isoformat())
        if target is not None:
            traded = sum(abs(target.get(t, 0.0) - weights.get(t, 0.0)) for t in target.keys() | weights.keys())
            equity *= 1.0 - fee * traded
            weights = {t: float(w) for t, w in target.items() if w > 0}

        curve[day] = equity
        prev = px

    return pd.Series(curve), weights


def round_trips(
    events: list[tuple[str, dict[str, float]]],
    adj: pd.DataFrame,
    equity: pd.Series,
    capital: float = CAPITAL,
    fee: float = FEE,
) -> tuple[list[dict], list[dict]]:
    """Split weight-based ledger events into (closed_trades, open_positions)."""
    prices = adj.sort_index().ffill()
    closed: list[dict] = []
    held: dict[str, dict] = {}
    value: dict[str, float] = {}
    total = capital

    days = [pd.Timestamp(d) for d, _ in events] + [equity.index[-1]]
    for (day, target), start, end in zip(events, days, days[1:]):
        for t in dict.fromkeys([*held, *target]):
            pos = held.setdefault(
                t,
                {"ticker": t, "entry_date": day, "pnl": 0.0, "fee": 0.0, "put": 0.0, "days": 0},
            )
            pos["fee"] += fee * abs(target.get(t, 0.0) * total - value.get(t, 0.0))
            if t not in target:
                closed.append({**held.pop(t), "exit_date": day, "reason": "rebalance"})

        put = {t: float(equity.loc[start]) * w for t, w in target.items()}
        value = {t: amt * float(prices.at[end, t] / prices.at[start, t]) for t, amt in put.items()}
        total = float(equity.loc[start]) - sum(put.values()) + sum(value.values())

        span = max((end - start).days, 0)
        for t, pos in held.items():
            pos["pnl"] += value[t] - put[t]
            pos["put"] += put[t] * span
            pos["days"] += span

    live = list(held.values())
    for pos in closed:
        pos["pnl"] -= pos["fee"]

    for pos in closed + live:
        put_days = pos.pop("put")
        held_days = pos.pop("days")
        pos["pct"] = (pos["pnl"] * held_days / put_days * 100.0) if put_days > 0 else 0.0

    return closed, live


def summarize_track(
    key: str,
    equity: pd.Series,
    weights: dict[str, float],
    closed: list[dict],
    live: list[dict],
    capital: float = CAPITAL,
) -> dict:
    """Build a JSON-safe track summary dictionary shared across all 6 tracks."""
    now = float(equity.iloc[-1])
    peaks = equity.cummax().clip(lower=capital)
    dd = float((equity / peaks - 1.0).min()) * 100.0

    def tidy(row: dict) -> dict:
        return {k: _clean(v) if isinstance(v, float) else v for k, v in row.items()}

    closed_clean = [tidy(r) for r in closed]
    live_clean = [{**tidy(r), "value": _clean(weights.get(r["ticker"], 0.0) * now)} for r in live]
    wins = sum(1 for r in closed_clean if (r.get("pnl") or 0.0) > 0)
    win_rate = round(wins / len(closed_clean) * 100.0, 1) if closed_clean else None

    return {
        "key": key,
        "capital": _clean(capital),
        "equity": _clean(now),
        "total_pct": _clean((now / capital - 1.0) * 100.0),
        "drawdown": _clean(dd),
        "realized": _clean(sum(r.get("pnl") or 0.0 for r in closed_clean)),
        "unrealized": _clean(sum(r.get("pnl") or 0.0 for r in live_clean)),
        "fees": _clean(sum(r.get("fee") or 0.0 for r in closed_clean + live_clean)),
        "win_rate": win_rate,
        "trades": len(closed_clean),
        "curve": [{"date": d.date().isoformat(), "equity": _clean(float(v))} for d, v in equity.items()],
        "open": live_clean,
        "closed": closed_clean,
    }
