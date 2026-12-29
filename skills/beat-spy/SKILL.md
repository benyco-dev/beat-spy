---
name: beat-spy
description: Run a $10,000 paper-trading arena comparing SPY Buy & Hold against 5 famous strategies (QQQ 10M SMA, RSI(2), Golden Cross, Dual Momentum) and a 2-round debate among 5 AI investment principles (Buffett, Lynch, Burry, Marks, Druckenmiller) using your existing Claude Code subscription — no extra API keys required. Use whenever the user asks to run beat-spy, start/update the SPY arena, or run the monthly 5-investor AI stock debate.
---

# beat-spy — $10,000 SPY Arena & 5-Investor AI Debate

This skill runs a transparent, fee-adjusted paper-trading comparison starting at **$10,000** per track (0.1% one-way commission, dividend-adjusted closes) and builds a self-contained bilingual HTML dashboard (`KO` / `EN`).

> **Disclaimer:** Paper trading and educational analysis only. Not financial advice. The five analyst personas apply publicly known investment principles only — never impersonate real individuals or claim their endorsement.

## Workflow

Determine whether the user wants a **quick 5-strategy backtest/update** or a **full 6-track run including the monthly 5-AI-principle debate**.

### Option A — Quick 5-Strategy Backtest & Update (no AI debate)
Run via `uvx` (or local `beat-spy` if installed):
```bash
uvx --from git+https://github.com/benyco-dev/beat-spy beat-spy run
```
This computes both the 3-year rule backtest and the forward arena (catching up any missed trading days automatically) and opens `~/.beat-spy/index.html`.

### Option B — Full 6-Track Run with Monthly 5-AI Debate (No API Key Needed)

1. **Fetch real S&P 100 market & fundamentals data:**
   ```bash
   uvx --from git+https://github.com/benyco-dev/beat-spy beat-spy prepare-debate --dir "${BEAT_SPY_DIR:-$HOME/.beat-spy}"
   ```
   Read `${BEAT_SPY_DIR:-$HOME/.beat-spy}/pending_debate.json`. It contains `month`, `as_of`, `tickers`, `personas`, and `fundamentals_csv`.

2. **Conduct the 2-Round 5-Principle Debate directly in this Claude session (no external API call):**
   Apply the 5 principles strictly from `fundamentals_csv` (do NOT invent news or numbers missing from the table; treat blanks as unknown, never zero; note that financial-sector net cash / FCF are intentionally blank):
   - **buffett**: durable moat, consistently high ROE, low debt, fair valuation.
   - **lynch**: growth at a reasonable price (low PEG), real earnings growth, healthy balance sheet.
   - **burry**: contrarian deep value on cash flow/assets; penalizes rich multiples, leverage, and euphoria.
   - **marks**: downside risk control first — stable earnings, low beta, balance-sheet resilience; avoids both hype and broken value traps.
   - **druckenmiller**: 12–18 month forward earnings inflection combined with positive price trend.

   - **Round 1**: Score every ticker in `tickers` from `0` to `100` (50 = neutral, use wide spread) for each of the 5 principles, and note each principle's top 3 favorites and top 3 avoids.
   - **Round 2 (Rebuttals & Final Scores)**: Have each principle challenge 2 specific picks from other principles based on the CSV numbers, then finalize each principle's 0–100 score for all tickers.
   - **Summary**: Identify the top 10 average-scored tickers and the single ticker with the largest max-minus-min score spread, then write concise bilingual (`ko` and `en`) summaries citing the CSV metrics without giving buy/sell advice.

3. **Write `${BEAT_SPY_DIR:-$HOME/.beat-spy}/debate_result.json`** matching this exact schema:
   ```json
   {
     "month": "YYYY-MM",
     "as_of": "YYYY-MM-DD",
     "model": "Claude Code",
     "final_scores": {
       "buffett": {"AAPL": 72, "...": 50},
       "lynch": {"AAPL": 68, "...": 50},
       "burry": {"AAPL": 38, "...": 50},
       "marks": {"AAPL": 74, "...": 50},
       "druckenmiller": {"AAPL": 66, "...": 50}
     },
     "rebuttals": [
       {
         "from": "burry",
         "to": "druckenmiller",
         "ticker": "NVDA",
         "text": {"ko": "...", "en": "..."}
       }
     ],
     "summary": {
       "overview": {"ko": "3문장 이내 요약", "en": "Summary within 3 sentences"},
       "picks": {
         "TICKER": {"ko": "60자 이내 지표 근거", "en": "Metric-backed rationale"}
       },
       "bull_why": {"ko": "높게 본 근거", "en": "Bull rationale"},
       "bear_why": {"ko": "낮게 본 근거", "en": "Bear rationale"}
     }
   }
   ```
   Every persona must score at least 95% of `tickers` with at least 5 distinct score values, or validation will reject the file.

4. **Validate, save, and rebuild the dashboard:**
   ```bash
   uvx --from git+https://github.com/benyco-dev/beat-spy beat-spy save-debate \
     "${BEAT_SPY_DIR:-$HOME/.beat-spy}/debate_result.json" \
     --dir "${BEAT_SPY_DIR:-$HOME/.beat-spy}"
   ```
   The code—not the LLM—validates all tickers, ranks the top 10 equally weighted, calculates Spearman rank correlation against the previous month's picks (if any), and opens the updated dashboard.

### Option C — Syncing to a Forked GitHub Pages Arena
If the user forked `benyco-dev/beat-spy` and enabled daily GitHub Actions updates on `gh-pages`:
1. Check out the `gh-pages` branch into a temporary worktree (keep `main` code-only):
   ```bash
   git fetch origin gh-pages
   git worktree add /tmp/beat-spy-pages gh-pages
   ```
2. Run Option B with `--dir /tmp/beat-spy-pages/data --out /tmp/beat-spy-pages --no-open`.
3. Commit and push only `data/` and `index.html`/`data.json` on `gh-pages`, then remove the worktree. Ask the user before pushing.
