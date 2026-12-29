"""Yahoo Finance market data fetcher, S&P 100 universe, and NYSE holiday calendar."""

from __future__ import annotations

import io
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import pandas as pd
import yfinance as yf
from pandas.tseries.holiday import (
    AbstractHolidayCalendar,
    GoodFriday,
    Holiday,
    USLaborDay,
    USMartinLutherKingJr,
    USMemorialDay,
    USPresidentsDay,
    USThanksgivingDay,
    nearest_workday,
    sunday_to_monday,
)

BASE_ETFS = ("SPY", "QQQ", "EFA", "BIL")

# Fallback S&P 100 list (excluding duplicate share class GOOG) when Wikipedia is unreachable.
FALLBACK_SP100 = (
    "AAPL", "ABBV", "ABT", "ACN", "ADBE", "AIG", "AMD", "AMGN", "AMT", "AMZN",
    "AVGO", "AXP", "BA", "BAC", "BK", "BKNG", "BLK", "BMY", "BRK-B", "C",
    "CAT", "CHTR", "CL", "CMCSA", "COF", "COP", "COST", "CRM", "CSCO", "CVS",
    "CVX", "DE", "DHR", "DIS", "DUK", "EMR", "FDX", "GD", "GE", "GILD",
    "GM", "GOOGL", "GS", "HD", "HON", "IBM", "INTC", "INTU", "ISRG", "JNJ",
    "JPM", "KO", "LIN", "LLY", "LMT", "LOW", "MA", "MCD", "MDLZ", "MDT",
    "MET", "META", "MMM", "MO", "MRK", "MS", "MSFT", "NEE", "NFLX", "NKE",
    "NOW", "NVDA", "ORCL", "PEP", "PFE", "PG", "PLTR", "PM", "PYPL", "QCOM",
    "RTX", "SBUX", "SCHW", "SO", "SPG", "T", "TGT", "TMO", "TMUS", "TSLA",
    "TXN", "UNH", "UNP", "UPS", "USB", "V", "VZ", "WFC", "WMT", "XOM",
)


class _NYSECalendar(AbstractHolidayCalendar):
    rules = [
        Holiday("New Year", month=1, day=1, observance=sunday_to_monday),
        USMartinLutherKingJr,
        USPresidentsDay,
        GoodFriday,
        USMemorialDay,
        Holiday("Juneteenth", month=6, day=19, observance=nearest_workday),
        Holiday("Independence", month=7, day=4, observance=nearest_workday),
        USLaborDay,
        USThanksgivingDay,
        Holiday("Christmas", month=12, day=25, observance=nearest_workday),
    ]


def ny_today() -> date:
    """Return today's date in New York (America/New_York)."""
    return datetime.now(ZoneInfo("America/New_York")).date()


def market_open(day: date) -> bool:
    """Return True if NYSE is scheduled to be open on `day`."""
    ts = pd.Timestamp(day)
    return ts.weekday() < 5 and ts not in _NYSECalendar().holidays(ts, ts)


def fetch_sp100_tickers() -> list[str]:
    """Fetch S&P 100 constituents from Wikipedia with a built-in fallback."""
    url = "https://en.wikipedia.org/wiki/S%26P_100"
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=20) as resp:
            html = resp.read().decode("utf-8")
        table = next(t for t in pd.read_html(io.StringIO(html)) if "Symbol" in t.columns)
        tickers = [str(s).strip().replace(".", "-") for s in table["Symbol"] if pd.notna(s)]
        cleaned = sorted({t for t in tickers if t and t != "GOOG"})
        if len(cleaned) >= 80:
            return cleaned
    except Exception:
        pass
    return list(FALLBACK_SP100)


def _extract_field(raw: pd.DataFrame, field: str, tickers: list[str]) -> pd.DataFrame:
    if raw.empty:
        return pd.DataFrame()
    if isinstance(raw.columns, pd.MultiIndex):
        lvl0 = set(raw.columns.get_level_values(0))
        if field in lvl0:
            df = raw[field].copy()
        else:
            df = raw.xs(field, axis=1, level=-1).copy()
    else:
        if field not in raw.columns:
            return pd.DataFrame()
        df = pd.DataFrame({tickers[0]: raw[field]})
    if isinstance(df, pd.Series):
        df = df.to_frame(name=tickers[0])
    df.index = pd.to_datetime(df.index).tz_localize(None)
    return df.sort_index()


def fetch_ohlc(
    tickers: list[str],
    start: date | str,
    end: date | str | None = None,
) -> dict[str, pd.DataFrame]:
    """Download dividend-adjusted Close, High, Low DataFrames via Yahoo Finance."""
    unique = sorted(set(tickers))
    kwargs: dict = {
        "start": str(start),
        "auto_adjust": True,
        "progress": False,
        "threads": True,
    }
    if end is not None:
        kwargs["end"] = str(end)
    raw = yf.download(unique, **kwargs)
    out = {}
    for field in ("Close", "High", "Low"):
        df = _extract_field(raw, field, unique)
        df = df.dropna(axis=1, how="all")
        out[field] = df
    return out


def fetch_close(
    tickers: list[str],
    start: date | str,
    end: date | str | None = None,
) -> pd.DataFrame:
    """Download dividend-adjusted daily Close prices."""
    return fetch_ohlc(tickers, start=start, end=end)["Close"]


def merge_price_cache(cache_path: Path, close_df: pd.DataFrame, required: list[str]) -> pd.DataFrame:
    """Persist close prices locally so acquired/delisted tickers never break historical replay."""
    old = pd.read_csv(cache_path, index_col=0, parse_dates=True) if cache_path.exists() else pd.DataFrame()
    if not old.empty:
        old.index = pd.to_datetime(old.index).tz_localize(None)
    merged = close_df.copy()
    for t in required:
        if t not in merged.columns:
            if t in old.columns:
                merged[t] = old[t]
            else:
                raise RuntimeError(f"Missing price history for required ticker: {t}")
    if not old.empty:
        # Backfill older dates from cache while keeping freshly adjusted series on overlap
        merged = merged.combine_first(old)
    merged = merged.sort_index().ffill()
    cache_path.parent.mkdir(parents=True, exist_ok=True)
    merged.to_csv(cache_path)
    return merged


def fetch_fundamentals_csv(tickers: list[str], close_df: pd.DataFrame) -> str:
    """Build a fundamentals + price momentum CSV table for AI 5-investor debate.

    For financial-sector companies, net cash and free cash flow are intentionally left blank
    because customer deposits distort balance-sheet cash metrics.
    """
    def one(ticker: str) -> dict:
        try:
            info = yf.Ticker(ticker).info or {}
        except Exception:
            return {}
        cap = info.get("marketCap")
        pct = lambda k: None if info.get(k) is None else info[k] * 100.0
        is_fin = info.get("sector") == "Financial Services"
        net_cash = None if is_fin or info.get("totalDebt") is None else (info.get("totalCash") or 0) - info["totalDebt"]
        fcf = None if is_fin else info.get("freeCashflow")
        return {
            "name": info.get("shortName"),
            "sector": info.get("sector"),
            "mkt_cap_B": cap / 1e9 if cap else None,
            "PE": info.get("trailingPE"),
            "fwd_PE": info.get("forwardPE"),
            "PBR": info.get("priceToBook"),
            "ROE_%": pct("returnOnEquity"),
            "op_margin_%": pct("operatingMargins"),
            "rev_growth_%": pct("revenueGrowth"),
            "earn_growth_%": pct("earningsGrowth"),
            "fcf_yield_%": (fcf / cap * 100.0) if (cap and fcf) else None,
            "net_cash_B": net_cash / 1e9 if net_cash is not None else None,
            "div_yield_%": info.get("dividendYield"),
            "beta": info.get("beta"),
        }

    with ThreadPoolExecutor(max_workers=8) as pool:
        rows = dict(zip(tickers, pool.map(one, tickers)))

    df = pd.DataFrame(rows).T
    if df["mkt_cap_B"].isna().mean() > 0.15:
        raise RuntimeError("Failed to fetch fundamentals for more than 15% of tickers.")

    valid = [t for t in tickers if t in close_df.columns]
    year = close_df[valid].tail(252)
    if len(year) >= 2:
        df["ret_1y_%"] = (year.iloc[-1] / year.iloc[0] - 1.0) * 100.0
        df["from_52w_high_%"] = (year.iloc[-1] / year.max() - 1.0) * 100.0

    text_cols = df[["name", "sector"]]
    num_cols = df.drop(columns=["name", "sector"]).apply(pd.to_numeric, errors="coerce").round(1)
    return pd.concat([text_cols, num_cols], axis=1).to_csv(index_label="ticker")
