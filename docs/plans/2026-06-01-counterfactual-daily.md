# counterfactual_daily.py 구현 계획

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** pullback/closing_price/breakout 오버나이트 일봉 전략의 진입 임계값·청산룰·사이징을 일봉으로 반사실(counterfactual) 시뮬해 strategy-tuning.md §4 정량 근거를 산출하는 스크립트를 만든다.

**Architecture:** 순수함수 계층(지표→진입→청산→백테스트→스윕→요약)과 I/O 계층(KIS 일봉 fetch·strategy_config 로드·출력)을 분리한다. `run_backtest(candles_by_code, ...)`가 미리 받은 일봉으로 동작하므로 합성 데이터로 단위테스트한다. 청산은 "오버나이트 단일 다음바" 모델 — 전일 종가 매수 → 익일 1개 바에서 갭인식 보수 청산.

**Tech Stack:** Python 3.12, asyncio, pytest, KIS REST(`get_daily_price_range`), SQLAlchemy async(strategy_config 로드). 기존 `shadow_vpvr_strategies.py` 골격 재사용.

**설계 문서:** `docs/specs/2026-06-01-counterfactual-daily-design.md`

**작업 디렉터리:** 스크립트는 `.claude/skills/strategy-tuning-analysis/scripts/`. 테스트는 같은 폴더(기존 `test_counterfactual_scalping.py`와 동일 패턴, importlib 로드).

**테스트 실행 위치:** 순수함수 단위테스트는 로컬에서 `cd .claude/skills/strategy-tuning-analysis/scripts && python -m pytest test_counterfactual_daily.py -v` (KIS/DB 불필요). I/O 계층(Task 7)은 컨테이너 실행으로 검증.

---

## 사실 근거 (소스에서 확인된 실제 값 — 이 계획의 코드는 이를 그대로 미러)

진입 게이트 (스캐너 `_evaluate`, 일봉은 최신→과거라 `daily_prices[1:]`=직전 N일, 당일 제외):
- **pullback** (`pullback/scanner.py`): `trading_value≥100_000_000_000` & `0.10≤high_change_pct≤high_change_max(기본1.0)` & `0.05≤pullback_pct≤0.10` & `close>MA20` & `close>MA5` & `bearish5≤3`. `high_change_pct=(고가-전일종가)/전일종가`, `pullback_pct=(고가-종가)/고가`, MA=직전 N일 종가 평균(당일 제외).
- **closing_price** (`closing_price/scanner.py`): `trading_value≥500_000_000` & `volume_ratio≤0.5` & `high_change_pct≥0.12` & `close>MA120` & `high_change_pct<0.25`(excessive_spike 제외). **BB는 점수 전용, 하드게이트 아님.** `volume_ratio=당일거래량/전일거래량`. (코드 default `ma_period=60`이나 docstring·의도는 120일선 → 백테스트 기본 120, 라이브 config로 덮어씀)
- **breakout** (`closing_price/breakout_scanner.py`): `trading_value≥500_000_000` & `0.03≤change_rate<0.25` & `volume_ratio≥1.5` & `today_high≥high_20d`(직전20일 최고가) & `close/today_high≥0.93`. `change_rate=(종가-전일종가)/전일종가`.

청산 (`pullback/engine.py` `_DEFAULTS`, `closing_price/engine.py`):
- pullback: SL `-0.04`, 분할 `[(0.02,0.33),(0.04,0.33),(0.05,1.0)]`, 강제청산 10:30.
- closing_price: SL `-0.05`, 분할 비활성→단일 TP `+0.05`, 강제청산 10:00.
- breakout: SL `-0.05`, 분할 config 구동(없으면 단일 +0.05).
- `compute_partial_exit_plan`: pnl 도달 최고단계까지 누적 매도(원수량 기준 ratio 합), 마지막 단계는 잔여 전량.

데이터/골격 (`shadow_vpvr_strategies.py`, `external/kis/domestic_stock.py`):
- `get_daily_price_range(code, start_date, end_date, period="D") -> list[DailyPrice(date,open_price,high_price,low_price,close_price,volume)]`. 최대 2년/100바 페이지네이션. 반환은 최신→과거일 수 있으니 **날짜 오름차순 정렬해 사용**.
- 유니버스: `load_stock_master()` → `[{"code","name","market"}]`, KOSPI 필터.
- KIS 부트스트랩: `KisAuth(redis, mode) → KisRestClient → KisDomesticStock`.
- 비용: `ROUND_TRIP_COST_PCT=0.0033`, `CAPITAL_PER_TRADE=2_000_000`.

**중요 차이(caveat):** 라이브 스캐너는 당일 등락률·거래량 rank로 유니버스를 잡지만, 과거 rank API가 없어 백테스트는 KOSPI 마스터 상위 N을 고정 유니버스로 쓴다. 진입 게이트(고가변동 ≥10~12%·change_rate≥3%)가 사실상 주도주를 자기선택하므로, 유니버스를 넓게(기본 200) 잡아 보완한다.

---

## 파일 구조

- **Create:** `.claude/skills/strategy-tuning-analysis/scripts/counterfactual_daily.py` — 전체 도구 (단일 파일, 기존 스크립트들과 동일 관행)
- **Create:** `.claude/skills/strategy-tuning-analysis/scripts/test_counterfactual_daily.py` — 순수함수 단위테스트
- **Modify:** `.claude/skills/strategy-tuning-analysis/SKILL.md` — counterfactual_daily.py 참조·사용 시점 추가 (cf.py 섹션과 대칭)
- **Modify:** `docs/strategy-research.md` — "백테스트 가능성 메모"의 daily 전략 항목 갱신(이제 가능)

함수 경계:
- 순수: `compute_indicators`, `entry_pullback/closing/breakout`, `simulate_overnight_exit`, `run_backtest`, `summarize`, `sweep_entry`, `sweep_exit`, `gap_distribution`, `format_report`
- I/O: `load_universe`, `fetch_candles`, `fetch_all_candles`, `load_live_config`, `main`

---

## Task 1: 스캐폴드 — 데이터클래스·상수·CLI·테스트 로더

**Files:**
- Create: `.claude/skills/strategy-tuning-analysis/scripts/counterfactual_daily.py`
- Create: `.claude/skills/strategy-tuning-analysis/scripts/test_counterfactual_daily.py`

- [ ] **Step 1: 스크립트 헤더·임포트·데이터클래스·상수 작성**

`counterfactual_daily.py`:
```python
"""pullback/closing_price/breakout 일봉 반사실(counterfactual) 백테스트.

오버나이트 전략(전일 종가 매수 → 익일 10:00/10:30 강제청산)의 진입 임계값·청산룰·사이징을
일봉 OHLCV로 재구성해 "그 값으로 바꿨다면 손익이 어떻게 됐을지"를 시뮬한다.
strategy-tuning.md §4 정량 근거 산출용. counterfactual_scalping.py 의 일봉 전략 대응물.

auto-stock-api 컨테이너에서 실행 (app 모듈 + KIS + DB 접근):
    docker cp counterfactual_daily.py auto-stock-api:/app/cfd.py
    docker exec -w /app auto-stock-api python cfd.py --universe 200

옵션: --universe N / --start YYYYMMDD / --end YYYYMMDD /
      --strategy pullback|closing_price|breakout|all / --cost 0.0033 /
      --mode mock|real / --optimistic

모델: 청산은 익일 단일 바. 갭(시가)은 정확, 장중은 SL우선 보수, 타임아웃=시가 프록시.
절대 P&L은 보수적 하한 — 용도는 임계값 간 상대 비교. --optimistic 으로 상한(밴드) 확인.

한계: ①진입=완성 일봉(종가≈15:20 호가) 재구현, 스캐너 장중 스냅샷과 미세 차이.
②오전 청산경로 근사. ③유니버스=KOSPI 마스터 상위N(과거 rank API 부재) — 게이트가 자기선택.
④현 마스터 기준 생존편향. ⑤동일 데이터로 임계값 탐색 → 과적합, forward 확인 전 운영 금지.
"""

from __future__ import annotations

import argparse
import asyncio
import math
import os
import sys
from dataclasses import dataclass
from datetime import datetime, timedelta

if "/app" not in sys.path:
    sys.path.insert(0, "/app")

CAPITAL_PER_TRADE = 2_000_000
ROUND_TRIP_COST_PCT = 0.0033

# 진입 게이트 기본값 (스캐너 소스 미러)
ENTRY_DEFAULTS = {
    "pullback": {
        "high_change_min": 0.10, "high_change_max": 1.0,
        "pullback_min": 0.05, "pullback_max": 0.10,
        "min_trading_value": 100_000_000_000,
        "ma_short": 5, "ma_long": 20, "max_bearish_candles": 3,
    },
    "closing_price": {
        "volume_ratio_max": 0.5, "high_change_min": 0.12,
        "ma_period": 120, "min_trading_value": 500_000_000,
        "excessive_spike": 0.25,
    },
    "breakout": {
        "min_change_rate": 0.03, "max_change_rate": 0.25,
        "volume_ratio_min": 1.5, "close_vs_high_min": 0.93,
        "high_lookback": 20, "min_trading_value": 500_000_000,
    },
}
# 청산 기본값 (engine 소스 미러). levels: [(pnl_pct, sell_ratio)], 마지막은 잔여 전량.
EXIT_DEFAULTS = {
    "pullback": {"sl_pct": -0.04, "levels": [(0.02, 0.33), (0.04, 0.33), (0.05, 1.0)]},
    "closing_price": {"sl_pct": -0.05, "levels": [(0.05, 1.0)]},
    "breakout": {"sl_pct": -0.05, "levels": [(0.05, 1.0)]},
}
STRATEGIES = ("pullback", "closing_price", "breakout")


@dataclass
class DailyCandle:
    date: str
    open: int
    high: int
    low: int
    close: int
    volume: int


@dataclass
class Trade:
    strategy: str
    stock_code: str
    entry_date: str
    entry_price: int
    exit_date: str
    exit_reason: str
    gross_pct: float
    net_pct: float
    gap_pct: float


def _parse_args(argv=None) -> argparse.Namespace:
    p = argparse.ArgumentParser(description="일봉 반사실 백테스트")
    p.add_argument("--universe", type=int, default=200)
    p.add_argument("--start", type=str, default=None)
    p.add_argument("--end", type=str, default=None)
    p.add_argument("--strategy", choices=(*STRATEGIES, "all"), default="all")
    p.add_argument("--cost", type=float, default=ROUND_TRIP_COST_PCT)
    p.add_argument("--mode", choices=("mock", "real"), default="real")
    p.add_argument("--optimistic", action="store_true")
    return p.parse_args(argv)
```

- [ ] **Step 2: 테스트 파일 로더 작성 (importlib, 기존 패턴)**

`test_counterfactual_daily.py`:
```python
import importlib.util
import pathlib

spec = importlib.util.spec_from_file_location(
    "cfd", pathlib.Path(__file__).with_name("counterfactual_daily.py")
)
cfd = importlib.util.module_from_spec(spec)
spec.loader.exec_module(cfd)


def C(date, o, h, low, c, v):  # DailyCandle 헬퍼
    return cfd.DailyCandle(date=date, open=o, high=h, low=low, close=c, volume=v)


def test_module_loads_and_constants():
    assert cfd.STRATEGIES == ("pullback", "closing_price", "breakout")
    assert cfd.EXIT_DEFAULTS["pullback"]["sl_pct"] == -0.04
    assert cfd._parse_args(["--strategy", "pullback"]).strategy == "pullback"
```

- [ ] **Step 3: 테스트 실행 — 통과 확인**

Run: `cd .claude/skills/strategy-tuning-analysis/scripts && python -m pytest test_counterfactual_daily.py -v`
Expected: PASS (1 passed). `import app.bootstrap` 가 없으므로 로컬에서 임포트 가능해야 함 — 만약 상단에 app 임포트가 섞이면 실패. Task 1 단계에선 app 임포트가 없어야 한다.

- [ ] **Step 4: 커밋**

```bash
git add .claude/skills/strategy-tuning-analysis/scripts/counterfactual_daily.py \
        .claude/skills/strategy-tuning-analysis/scripts/test_counterfactual_daily.py
git commit -m "feat(tuning): counterfactual_daily 스캐폴드 — 데이터클래스·상수·CLI"
```

---

## Task 2: ② 지표 계층 (순수함수)

**Files:**
- Modify: `counterfactual_daily.py`
- Test: `test_counterfactual_daily.py`

캔들 리스트는 **날짜 오름차순**(과거→최신). 인덱스 i = 진입(스캔) 당일. MA·고가 등은 직전 N개(당일 제외) = `candles[i-N:i]`.

- [ ] **Step 1: 실패 테스트 작성**

```python
def _mk_series(n, close=10000, vol=1000):
    # n개 평탄 캔들 (과거→최신)
    return [C(f"2026{i:04d}", close, close, close, close, vol) for i in range(n)]


def test_indicators_basic():
    s = _mk_series(25)
    # 오늘(i=24): 고가 11000, 종가 10500, 거래량 2000, 전일종가 10000
    s[24] = C("20260125", 10200, 11000, 10100, 10500, 2000)
    ind = cfd.compute_indicators(s, 24, ma_windows=(5, 20), bb_period=20, high_lookback=20)
    assert round(ind["high_change_pct"], 4) == 0.1  # (11000-10000)/10000
    assert round(ind["pullback_pct"], 6) == round((11000 - 10500) / 11000, 6)
    assert round(ind["change_rate"], 4) == 0.05  # (10500-10000)/10000
    assert round(ind["volume_ratio"], 2) == 2.0  # 2000/1000
    assert ind["ma20"] == 10000  # 직전 20봉 종가 평균
    assert ind["trading_value"] == 10500 * 2000


def test_indicators_insufficient_history_returns_none():
    s = _mk_series(10)
    assert cfd.compute_indicators(s, 5, ma_windows=(120,), bb_period=20, high_lookback=20) is None
```

- [ ] **Step 2: 실패 확인**

Run: `python -m pytest test_counterfactual_daily.py -k indicators -v`
Expected: FAIL ("module 'cfd' has no attribute 'compute_indicators'")

- [ ] **Step 3: 구현**

`counterfactual_daily.py`에 추가:
```python
def _mean(xs) -> float:
    return sum(xs) / len(xs)


def compute_indicators(candles, i, *, ma_windows=(5, 20), bb_period=20, high_lookback=20):
    """candles[i] 진입일 기준 지표. lookback 부족 시 None.
    candles 는 날짜 오름차순. MA/고가/BB 는 직전 N봉(당일 제외) = candles[i-N:i].
    """
    need = max(*ma_windows, bb_period, high_lookback, 1)
    if i < need or i < 1:
        return None
    today = candles[i]
    prev_close = candles[i - 1].close
    if prev_close <= 0 or today.high <= 0 or today.close <= 0:
        return None
    ind = {
        "high_change_pct": (today.high - prev_close) / prev_close,
        "pullback_pct": (today.high - today.close) / today.high,
        "change_rate": (today.close - prev_close) / prev_close,
        "volume_ratio": (today.volume / candles[i - 1].volume) if candles[i - 1].volume > 0 else 0.0,
        "close_vs_high": today.close / today.high,
        "trading_value": today.close * today.volume,
        "bearish5": sum(1 for p in candles[i - 5:i] if p.close < p.open),
    }
    for w in ma_windows:
        ind[f"ma{w}"] = _mean([p.close for p in candles[i - w:i]])
    bb_closes = [p.close for p in candles[i - bb_period:i]]
    bb_mid = _mean(bb_closes)
    bb_std = math.sqrt(_mean([(c - bb_mid) ** 2 for c in bb_closes]))
    ind["bb_lower"] = bb_mid - 2.0 * bb_std
    ind["high_lookback_max"] = max(p.high for p in candles[i - high_lookback:i])
    return ind
```

- [ ] **Step 4: 통과 확인**

Run: `python -m pytest test_counterfactual_daily.py -k indicators -v`
Expected: PASS (2 passed)

- [ ] **Step 5: 커밋**

```bash
git add -A && git commit -m "feat(tuning): counterfactual_daily 지표 계층 + 테스트"
```

---

## Task 3: ③ 진입규칙 계층 (3전략, 순수함수)

**Files:**
- Modify: `counterfactual_daily.py`
- Test: `test_counterfactual_daily.py`

- [ ] **Step 1: 실패 테스트 (경계값)**

```python
def _entry_series():
    # 직전 20봉 종가 10000(평탄), 거래량 1e7 → 오늘만 조작
    s = [C(f"x{i:03d}", 10000, 10000, 10000, 10000, 10_000_000) for i in range(21)]
    return s


def test_entry_pullback_pass_and_boundary():
    s = _entry_series()
    cfg = cfd.ENTRY_DEFAULTS["pullback"]
    # 거래대금 충족 위해 거래량 키움: 종가 10500*vol ≥ 1000억 → vol ≥ ~9.52e6 (1e7 ok)
    # 고가 11500(+15%), 종가 10500(눌림 (11500-10500)/11500=8.7% in[5,10]), close>MA5,MA20
    s[20] = C("d20", 10300, 11500, 10200, 10500, 10_000_000)
    ok, snap = cfd.entry_pullback(s, 20, cfg)
    assert ok is True
    # 눌림 과다(고가 대비 -12%) → reject
    s[20] = C("d20", 10300, 12000, 10000, 10560, 10_000_000)  # pullback=(12000-10560)/12000=12%
    ok2, _ = cfd.entry_pullback(s, 20, cfg)
    assert ok2 is False


def test_entry_closing_high_change_boundary():
    s = _entry_series()
    cfg = dict(cfd.ENTRY_DEFAULTS["closing_price"], ma_period=20)  # 테스트는 20봉만
    # vol_ratio ≤0.5: 오늘 거래량 = 전일*0.4. high_change 0.119 < 0.12 → reject
    s[20] = C("d20", 10100, int(10000 * 1.119), 10050, 10500, 4_000_000)
    assert cfd.entry_closing(s, 20, cfg)[0] is False
    # high_change 0.13 ≥0.12, close>MA20, vol_ratio 0.4, hc<0.25 → pass
    s[20] = C("d20", 10100, int(10000 * 1.13), 10050, 10500, 4_000_000)
    assert cfd.entry_closing(s, 20, cfg)[0] is True
    # excessive_spike: high_change 0.26 → reject
    s[20] = C("d20", 10100, int(10000 * 1.26), 10050, 10500, 4_000_000)
    assert cfd.entry_closing(s, 20, cfg)[0] is False


def test_entry_breakout_change_rate_and_breakout_boundary():
    s = _entry_series()
    cfg = dict(cfd.ENTRY_DEFAULTS["breakout"], high_lookback=20)
    # change_rate 0.05, vol_ratio 2.0, today_high 10600≥직전20최고 10000, close/high=10500/10600=0.991≥0.93
    s[20] = C("d20", 10100, 10600, 10050, 10500, 20_000_000)
    assert cfd.entry_breakout(s, 20, cfg)[0] is True
    # change_rate 0.26 ≥0.25 → reject
    s[20] = C("d20", 10100, 13000, 10050, 12600, 20_000_000)
    assert cfd.entry_breakout(s, 20, cfg)[0] is False
    # weak close: close/high 0.90 <0.93 → reject (change_rate 0.05 충족)
    s[20] = C("d20", 10100, 11667, 10050, 10500, 20_000_000)  # 10500/11667≈0.90
    assert cfd.entry_breakout(s, 20, cfg)[0] is False
```

- [ ] **Step 2: 실패 확인**

Run: `python -m pytest test_counterfactual_daily.py -k entry -v`
Expected: FAIL ("has no attribute 'entry_pullback'")

- [ ] **Step 3: 구현**

```python
def entry_pullback(candles, i, cfg):
    ind = compute_indicators(candles, i, ma_windows=(cfg["ma_short"], cfg["ma_long"]),
                             bb_period=20, high_lookback=20)
    if ind is None:
        return False, {}
    close = candles[i].close
    hc, pb = ind["high_change_pct"], ind["pullback_pct"]
    if ind["trading_value"] < cfg["min_trading_value"]:
        return False, {}
    if not (cfg["high_change_min"] <= hc <= cfg["high_change_max"]):
        return False, {}
    if not (cfg["pullback_min"] <= pb <= cfg["pullback_max"]):
        return False, {}
    if close <= ind[f"ma{cfg['ma_long']}"] or close <= ind[f"ma{cfg['ma_short']}"]:
        return False, {}
    if ind["bearish5"] > cfg["max_bearish_candles"]:
        return False, {}
    return True, {"high_change_pct": hc, "pullback_pct": pb,
                  "trading_value": ind["trading_value"]}


def entry_closing(candles, i, cfg):
    mp = cfg["ma_period"]
    ind = compute_indicators(candles, i, ma_windows=(mp,), bb_period=20, high_lookback=20)
    if ind is None:
        return False, {}
    close = candles[i].close
    hc, vr = ind["high_change_pct"], ind["volume_ratio"]
    if ind["trading_value"] < cfg["min_trading_value"]:
        return False, {}
    if vr > cfg["volume_ratio_max"]:
        return False, {}
    if hc < cfg["high_change_min"]:
        return False, {}
    if close <= ind[f"ma{mp}"]:
        return False, {}
    if hc >= cfg["excessive_spike"]:
        return False, {}
    return True, {"high_change_pct": hc, "volume_ratio": vr,
                  "trading_value": ind["trading_value"]}


def entry_breakout(candles, i, cfg):
    ind = compute_indicators(candles, i, ma_windows=(20,), bb_period=20,
                             high_lookback=cfg["high_lookback"])
    if ind is None:
        return False, {}
    today = candles[i]
    cr, vr = ind["change_rate"], ind["volume_ratio"]
    cvh = ind["close_vs_high"]
    if ind["trading_value"] < cfg["min_trading_value"]:
        return False, {}
    if cr < cfg["min_change_rate"] or cr >= cfg["max_change_rate"]:
        return False, {}
    if vr < cfg["volume_ratio_min"]:
        return False, {}
    if today.high < ind["high_lookback_max"]:
        return False, {}
    if cvh < cfg["close_vs_high_min"]:
        return False, {}
    return True, {"change_rate": cr, "volume_ratio": vr, "close_vs_high": cvh,
                  "trading_value": ind["trading_value"]}


ENTRY_FUNCS = {
    "pullback": entry_pullback,
    "closing_price": entry_closing,
    "breakout": entry_breakout,
}
```

- [ ] **Step 4: 통과 확인**

Run: `python -m pytest test_counterfactual_daily.py -k entry -v`
Expected: PASS (3 passed). 실패 시 테스트의 수치(거래대금·눌림율) 재계산 — 게이트 로직은 소스 미러이므로 테스트 입력을 맞춘다.

- [ ] **Step 5: 커밋**

```bash
git add -A && git commit -m "feat(tuning): counterfactual_daily 진입규칙 3전략 + 경계 테스트"
```

---

## Task 4: ④ 청산 시뮬 (갭인식 보수 + optimistic)

**Files:**
- Modify: `counterfactual_daily.py`
- Test: `test_counterfactual_daily.py`

`simulate_overnight_exit(entry, nb, sl_pct, levels, optimistic=False) -> (exit_reason, gross_pct)`.
nb = 익일 DailyCandle. 모델:
1. `open_pnl ≤ sl_pct` → `("gap_stop", open_pnl)`
2. `open_pnl ≥ levels[-1][0]`(최종 TP) → `("gap_tp", open_pnl)`
3. 보수(optimistic=False): `low_pnl ≤ sl_pct` → `("stop_loss", sl_pct)`, 그 외 `("timeout", open_pnl)`
4. optimistic=True: 고가로 분할 TP 인정(원수량 ratio 가중), 최종단계 도달 시 `("take_profit", Σ)`, 아니면 잔여는 low가 SL 닿으면 SL·아니면 시가(timeout)로 청산.

- [ ] **Step 1: 실패 테스트**

```python
PB = cfd.EXIT_DEFAULTS["pullback"]["levels"]   # [(0.02,0.33),(0.04,0.33),(0.05,1.0)]
SL_PB = cfd.EXIT_DEFAULTS["pullback"]["sl_pct"] # -0.04


def test_exit_gap_stop():
    nb = C("n", 9500, 9600, 9400, 9550, 1000)  # 시가 -5% ≤ -4%
    r, pnl = cfd.simulate_overnight_exit(10000, nb, SL_PB, PB)
    assert r == "gap_stop"
    assert round(pnl, 4) == -0.05


def test_exit_gap_tp():
    nb = C("n", 10600, 10700, 10550, 10650, 1000)  # 시가 +6% ≥ 최종 TP 5%
    r, pnl = cfd.simulate_overnight_exit(10000, nb, SL_PB, PB)
    assert r == "gap_tp"
    assert round(pnl, 4) == 0.06


def test_exit_conservative_intraday_sl():
    nb = C("n", 10050, 10200, 9550, 10100, 1000)  # 시가 +0.5%(밴드), 저가 -4.5% ≤ SL
    r, pnl = cfd.simulate_overnight_exit(10000, nb, SL_PB, PB)
    assert r == "stop_loss"
    assert round(pnl, 4) == -0.04  # 보수: 고가(+2%) 무시, SL 우선


def test_exit_conservative_timeout():
    nb = C("n", 10100, 10800, 9900, 10500, 1000)  # 시가 +1%(밴드), 저가 -1%(SL미달)
    r, pnl = cfd.simulate_overnight_exit(10000, nb, SL_PB, PB)
    assert r == "timeout"
    assert round(pnl, 4) == 0.01  # 보수: 고가 +8% 무시, 시가 프록시


def test_exit_optimistic_partial_then_timeout():
    # 고가 +4%(2%,4% 단계 도달, 5% 미달), 저가 -1%(SL미달), 시가 +1%
    nb = C("n", 10100, 10400, 9900, 10300, 1000)
    r, pnl = cfd.simulate_overnight_exit(10000, nb, SL_PB, PB, optimistic=True)
    # 0.33*0.02 + 0.33*0.04 + 잔여0.34*시가0.01
    assert round(pnl, 5) == round(0.33 * 0.02 + 0.33 * 0.04 + 0.34 * 0.01, 5)
    assert r == "take_profit"


def test_exit_optimistic_full_tp():
    nb = C("n", 10100, 10600, 9900, 10550, 1000)  # 고가 +6% → 최종 5% 도달
    r, pnl = cfd.simulate_overnight_exit(10000, nb, SL_PB, PB, optimistic=True)
    # 0.33*0.02 + 0.33*0.04 + 잔여0.34*0.05
    assert round(pnl, 5) == round(0.33 * 0.02 + 0.33 * 0.04 + 0.34 * 0.05, 5)
    assert r == "take_profit"


def test_exit_single_level_closing():
    lv = cfd.EXIT_DEFAULTS["closing_price"]["levels"]  # [(0.05,1.0)]
    nb = C("n", 10100, 10800, 9900, 10500, 1000)  # 보수: 고가 무시 → timeout 시가 +1%
    assert cfd.simulate_overnight_exit(10000, nb, -0.05, lv)[0] == "timeout"
    # optimistic: 고가 +8% → 최종 5% 단일 전량
    r, pnl = cfd.simulate_overnight_exit(10000, nb, -0.05, lv, optimistic=True)
    assert r == "take_profit" and round(pnl, 4) == 0.05
```

- [ ] **Step 2: 실패 확인**

Run: `python -m pytest test_counterfactual_daily.py -k exit -v`
Expected: FAIL ("has no attribute 'simulate_overnight_exit'")

- [ ] **Step 3: 구현**

```python
def simulate_overnight_exit(entry, nb, sl_pct, levels, optimistic=False):
    """익일 단일 바 청산. 반환 (exit_reason, gross_pct)."""
    open_pnl = (nb.open - entry) / entry
    low_pnl = (nb.low - entry) / entry
    high_pnl = (nb.high - entry) / entry
    final_tp = levels[-1][0]

    if open_pnl <= sl_pct:
        return "gap_stop", open_pnl
    if open_pnl >= final_tp:
        return "gap_tp", open_pnl

    if not optimistic:
        if low_pnl <= sl_pct:
            return "stop_loss", sl_pct
        return "timeout", open_pnl

    # optimistic: 고가로 분할 TP 인정 (원수량 ratio 가중)
    realized = 0.0
    remaining = 1.0
    credited = False
    for idx, (pct, ratio) in enumerate(levels):
        if high_pnl < pct:
            break
        credited = True
        if idx == len(levels) - 1:  # 최종 단계: 잔여 전량
            realized += remaining * pct
            remaining = 0.0
            break
        realized += ratio * pct
        remaining -= ratio
    if remaining > 0:
        if low_pnl <= sl_pct:
            realized += remaining * sl_pct
        else:
            realized += remaining * open_pnl
    reason = "take_profit" if credited else ("stop_loss" if low_pnl <= sl_pct else "timeout")
    return reason, realized
```

- [ ] **Step 4: 통과 확인**

Run: `python -m pytest test_counterfactual_daily.py -k exit -v`
Expected: PASS (7 passed)

- [ ] **Step 5: 커밋**

```bash
git add -A && git commit -m "feat(tuning): counterfactual_daily 청산 시뮬(갭인식 보수+optimistic)"
```

---

## Task 5: ⑤ run_backtest + summarize (순수, 합성 데이터 테스트)

**Files:**
- Modify: `counterfactual_daily.py`
- Test: `test_counterfactual_daily.py`

`run_backtest(strategy, candles_by_code, entry_cfg, exit_cfg, cost, optimistic) -> list[Trade]`:
각 종목 캔들을 오름차순으로 두고 i=need..len-2 순회(마지막 바는 익일 청산바 필요해서 제외).
진입 성립 시 entry=close, 익일 nb=candles[i+1]로 청산 → Trade. 한 종목당 한 번 진입하면 다음 i로(중복 진입 허용: 매 신호마다 독립 round-trip — 오버나이트라 보유 1일, 다음날 또 신호면 또 진입).

- [ ] **Step 1: 실패 테스트**

```python
def test_run_backtest_and_summarize():
    # pullback 진입 1건 발생하도록 21봉 + 익일바 1개(총 22)
    s = [C(f"x{i:03d}", 10000, 10000, 10000, 10000, 10_000_000) for i in range(21)]
    s.append(C("entryd", 10300, 11500, 10200, 10500, 10_000_000))  # i=21 진입일
    s.append(C("exitd", 10500, 10800, 10450, 10700, 9_000_000))    # i=22 익일 청산바
    trades = cfd.run_backtest(
        "pullback", {"005930": s},
        cfd.ENTRY_DEFAULTS["pullback"], cfd.EXIT_DEFAULTS["pullback"],
        cost=0.0033, optimistic=False,
    )
    assert len(trades) == 1
    t = trades[0]
    assert t.entry_price == 10500 and t.exit_reason == "timeout"
    # 보수 timeout = 시가 프록시 (10500-10500)/10500 = 0
    assert round(t.gross_pct, 4) == 0.0
    assert round(t.net_pct, 4) == round(-0.0033, 4)  # 비용만
    summ = cfd.summarize(trades)
    assert summ["n"] == 1
    assert "timeout" in summ["reasons"]


def test_run_backtest_no_entry():
    s = [C(f"x{i:03d}", 10000, 10000, 10000, 10000, 10_000_000) for i in range(23)]
    trades = cfd.run_backtest(
        "pullback", {"x": s}, cfd.ENTRY_DEFAULTS["pullback"],
        cfd.EXIT_DEFAULTS["pullback"], cost=0.0033, optimistic=False)
    assert trades == []
    assert cfd.summarize(trades)["n"] == 0
```

- [ ] **Step 2: 실패 확인**

Run: `python -m pytest test_counterfactual_daily.py -k "run_backtest or summarize" -v`
Expected: FAIL ("has no attribute 'run_backtest'")

- [ ] **Step 3: 구현**

```python
def _min_history(strategy, entry_cfg):
    if strategy == "pullback":
        return max(entry_cfg["ma_long"], 20)
    if strategy == "closing_price":
        return max(entry_cfg["ma_period"], 20)
    return max(entry_cfg["high_lookback"], 20)


def run_backtest(strategy, candles_by_code, entry_cfg, exit_cfg, cost, optimistic):
    entry_fn = ENTRY_FUNCS[strategy]
    sl_pct, levels = exit_cfg["sl_pct"], exit_cfg["levels"]
    need = _min_history(strategy, entry_cfg)
    trades = []
    for code, candles in candles_by_code.items():
        if len(candles) < need + 2:
            continue
        for i in range(need, len(candles) - 1):
            ok, _snap = entry_fn(candles, i, entry_cfg)
            if not ok:
                continue
            entry = candles[i].close
            nb = candles[i + 1]
            if entry <= 0:
                continue
            reason, gross = simulate_overnight_exit(entry, nb, sl_pct, levels, optimistic)
            gap = (nb.open - entry) / entry
            trades.append(Trade(
                strategy=strategy, stock_code=code,
                entry_date=candles[i].date, entry_price=entry,
                exit_date=nb.date, exit_reason=reason,
                gross_pct=gross, net_pct=gross - cost, gap_pct=gap,
            ))
    return trades


def summarize(trades):
    n = len(trades)
    if n == 0:
        return {"n": 0, "win_pct": 0.0, "avg_net": 0.0, "sum_net_krw": 0, "reasons": {}}
    wins = sum(1 for t in trades if t.net_pct > 0)
    reasons = {}
    for t in trades:
        reasons[t.exit_reason] = reasons.get(t.exit_reason, 0) + 1
    return {
        "n": n,
        "win_pct": wins / n * 100,
        "avg_net": sum(t.net_pct for t in trades) / n,
        "sum_net_krw": int(sum(t.net_pct * CAPITAL_PER_TRADE for t in trades)),
        "reasons": reasons,
    }
```

- [ ] **Step 4: 통과 확인**

Run: `python -m pytest test_counterfactual_daily.py -k "run_backtest or summarize" -v`
Expected: PASS (2 passed)

- [ ] **Step 5: 커밋**

```bash
git add -A && git commit -m "feat(tuning): counterfactual_daily run_backtest + summarize"
```

---

## Task 6: ⑥ 스윕 (진입 임계값 / 청산 / 갭분포)

**Files:**
- Modify: `counterfactual_daily.py`
- Test: `test_counterfactual_daily.py`

- [ ] **Step 1: 실패 테스트**

```python
def _two_entry_codes():
    # pullback 진입 2건(코드 2개), 각각 익일바 포함
    def series(hc_high):
        s = [C(f"x{i:03d}", 10000, 10000, 10000, 10000, 10_000_000) for i in range(21)]
        s.append(C("e", 10300, hc_high, 10200, 10500, 10_000_000))
        s.append(C("x", 10500, 10800, 10450, 10700, 9_000_000))
        return s
    return {"A": series(11500), "B": series(13500)}  # B는 고가변동 +35%


def test_sweep_entry_high_change_max():
    cbc = _two_entry_codes()
    rows = cfd.sweep_entry(
        "pullback", cbc, cfd.ENTRY_DEFAULTS["pullback"],
        cfd.EXIT_DEFAULTS["pullback"], "high_change_max", [0.20, 1.0],
        cost=0.0033, optimistic=False)
    by_val = {r["value"]: r for r in rows}
    # high_change_max=0.20 → B(+35%) 탈락, A(+15%)만 진입 = 1건
    assert by_val[0.20]["n"] == 1
    assert by_val[1.0]["n"] == 2


def test_gap_distribution():
    s = [C(f"x{i:03d}", 10000, 10000, 10000, 10000, 10_000_000) for i in range(21)]
    s.append(C("e", 10300, 11500, 10200, 10500, 10_000_000))
    s.append(C("x", 9975, 10800, 9900, 10700, 9_000_000))  # 갭 -5%
    trades = cfd.run_backtest("pullback", {"A": s}, cfd.ENTRY_DEFAULTS["pullback"],
                              cfd.EXIT_DEFAULTS["pullback"], 0.0033, False)
    dist = cfd.gap_distribution(trades)
    assert dist["n"] == 1
    assert dist["gap_down_pct"] == 100.0  # 전부 갭다운
```

- [ ] **Step 2: 실패 확인**

Run: `python -m pytest test_counterfactual_daily.py -k "sweep or gap_distribution" -v`
Expected: FAIL ("has no attribute 'sweep_entry'")

- [ ] **Step 3: 구현**

```python
def sweep_entry(strategy, candles_by_code, base_entry_cfg, exit_cfg, param, values,
                cost, optimistic):
    rows = []
    for v in values:
        cfg = dict(base_entry_cfg, **{param: v})
        trades = run_backtest(strategy, candles_by_code, cfg, exit_cfg, cost, optimistic)
        s = summarize(trades)
        rows.append({"value": v, **s})
    return rows


def sweep_exit(strategy, candles_by_code, entry_cfg, base_exit_cfg, param, values,
               cost, optimistic):
    rows = []
    for v in values:
        ecfg = dict(base_exit_cfg, **{param: v})
        trades = run_backtest(strategy, candles_by_code, entry_cfg, ecfg, cost, optimistic)
        s = summarize(trades)
        rows.append({"value": v, **s})
    return rows


def gap_distribution(trades):
    n = len(trades)
    if n == 0:
        return {"n": 0, "gap_down_pct": 0.0, "buckets": {}}
    buckets = {"<=-5%": 0, "-5~-2%": 0, "-2~0%": 0, "0~2%": 0, ">2%": 0}
    downs = 0
    for t in trades:
        g = t.gap_pct
        if g < 0:
            downs += 1
        if g <= -0.05:
            buckets["<=-5%"] += 1
        elif g <= -0.02:
            buckets["-5~-2%"] += 1
        elif g < 0:
            buckets["-2~0%"] += 1
        elif g < 0.02:
            buckets["0~2%"] += 1
        else:
            buckets[">2%"] += 1
    return {"n": n, "gap_down_pct": downs / n * 100, "buckets": buckets}
```

- [ ] **Step 4: 통과 확인**

Run: `python -m pytest test_counterfactual_daily.py -k "sweep or gap_distribution" -v`
Expected: PASS (2 passed)

- [ ] **Step 5: 전체 단위테스트 통과 확인 + 커밋**

Run: `python -m pytest test_counterfactual_daily.py -v`
Expected: PASS (전체)

```bash
git add -A && git commit -m "feat(tuning): counterfactual_daily 스윕(진입/청산/갭분포)"
```

---

## Task 7: I/O 계층 + main 배선

**Files:**
- Modify: `counterfactual_daily.py`

이 계층은 KIS·DB·Redis I/O라 로컬 단위테스트 불가 — 컨테이너 실행으로 검증. `import app.bootstrap` 등 app 임포트는 **함수 안에서 지연 임포트**해 순수함수 테스트(로컬)가 깨지지 않게 한다.

- [ ] **Step 1: I/O 함수 + report + main 작성 (파일 끝에 추가)**

```python
SWEEP_PARAMS = {
    "pullback": [("high_change_max", [0.15, 0.18, 0.20, 0.25, 1.0])],
    "closing_price": [("high_change_min", [0.12, 0.15, 0.18, 0.20]),
                      ("volume_ratio_max", [0.3, 0.4, 0.5, 0.7])],
    "breakout": [("max_change_rate", [0.15, 0.20, 0.25]),
                 ("volume_ratio_min", [1.5, 2.0, 3.0])],
}
SL_SWEEP = [-0.03, -0.04, -0.05, -0.06, -0.08]


async def load_universe(limit):
    from app.domains.stock.master_loader import load_stock_master
    master = await load_stock_master()
    kospi = sorted([s for s in master if s["market"] == "kospi"], key=lambda x: x["code"])
    return kospi[:limit]


async def fetch_candles(kis, code, start, end):
    daily = await kis.get_daily_price_range(code, start_date=start, end_date=end, period="D")
    rows = [DailyCandle(date=d.date, open=d.open_price, high=d.high_price,
                        low=d.low_price, close=d.close_price, volume=d.volume)
            for d in daily if d.close_price > 0]
    rows.sort(key=lambda c: c.date)  # 오름차순(과거→최신)
    return rows


async def fetch_all_candles(kis, universe, start, end):
    out = {}
    for item in universe:
        try:
            rows = await fetch_candles(kis, item["code"], start, end)
            if rows:
                out[item["code"]] = rows
        except Exception as e:
            print(f"# fetch 실패 {item['code']}: {e}", file=sys.stderr)
    return out


async def load_live_config(strategy):
    """strategy_config 에서 진입/청산 임계값 로드. 실패·부재 시 기본값."""
    entry = dict(ENTRY_DEFAULTS[strategy])
    exit_cfg = dict(EXIT_DEFAULTS[strategy])
    try:
        from sqlalchemy import select
        from app.common.database import async_session_factory
        from app.domains.setting.models import StrategyConfig  # 실제 모델 경로는 구현 시 확인
        name_map = {"pullback": "pullback_strategy",
                    "closing_price": "closing_price_strategy",
                    "breakout": "breakout_strategy"}
        async with async_session_factory() as db:
            row = (await db.execute(
                select(StrategyConfig).where(StrategyConfig.name == name_map[strategy])
            )).scalar_one_or_none()
            if row and isinstance(row.config, dict):
                for k in entry:
                    if k in row.config:
                        entry[k] = row.config[k]
    except Exception as e:
        print(f"# live config 로드 실패({strategy}), 기본값 사용: {e}", file=sys.stderr)
    return entry, exit_cfg


def format_report(strategy, baseline, sweeps, exit_sweep, gap, optimistic):
    L = []
    mode = "OPTIMISTIC(상한)" if optimistic else "CONSERVATIVE(하한)"
    L.append(f"\n===== {strategy} [{mode}] =====")
    b = baseline
    L.append(f"[베이스라인] N={b['n']} 승률={b['win_pct']:.1f}% "
             f"평균net={b['avg_net']*100:+.3f}% 순손익={b['sum_net_krw']:,}원 "
             f"청산={b['reasons']}")
    for param, rows in sweeps:
        L.append(f"\n[진입 스윕] {param}")
        best = max((r for r in rows if r["n"] >= 20), key=lambda r: r["sum_net_krw"], default=None)
        for r in rows:
            star = " ★" if best and r["value"] == best["value"] else ""
            L.append(f"  {param}={r['value']}: N={r['n']} 승={r['win_pct']:.1f}% "
                     f"net평균={r['avg_net']*100:+.3f}% 합={r['sum_net_krw']:,}{star}")
    L.append("\n[청산 SL 스윕] (SL 튜닝 효용 검증)")
    for r in exit_sweep:
        L.append(f"  sl={r['value']}: N={r['n']} 승={r['win_pct']:.1f}% "
                 f"net평균={r['avg_net']*100:+.3f}% 합={r['sum_net_krw']:,}")
    L.append(f"\n[갭다운 노출] N={gap['n']} 갭다운={gap['gap_down_pct']:.1f}% 버킷={gap['buckets']}")
    return "\n".join(L)


async def run_strategy(kis, strategy, candles_by_code, cost, optimistic):
    entry_cfg, exit_cfg = await load_live_config(strategy)
    baseline = summarize(run_backtest(strategy, candles_by_code, entry_cfg, exit_cfg, cost, optimistic))
    sweeps = [(param, sweep_entry(strategy, candles_by_code, entry_cfg, exit_cfg,
                                  param, vals, cost, optimistic))
              for param, vals in SWEEP_PARAMS[strategy]]
    exit_sweep = sweep_exit(strategy, candles_by_code, entry_cfg, exit_cfg,
                            "sl_pct", SL_SWEEP, cost, optimistic)
    trades = run_backtest(strategy, candles_by_code, entry_cfg, exit_cfg, cost, optimistic)
    gap = gap_distribution(trades)
    return format_report(strategy, baseline, sweeps, exit_sweep, gap, optimistic)


async def main():
    import app.bootstrap  # noqa: F401
    from redis.asyncio import from_url
    from app.external.kis.auth import KisAuth
    from app.external.kis.domestic_stock import KisDomesticStock
    from app.external.kis.rest_client import KisRestClient

    args = _parse_args()
    end = args.end or datetime.now().strftime("%Y%m%d")
    start = args.start or (datetime.strptime(end, "%Y%m%d") - timedelta(days=730)).strftime("%Y%m%d")
    strategies = STRATEGIES if args.strategy == "all" else (args.strategy,)

    redis_client = from_url(os.getenv("REDIS_URL", "redis://auto-stock-redis:6379/0"),
                            decode_responses=True)
    kis = KisDomesticStock(KisRestClient(KisAuth(redis_client=redis_client, mode=args.mode)))

    universe = await load_universe(args.universe)
    print(f"# 유니버스={len(universe)} 기간={start}~{end} 비용={args.cost} "
          f"optimistic={args.optimistic}")
    candles_by_code = await fetch_all_candles(kis, universe, start, end)
    print(f"# 캔들 확보 종목={len(candles_by_code)}")

    for st in strategies:
        print(await run_strategy(kis, st, candles_by_code, args.cost, args.optimistic))

    print("\n# 한계: 청산=익일 단일바 근사(갭 정확/장중 SL우선 보수/타임아웃=시가). "
          "절대 P&L 하한, 상대 비교 유효. 유니버스=마스터 상위N(과거 rank 부재). "
          "동일 데이터 임계값 탐색 → 과적합, forward 확인 전 운영 금지.")


if __name__ == "__main__":
    asyncio.run(main())
```

- [ ] **Step 2: 로컬 임포트 안전성 확인 (app 임포트가 모듈 로드를 깨지 않는지)**

Run: `cd .claude/skills/strategy-tuning-analysis/scripts && python -c "import importlib.util,pathlib; s=importlib.util.spec_from_file_location('cfd','counterfactual_daily.py'); m=importlib.util.module_from_spec(s); s.loader.exec_module(m); print('OK', m.SWEEP_PARAMS['pullback'])"`
Expected: `OK [('high_change_max', [0.15, 0.18, 0.2, 0.25, 1.0])]` — app 임포트가 main()/함수 내부 지연 임포트라 모듈 로드는 성공.

- [ ] **Step 3: 전체 단위테스트 재확인**

Run: `python -m pytest test_counterfactual_daily.py -v`
Expected: PASS (전체 — I/O 추가가 순수함수 테스트를 깨지 않음)

- [ ] **Step 4: 모델 경로 확인 메모 처리**

`load_live_config`의 `from app.domains.setting.models import StrategyConfig`와 `name_map` 값은 구현 시 실제 테이블/모델로 확인한다(grep `class StrategyConfig`, strategy_config row의 `name` 컬럼 값). 확인 전까지는 except 폴백으로 기본값이 쓰이므로 동작은 안전. 실제 컨테이너 실행(Task 7 Step 5)에서 "live config 로드 실패" 경고가 뜨면 경로를 고친다.

- [ ] **Step 5: 커밋 (컨테이너 실행 검증은 머지 후 사용자 단계)**

```bash
git add -A && git commit -m "feat(tuning): counterfactual_daily I/O 계층 + main 배선"
```

> 컨테이너 스모크 실행(사용자/배포 단계): `--strategy closing_price --universe 50` 로 소표본 먼저 돌려 N>0·포맷·live config 경고 여부 확인 후 `--universe 200` 전량.

---

## Task 8: 스킬·리서치 문서에 등록

**Files:**
- Modify: `.claude/skills/strategy-tuning-analysis/SKILL.md`
- Modify: `docs/strategy-research.md`

- [ ] **Step 1: SKILL.md 에 counterfactual_daily 섹션 추가**

`### 스캘핑 임계값 카운터팩추얼 (counterfactual_scalping.py)` 섹션 바로 뒤에 추가:
```markdown
### 일봉 전략 카운터팩추얼 (`counterfactual_daily.py`)

pullback·closing_price·breakout(오버나이트 일봉 전략)의 진입 임계값·청산룰(SL/TP/timeout)·사이징을
**일봉으로 반사실 시뮬**한다. 스캘핑과 달리 이 셋은 호가/체결강도가 필요 없어 진입 조건이 일봉
OHLCV로 100% 재구성된다. 청산은 "전일 종가 매수 → 익일 단일 바" 모델(갭=정확, 장중 SL우선 보수,
타임아웃=시가 프록시). KOSPI 마스터 상위 N(기본 200)을 2년치 일봉으로 재스캔해 표본을 확보한다.

\```bash
scp -i ~/.ssh/oracle_key .../scripts/counterfactual_daily.py ubuntu@<oracle>:/tmp/cfd.py
ssh -i ~/.ssh/oracle_key ubuntu@<oracle> \
  "docker cp /tmp/cfd.py auto-stock-api:/app/cfd.py && \
   docker exec -w /app auto-stock-api python cfd.py --universe 200"
# --strategy / --optimistic(상한밴드) / --start --end / 끝나면 정리
\```

출력: 전략별 베이스라인(N·승률·net·청산사유) + 진입 임계값 스윕(★=최소표본 중 net합 최대) +
**SL 스윕**("SL 튜닝 무의미" 가설 직접 검증) + **갭다운 노출 분포**(사이징 근거). 이 출력을 문서
**4번**의 근거로 쓴다. 기본은 보수 하한, `--optimistic`으로 상한을 같이 봐 밴드를 만든다.

한계: ①진입=완성 일봉(종가≈15:20 호가) 재구현 — 스캐너 장중 스냅샷과 미세 차이. ②장중 청산경로
근사(갭 정확, 그 외 보수). ③유니버스=마스터 상위N(과거 rank API 부재) — 게이트가 자기선택.
④동일 데이터 임계값 탐색 → 과적합, forward 확인 전 운영 금지. 표본·방향성 얇으면 §4에 "관찰됨, 데이터 더 필요".
```

- [ ] **Step 2: SKILL.md 데이터 수집 도구 매핑 한 줄 추가**

`## 데이터 수집` 도입부(번들 스크립트 설명) 부근에, 전략별 반사실 도구 매핑을 명시:
```markdown
**반사실 도구 (전략별)**: scalping→`counterfactual_scalping.py`(틱 forward), pullback·closing_price·breakout→`counterfactual_daily.py`(일봉 재스캔). daytrading은 분봉 데이터 부족으로 반사실 불가 — `analyze_strategy_pnl.py`의 [GE]·[6]·[5]·[R] 상관분석까지만(§4는 "관찰됨/instrumentation gap"으로). swing(일봉)은 신규 발굴이면 `shadow_*.py`(→research.md).
```

- [ ] **Step 3: strategy-research.md "백테스트 가능성 메모" 갱신**

`## 백테스트 가능성 메모 (스캘핑·데이트레이딩)` 표에서 데이트레이딩 행 아래/주석에, daily 전략 가능 사실을 추가:
```markdown
> **갱신 2026-06-01**: pullback·closing_price·breakout(오버나이트 일봉 전략)은 진입이 일봉 OHLCV로
> 100% 재구성돼 `counterfactual_daily.py`로 반사실 백테스트 가능(2년 재스캔). 청산은 익일 단일바
> 갭인식 근사. daytrading만 분봉 데이터 부족으로 여전히 불가(분봉 수집 누적 대기).
```

- [ ] **Step 4: 커밋**

```bash
git add .claude/skills/strategy-tuning-analysis/SKILL.md docs/strategy-research.md
git commit -m "docs(tuning): counterfactual_daily 스킬·리서치 문서 등록"
```

---

## 자가 검토 결과

- **스펙 커버리지**: 설계 6유닛 → Task1(데이터/CLI)·Task2(②지표)·Task3(③진입)·Task4(④청산)·Task5(⑤백테스트/요약)·Task6(스윕)·Task7(⑥출력+I/O). 능력 매트릭스 등록=Task8. caveat은 docstring+format_report 푸터+SKILL.md 3곳. ✅
- **플레이스홀더**: `load_live_config`의 모델 경로만 미확정 — Task7 Step4에서 명시적으로 "구현 시 grep 확인, 폴백 안전"으로 처리(코드는 except 폴백 포함). 그 외 전부 실제 코드.
- **타입 일관성**: `simulate_overnight_exit`는 전 태스크에서 `(reason, gross)` 반환 일관. `run_backtest`→`Trade`→`summarize`/`gap_distribution` 필드명(`net_pct`,`gap_pct`,`exit_reason`) 일관. `ENTRY_FUNCS`/`EXIT_DEFAULTS`/`SWEEP_PARAMS` 키=`STRATEGIES` 일관.
- **검증 한계**: Task7 I/O는 로컬 단위테스트 불가 → 컨테이너 스모크(머지 후 사용자 단계)로 검증. 순수 로직(Task2~6)은 전부 로컬 pytest 커버.
