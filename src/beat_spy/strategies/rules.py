"""Pure rule-based strategies compared head-to-head against SPY with $10,000.

Tracks implemented here (all no-I/O pure functions):
  1. spy           — Buy & hold SPY
  2. qqq_10m       — QQQ 10-month SMA (monthly close > 10M average -> QQQ, else BIL)
  3. golden_cross  — SPY 50/200-day moving average crossover (50 > 200 -> SPY, else BIL)
  4. dual_momentum — Monthly 12M top performer among SPY/QQQ/EFA vs BIL (no survivorship bias)
  5. rsi2          — Connors RSI(2) < 5 above 200-day SMA, SMA(10) exit / 2.5x ATR(14) stop / 20d max hold
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from beat_spy.strategies.ledger import CAPITAL, FEE, round_trips, simulate_weights, summarize_track

MOMENTUM_ASSETS = ("SPY", "QQQ", "EFA")
SAFE_ASSET = "BIL"


def _month_first_days(index: pd.DatetimeIndex, start_ts: pd.Timestamp) -> list[pd.Timestamp]:
    sliced = index[index >= start_ts]
    if sliced.empty:
        return []
    firsts = list(sliced.to_series().groupby(sliced.to_period("M")).first())
    if firsts[0] != sliced[0]:
        firsts.insert(0, sliced[0])
    return firsts


# ── 1. SPY Buy & Hold ────────────────────────────────────────────────


def plan_spy(close: pd.DataFrame, start_date: str) -> list[tuple[str, dict[str, float]]]:
    days = close.index[close.index >= pd.Timestamp(start_date)]
    if days.empty:
        raise ValueError(f"No trading day on or after {start_date}")
    return [(days[0].date().isoformat(), {"SPY": 1.0})]


# ── 2. QQQ 10-Month Moving Average ──────────────────────────────────


def eval_qqq_10m(qqq_close: pd.Series, as_of: pd.Timestamp, months: int = 10) -> tuple[bool, float, float]:
    """Check whether completed month-end QQQ close is strictly above its 10-month average."""
    month_start = pd.Timestamp(as_of).replace(day=1)
    done = qqq_close[qqq_close.index < month_start].dropna()
    ends = done.groupby(done.index.to_period("M")).last().tail(months)
    if len(ends) < months:
        raise ValueError(f"Need {months} completed months of QQQ data before {as_of.date()}, got {len(ends)}")
    last_close = float(ends.iloc[-1])
    avg = float(ends.mean())
    return last_close > avg, last_close, avg


def plan_qqq_10m(close: pd.DataFrame, start_date: str) -> tuple[list[tuple[str, dict[str, float]]], dict]:
    firsts = _month_first_days(close.index, pd.Timestamp(start_date))
    events: list[tuple[str, dict[str, float]]] = []
    meta: dict = {}
    last_asset: str | None = None
    for day in firsts:
        above, last_val, avg_val = eval_qqq_10m(close["QQQ"], day)
        asset = "QQQ" if above else SAFE_ASSET
        meta = {
            "above": above,
            "close": round(last_val, 2),
            "average": round(avg_val, 2),
            "holding": asset,
            "as_of": day.date().isoformat(),
        }
        if asset != last_asset:
            events.append((day.date().isoformat(), {asset: 1.0}))
            last_asset = asset
    return events, meta


# ── 3. Golden Cross (SPY 50/200-day SMA) ────────────────────────────


def plan_golden_cross(
    close: pd.DataFrame,
    start_date: str,
    fast: int = 50,
    slow: int = 200,
) -> tuple[list[tuple[str, dict[str, float]]], dict]:
    """Switch SPY / BIL using prior-day 50-day vs 200-day SMA (zero look-ahead)."""
    spy = close["SPY"].dropna()
    sma_fast = spy.rolling(fast).mean()
    sma_slow = spy.rolling(slow).mean()
    # Shift by 1 trading day so day `d` trades only on confirmed close from `d-1`
    signal_above = (sma_fast > sma_slow).shift(1)

    start_ts = pd.Timestamp(start_date)
    active_days = spy.index[spy.index >= start_ts]
    if active_days.empty:
        raise ValueError(f"No SPY trading day on or after {start_date}")

    events: list[tuple[str, dict[str, float]]] = []
    last_asset: str | None = None
    for day in active_days:
        sig = signal_above.loc[day]
        if pd.isna(sig):
            raise ValueError(f"Need at least {slow} trading days before {start_date} for Golden Cross")
        asset = "SPY" if bool(sig) else SAFE_ASSET
        if asset != last_asset:
            events.append((day.date().isoformat(), {asset: 1.0}))
            last_asset = asset

    latest_day = active_days[-1]
    meta = {
        "above": bool(sma_fast.loc[latest_day] > sma_slow.loc[latest_day]),
        "sma50": round(float(sma_fast.loc[latest_day]), 2),
        "sma200": round(float(sma_slow.loc[latest_day]), 2),
        "holding": last_asset or SAFE_ASSET,
        "as_of": latest_day.date().isoformat(),
    }
    return events, meta


# ── 4. Dual Momentum (12-Month ETF Rotation) ────────────────────────


def eval_dual_momentum(close: pd.DataFrame, as_of: pd.Timestamp, months: int = 12) -> tuple[str, dict[str, float], bool]:
    """Compare completed 12-month returns of SPY, QQQ, EFA against BIL."""
    month_start = pd.Timestamp(as_of).replace(day=1)
    needed = list(MOMENTUM_ASSETS) + [SAFE_ASSET]
    done = close[needed].loc[close.index < month_start].dropna(how="all").ffill()
    ends = done.groupby(done.index.to_period("M")).last()
    if len(ends) < months + 1:
        raise ValueError(f"Need {months + 1} completed months before {as_of.date()} for Dual Momentum, got {len(ends)}")

    recent = ends.iloc[-1]
    past = ends.iloc[-(months + 1)]
    rets = {t: float(recent[t] / past[t] - 1.0) * 100.0 for t in needed}
    best_risk = max(MOMENTUM_ASSETS, key=lambda t: rets[t])
    above_bil = rets[best_risk] > rets[SAFE_ASSET]
    winner = best_risk if above_bil else SAFE_ASSET
    return winner, {k: round(v, 2) for k, v in rets.items()}, above_bil


def plan_dual_momentum(close: pd.DataFrame, start_date: str) -> tuple[list[tuple[str, dict[str, float]]], dict]:
    firsts = _month_first_days(close.index, pd.Timestamp(start_date))
    events: list[tuple[str, dict[str, float]]] = []
    meta: dict = {}
    last_asset: str | None = None
    for day in firsts:
        winner, rets, above_bil = eval_dual_momentum(close, day)
        meta = {
            "holding": winner,
            "above_bil": above_bil,
            "returns_12m": rets,
            "as_of": day.date().isoformat(),
        }
        if winner != last_asset:
            events.append((day.date().isoformat(), {winner: 1.0}))
            last_asset = winner
    return events, meta


# ── 5. RSI(2) Mean Reversion + 200SMA + ATR(14) Stop ────────────────


def _compute_rsi(close: pd.DataFrame, period: int = 2) -> pd.DataFrame:
    delta = close.diff()
    gain = delta.clip(lower=0.0)
    loss = -delta.clip(upper=0.0)
    avg_gain = gain.ewm(alpha=1.0 / period, adjust=False).mean()
    avg_loss = loss.ewm(alpha=1.0 / period, adjust=False).mean()
    rs = avg_gain / avg_loss.replace(0.0, np.nan)
    return (100.0 - 100.0 / (1.0 + rs)).fillna(50.0)


def _compute_atr(high: pd.DataFrame, low: pd.DataFrame, close: pd.DataFrame, period: int = 14) -> pd.DataFrame:
    prev = close.shift(1)
    tr1 = high - low
    tr2 = (high - prev).abs()
    tr3 = (low - prev).abs()
    tr = np.maximum(np.maximum(tr1, tr2), tr3)
    return tr.ewm(alpha=1.0 / period, adjust=False).mean()


def simulate_rsi2(
    close: pd.DataFrame,
    high: pd.DataFrame,
    low: pd.DataFrame,
    start_date: str,
    capital: float = CAPITAL,
    fee: float = FEE,
    risk_pct: float = 1.0,
    max_orders_per_day: int = 5,
    max_position_pct: float = 25.0,
    rsi_threshold: float = 5.0,
    atr_mult: float = 2.5,
    max_hold_days: int = 20,
) -> dict:
    """Portfolio-level simulation of Connors RSI(2) + 200SMA + 2.5x ATR stop on universe OHLC."""
    tickers = sorted(c for c in close.columns if c in high.columns and c in low.columns)
    c_df = close[tickers].sort_index().ffill()
    h_df = high[tickers].reindex(c_df.index).ffill()
    l_df = low[tickers].reindex(c_df.index).ffill()

    sma200 = c_df.rolling(200).mean()
    sma10 = c_df.rolling(10).mean()
    rsi2 = _compute_rsi(c_df, period=2)
    atr14 = _compute_atr(h_df, l_df, c_df, period=14)

    # Confirm signals on day d-1 close, execute on day d close (conservative, zero look-ahead)
    entry_cond = (c_df > sma200) & (rsi2 < rsi_threshold) & atr14.notna() & sma200.notna()

    start_ts = pd.Timestamp(start_date)
    days = c_df.index[c_df.index >= start_ts]
    if days.empty:
        raise ValueError(f"No trading days on or after {start_date} for RSI(2)")

    cash = capital
    open_pos: dict[str, dict] = {}
    closed: list[dict] = []
    curve_map: dict[pd.Timestamp, float] = {}
    total_fees = 0.0

    for day in days:
        day_iso = day.date().isoformat()
        px_c = c_df.loc[day]
        px_l = l_df.loc[day]
        s10 = sma10.loc[day]

        # 1) Exits first (free up cash)
        to_close: list[tuple[str, float, str]] = []
        for t, pos in open_pos.items():
            pos["hold_days"] += 1
            cur_c = float(px_c[t])
            cur_l = float(px_l[t])
            if np.isnan(cur_c):
                continue
            if not np.isnan(cur_l) and cur_l <= pos["stop"]:
                to_close.append((t, min(pos["stop"], cur_c), "stop"))
            elif not np.isnan(s10[t]) and cur_c > float(s10[t]):
                to_close.append((t, cur_c, "target_sma"))
            elif pos["hold_days"] >= max_hold_days:
                to_close.append((t, cur_c, "time"))

        for t, exit_px, reason in to_close:
            pos = open_pos.pop(t)
            proceeds = pos["qty"] * exit_px
            sell_fee = proceeds * fee
            cash += proceeds - sell_fee
            total_fees += sell_fee
            trade_fee = pos["buy_fee"] + sell_fee
            gross_pnl = (exit_px - pos["entry"]) * pos["qty"]
            net_pnl = gross_pnl - trade_fee
            cost = pos["qty"] * pos["entry"]
            closed.append(
                {
                    "ticker": t,
                    "qty": pos["qty"],
                    "entry": round(pos["entry"], 2),
                    "exit": round(exit_px, 2),
                    "entry_date": pos["entry_date"],
                    "exit_date": day_iso,
                    "reason": reason,
                    "pnl": round(net_pnl, 2),
                    "fee": round(trade_fee, 2),
                    "pct": round(net_pnl / cost * 100.0, 2) if cost > 0 else 0.0,
                }
            )

        # 2) New entries from today's signals (rank by tightest stop width)
        sig_row = entry_cond.loc[day]
        candidates = [t for t in tickers if bool(sig_row[t]) and t not in open_pos]
        if candidates:
            equity_now = cash + sum(p["qty"] * float(px_c[t]) for t, p in open_pos.items() if not np.isnan(px_c[t]))
            scored = []
            for t in candidates:
                ep = float(px_c[t])
                av = float(atr14.loc[day, t])
                sp = ep - atr_mult * av
                if sp > 0 and ep > sp:
                    scored.append((ep - sp, t, ep, sp))
            scored.sort(key=lambda x: (x[0], x[1]))

            taken = 0
            for stop_width, t, ep, sp in scored:
                if taken >= max_orders_per_day:
                    break
                qty = int((equity_now * (risk_pct / 100.0)) // stop_width)
                cap_qty = int((equity_now * (max_position_pct / 100.0)) // ep)
                qty = min(qty, cap_qty)
                if qty < 1:
                    continue
                cost = qty * ep
                buy_fee = cost * fee
                if cost + buy_fee > cash:
                    continue
                cash -= cost + buy_fee
                total_fees += buy_fee
                open_pos[t] = {
                    "ticker": t,
                    "qty": qty,
                    "entry": ep,
                    "stop": sp,
                    "entry_date": day_iso,
                    "buy_fee": buy_fee,
                    "hold_days": 0,
                }
                taken += 1

        # 3) Mark to market
        equity_eod = cash + sum(p["qty"] * float(px_c[t]) for t, p in open_pos.items() if not np.isnan(px_c[t]))
        curve_map[day] = equity_eod

    eq = pd.Series(curve_map)
    now = float(eq.iloc[-1])
    last_px = c_df.loc[days[-1]]

    live: list[dict] = []
    weights: dict[str, float] = {}
    for t, pos in sorted(open_pos.items(), key=lambda kv: kv[1]["entry_date"], reverse=True):
        cur = float(last_px[t]) if not np.isnan(last_px[t]) else pos["entry"]
        val = pos["qty"] * cur
        cost = pos["qty"] * pos["entry"]
        pnl = val - cost
        weights[t] = val / now if now > 0 else 0.0
        live.append(
            {
                "ticker": t,
                "qty": pos["qty"],
                "entry": round(pos["entry"], 2),
                "now": round(cur, 2),
                "stop": round(pos["stop"], 2),
                "entry_date": pos["entry_date"],
                "pnl": round(pnl, 2),
                "fee": round(pos["buy_fee"], 2),
                "pct": round(pnl / cost * 100.0, 2) if cost > 0 else 0.0,
                "to_stop": round((cur - pos["stop"]) / cur * 100.0, 1) if cur > 0 else None,
            }
        )

    summary = summarize_track("rsi2", eq, weights, closed, live, capital=capital)
    summary["fees"] = round(total_fees, 2)
    return summary


# ── Run all 5 rule tracks together ───────────────────────────────────


def run_rule_tracks(
    etf_close: pd.DataFrame,
    universe_ohlc: dict[str, pd.DataFrame],
    start_date: str,
    capital: float = CAPITAL,
    fee: float = FEE,
) -> tuple[list[dict], dict]:
    """Run all 5 deterministic tracks from the exact same `start_date` with `capital`."""
    meta: dict = {}
    tracks: list[dict] = []

    spy_events = plan_spy(etf_close, start_date)
    spy_eq, spy_w = simulate_weights(spy_events, etf_close, capital=capital, fee=fee)
    spy_closed, spy_live = round_trips(spy_events, etf_close, spy_eq, capital=capital, fee=fee)
    tracks.append(summarize_track("spy", spy_eq, spy_w, spy_closed, spy_live, capital=capital))

    qqq_events, meta["qqq_10m"] = plan_qqq_10m(etf_close, start_date)
    qqq_eq, qqq_w = simulate_weights(qqq_events, etf_close, capital=capital, fee=fee)
    qqq_closed, qqq_live = round_trips(qqq_events, etf_close, qqq_eq, capital=capital, fee=fee)
    tracks.append(summarize_track("qqq_10m", qqq_eq, qqq_w, qqq_closed, qqq_live, capital=capital))

    gc_events, meta["golden_cross"] = plan_golden_cross(etf_close, start_date)
    gc_eq, gc_w = simulate_weights(gc_events, etf_close, capital=capital, fee=fee)
    gc_closed, gc_live = round_trips(gc_events, etf_close, gc_eq, capital=capital, fee=fee)
    tracks.append(summarize_track("golden_cross", gc_eq, gc_w, gc_closed, gc_live, capital=capital))

    mom_events, meta["dual_momentum"] = plan_dual_momentum(etf_close, start_date)
    mom_eq, mom_w = simulate_weights(mom_events, etf_close, capital=capital, fee=fee)
    mom_closed, mom_live = round_trips(mom_events, etf_close, mom_eq, capital=capital, fee=fee)
    tracks.append(summarize_track("dual_momentum", mom_eq, mom_w, mom_closed, mom_live, capital=capital))

    rsi_summary = simulate_rsi2(
        universe_ohlc["Close"],
        universe_ohlc["High"],
        universe_ohlc["Low"],
        start_date=start_date,
        capital=capital,
        fee=fee,
    )
    tracks.append(rsi_summary)

    return tracks, meta
