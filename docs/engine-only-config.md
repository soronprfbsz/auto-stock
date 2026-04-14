# Engine-Only Config Values

seeds.py(DB)에 노출되지 않고 엔진 코드에서만 사용되는 설정값 목록.
이 값들은 하드코딩 또는 엔진 내부 기본값으로만 존재하며, UI/seeds를 통한 변경이 불가능하다.

> 감사 기준일: 2026-04-14

---

## scalping

| 키 | 기본값 | 설명 |
|---|---|---|
| `stop_loss_reentry_cooldown_minutes` | 15 | 손절 후 재진입 쿨다운 (분) |
| `fast_fail_reentry_cooldown_minutes` | 3 | 빠른 실패 후 재진입 쿨다운 (분) |
| `max_open_drop_pct` | -0.01 | 시가 대비 과도 하락 차단 |
| `regime_filter_enabled` | True | 레짐 필터 활성화 |
| `market_crash_threshold` | -0.015 | KOSPI 급락 기준 |
| `adx_trending_threshold` | 25.0 | ADX 하락추세 기준 |
| `adx_min_candles` | 30 | ADX 계산 최소 캔들 수 |
| `max_gap_down_pct` | -0.02 | 시가 갭하락 기준 |

---

## daytrading (screening 섹션)

| 키 | 기본값 | 설명 |
|---|---|---|
| `min_trading_value` | 30,000,000,000 | 최소 거래대금 |
| `min_volume_change_ratio` | 2.0 | 최소 거래량변화비 |
| `min_change_rate` | 0.02 | 최소 등락률 |
| `max_change_rate` | 0.10 | 최대 등락률 |
| `max_spread_pct` | 0.01 | 최대 스프레드 |
| `scan_pool_size` | 100 | 스캔 풀 크기 |
| `market_crash_threshold` | -0.015 | KOSPI 급락 기준 |
| `index_flat_threshold` | 0.001 | KOSPI 평탄 기준 |
| `vkospi_caution_threshold` | 28 | VKOSPI 주의 기준 |
| `vkospi_block_threshold` | 35 | VKOSPI 차단 기준 |

---

## closing_price (scanner 섹션)

| 키 | 기본값 | 설명 |
|---|---|---|
| `volume_ratio_max` | 1.0 | 거래량비율 상한 |
| `high_change_min` | 0.07 | 최소 급등폭 |
| `ma_period` | 60 | 이평선 기간 |
| `min_trading_value` | 500,000,000 | 최소 거래대금 |
| `bb_period` | 20 | 볼린저밴드 기간 |
| `bb_num_std` | 2.0 | 볼린저밴드 표준편차 |
| `max_candidates` | 10 | 최대 후보 수 |
| `scan_universe_limit` | 120 | 스캔 유니버스 크기 |

---

## breakout (scanner 섹션)

| 키 | 기본값 | 설명 |
|---|---|---|
| `min_change_rate` | 0.03 | 최소 등락률 |
| `max_change_rate` | 0.25 | 최대 등락률 |
| `volume_ratio_min` | 1.5 | 최소 거래량배수 |
| `close_vs_high_min` | 0.93 | 종가/고가 최소비율 |
| `close_vs_high_exclude` | 0.90 | 제외 기준 |
| `high_lookback` | 20 | 신고가 기준기간 |
| `min_trading_value` | 500,000,000 | 최소 거래대금 |
| `max_candidates` | 10 | 최대 후보 수 |
| `scan_universe_limit` | 120 | 스캔 유니버스 크기 |

---

## pullback (scanner 섹션)

| 키 | 기본값 | 설명 |
|---|---|---|
| `high_change_min` | 0.07 | 최소 급등폭 |
| `pullback_min` | 0.05 | 최소 눌림폭 |
| `pullback_max` | 0.10 | 최대 눌림폭 |
| `min_trading_value` | 50,000,000,000 | 최소 거래대금 |
| `ma_short` | 5 | 단기 이평선 |
| `ma_long` | 20 | 장기 이평선 |
| `max_bearish_candles` | 3 | 최대 음봉 수 |
| `min_score` | 50 | 최소 점수 |
| `max_candidates` | 10 | 최대 후보 수 |
| `scan_universe_limit` | 120 | 스캔 유니버스 크기 |

---

## swing

| 키 | 기본값 | 설명 |
|---|---|---|
| `no_reaction` (exit_rules) | days, min_profit_pct | 무반응 청산 조건 |
| `partial_take_profit_pct` / `sell_ratio` | levels 배열 | 분할 익절 레벨 |

---

## swing_rsi_momentum

| 키 | 기본값 | 설명 |
|---|---|---|
| `rsi_momentum.min_3m_performance` | 0.0 | 최소 3개월 성과 |
| `scan_universe_limit` | 300 | 스캔 유니버스 크기 |
| `soft_stop_pct` | -0.05 | 소프트 손절 |
