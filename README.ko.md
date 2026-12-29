# beat-spy

<p>
  <strong><a href="README.md">🇺🇸 English (README.md)</a></strong> ·
  <a href="https://benyco-dev.github.io/beat-spy/">6트랙 샘플 대시보드</a> ·
  <a href="https://benyco-dev.github.io/project-auto-trading-scanner/">매일 실행 중인 라이브 검증 대시보드</a>
</p>

**유명 매매기법 5개와 AI 투자 대가 5명은 과연 SPY 단순 보유를 이길 수 있을까?**

`beat-spy`는 **6개 트랙을 똑같이 $10,000로 시작**해, **편도 수수료 0.1%(왕복 0.2%)**와 배당 포함 수정종가를 동일하게 반영하고 한·영 전환 대시보드로 비교하는 무료 오픈소스 모의매매 도구입니다.

- **별도 API 키 0개** — 규칙 기반 5개 트랙은 무료 Yahoo Finance로 실행되고, AI 5인 토론은 이미 사용 중인 **Claude Code** 구독 그대로 실행합니다.
- **포크 한 번으로 매일 무료 자동 갱신** — 저장소를 포크하고 변수 1개와 GitHub Pages만 켜면, PC가 꺼져 있어도 GitHub Actions가 평일 미국장 마감 후 자동으로 나만의 대시보드를 갱신합니다.
- **선행편향 없는 공정 비교** — AI 5인 토론은 과거 주가를 이미 알고 있으므로 과거 백테스트에서 의도적으로 제외하고, 실제 토론을 시작한 날부터 앞으로의 성적만 기록합니다.

> **안내:** 모의매매·교육 및 검증 목적의 도구이며 **투자 권유가 아닙니다.** 실제 주문은 나가지 않습니다. AI 5인 토론은 유명 투자자들의 공개된 투자 원칙만 적용하며 실제 인물의 의견이 아닙니다.

---

## 6개 비교 트랙 ($10,000 동일 출발)

| 트랙 | 규칙 | 교체 주기 | 지난 3년 | 오늘부터 대결 |
|---|---|---|:---:|:---:|
| **SPY 보유** | 첫날 SPY를 사서 그대로 보유 (이겨야 할 기준) | 없음 | ✅ | ✅ |
| **AI 5인 토론** | 5개 투자 원칙(버핏·린치·버리·막스·드러켄밀러)이 S&P 100 재무·주가 표로 2라운드(채점+반박) 토론 후 코드가 상위 10종목 동일 비중 선정 | 월 1회 | ❌ *(선행편향 방지)* | ✅ |
| **QQQ 10개월선** | 전월 말 종가가 최근 10개월 평균보다 높으면 `QQQ`, 아니면 단기국채(`BIL`) | 월 1회 | ✅ | ✅ |
| **RSI(2)** | S&P 100 중 200일선 위 + RSI(2)<5 진입, 10일선 익절 / ATR(14)×2.5 손절 / 20거래일 시간청산 (거래당 리스크 1%, 일 최대 5종목) | 매일 | ✅ | ✅ |
| **골든크로스** | 전일 종가 기준 SPY 50일선 > 200일선이면 `SPY`, 데드크로스면 `BIL` | 교차 시 | ✅ | ✅ |
| **듀얼 모멘텀** | `SPY`·`QQQ`·`EFA` 중 전월 말 기준 12개월 수익률 1위가 `BIL`보다 높으면 보유, 아니면 `BIL` (ETF 기반, 생존편향 없음) | 월 1회 | ✅ | ✅ |

---

## 빠른 시작

### 1. 포크해서 PC 꺼놔도 매일 무료 자동 갱신하기 (추천)

1. 이 저장소를 GitHub에서 **Fork** 합니다.
2. **Settings → Secrets and variables → Actions → Variables**에서 변수 1개를 추가합니다.
   - `ENABLE_DAILY_UPDATE` = `true`
3. **Actions → Daily Arena Update (GitHub Pages) → Run workflow**를 처음 한 번 실행해 `gh-pages` 브랜치를 초기화합니다.
4. **Settings → Pages → Branch: `gh-pages` / `/ (root)`** 를 선택합니다.
5. 이제 평일 미국장 마감 후 자동으로 장부와 `https://<내-아이디>.github.io/beat-spy/` 대시보드가 무료로 갱신됩니다.

### 2. Claude Code로 API 키 없이 AI 5인 월간 토론 붙이기

Claude Code에서 아래 2줄로 플러그인을 설치합니다.

```text
/plugin marketplace add benyco-dev/beat-spy
/plugin install beat-spy@beat-spy
```

그다음 Claude Code에 한마디만 입력하세요.

> "이번 달 beat-spy AI 5인 토론 돌리고 대시보드 열어줘"

실제 S&P 100 재무·주가 표를 수집해 쓰던 구독 그대로 2라운드 반박 토론을 진행하고, 파이썬 코드가 지어낸 종목과 누락을 검증한 뒤 대시보드를 갱신합니다.

### 3. 포크 전에 내 컴퓨터에서 1줄로 바로 체험 (`uvx`)

```bash
uvx --from git+https://github.com/benyco-dev/beat-spy beat-spy
```

최근 3년 5개 기법 vs SPY 비교 차트와 오늘부터 시작하는 로컬 장부(`~/.beat-spy/`) 대시보드가 브라우저로 바로 열립니다. 일주일이나 한 달 뒤에 다시 실행해도 빠진 거래일을 자동으로 채워서 이어 붙입니다.

---

## 아키텍처

### 1. 전체 구조 및 포크 무인 자동화

```mermaid
flowchart TB
  YF["Yahoo Finance<br/>배당 포함 시세 · 재무지표"]
  CC["로컬 Claude Code<br/>(월 1회 AI 5인 토론 · API 키 없음)"]
  GA["GitHub Actions<br/>(평일 22:00 UTC · 무료)"]
  MAIN[("main 브랜치<br/>소스 코드만 유지")]
  GHP[("gh-pages 브랜치<br/>data/ledger.json + index.html")]
  PAGES["GitHub Pages<br/>나만의 공개 대시보드"]

  MAIN -->|"워크플로 실행"| GA
  YF -->|"일별 시세"| GA
  GA -->|"규칙 5트랙 + AI 보유종목 갱신"| GHP
  YF -->|"S&P 100 재무 표"| CC
  CC -->|"월간 AI 10종목 반영"| GHP
  GHP -->|"정적 대시보드 제공"| PAGES
```

`main`에는 코드만 두고 실행 산출물(장부·HTML)은 `gh-pages`에 분리해 두어, 포크 후 원본 코드 업데이트를 받아와도 내 매매기록과 충돌하지 않습니다.

### 2. 일별 갱신 흐름

```mermaid
flowchart TB
  A["평일 미국장 마감"] --> B{"미국장 개장일?"}
  B -->|"휴장"| X["건너뜀"]
  B -->|"개장"| C["시세 조회 · 캐시 병합"]
  C --> D["출발일부터 규칙 5트랙 재계산"]
  C --> E["저장된 AI 월간 비중 평가"]
  D --> F["한·영 index.html + data.json 생성"]
  E --> F
  F --> G["gh-pages 또는 ~/.beat-spy/ 저장"]
```

### 3. 앱 내부 도메인 경계

```mermaid
flowchart TB
  CLI["cli.py<br/>명령어 실행 · 흐름 조합"]
  MKT["market/yahoo.py<br/>Yahoo Finance I/O · 휴장일 · 시세 캐시"]
  STR["strategies/<br/>순수 도메인 로직 (I/O 없음)<br/>ledger.py · rules.py · debate.py"]
  DASH["dashboard/<br/>render.py · template.html<br/>단일 파일 한·영 대시보드"]

  CLI --> MKT
  CLI --> STR
  CLI --> DASH
```

- `strategies/`는 네트워크·파일 I/O가 전혀 없는 순수 함수로 구성해 오프라인 단위 테스트(`tests/test_beat_spy.py`)로 검증합니다.
- `market/`이 외부 시세 조회와 `prices_cache.csv` 백업을 전담해 상장폐지·인수 종목이 생겨도 과거 장부가 깨지지 않습니다.
- `dashboard/`는 JSON을 XSS 안전 이스케이프 후 단일 HTML 파일에 내장해 로컬(`file://`)과 GitHub Pages 모두에서 동작합니다.

---

## 개발 및 테스트

```bash
git clone https://github.com/benyco-dev/beat-spy.git
cd beat-spy
uv venv && uv pip install -e .
.venv/bin/python -m unittest discover -s tests -v
```

## 라이선스 및 에셋

- 코드: [MIT License](LICENSE)
- 폰트: [Pretendard](https://github.com/orioncactus/pretendard) (SIL OFL 1.1, jsDelivr CDN)
- 시세 데이터: Yahoo Finance (`yfinance`, 지연 시세)
