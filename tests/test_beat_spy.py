"""Offline unit tests for beat-spy (zero network access required)."""

from __future__ import annotations

import json
import tempfile
import unittest
from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd

from beat_spy.dashboard.render import render_html, write_dashboard
from beat_spy.market.yahoo import market_open
from beat_spy.strategies.debate import biggest_clash, check_scores, rank_scores, score_skill, validate_debate_payload
from beat_spy.strategies.ledger import CAPITAL, FEE, round_trips, simulate_weights, summarize_track
from beat_spy.strategies.rules import (
    eval_dual_momentum,
    eval_qqq_10m,
    plan_dual_momentum,
    plan_golden_cross,
    plan_qqq_10m,
    plan_spy,
    run_rule_tracks,
    simulate_rsi2,
)


def _synthetic_etf_prices(days: int = 520) -> pd.DataFrame:
    idx = pd.bdate_range("2024-01-02", periods=days)
    t = np.arange(days, dtype=float)
    spy = 450.0 * np.exp(0.0004 * t + 0.06 * np.sin(t / 45.0))
    qqq = 380.0 * np.exp(0.0005 * t + 0.09 * np.sin(t / 35.0))
    efa = 75.0 * np.exp(0.0002 * t + 0.04 * np.cos(t / 50.0))
    bil = 91.0 * np.exp(0.00015 * t)
    return pd.DataFrame({"SPY": spy, "QQQ": qqq, "EFA": efa, "BIL": bil}, index=idx)


def _synthetic_universe_ohlc(days: int = 520) -> dict[str, pd.DataFrame]:
    idx = pd.bdate_range("2024-01-02", periods=days)
    rng = np.random.default_rng(7)
    close_cols, high_cols, low_cols = {}, {}, {}
    for i in range(12):
        tk = f"STK{i:02d}"
        shocks = rng.normal(0.0005, 0.015, size=days)
        # Inject sharp 2-day pullbacks in uptrends to trigger RSI(2) < 5
        for dip in (240 + i * 5, 320 + i * 4, 410 + i * 3):
            if dip + 2 < days:
                shocks[dip] = -0.045
                shocks[dip + 1] = -0.035
                shocks[dip + 2] = 0.04
        c = 100.0 * np.exp(np.cumsum(shocks))
        close_cols[tk] = c
        high_cols[tk] = c * 1.015
        low_cols[tk] = c * 0.985
    return {
        "Close": pd.DataFrame(close_cols, index=idx),
        "High": pd.DataFrame(high_cols, index=idx),
        "Low": pd.DataFrame(low_cols, index=idx),
    }


class TestLedgerAndRules(unittest.TestCase):
    def test_market_calendar_holidays(self) -> None:
        self.assertFalse(market_open(date(2026, 12, 25)))  # Christmas
        self.assertFalse(market_open(date(2026, 12, 26)))  # Saturday
        self.assertTrue(market_open(date(2026, 12, 28)))   # Monday

    def test_weight_replay_applies_fees_and_tracks_pnl(self) -> None:
        idx = pd.bdate_range("2026-01-02", periods=5)
        adj = pd.DataFrame({"SPY": [100.0, 110.0, 110.0, 110.0, 121.0], "BIL": [100.0] * 5}, index=idx)
        events = [
            (idx[0].date().isoformat(), {"SPY": 1.0}),
            (idx[2].date().isoformat(), {"BIL": 1.0}),
        ]
        eq, weights = simulate_weights(events, adj, capital=10_000.0, fee=0.001)
        # Day 0: buy SPY -> 10000 * (1 - 0.001) = 9990
        # Day 1-2: +10% -> 10989; switch SPY->BIL (traded=2.0) -> 10989 * (1 - 0.002) = 10967.022
        self.assertAlmostEqual(float(eq.iloc[0]), 9990.0, places=2)
        self.assertAlmostEqual(float(eq.iloc[-1]), 10989.0 * 0.998, places=2)
        self.assertEqual(weights, {"BIL": 1.0})

        closed, live = round_trips(events, adj, eq, capital=10_000.0, fee=0.001)
        self.assertEqual(len(closed), 1)
        self.assertEqual(closed[0]["ticker"], "SPY")
        self.assertEqual(len(live), 1)
        self.assertEqual(live[0]["ticker"], "BIL")
        summary = summarize_track("spy", eq, weights, closed, live)
        self.assertEqual(summary["key"], "spy")
        self.assertGreater(summary["total_pct"], 9.0)

    def test_qqq_10m_ignores_current_incomplete_month(self) -> None:
        idx = pd.bdate_range("2025-01-02", "2026-02-20")
        s = pd.Series(np.linspace(100.0, 200.0, len(idx)), index=idx)
        # Crash mid-February should NOT affect Feb evaluation (uses completed months through Jan)
        s.loc["2026-02-01":] = 50.0
        above, last_val, avg_val = eval_qqq_10m(s, pd.Timestamp("2026-02-15"))
        self.assertTrue(above)
        self.assertGreater(last_val, avg_val)

    def test_golden_cross_has_zero_lookahead(self) -> None:
        etf = _synthetic_etf_prices(520)
        start = etf.index[260].date().isoformat()
        events, meta = plan_golden_cross(etf, start)
        self.assertTrue(events)
        self.assertEqual(events[0][0], start)
        self.assertIn(meta["holding"], ("SPY", "BIL"))

    def test_dual_momentum_selects_top_etf_or_bil(self) -> None:
        etf = _synthetic_etf_prices(520)
        as_of = etf.index[360]
        winner, rets, above_bil = eval_dual_momentum(etf, as_of)
        self.assertIn(winner, ("SPY", "QQQ", "EFA", "BIL"))
        self.assertEqual(set(rets.keys()), {"SPY", "QQQ", "EFA", "BIL"})
        if above_bil:
            self.assertNotEqual(winner, "BIL")

    def test_all_five_rule_tracks_run_together(self) -> None:
        etf = _synthetic_etf_prices(520)
        univ = _synthetic_universe_ohlc(520)
        start = etf.index[320].date().isoformat()
        tracks, meta = run_rule_tracks(etf, univ, start_date=start, capital=CAPITAL, fee=FEE)
        keys = [t["key"] for t in tracks]
        self.assertEqual(keys, ["spy", "qqq_10m", "golden_cross", "dual_momentum", "rsi2"])
        for t in tracks:
            self.assertEqual(t["capital"], 10_000.0)
            self.assertGreater(len(t["curve"]), 100)
            self.assertLessEqual(t["drawdown"], 0.0)
        self.assertIn("qqq_10m", meta)
        self.assertIn("golden_cross", meta)
        self.assertIn("dual_momentum", meta)

    def test_rsi2_executes_trades_and_respects_cash(self) -> None:
        univ = _synthetic_universe_ohlc(460)
        start = univ["Close"].index[220].date().isoformat()
        res = simulate_rsi2(univ["Close"], univ["High"], univ["Low"], start_date=start)
        self.assertEqual(res["key"], "rsi2")
        self.assertGreater(res["trades"] + len(res["open"]), 0)
        self.assertGreater(res["equity"], 0.0)


class TestDebateAndDashboard(unittest.TestCase):
    def test_debate_validation_drops_hallucinated_and_ranks(self) -> None:
        tickers = [f"T{i:02d}" for i in range(20)]
        finals = {}
        for idx, p in enumerate(("버핏", "Lynch", "burry", "Marks", "드러켄밀러")):
            scores = {t: (30 + (i * 3 + idx * 7) % 65) for i, t in enumerate(tickers)}
            scores["FAKE_TICKER"] = 100
            finals[p] = scores
        # Force biggest clash on T00
        finals["버핏"]["T00"] = 95
        finals["burry"]["T00"] = 10

        payload = {
            "month": "2026-12",
            "as_of": "2026-12-28",
            "model": "Claude Code",
            "final_scores": finals,
            "rebuttals": [{"from": "버리", "to": "Buffett", "ticker": "T00", "text": {"ko": "고평가", "en": "Expensive"}}],
            "summary": {
                "overview": {"ko": "요약", "en": "Summary"},
                "picks": {"T00": {"ko": "근거", "en": "Reason"}},
                "bull_why": {"ko": "높은 ROE", "en": "High ROE"},
                "bear_why": {"ko": "높은 PER", "en": "Rich PE"},
            },
        }
        rec = validate_debate_payload(payload, tickers)
        self.assertEqual(len(rec["picks"]), 10)
        self.assertNotIn("FAKE_TICKER", rec["scores"])
        self.assertEqual(rec["clash"]["ticker"], "T00")
        self.assertEqual(rec["clash"]["bull"], "buffett")
        self.assertEqual(rec["clash"]["bear"], "burry")
        self.assertAlmostEqual(sum(rec["weights"].values()), 1.0, places=4)

        # Skill correlation sanity
        rets = pd.Series({t: rec["scores"][t] / 1000.0 for t in tickers})
        self.assertEqual(score_skill(rec["scores"], rets), 1.0)

    def test_check_scores_rejects_low_coverage_or_flat_scores(self) -> None:
        tickers = [f"T{i}" for i in range(20)]
        with self.assertRaises(ValueError):
            check_scores({"T0": 80, "T1": 20}, tickers)
        with self.assertRaises(ValueError):
            check_scores({t: 50 for t in tickers}, tickers)

    def test_dashboard_escapes_script_injection(self) -> None:
        report = {
            "generated_at": "2026-12-29 05:00 UTC",
            "capital": 10000.0,
            "commission_pct": 0.1,
            "demo_mode": True,
            "live_arena_url": "https://example.com/live",
            "repo_url": "https://example.com/repo",
            "forward": {
                "start_date": "2026-12-28",
                "tracks": [],
                "meta": {},
                "ai": {"summary": {"ko": "</script><img src=x onerror=alert(1)>", "en": "ok"}},
                "skill": [],
            },
            "backtest": None,
        }
        html = render_html(report)
        self.assertNotIn("</script><img", html)
        self.assertIn("\\u003c/script\\u003e", html)
        self.assertIn('const TRACK_ORDER = ["spy", "ai"', html)
        self.assertIn('DATA.forward?.tracks?.length ? "forward" : "backtest"', html)

        with tempfile.TemporaryDirectory() as tmp:
            html_path, json_path = write_dashboard(report, Path(tmp))
            self.assertTrue(html_path.exists())
            self.assertTrue(json_path.exists())
            self.assertEqual(json.loads(json_path.read_text("utf-8"))["capital"], 10000.0)


if __name__ == "__main__":
    unittest.main()
