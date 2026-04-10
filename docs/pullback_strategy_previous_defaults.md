# Dante(눌림목반등) 이전 기본 설정

2026-04-10 기준으로 눌림목반등 후보 수를 줄이고 품질을 높이기 위해 기본 필터를 강화했다.

## 변경 전 설정

아래 값은 변경 전 스캐너 기본 seed 값이다.

```json
{
  "scanner": {
    "high_change_min": 0.07,
    "pullback_min": 0.04,
    "pullback_max": 0.12,
    "min_trading_value": 25000000000,
    "ma_short": 5,
    "ma_long": 20,
    "max_bearish_candles": 3,
    "max_candidates": 10
  }
}
```

## 변경 후 설정

현재 기본값은 아래와 같다.

```json
{
  "scanner": {
    "high_change_min": 0.07,
    "pullback_min": 0.05,
    "pullback_max": 0.10,
    "min_trading_value": 50000000000,
    "ma_short": 5,
    "ma_long": 20,
    "max_bearish_candles": 3,
    "min_score": 50,
    "max_candidates": 10
  }
}
```

## 복원 방법

후보가 너무 적어지거나 매수 기회가 과도하게 줄면 `backend/app/common/seeds.py`의 `pullback_strategy.config.scanner`를 변경 전 설정으로 되돌린 뒤 기본값 복원을 실행한다.

운영 DB에 직접 반영할 때도 같은 JSON 값을 `pullback_strategy`의 `config.scanner`에 적용하면 된다.
