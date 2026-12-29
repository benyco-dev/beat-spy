"""Pure AI 5-investor debate specification, score validation, ranking, and skill check."""

from __future__ import annotations

import pandas as pd

TOP_N = 10

# Publicly known investment principles only — never impersonating real individuals.
PERSONAS = {
    "buffett": {
        "ko": "버핏",
        "en": "Buffett",
        "principle_ko": (
            "이해하기 쉬운 사업, 오래가는 경쟁우위, 높고 꾸준한 ROE, 적은 부채를 본다. "
            "훌륭한 기업이라도 이익 대비 가격이 비싸면 기다리며, 이익 변동성이 큰 기업을 피한다."
        ),
        "principle_en": (
            "Seeks durable competitive advantages, consistently high ROE, low debt, and reasonable valuation. "
            "Waits patiently when great companies trade at rich multiples and avoids erratic earnings."
        ),
    },
    "lynch": {
        "ko": "린치",
        "en": "Lynch",
        "principle_ko": (
            "이익 성장률 대비 PER(PEG)이 합리적인 성장주를 찾는다. 실적이 실제로 개선되고 있어야 하며, "
            "성장이 멈춘 저평가 함정을 피하고 재무 건전성을 확인한다."
        ),
        "principle_en": (
            "Looks for growth at a reasonable price (low PEG) backed by real earnings acceleration, "
            "avoiding stagnant value traps while verifying solid balance-sheet health."
        ),
    },
    "burry": {
        "ko": "버리",
        "en": "Burry",
        "principle_ko": (
            "모두가 열광하는 종목을 의심한다. 현금흐름과 순자산 대비 극단적으로 싼 종목만 높게 보며, "
            "높은 배수·과다 부채·이미 급등한 주가의 하락 위험을 먼저 따진다."
        ),
        "principle_en": (
            "Skeptical of consensus favorites. Demands deep margin of safety on cash flow and assets, "
            "penalizing rich multiples, high leverage, and crowded high-flyers."
        ),
    },
    "marks": {
        "ko": "막스",
        "en": "Marks",
        "principle_ko": (
            "틀렸을 때 얼마나 잃는지를 먼저 본다. 이익이 안정적이고 부채가 적으며 베타가 낮아 하락장에서도 "
            "버틸 종목을 높게 본다. 과열 종목도, 망가졌을지 모르는 극단적 저가주도 경계한다."
        ),
        "principle_en": (
            "Focuses on downside protection first: stable earnings, low leverage, and low beta that survive "
            "bad markets. Avoids both euphoric narratives and broken deep-value traps."
        ),
    },
    "druckenmiller": {
        "ko": "드러켄밀러",
        "en": "Druckenmiller",
        "principle_ko": (
            "과거 실적보다 앞으로 12~18개월의 모멘텀 변화를 본다. 이익 성장과 주가 추세가 함께 좋아지는 "
            "종목에 올라타며, 싸다는 이유만으로 사지 않고 추세가 꺾이면 과감히 낮춘다."
        ),
        "principle_en": (
            "Focuses on the next 12-18 months of earnings inflection paired with positive price momentum. "
            "Refuses to hold cheap stocks with deteriorating trends."
        ),
    },
}

_NAME_ALIASES = {
    alias.lower(): key
    for key, info in PERSONAS.items()
    for alias in (key, info["ko"], info["en"])
}


def normalize_persona(name: str) -> str:
    key = _NAME_ALIASES.get(str(name).strip().lower())
    if not key:
        raise ValueError(f"Unknown persona: {name!r}. Expected one of {list(PERSONAS)}")
    return key


def check_scores(scores: dict[str, int | float], valid_tickers: list[str], min_coverage: float = 0.95) -> dict[str, int]:
    """Validate an analyst's 0-100 score map: drop hallucinated tickers, enforce coverage & spread."""
    known = set(valid_tickers)
    clean: dict[str, int] = {}
    for t, s in scores.items():
        tk = str(t).strip().upper()
        if tk in known and isinstance(s, (int, float)) and 0 <= s <= 100:
            clean[tk] = int(round(s))
    if len(clean) < min_coverage * len(valid_tickers):
        raise ValueError(f"Too few valid scores: {len(clean)}/{len(valid_tickers)} (need >= {min_coverage:.0%})")
    if len(set(clean.values())) < 5:
        raise ValueError("Scores lack spread (fewer than 5 distinct values)")
    return clean


def rank_scores(finals: dict[str, dict[str, int]]) -> list[tuple[str, float]]:
    """Average final scores across all 5 personas; missing scores default to neutral (50)."""
    df = pd.DataFrame(finals).fillna(50.0)
    means = df.mean(axis=1)
    return sorted(((str(t), float(s)) for t, s in means.items()), key=lambda x: (-x[1], x[0]))


def biggest_clash(finals: dict[str, dict[str, int]]) -> dict:
    """Find the ticker with the widest score disagreement across the 5 principles."""
    df = pd.DataFrame(finals).dropna()
    if df.empty:
        raise ValueError("No ticker scored by all analysts")
    spread = df.max(axis=1) - df.min(axis=1)
    ticker = str(spread.idxmax())
    row = df.loc[ticker]
    return {
        "ticker": ticker,
        "bull": str(row.idxmax()),
        "bear": str(row.idxmin()),
        "high": int(row.max()),
        "low": int(row.min()),
    }


def score_skill(scores: dict[str, float], next_returns: pd.Series) -> float | None:
    """Spearman rank correlation (-1 to +1) between debate scores and subsequent returns."""
    df = pd.DataFrame({"s": pd.Series(scores), "r": next_returns}).dropna()
    if len(df) < 5:
        return None
    val = df["s"].rank().corr(df["r"].rank())
    return None if pd.isna(val) else round(float(val), 3)


def validate_debate_payload(payload: dict, valid_tickers: list[str]) -> dict:
    """Validate and normalize a Claude-generated 5-investor debate JSON file.

    Expected payload shape:
      {
        "month": "2026-12",
        "as_of": "2026-12-28",
        "model": "Claude Code",
        "final_scores": { "buffett": {"AAPL": 78, ...}, ... },   # all 5 personas
        "rebuttals": [ {"from": "burry", "to": "druckenmiller", "ticker": "NVDA", "text": "..."} ],
        "summary": {
          "ko": "...", "en": "...",
          "picks": { "AAPL": {"ko": "...", "en": "..."}, ... },
          "bull_why": {"ko": "...", "en": "..."},
          "bear_why": {"ko": "...", "en": "..."}
        }
      }
    """
    raw_finals = payload.get("final_scores")
    if not isinstance(raw_finals, dict):
        raise ValueError("Debate JSON must contain 'final_scores' dict keyed by the 5 personas")

    finals: dict[str, dict[str, int]] = {}
    for raw_name, score_map in raw_finals.items():
        key = normalize_persona(raw_name)
        if not isinstance(score_map, dict):
            raise ValueError(f"final_scores[{raw_name!r}] must be a dict of ticker -> score")
        finals[key] = check_scores(score_map, valid_tickers)

    missing_personas = set(PERSONAS) - set(finals)
    if missing_personas:
        raise ValueError(f"Missing personas in final_scores: {sorted(missing_personas)}")

    ranked = rank_scores(finals)
    scores_avg = {t: round(s, 2) for t, s in ranked}
    top_picks = [t for t, _ in ranked[:TOP_N]]
    clash = biggest_clash(finals)

    def _bilingual(val) -> dict[str, str]:
        if isinstance(val, dict):
            ko = str(val.get("ko") or val.get("en") or "")[:600]
            en = str(val.get("en") or val.get("ko") or "")[:600]
            return {"ko": ko, "en": en}
        text = str(val or "")[:600]
        return {"ko": text, "en": text}

    rebuttals = []
    for r in payload.get("rebuttals") or []:
        if not isinstance(r, dict) or not r.get("ticker"):
            continue
        rebuttals.append(
            {
                "from": normalize_persona(r["from"]),
                "to": normalize_persona(r["to"]),
                "ticker": str(r["ticker"]).strip().upper(),
                "text": _bilingual(r.get("text", "")),
            }
        )

    raw_sum = payload.get("summary") or {}
    raw_picks = raw_sum.get("picks") or {}
    picks_out = [
        {
            "ticker": t,
            "score": round(scores_avg[t], 1),
            "why": _bilingual(raw_picks.get(t, "")),
        }
        for t in top_picks
    ]

    return {
        "month": str(payload["month"]),
        "as_of": str(payload["as_of"]),
        "model": str(payload.get("model") or "Claude Code")[:80],
        "count": len(valid_tickers),
        "tickers": list(valid_tickers),
        "scores": scores_avg,
        "final_scores": finals,
        "picks": picks_out,
        "weights": {t: round(1.0 / len(top_picks), 6) for t in top_picks},
        "clash": {
            **clash,
            "bull_why": _bilingual(raw_sum.get("bull_why", "")),
            "bear_why": _bilingual(raw_sum.get("bear_why", "")),
        },
        "summary": _bilingual(raw_sum.get("overview") or raw_sum.get("summary") or raw_sum),
        "rebuttals": rebuttals[:12],
    }
