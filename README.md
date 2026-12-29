# beat-spy

<p>
  <strong><a href="README.ko.md">🇰🇷 한국어 안내 (README.ko.md)</a></strong> ·
  <a href="https://benyco-dev.github.io/beat-spy/">Sample 6-Track Dashboard</a> ·
  <a href="https://benyco-dev.github.io/project-auto-trading-scanner/">Live Daily Arena</a>
</p>

**Can famous trading strategies — or 5 AI investment principles — actually beat buying and holding SPY?**

`beat-spy` starts **6 tracks** with the exact same **$10,000**, applies the exact same **0.1% one-way fee (0.2% round-trip)** and dividend-adjusted prices, and renders an interactive bilingual (`EN` / `KO`) dashboard.

- **Zero API keys required** — rule-based tracks run free via Yahoo Finance; the 5-AI-principle debate runs directly inside your existing **Claude Code** subscription.
- **Free daily auto-update on GitHub** — fork the repo, enable one variable and GitHub Pages, and GitHub Actions updates your personal dashboard every US market day even while your computer is off.
- **Honest comparison** — the 5-AI track is intentionally excluded from historical backtests (no look-ahead bias) and is tracked strictly forward from the day you debate.

> **Disclaimer:** Paper trading and educational analysis only — **not financial advice**. No real orders are ever placed. The 5 AI analysts apply publicly known investment principles only and do not represent real individuals.

---

## The 6 Tracks ($10,000 Start Each)

| Track | Rule | Rebalance | Backtest | Forward |
|---|---|---|:---:|:---:|
| **SPY Buy & Hold** | Buy SPY on day 1 and hold (benchmark) | Never | ✅ | ✅ |
| **AI 5-Investor Debate** | 5 principles (Buffett, Lynch, Burry, Marks, Druckenmiller) score S&P 100 fundamentals in 2 rounds (scoring + rebuttals); code selects top 10 equal-weight | Monthly | ❌ *(no look-ahead)* | ✅ |
| **QQQ 10M SMA** | Hold QQQ if prior month-end close > 10-month average, else T-bills (`BIL`) | Monthly | ✅ | ✅ |
| **RSI(2)** | S&P 100 close > 200-day SMA & RSI(2) < 5; exit SMA(10) / 2.5×ATR(14) stop / 20 trading days (1% risk per trade, max 5/day) | Daily | ✅ | ✅ |
| **Golden Cross** | Hold SPY when prior-day 50-day SMA > 200-day SMA, else `BIL` | On cross | ✅ | ✅ |
| **Dual Momentum** | Monthly 12-month top performer among `SPY`, `QQQ`, `EFA` if > `BIL`, else `BIL` (ETF-based, zero survivorship bias) | Monthly | ✅ | ✅ |

---

## Quick Start

### 1. Free Daily Auto-Updating Personal Dashboard (Recommended — Fork)

Run your own live 6-track arena for **$0** with your PC turned off:

1. **Fork** this repository on GitHub.
2. Go to **Settings → Secrets and variables → Actions → Variables** and add:
   - `ENABLE_DAILY_UPDATE` = `true`
3. Go to **Actions → Daily Arena Update (GitHub Pages) → Run workflow** once to initialize your `gh-pages` branch.
4. Go to **Settings → Pages → Source: Deploy from a branch → `gh-pages` / `/ (root)`**.
5. Your personal dashboard now updates automatically every weekday after US market close at `https://<your-username>.github.io/beat-spy/`.

### 2. Add the Monthly AI 5-Investor Debate via Claude Code (No API Key)

Install the plugin in Claude Code (2 lines):

```text
/plugin marketplace add benyco-dev/beat-spy
/plugin install beat-spy@beat-spy
```

Then just ask Claude Code:

> "Run this month's beat-spy 5-investor AI debate and open the dashboard."

Claude fetches real S&P 100 fundamentals (Yahoo Finance), runs the 2-round debate using your existing Claude Code subscription, validates all scores via Python code (dropping hallucinated tickers and enforcing ≥95% coverage), and updates the dashboard.

### 3. Try Locally in 1 Line (`uvx`)

Preview the 3-year 5-strategy backtest and start a local `~/.beat-spy/` ledger without forking:

```bash
uvx --from git+https://github.com/benyco-dev/beat-spy beat-spy
```

Re-run the same command anytime (a week or a month later) — `beat-spy` automatically catches up every missed trading day from Yahoo Finance.

---

## Architecture

### 1. System & Fork Automation Flow

```mermaid
flowchart TB
  YF["Yahoo Finance<br/>Dividend-adjusted OHLC & Fundamentals"]
  CC["Local Claude Code<br/>(Monthly 5-AI Debate, No API Key)"]
  GA["GitHub Actions<br/>(Weekday 22:00 UTC, Free)"]
  MAIN[("main branch<br/>Code only")]
  GHP[("gh-pages branch<br/>data/ledger.json + index.html")]
  PAGES["GitHub Pages<br/>Personal Live Dashboard"]

  MAIN -->|"runs workflow"| GA
  YF -->|"daily prices"| GA
  GA -->|"updates 5 rules + AI holdings"| GHP
  YF -->|"S&P 100 fundamentals"| CC
  CC -->|"monthly AI 10 picks"| GHP
  GHP -->|"serves static HTML"| PAGES
```

`main` stays code-only while `gh-pages` holds your ledger and rendered HTML, so pulling upstream code updates never conflicts with your trading history.

### 2. Monthly Debate & Daily Update Flow

```mermaid
flowchart TB
  A["Weekday US Market Close"] --> B{"US Market Open?"}
  B -->|"Holiday"| X["Skip"]
  B -->|"Open"| C["Fetch prices & merge cache"]
  C --> D["Replay 5 rule tracks from start_date"]
  C --> E["Replay saved AI monthly weights"]
  D --> F["Render bilingual index.html + data.json"]
  E --> F
  F --> G["Publish to gh-pages or ~/.beat-spy/"]
```

### 3. Internal Domain Boundaries

```mermaid
flowchart TB
  CLI["cli.py<br/>Orchestration & Arguments"]
  MKT["market/yahoo.py<br/>Yahoo Finance I/O, NYSE Calendar, Price Cache"]
  STR["strategies/<br/>Pure Domain Logic (Zero I/O)<br/>ledger.py · rules.py · debate.py"]
  DASH["dashboard/<br/>render.py · template.html<br/>Self-contained EN/KO UI"]

  CLI --> MKT
  CLI --> STR
  CLI --> DASH
```

- `strategies/` contains **pure functions only** (no network, no disk I/O), verified offline by `tests/test_beat_spy.py`.
- `market/` isolates all external data fetches and local `prices_cache.csv` persistence (preventing delisted/acquired tickers from breaking historical replays).
- `dashboard/` safely escapes and embeds JSON into a single self-contained HTML file that works both offline (`file://`) and on GitHub Pages.

---

## Development & Tests

```bash
git clone https://github.com/benyco-dev/beat-spy.git
cd beat-spy
uv venv && uv pip install -e .
.venv/bin/python -m unittest discover -s tests -v
```

## Credits & Licenses

- Code: [MIT License](LICENSE)
- Font: [Pretendard](https://github.com/orioncactus/pretendard) (SIL OFL 1.1) loaded via jsDelivr CDN
- Market data: Yahoo Finance (`yfinance`, delayed quotes)
