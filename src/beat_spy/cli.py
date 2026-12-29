"""Command-line interface for beat-spy."""

from __future__ import annotations

import argparse
import json
import os
import sys
import webbrowser
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pandas as pd

from beat_spy.dashboard.render import write_dashboard
from beat_spy.market.yahoo import (
    BASE_ETFS,
    fetch_close,
    fetch_fundamentals_csv,
    fetch_ohlc,
    fetch_sp100_tickers,
    market_open,
    merge_price_cache,
    ny_today,
)
from beat_spy.strategies.debate import PERSONAS, score_skill, validate_debate_payload
from beat_spy.strategies.ledger import CAPITAL, FEE, round_trips, simulate_weights, summarize_track
from beat_spy.strategies.rules import run_rule_tracks

DEFAULT_DIR = Path.home() / ".beat-spy"
REPO_URL = os.environ.get("BEAT_SPY_REPO_URL", "https://github.com/benyco-dev/beat-spy")
LIVE_ARENA_URL = os.environ.get(
    "BEAT_SPY_LIVE_URL", "https://benyco-dev.github.io/project-auto-trading-scanner/"
)


def _load_ledger(data_dir: Path) -> dict | None:
    path = data_dir / "ledger.json"
    if not path.exists():
        return None
    return json.loads(path.read_text(encoding="utf-8"))


def _save_ledger(data_dir: Path, ledger: dict) -> Path:
    data_dir.mkdir(parents=True, exist_ok=True)
    path = data_dir / "ledger.json"
    path.write_text(json.dumps(ledger, ensure_ascii=False, indent=2), encoding="utf-8")
    return path


def _build_ai_track(
    data_dir: Path,
    ledger: dict,
    close_df: pd.DataFrame,
    capital: float,
    fee: float,
) -> tuple[dict | None, dict | None, list[dict]]:
    ai_events = ledger.get("ai_events") or []
    if not ai_events:
        return None, None, []

    plan = [(e["date"], e["weights"]) for e in ai_events]
    held = sorted({t for _, w in plan for t in w})
    missing = [t for t in held if t not in close_df.columns]
    if missing:
        extra = fetch_close(missing, pd.Timestamp(plan[0][0]).date() - timedelta(days=10))
        close_df = merge_price_cache(data_dir / "prices_cache.csv", close_df.combine_first(extra), held)

    eq, weights = simulate_weights(plan, close_df, capital=capital, fee=fee)
    closed, live = round_trips(plan, close_df, eq, capital=capital, fee=fee)
    track = summarize_track("ai", eq, weights, closed, live, capital=capital)

    last_month = ai_events[-1]["month"]
    debate_path = data_dir / "debates" / f"{last_month}.json"
    ai_meta = None
    if debate_path.exists():
        rec = json.loads(debate_path.read_text(encoding="utf-8"))
        ai_meta = {
            "month": rec["month"],
            "date": ai_events[-1]["date"],
            "model": rec.get("model", "Claude Code"),
            "count": rec.get("count", len(rec.get("tickers", []))),
            "summary": rec["summary"],
            "picks": rec["picks"],
            "clash": rec["clash"],
            "rebuttals": rec.get("rebuttals", []),
        }
    skills = [e["skill"] for e in ai_events if e.get("skill")]
    return track, ai_meta, skills


def build_report(
    data_dir: Path,
    backtest_years: int = 3,
    demo_mode: bool = False,
    start_override: str | None = None,
) -> dict:
    """Compute both the forward arena (up to 6 tracks) and 3-year rule backtest (5 tracks)."""
    today = ny_today()
    ledger = _load_ledger(data_dir)
    sp100 = fetch_sp100_tickers()

    # Need ~14 months before the earliest start date for 12M momentum & 200-day SMA warm-up.
    bt_target = today - timedelta(days=365 * backtest_years)
    fwd_target = date.fromisoformat(start_override or (ledger["start_date"] if ledger else today.isoformat()))
    earliest = min(bt_target, fwd_target)
    fetch_start = earliest - timedelta(days=440)

    ai_held = sorted({t for e in (ledger or {}).get("ai_events", []) for t in e["weights"]})
    all_tickers = sorted(set(BASE_ETFS) | set(sp100) | set(ai_held))
    print(f"[beat-spy] Fetching market data for {len(all_tickers)} tickers since {fetch_start}...")
    ohlc = fetch_ohlc(all_tickers, start=fetch_start)
    etf_close = ohlc["Close"][[t for t in BASE_ETFS if t in ohlc["Close"].columns]].dropna(how="all").ffill()
    if len(etf_close.columns) < len(BASE_ETFS):
        missing = sorted(set(BASE_ETFS) - set(etf_close.columns))
        raise RuntimeError(f"Failed to download base ETFs: {missing}")

    latest_trading_day = etf_close.index[-1].date().isoformat()
    if ledger is None:
        start_day = start_override or latest_trading_day
        # Snap to an actual trading day on or after start_day (or latest available)
        valid_days = etf_close.index[etf_close.index >= pd.Timestamp(start_day)]
        snapped = valid_days[0].date().isoformat() if not valid_days.empty else latest_trading_day
        ledger = {"version": 1, "capital": CAPITAL, "fee": FEE, "start_date": snapped, "ai_events": []}
        _save_ledger(data_dir, ledger)

    capital = float(ledger.get("capital", CAPITAL))
    fee = float(ledger.get("fee", FEE))
    fwd_start = ledger["start_date"]

    merged_close = merge_price_cache(data_dir / "prices_cache.csv", ohlc["Close"], list(BASE_ETFS) + ai_held)
    univ_tickers = [t for t in sp100 if t in ohlc["Close"].columns]
    univ_ohlc = {k: v[univ_tickers] for k, v in ohlc.items()}

    # 1. Forward arena (SPY benchmark first, then AI 5-investor debate, then remaining rules)
    fwd_tracks, fwd_meta = run_rule_tracks(etf_close, univ_ohlc, start_date=fwd_start, capital=capital, fee=fee)
    ai_track, ai_meta, skills = _build_ai_track(data_dir, ledger, merged_close, capital=capital, fee=fee)
    if ai_track is not None:
        spy_idx = next((i for i, t in enumerate(fwd_tracks) if t["key"] == "spy"), -1)
        fwd_tracks.insert(spy_idx + 1, ai_track)

    # 2. Historical backtest (rules only — AI excluded to prevent look-ahead bias)
    bt_days = etf_close.index[etf_close.index >= pd.Timestamp(bt_target)]
    bt_start = bt_days[0].date().isoformat()
    bt_tracks, bt_meta = run_rule_tracks(etf_close, univ_ohlc, start_date=bt_start, capital=capital, fee=fee)

    return {
        "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
        "capital": capital,
        "commission_pct": round(fee * 100.0, 3),
        "demo_mode": demo_mode,
        "live_arena_url": LIVE_ARENA_URL,
        "repo_url": REPO_URL,
        "forward": {
            "start_date": fwd_start,
            "tracks": fwd_tracks,
            "meta": fwd_meta,
            "ai": ai_meta,
            "skill": skills,
        },
        "backtest": {
            "years": backtest_years,
            "start_date": bt_start,
            "tracks": bt_tracks,
            "meta": bt_meta,
        },
    }


def _print_summary(report: dict) -> None:
    for label, section in (("Forward Arena", report["forward"]), ("3-Year Backtest", report["backtest"])):
        if not section:
            continue
        print(f"\n=== {label} (since {section['start_date']}, ${report['capital']:,.0f} start) ===")
        spy = next((t for t in section["tracks"] if t["key"] == "spy"), None)
        spy_pct = spy["total_pct"] if spy else 0.0
        print(f"{'Track':<16} {'Equity':>11} {'Return':>9} {'vs SPY':>9} {'Max DD':>9} {'Fees':>8}")
        print("-" * 66)
        for t in sorted(section["tracks"], key=lambda x: -(x["total_pct"] or 0.0)):
            diff = (t["total_pct"] or 0.0) - spy_pct
            vs = "  (base)" if t["key"] == "spy" else f"{diff:+8.2f}p"
            print(
                f"{t['key']:<16} ${t['equity']:>10,.2f} {t['total_pct']:>+8.2f}% "
                f"{vs:>9} {t['drawdown']:>8.2f}% ${t['fees']:>7.2f}"
            )


def cmd_run(args: argparse.Namespace) -> int:
    data_dir: Path = args.dir
    out_dir: Path = args.out or data_dir
    if args.only_market_open and not args.force and not market_open(ny_today()):
        print("[beat-spy] US market is closed today; skipping update.")
        return 0
    report = build_report(
        data_dir=data_dir,
        backtest_years=args.years,
        demo_mode=args.demo,
        start_override=args.start,
    )
    html_path, _ = write_dashboard(report, out_dir, filename=args.filename)
    _print_summary(report)
    print(f"\n[beat-spy] Dashboard written to: {html_path}")
    if not args.no_open:
        webbrowser.open(html_path.resolve().as_uri())
    return 0


def cmd_prepare_debate(args: argparse.Namespace) -> int:
    data_dir: Path = args.dir
    data_dir.mkdir(parents=True, exist_ok=True)
    today = ny_today()
    sp100 = fetch_sp100_tickers()
    print(f"[beat-spy] Fetching S&P 100 prices & fundamentals for {len(sp100)} tickers...")
    close_df = fetch_close(sp100, start=today - timedelta(days=400))
    tickers = [t for t in sp100 if t in close_df.columns]
    as_of = close_df.index[-1].date().isoformat()
    csv_table = fetch_fundamentals_csv(tickers, close_df)
    payload = {
        "month": as_of[:7],
        "as_of": as_of,
        "tickers": tickers,
        "personas": PERSONAS,
        "fundamentals_csv": csv_table,
    }
    out_path = args.out or (data_dir / "pending_debate.json")
    out_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"[beat-spy] Wrote {len(tickers)} tickers & fundamentals to {out_path}")
    return 0


def cmd_save_debate(args: argparse.Namespace) -> int:
    data_dir: Path = args.dir
    raw = json.loads(Path(args.input).read_text(encoding="utf-8"))
    pending_path = data_dir / "pending_debate.json"
    if pending_path.exists():
        valid_tickers = json.loads(pending_path.read_text(encoding="utf-8"))["tickers"]
    else:
        valid_tickers = fetch_sp100_tickers()

    rec = validate_debate_payload(raw, valid_tickers)
    debates_dir = data_dir / "debates"
    debates_dir.mkdir(parents=True, exist_ok=True)
    debate_file = debates_dir / f"{rec['month']}.json"
    debate_file.write_text(json.dumps(rec, ensure_ascii=False, indent=2), encoding="utf-8")

    ledger = _load_ledger(data_dir)
    if ledger is None:
        ledger = {"version": 1, "capital": CAPITAL, "fee": FEE, "start_date": rec["as_of"], "ai_events": []}

    # Compute prior month's Spearman skill score if a previous debate exists
    skill_entry = None
    prev_events = [e for e in ledger["ai_events"] if e["month"] != rec["month"]]
    if prev_events:
        prev = prev_events[-1]
        prev_file = debates_dir / f"{prev['month']}.json"
        if prev_file.exists():
            prev_scores = json.loads(prev_file.read_text(encoding="utf-8"))["scores"]
            px = fetch_close(list(prev_scores), start=pd.Timestamp(prev["date"]).date() - timedelta(days=5))
            sliced = px.loc[prev["date"]:]
            if len(sliced) >= 2:
                val = score_skill(prev_scores, sliced.iloc[-1] / sliced.iloc[0] - 1.0)
                if val is not None:
                    skill_entry = {"month": prev["month"], "value": val}

    new_event = {"month": rec["month"], "date": rec["as_of"], "weights": rec["weights"]}
    if skill_entry:
        new_event["skill"] = skill_entry
    ledger["ai_events"] = prev_events + [new_event]
    ledger["ai_events"].sort(key=lambda e: e["date"])
    _save_ledger(data_dir, ledger)
    print(f"[beat-spy] Saved validated debate to {debate_file}")
    print(f"[beat-spy] Top {len(rec['picks'])} picks: {', '.join(p['ticker'] for p in rec['picks'])}")

    if not args.skip_render:
        out_dir = args.out or data_dir
        report = build_report(data_dir=data_dir, backtest_years=args.years, demo_mode=args.demo)
        html_path, _ = write_dashboard(report, out_dir, filename=args.filename)
        _print_summary(report)
        print(f"\n[beat-spy] Updated dashboard: {html_path}")
        if not args.no_open:
            webbrowser.open(html_path.resolve().as_uri())
    return 0


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(
        prog="beat-spy",
        description="$10,000 paper-trading arena: SPY Buy & Hold vs 5 strategies + 5 AI investment principles.",
    )
    sub = ap.add_subparsers(dest="cmd")

    def add_common(p: argparse.ArgumentParser) -> None:
        p.add_argument("--dir", type=Path, default=DEFAULT_DIR, help="Ledger & debates directory (default: ~/.beat-spy)")
        p.add_argument("--out", type=Path, default=None, help="Output directory for index.html & data.json")
        p.add_argument("--filename", default="index.html", help="Dashboard HTML filename (default: index.html)")
        p.add_argument("--years", type=int, default=3, help="Backtest lookback years (default: 3)")
        p.add_argument("--demo", action="store_true", help="Display sample snapshot banner on the dashboard")
        p.add_argument("--no-open", action="store_true", help="Do not open the dashboard in a browser")

    p_run = sub.add_parser("run", help="Run/update the arena and open the interactive dashboard")
    add_common(p_run)
    p_run.add_argument("--start", default=None, help="Override forward arena start date (YYYY-MM-DD)")
    p_run.add_argument("--only-market-open", action="store_true", help="Skip if US market is closed today")
    p_run.add_argument("--force", action="store_true", help="Run even on US market holidays")
    p_run.set_defaults(func=cmd_run)

    p_upd = sub.add_parser("update", help="Headless update for GitHub Actions / cron")
    add_common(p_upd)
    p_upd.add_argument("--start", default=None, help="Initial forward start date if no ledger exists")
    p_upd.add_argument("--force", action="store_true", help="Run even on US market holidays")
    p_upd.set_defaults(func=cmd_run, no_open=True, only_market_open=True)

    p_prep = sub.add_parser("prepare-debate", help="Fetch S&P 100 fundamentals CSV for the Claude Code AI 5-investor debate")
    p_prep.add_argument("--dir", type=Path, default=DEFAULT_DIR, help="Ledger & debates directory")
    p_prep.add_argument("--out", type=Path, default=None, help="Path for pending_debate.json")
    p_prep.set_defaults(func=cmd_prepare_debate)

    p_save = sub.add_parser("save-debate", help="Validate and save an AI 5-investor debate JSON, then update dashboard")
    p_save.add_argument("input", type=Path, help="Path to debate_result.json produced by Claude Code")
    add_common(p_save)
    p_save.add_argument("--skip-render", action="store_true", help="Save ledger only without rebuilding dashboard")
    p_save.set_defaults(func=cmd_save_debate)

    return ap


def main(argv: list[str] | None = None) -> int:
    ap = build_parser()
    raw_argv = list(sys.argv[1:] if argv is None else argv)
    if not raw_argv or raw_argv[0].startswith("-"):
        raw_argv = ["run", *raw_argv]
    args = ap.parse_args(raw_argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
