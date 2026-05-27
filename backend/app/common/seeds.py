"""기본 전략 설정 시드 데이터"""

from sqlalchemy import select

from sqlalchemy.ext.asyncio import AsyncSession

from app.domains.setting.models import StrategyConfig

SEED_CONFIGS = [
    {
        "name": "swing_strategy",
        "display_name": "스윙(공시)",
        "category": "strategy",
        "color": "blue",
        "sort_order": 2,
        "scan_tag": None,
        "is_active": True,
        "config": {
            "strategy_type": "swing",
            "engine_type": "swing",
            "capital_allocation_pct": 0.05,
            "max_hold_days": 10,
            "stop_loss_pct": -0.05,
            "take_profit_pct": 0.10,
            "partial_take_profit_pct": 0.06,
            "partial_take_profit_ratio": 0.5,
            "no_reaction_days": 3,
            "max_holdings": 7,
            "min_ai_score": 15,
            "gap_limit_pct": 0.08,
            "dart_polling_interval_sec": 120,
            "exit_rules": {
                "stop_loss": {"is_enabled": True, "mode": "fixed", "pct": -0.05},
                "take_profit": {"is_enabled": True, "mode": "fixed", "pct": 0.10},
                "partial_take_profit": {
                    "is_enabled": True,
                    "levels": [{"pct": 0.06, "sell_ratio": 0.5}],
                },
                "trailing_stop": {"is_enabled": False},
                "max_hold": {"is_enabled": True, "mode": "days", "value": 10},
                "no_reaction": {"is_enabled": True, "days": 3, "min_profit_pct": 0.01},
                "fast_fail": {"is_enabled": False},
                "force_exit": {"is_enabled": False},
            },
            "position_sizing": {
                "min_ratio": 0.25,
                "base_ratio": 0.35,
                "max_ratio": 0.50,
                "tier_max_threshold": 80,
                "tier_base_threshold": 50,
            },
            "risk": {
                "max_concurrent_holdings": 7,
            },
            "guide": {
                "summary": (
                    "DART 공시(잠정실적, 수주, 자사주 매입 등)를 AI가 분석하여 1~2주 보유 스윙 매매를 수행합니다."
                ),
                "buyTiming": (
                    "장 종료 후 16시에 당일 공시를 수집하고 AI가 100점 만점으로 점수화합니다. "
                    "50점 이상 종목을 다음 날 09:45에 매수합니다."
                ),
                "holdTiming": "매일 14시에 보유 종목의 현재가를 확인하여 손절/익절/기간만료 조건을 체크합니다.",
                "sellTiming": "손절 -5% / 익절 +10% / 최대 보유 10거래일 중 하나에 해당하면 매도합니다.",
            },
        },
    },
    {
        "name": "scalping_strategy",
        "display_name": "스캘핑",
        "category": "strategy",
        "color": "red",
        "sort_order": 0,
        "scan_tag": None,
        # 2026-05-27: scalping_morning(오전 눌림목/VWAP) 전략으로 대체, 운영 중단.
        "is_active": False,
        "config": {
            "strategy_type": "scalping",
            "engine_type": "scalping",
            "capital_allocation_pct": 0.10,
            "min_signal_count": 2,
            "min_buy_signal_count": 2,
            "max_opposing_signals": 1,
            "min_data_length": 5,
            # 종목당 1일 최대 진입 횟수. 2026-05-15 휴림로봇 사고에서 같은 떨어지는 칼날에
            # 3회 반복 손절(-3% 누적) 발생 → 4 → 3 으로 단축. 정상 익절-재진입 1회는 허용.
            "max_daily_entries_per_stock": 3,
            "stop_loss_reentry_cooldown_minutes": 15,
            "fast_fail_reentry_cooldown_minutes": 3,
            # 품질 필터
            "max_open_drop_pct": -0.01,
            "min_trading_value": 300000000,
            "max_spread_pct": 0.015,
            "min_top_bid_ask_ratio": 1.1,
            "min_top3_bid_ask_ratio": 1.05,
            # 레짐 필터 (모멘텀 눌림목 전략 기반)
            "regime_filter_enabled": True,
            "market_crash_threshold": -0.015,  # KOSPI ≤ -1.5% → 전체 차단
            "adx_trending_threshold": 25.0,  # -DI > +DI이면서 ADX > 25 → 하락 추세 차단
            "adx_min_candles": 30,
            "max_gap_down_pct": -0.02,  # 시가 갭하락 -2% 이상 → 당일 차단
            "skip_ai": False,
            # 지표 파라미터 (모멘텀 눌림목 최적화)
            "indicators": {
                # RSI: 9기간 / 임계값 ≤35 (5기간 ≤30 보다 안정적이고 빈도 적정)
                "rsi": {"period": 9, "oversold": 35, "overbought": 70},
                # MACD: 단기 민감 설정 유지 (1분봉 스캘핑용), 보조 신호로 사용
                "macd": {"fast": 5, "slow": 13, "signal": 6},
                # VWAP: 1.0% 이탈 기준 (0.3%는 정상 변동 범위 내로 변별력 없음)
                "vwap": {"min_bars": 5, "deviation_threshold": 1.0, "direction_filter": False},
                # Volume Ratio: 2.0x 이상 (1.5x는 통계적 유의성 부족)
                "volume_ratio": {"ma_period": 20, "threshold": 2.0},
                # 볼린저밴드: 핵심 지표로 사용 (20기간 2σ 유지)
                "bollinger": {"period": 20, "num_std": 2.0},
                "atr": {"period": 14},
            },
            # 스캘핑은 tick_exit_rules._SIGNAL_EXIT_PARAMS에서 신호별 차등 TP/SL 적용
            # DB exit_rules는 UI 표시용 대표값만 유지 (실제 동작은 코드 하드코딩)
            "exit_rules": {
                "take_profit": {"is_enabled": True, "mode": "fixed", "pct": 0.01},
                "stop_loss": {"is_enabled": True, "mode": "fixed", "pct": -0.005},
                "max_hold": {"is_enabled": True, "mode": "minutes", "value": 3},
            },
            "screener": {
                "polling_interval_sec": 60,
                "min_volume_change_rate": 100.0,
                "min_change_rate": 2.0,
                "max_change_rate": 15.0,
                "max_price": 500000,
                # 저가주 차단 (호가단위 비율 큰 종목 — 1800원+5원호가 = 0.28%/tick →
                # 시장가 매수 슬리피지가 TP threshold 의 큰 부분을 까먹음).
                # 운영 데이터(2026-05-04 대창 012800 6진입 5손실) 기반.
                "min_price": 3000,
                # 300M → 1B: 저가주가 거래량 많아 통과하던 패턴 차단.
                "min_trading_value": 1000000000,
                # momentum_exception 우회 경로의 거래대금도 100M → 300M 로 강화.
                "momentum_exception_min_trading_value": 300000000,
                "max_spread_pct": 0.015,
                "quality_check_limit": 4,
                "quality_cache_ttl_sec": 180,
                "candidate_retention_sec": 300,
                "max_candidates": 20,
            },
            # 틱 평가 스크리닝 임계값 (DB→tick_evaluator 주입)
            "tick_screening": {
                "min_change_pct": 0.8,  # 전일 대비 최소 상승률 (%)
                # 체결강도 최소값. 130=매우 강한 우위, 120=강한 우위, 110=우위 확실, 100=균형.
                # 2026-05-15 단조성 분석 (entry_rejected 14일치):
                # - 90-99 구간: avg_3m -0.30%, 익절률 15% (보호 효과 ↑)
                # - 100-104 구간: avg_3m +0.26%, p50 +0.19%, 익절률 27.7% (가장 수익적)
                # - 105-109 구간: avg_3m -0.05% (중간)
                # 110 → 100: 가장 수익적인 100-104 구간을 통과시킨다.
                "min_exec_strength": 100.0,
                "max_change_pct": 27.0,  # 전일대비 이 비율(%) 이상 상승 종목은 상한가 근접 차단. TP_max 2%+슬리피지 감안 1.30/1.02−1≈27.45% 이하
                # 2026-05-15 게이트 효용성 분석: 0.5% 컷 차단 후
                # -1% 손실 비율 3%로 보호력 미약. 0.005 → 0.003.
                "min_volume_ratio": 0.003,  # 60초 거래량 / 일평균 거래량 최소 비율 (0.3%)
                # 당일 추세 게이트 — 하락 추세 종목 진입 차단
                # 2026-05-15 게이트 효용성 분석: 0.3% 컷 차단 후
                # 2분 평균 +0.13%, 35%가 +0.3% 이상 상승 → 보호력 없음. 0.003 → 0.008.
                "vwap_drop_block_pct": 0.008,  # VWAP 아래 이 비율 이상이면 차단 (0.8%)
                # 당일 고가/시가 이중 이탈 (둘 다 만족 시 차단 = 추세 전환 판정)
                # 하나만 위반이면 눌림목으로 간주해 통과. 눌림목 스캘핑 성격 유지.
                "day_drop_from_high_pct": -0.02,  # 고가 대비 -2%↓
                "day_drop_from_open_pct": -0.005,  # 시가 대비 -0.5%↓
                # 떨어지는 칼날 단독 차단 (마하세븐 "떨어지는 칼날은 잡지 마라").
                # day_open 위에 있어도 고점에서 이 비율 이상 하락이면 단독 차단.
                # 2026-05-15 휴림로봇(090710): drop_from_high=-10.48% 인데 drop_from_open=+3.46%
                # 라 day_downtrend AND 게이트 통과 → 같은 칼날 3회 반복 손절. -7% 로 봉쇄.
                "max_drop_from_high_single_pct": -0.07,
                # 대장주 판정 (마하세븐 "시장 주도주만") — 당일 고가 상승률 기준
                "min_day_high_change_pct": 0.03,  # 고가 기준 전일 대비 +3%↑ 필수
                # 장전 재료 급등 배제 (마하세븐 "기존 분석 종목만")
                # 전일 거래량 / 20일 평균 이 비율 미만이면 비활성 종목 → 배제
                "inactive_prev_day_ratio": 0.10,  # 10% 미만이면 배제
                # 1파 매수 (마하세븐 "고점 후 1차 눌림만") — 돌파 실패형 차단
                # 2026-05-15 게이트 효용성 분석: 14일 39건 차단 중 -1% 손실 사례 0건, 38%가 +0.3% 이상 상승,
                # 평균 +0.302% (전 게이트 최대 헛수고). 1 → 5 로 사실상 비활성화.
                "max_pullback_attempts_per_wave": 5,  # 고가 갱신 이후 눌림 N회까지만 허용
                # 5분봉 상승 추세 게이트 (마하세븐 "5분봉 차트로 추세 확인")
                # 장 시작 15분 미만(5분봉 3개 확보 전)은 엄격히 차단.
                "min_5m_up_candles": 2,  # 직전 3개 5분봉 중 N개 이상 양봉 (2=느슨, 3=엄격)
                "require_5m_rising_close": True,  # 최근 종가 > 이전 종가 요구
                # 실시간 유동성 필터 — 60초 동안 N틱 미만이면 호가 갱신 멈춘 종목으로 간주.
                # 운영 데이터(2026-05-04) 분석에서 LOSS 평균 117.6 ticks/min vs WIN 평균
                # 205.4 ticks/min 으로 유동성이 win/loss 의 강한 구분자임이 확인됨 → 60→120
                # 으로 상향. 1분 블랙리스트 후 활성화되면 자동 재평가.
                "min_tick_rate_per_min": 120,
                # 저가주 차단 (실시간 — screener 우회 momentum_exception 보호)
                "min_price": 3000,
                # 점심시간 진입 일시정지 (hhmm) — 저유동·저변동성 구간 신규 진입 차단.
                # 운영 DB 30일 분석: 스캘핑 trade 09:30~11:00 누적 +7.33 vs 11:30 이후 -8.63.
                # 11:15~13:30 차단, 13:30 오후장 재개. 보유 청산은 영향 없음. 0=비활성.
                "lunch_pause_start_hhmm": 1115,
                "lunch_pause_end_hhmm": 1330,
                # 종목별 연속 손절 단계별 cooldown (마하세븐: "꺾인 종목 대기")
                # 2회=N분, 3회=2N분, 4회 이상=장마감까지. 수익 시 즉시 리셋.
                "loss_streak_cooldown_min": 15,  # 2회째 cooldown 시작 단위 (분)
                "loss_streak_hard_limit": 4,  # 이 횟수 이상 시 당일 종료까지 차단
                # Blacklist TTL override (분 단위). 코드 default 는 low_tick_rate=1 분이지만
                # 운영 데이터(2026-05-13~14)에서 매시간 700~1,000건 누적되어 5/14 10시 이후
                # candidate 3,045건이 전부 reject → 거래 0건. 0=즉시 해제로 평가 재시도 회복.
                "blacklist_ttl_min": {"low_tick_rate": 0},
            },
            # 틱 청산 규칙 (신호별 TP/SL/timeout — UI에서 조정)
            "tick_exit": {
                # 마하세븐 정렬 (A안): 왕복 비용 약 0.3% 반영 Net R:R 재검증.
                # 모든 신호 R:R 2:1 유지, -1~2% 손절 원칙에 맞춰 체류 여유 확대.
                # timeout: 운영 데이터(2026-04-30~05-04) 분석에서 timeout 직후 5분 내
                # +2~3.86% 추가 상승 케이스 다수 → 보수 120→180s, 공격 180→240s 로
                # 모멘텀 시작 직전 cut 차단. 진입 직후 흔들림 흡수 + 추세 확인 시간 확보.
                "orderbook_imbalance": {"tp": 0.012, "sl": -0.006, "timeout": 180},
                "strength_surge": {"tp": 0.012, "sl": -0.006, "timeout": 180},
                "range_bottom_entry": {"tp": 0.018, "sl": -0.009, "timeout": 180},
                # 2026-05-15 14일 trade 분석: TP 2% 도달 13%(3/23), SL 39%. net 비용 0.3% 반영 시
                # gross 1%/-1% 는 R:R 0.54 비대칭. 다른 보수 신호와 동일 1.2%/-0.6% 로 정렬 (R:R gross 2:1).
                "tick_impulse": {"tp": 0.012, "sl": -0.006, "timeout": 240},
                "volume_spike": {"tp": 0.020, "sl": -0.010, "timeout": 240},
                # 모멘텀 소멸 청산: N초 경과 + 손실이 임계 이하일 때만 발동.
                # 기존(90s/pnl≤0)은 pnl=0 근처에서도 즉시 청산해 반등 기회를 놓쳤음.
                "no_momentum_sec": 150,  # 90 → 150 (더 기다림)
                # 2026-05-15 분석: no_momentum 청산 9건 100% 손실 마감(평균 -0.41%).
                # -0.2% 임계가 빠르게 컷되어 손실 확장 → -0.5% 로 완화. timeout(평균 -0.015%) 으로 흘러 손실 축소.
                "no_momentum_min_loss_pct": -0.005,
                # Time-based BE+ 익절 ("먹으면 튀어라"): be_plus_sec 경과 + pnl ≥ be_plus_pct
                # 이면 즉시 익절. 0.5% 임계는 +0.41~0.47% 작은 수익에서 끊어 직후 +1.6~2.2%
                # 추가 상승을 놓치는 패턴 다수 → 0.8% 로 상향해 의미 있는 수익에서만 발동.
                "be_plus_sec": 90,
                "be_plus_pct": 0.008,
                # Trailing stop — peak 수익률이 activation 이상 도달 후 그 peak 에서 drop
                # 이상 되돌리면 청산. BE+ 위 단계의 익절 보호로 추세 추격 후 반전 지점 확정.
                # 운영 데이터(2026-05-13~14)의 "BE+ 0.8% 익절 후 추가 상승 놓침" 패턴 보완.
                "trailing_stop_activation_pct": 0.012,
                "trailing_stop_drop_pct": 0.005,
                # 호가단위 기반 SL 최소 여유 (저가주 노이즈 튕김 방지)
                # effective_sl = min(설정 SL %, -min_sl_ticks × 호가단위 / 매수가)
                # 예) 2,280원(5원 tick) + sl_pct=-0.5% + min_sl_ticks=3:
                #     tick_based = -3×5/2280 = -0.66% → -0.66% 적용 (설정보다 느슨)
                # 100,000원(100원 tick) + sl_pct=-0.5%: tick_based=-0.3% → -0.5% 적용
                "min_sl_ticks": 3,
            },
            # 포지션 사이징: slot-balanced 방식 사용 (잔여자본 ÷ 남은슬롯)
            # tier 기반 필드는 제거. 실시간 신호는 다음 신호 점수를 예측 못해 균등 배분이 최적.
            "risk": {
                "max_concurrent_holdings": 3,
                # 계좌 안전장치: 당일 누적 손실이 이 비율 이하로 내려가면 해당 전략 신규 진입 중단.
                # 현재는 데이터 수집 단계라 -10% 까지 열어둠(마하세븐 기본 -3% 대비 3배↑).
                # TP/SL 튜닝 검증 끝나면 -3%~-5% 수준으로 좁히는 것을 권장.
                "daily_max_loss_rate": -0.10,
            },
            "guide": {
                "summary": (
                    "실시간 틱·호가 이벤트 기반 단타 스캘핑. "
                    "상승 모멘텀 종목에서 체결강도·호가불균형·레인지하단 등 "
                    "틱 신호로 짧게 진입·청산합니다."
                ),
                "buyTiming": (
                    "전일 대비 상승 + 체결강도·거래량 스크리닝 통과 + "
                    "레인지 하단 진입·체결 임펄스·호가 불균형 등 "
                    "틱 신호 동시 감지 시 매수. "
                    "배분액 = 전략자본 × 1/최대보유수 (신호당 균등, slot-balanced)"
                ),
                "holdTiming": ("실시간 품질 필터(스프레드·유동성) 통과 + 회로차단기(일일 손실·진입 한도) 점검"),
                # sellTiming 제거: summary.ts가 exit_rules에서 자동 계산 (값 변경 시 동기화됨)
            },
        },
    },
    {
        # 신규 스캘핑 전략 (2026-05-27 백테스트 도입) — "오전 눌림목/VWAP 회귀".
        # 기존 scalping 엔진(TradingEngine) 재사용 + config로 게이트 차등.
        # 진입: 오전(≤10시) & change_pct≤12 & (range_position≤0.25 OR 현재가≤당일VWAP).
        # 매도: 고정 120초 보유 + 보호 SL -0.6% (조기 TP/be_plus/trailing 제거).
        # ⚠️ 백테스트 표본 4거래일(과적합 위험) — 소액·forward 검증 전제. vwap_reversion은
        # 초기 false(S1-core, per-trade 더 견고)로 시작, 데이터 축적 후 true(UNION) 토글.
        "name": "scalping_morning_strategy",
        "display_name": "스캘핑(오전)",
        "category": "strategy",
        "color": "pink",
        "sort_order": 8,
        "scan_tag": None,
        # 2026-05-27: -0.6% 손절 노이즈 휩쏘로 당일 운영 중단. VWAP회귀 5분 후보로 재탐색 중(strategy-research.md).
        "is_active": False,
        "config": {
            "strategy_type": "scalping_morning",
            "engine_type": "scalping",
            "capital_allocation_pct": 0.05,  # 기존 운영 scalping 실제 비중(0.05)과 동일 (사용자 지정)
            "min_signal_count": 2,
            "min_buy_signal_count": 2,
            "max_opposing_signals": 1,
            "min_data_length": 5,
            "max_daily_entries_per_stock": 3,
            "stop_loss_reentry_cooldown_minutes": 15,
            "fast_fail_reentry_cooldown_minutes": 3,
            "max_open_drop_pct": -0.01,
            "min_trading_value": 300000000,
            "max_spread_pct": 0.015,
            "min_top_bid_ask_ratio": 1.1,
            "min_top3_bid_ask_ratio": 1.05,
            "regime_filter_enabled": True,
            "market_crash_threshold": -0.015,
            "adx_trending_threshold": 25.0,
            "adx_min_candles": 30,
            "max_gap_down_pct": -0.02,
            "skip_ai": False,
            "indicators": {
                "rsi": {"period": 9, "oversold": 35, "overbought": 70},
                "macd": {"fast": 5, "slow": 13, "signal": 6},
                "vwap": {"min_bars": 5, "deviation_threshold": 1.0, "direction_filter": False},
                "volume_ratio": {"ma_period": 20, "threshold": 2.0},
                "bollinger": {"period": 20, "num_std": 2.0},
                "atr": {"period": 14},
            },
            # UI 표시용 대표값 (실제 청산은 tick_exit). 고정 120초 + SL -0.6%.
            "exit_rules": {
                "take_profit": {"is_enabled": False, "mode": "fixed", "pct": 0.02},
                "stop_loss": {"is_enabled": True, "mode": "fixed", "pct": -0.006},
                "max_hold": {"is_enabled": True, "mode": "minutes", "value": 2},
            },
            "screener": {
                "polling_interval_sec": 60,
                "min_volume_change_rate": 100.0,
                "min_change_rate": 2.0,
                "max_change_rate": 12.0,  # 과열 추격 차단 (scalping 15 → 12)
                "max_price": 500000,
                "min_price": 3000,
                "min_trading_value": 1000000000,
                "momentum_exception_min_trading_value": 300000000,
                "max_spread_pct": 0.015,
                "quality_check_limit": 4,
                "quality_cache_ttl_sec": 180,
                "candidate_retention_sec": 300,
                "max_candidates": 20,
            },
            "tick_screening": {
                "min_change_pct": 0.8,
                "min_exec_strength": 100.0,
                # 과열 추격 차단 (백테스트 change_pct≤12). scalping 27 → 12.
                "max_change_pct": 12.0,
                "min_volume_ratio": 0.003,
                "vwap_drop_block_pct": 0.008,
                "day_drop_from_high_pct": -0.02,
                "day_drop_from_open_pct": -0.005,
                "max_drop_from_high_single_pct": -0.07,
                "min_day_high_change_pct": 0.03,
                "inactive_prev_day_ratio": 0.10,
                "max_pullback_attempts_per_wave": 5,
                "min_5m_up_candles": 2,
                "require_5m_rising_close": True,
                "min_tick_rate_per_min": 120,
                "min_price": 3000,
                # 오전 한정 전략 — 점심 게이트는 max_entry_hhmm(10:00)이 이미 차단하므로 비활성.
                "lunch_pause_start_hhmm": 0,
                "lunch_pause_end_hhmm": 0,
                "loss_streak_cooldown_min": 15,
                "loss_streak_hard_limit": 4,
                "blacklist_ttl_min": {"low_tick_rate": 0},
                # ── 신규 게이트 (scalping_morning 전용) ──
                "max_entry_hhmm": 1000,  # KST 10:00 이후 신규 진입 차단 (오전 한정)
                "range_bottom_threshold": 0.25,  # S1: range_position ≤ 0.25 (scalping 0.4)
                "vwap_reversion_enabled": False,  # S2 분기 토글. 초기 S1-core, 검증 후 true(UNION)
                "vwap_reversion_max_gap_pct": 0.0,  # 현재가 ≤ 당일 VWAP
            },
            # 매도전략(백테스트 SELL_NEW): 고정 120초 보유 + 보호 SL -0.6%.
            # 조기 익절 제거 — tp 매우 크게(미발동), be_plus/trailing 비활성. timeout(120)이
            # 항상 no_momentum(150)보다 먼저 발동하므로 순수 "120초 또는 -0.6%" 청산.
            "tick_exit": {
                "orderbook_imbalance": {"tp": 9.99, "sl": -0.006, "timeout": 120},
                "strength_surge": {"tp": 9.99, "sl": -0.006, "timeout": 120},
                "range_bottom_entry": {"tp": 9.99, "sl": -0.006, "timeout": 120},
                "vwap_reversion_entry": {"tp": 9.99, "sl": -0.006, "timeout": 120},
                "tick_impulse": {"tp": 9.99, "sl": -0.006, "timeout": 120},
                "volume_spike": {"tp": 9.99, "sl": -0.006, "timeout": 120},
                "no_momentum_sec": 150,  # >120 timeout → 사실상 미발동
                "no_momentum_min_loss_pct": -0.005,
                "be_plus_sec": 999999,  # be_plus 비활성
                "be_plus_pct": 9.99,
                "trailing_stop_activation_pct": 0.0,  # trailing 비활성
                "trailing_stop_drop_pct": 0.0,
                "min_sl_ticks": 3,
            },
            "risk": {
                "max_concurrent_holdings": 3,
                "daily_max_loss_rate": -0.10,
            },
            "guide": {
                "summary": (
                    "오전(09:00~10:00) 한정 눌림목/VWAP 회귀 스캘핑. 과열되지 않은(전일比 ≤12%) "
                    "종목의 레인지 하단 또는 당일 VWAP 이하에서 진입, 120초 보유 후 청산."
                ),
                "buyTiming": (
                    "KST 10:00 이전 + 전일比 ≤12% + (60초 레인지 하단 25% 이내 OR 현재가 ≤ 당일 VWAP). "
                    "배분액 = 전략자본 × 1/최대보유수 (slot-balanced)"
                ),
                "holdTiming": "고정 120초 보유 + 보호 손절 -0.6%. 조기 익절 없음(2분 바운스 수취).",
            },
        },
    },
    {
        "name": "swing_rsi_momentum_strategy",
        "display_name": "스윙(RSI)",
        "category": "strategy",
        "color": "purple",
        "sort_order": 3,
        "scan_tag": "[RSI모멘텀",
        "is_active": True,
        "config": {
            "strategy_type": "swing_rsi_momentum",
            "engine_type": "swing",
            "capital_allocation_pct": 0.05,
            "max_hold_days": 10,
            "take_profit_pct": 0.03,
            "soft_stop_pct": -0.05,
            "max_holdings": 7,
            "min_rsi_momentum_score": 30,
            "rsi_momentum": {
                "rsi_threshold": 32.0,
                "min_3m_performance": 0.0,
            },
            "scan_universe_limit": 60,
            "exit_rules": {
                "stop_loss": {"is_enabled": True, "mode": "fixed", "pct": -0.05},
                "take_profit": {"is_enabled": True, "mode": "fixed", "pct": 0.03},
                "partial_take_profit": {"is_enabled": False, "levels": []},
                "trailing_stop": {"is_enabled": False},
                "max_hold": {"is_enabled": True, "mode": "days", "value": 10},
                "no_reaction": {"is_enabled": False},
                "fast_fail": {"is_enabled": False},
                "force_exit": {"is_enabled": False},
                "custom": {"rsi_exit_threshold": 70, "bollinger_upper_exit": True},
            },
            "position_sizing": {
                "min_ratio": 0.25,
                "base_ratio": 0.35,
                "max_ratio": 0.50,
                "tier_max_threshold": 80,
                "tier_base_threshold": 50,
            },
            "risk": {
                "max_concurrent_holdings": 7,
            },
            "guide": {
                "summary": (
                    "jabberw0ckee 전략(Reddit r/swingtrading) 국내 적용. "
                    "최근 3~12개월 고성과 모멘텀 주식이 RSI(14) < 30 과매도에 진입할 때 매수합니다. "
                    "Momentum Effect: 고성과주는 과매도 후 반드시 평균회귀합니다."
                ),
                "buyTiming": (
                    "15:40~15:50 장 마감 후 KOSPI 대형주 300종목의 일봉 RSI를 계산합니다. "
                    "RSI<32 + 3개월 성과 0% 이상 + 모멘텀 점수≥30인 종목을 후보로 등록. "
                    "다음 날 09:45에 진입 (갭 흡수 후 표준 진입 시각, VKOSPI 높으면 포지션 50% 축소)."
                ),
                "holdTiming": "매일 14:00에 청산 조건(익절/볼린저상단/RSI70/손절/기간만료)을 체크합니다.",
                "sellTiming": "익절 +3% / 볼린저 상단 도달 / RSI≥70(평균회귀 완료) / Soft Stop -5% / 최대 10거래일",
            },
        },
    },
    {
        "name": "swing_ma20_pullback_strategy",
        "display_name": "스윙(MA20)",
        "category": "strategy",
        "color": "teal",
        # 기존 closing_price=4가 점유 중이므로 끝쪽 sort_order. 운영 DB에 이미 시드된 다른
        # 행의 sort_order는 seeds가 덮지 않으므로 신규 행만 99에 배치한다.
        "sort_order": 8,
        "scan_tag": "[MA20눌림목",
        "is_active": True,
        "config": {
            "strategy_type": "swing_ma20_pullback",
            "engine_type": "swing",
            "capital_allocation_pct": 0.10,
            "max_hold_days": 10,
            "take_profit_pct": 0.10,
            "stop_loss_pct": -0.05,
            "max_holdings": 7,
            "min_ma20_pullback_score": 30,
            "ma20_pullback": {
                "ma20_tolerance": 0.02,
                "vol_ratio_min": 1.3,
                "near_52w_low_factor": 1.03,
            },
            "scan_universe_limit": 100,
            "exit_rules": {
                "stop_loss": {"is_enabled": True, "mode": "fixed", "pct": -0.05},
                "take_profit": {"is_enabled": True, "mode": "fixed", "pct": 0.10},
                "partial_take_profit": {"is_enabled": False, "levels": []},
                "trailing_stop": {"is_enabled": False},
                "max_hold": {"is_enabled": True, "mode": "days", "value": 10},
                "no_reaction": {"is_enabled": False},
                "fast_fail": {"is_enabled": False},
                "force_exit": {"is_enabled": False},
            },
            "position_sizing": {
                "min_ratio": 0.25,
                "base_ratio": 0.35,
                "max_ratio": 0.50,
                "tier_max_threshold": 70,
                "tier_base_threshold": 45,
            },
            "risk": {
                "max_concurrent_holdings": 7,
            },
            "guide": {
                "summary": (
                    "주린맵 MA20 눌림목 + 거래량 동반 반등 전략. 2024-05~2026-05 KOSPI 대형주 "
                    "100종목·769거래 백테스트에서 누적 +1.50M (ROI +0.097%/거래), 특히 한국 시장 평균회귀 "
                    "전략 전반이 작동 안 한 최근 6개월에도 +4.44M 흑자 유지가 확인된 신호. "
                    "단순 평균회귀가 아닌 '거래량 동반'이 차별점."
                ),
                "buyTiming": (
                    "15:40~15:50 장 마감 후 KOSPI 대형주 100종목의 일봉을 스캔. "
                    "|close - MA20|/MA20 ≤ 2% AND close > 전일 종가 AND 일중 거래량 ≥ 20일평균×1.3 "
                    "AND 260일 저점 +3% 이내가 아닐 것. 다음 날 09:45 진입(갭 흡수 후 표준 진입 시각)."
                ),
                "holdTiming": ("매일 14:00에 기본 청산 조건(익절/손절/기간만료)을 점검. 평균 보유 ≈ 7거래일."),
                "sellTiming": "익절 +10% / 손절 -5% / 최대 10거래일 (손익비 1:2)",
            },
        },
    },
    {
        "name": "closing_price_strategy",
        "display_name": "Dante(Core)",
        "category": "strategy",
        "color": "orange",
        "sort_order": 4,
        "scan_tag": "[종가베팅",
        "is_active": True,
        "config": {
            "strategy_type": "closing_price",
            "engine_type": "closing_price",
            "capital_allocation_pct": 0.10,
            "stop_loss_pct": -0.05,
            "take_profit_pct": 0.05,
            # 종가베팅은 익일 갭상승 차익 실현이 09:00~09:30에 가장 강함 (학술/실무 통계).
            # 09:30 시점 미상승 종목은 추가 보유로 갭 차익을 잃을 위험이 큼 → 10:00 → 09:30.
            "morning_exit_hour": 9,
            "morning_exit_minute": 30,
            "max_holdings": 6,
            "exit_rules": {
                "stop_loss": {"is_enabled": True, "mode": "fixed", "pct": -0.05},
                "take_profit": {"is_enabled": True, "mode": "fixed", "pct": 0.05},
                "partial_take_profit": {"is_enabled": False, "levels": []},
                "trailing_stop": {"is_enabled": False},
                "max_hold": {"is_enabled": False},
                "no_reaction": {"is_enabled": False},
                "fast_fail": {"is_enabled": False},
                "force_exit": {"is_enabled": True, "hour": 9, "minute": 30},
            },
            "scanner": {
                "volume_ratio_max": 1.0,
                # high_change_min 0.07 → 0.12: 실거래 15건(real+mock) 분석에서
                # 당일 고가변동률(장중 급등 강도)이 winner/loser 최대 분리 지표였음.
                # high_change < 12% 구간 1승5패(승률 17%) vs ≥12% 구간 6승3패(승률 67%).
                # 약한 급등(7~11%)은 익일 갭상승 동력이 부족 → 손절 -5% 직행 다수.
                "high_change_min": 0.12,
                # ma_period: 60→20으로 축소 (KIS API 일봉 1회 호출당 30개 반환 한계 우회 +
                # 스캘핑·단타 맥락엔 20일 MA가 더 유의미)
                "ma_period": 20,
                # 거래대금 5억 → 300억: 14일 데이터 분석에서 거래대금 ≥300억 종목의
                # 다음날 갭업 승률이 80%(베이스 58.8%) 로 가장 강력한 winner/loser
                # 분리 지표였음. 유동성 충분한 종목이 추격 매수 / 차익실현에 안정적.
                "min_trading_value": 30000000000,
                "bb_period": 20,
                "bb_num_std": 2.0,
                "max_candidates": 10,
                "scan_universe_limit": 60,
            },
            "position_sizing": {
                "min_ratio": 0.20,
                "base_ratio": 0.30,
                "max_ratio": 0.45,
                "tier_max_threshold": 80,
                "tier_base_threshold": 50,
            },
            "risk": {
                "max_concurrent_holdings": 6,
            },
            "guide": {
                "summary": (
                    "장 마감 직전(15:20) 수급이 소진된 급등주를 매수, "
                    "다음 날 시초가~오전장에서 +3~5% 수익 실현. 보유 최대 1일."
                ),
                "buyTiming": (
                    "15:10 거래량 감소+당일 급등+이평선 위+볼린저 하단 조건으로 스캔. AI 필터 후 15:20~15:30 종가 매수."
                ),
                "holdTiming": "다음 날 09:00부터 손절(-5%)/익절(+3~5%) 체크",
                "sellTiming": "손절 -5% / 익절 +3~5% / 09:30 미상승 시 전량 매도",
            },
        },
    },
    {
        "name": "breakout_strategy",
        "display_name": "Dante(종가돌파추격)",
        "category": "strategy",
        "color": "emerald",
        "sort_order": 5,
        "scan_tag": "[돌파추격",
        "is_active": True,
        "config": {
            "strategy_type": "breakout",
            "engine_type": "breakout",
            "capital_allocation_pct": 0.30,
            "stop_loss_pct": -0.03,
            # 분할 익절 levels 활성화 시 engine이 사용하지 않는 legacy 필드. 화면/API 표기
            # 일관성을 위해 levels 마지막 단계(+10%)와 같은 값으로 유지.
            "take_profit_pct": 0.10,
            "morning_exit_hour": 10,
            "morning_exit_minute": 0,
            "max_holdings": 6,
            "exit_rules": {
                "stop_loss": {"is_enabled": True, "mode": "fixed", "pct": -0.03},
                # 강한 돌파는 +10%까지 흐름 가능하므로 1차 +5%(50%) + 2차 +10%(잔여 전량)으로
                # R:R 개선. levels에 마지막 단계까지 명시해야 compute_partial_exit_plan의
                # "is_last → 잔여 전량" 룰이 +10%에서 발동된다 (단일 레벨이면 +5%에서 전량 매도).
                "take_profit": {"is_enabled": True, "mode": "fixed", "pct": 0.10},
                "partial_take_profit": {
                    "is_enabled": True,
                    "levels": [
                        {"pct": 0.05, "sell_ratio": 0.5},
                        {"pct": 0.10, "sell_ratio": 1.0},
                    ],
                },
                "trailing_stop": {"is_enabled": False},
                "max_hold": {"is_enabled": False},
                "no_reaction": {"is_enabled": False},
                "fast_fail": {"is_enabled": False},
                "force_exit": {"is_enabled": True, "hour": 10, "minute": 0},
            },
            "scanner": {
                "min_change_rate": 0.03,
                "max_change_rate": 0.25,
                "volume_ratio_min": 1.5,
                # 종가/고가 0.93 → 0.95: 14일 분석에서 0.95 이상 종목의 다음날 갭업
                # 승률이 80%(베이스 50%) 로 강한 분리 지표. 종가가 고가 95% 이내에
                # 마감한 강한 돌파만 채택.
                "close_vs_high_min": 0.95,
                "close_vs_high_exclude": 0.90,
                "high_lookback": 20,
                # 신고가 강도 가산점 — 60일/120일 신고가도 함께 돌파하면 보너스 점수 부여.
                "high_lookback_strong": 60,
                "high_lookback_strongest": 120,
                # 거래대금 필터 30억 → 500억: 14일 분석에서 winner 평균 6,257억 vs
                # loser 1,072억. 거래대금 충분 + close_vs_high 결합 시 승률 80%
                # (제외된 3건은 모두 손실).
                "min_trading_value": 50000000000,
                "max_candidates": 10,
                "scan_universe_limit": 60,
            },
            "position_sizing": {
                "min_ratio": 0.20,
                "base_ratio": 0.30,
                "max_ratio": 0.45,
                "tier_max_threshold": 80,
                "tier_base_threshold": 50,
            },
            "risk": {
                "max_concurrent_holdings": 6,
            },
            "guide": {
                "summary": (
                    "장중 전고점을 돌파하며 강한 종가를 형성한 종목을 15:20에 매수, "
                    "다음 날 갭업 수익을 실현. 보유 최대 1일."
                ),
                "buyTiming": (
                    "15:10 등락률/거래량 상위에서 전고점 돌파+강한 종가 스캔. AI가 돌파 강도 판단 후 15:20~15:30 매수."
                ),
                "holdTiming": "다음 날 09:00부터 손절(-3%) / 분할 익절 +5%(50%) / 전량 +10% 체크",
                "sellTiming": "손절 -3% / 분할익절 +5%(50%) / 전량익절 +10% / 10:00 미상승 시 전량 매도",
            },
        },
    },
    {
        "name": "pullback_strategy",
        "display_name": "Dante(눌림목반등)",
        "category": "strategy",
        "color": "cyan",
        "sort_order": 6,
        "scan_tag": "[눌림목반등",
        "is_active": True,
        "config": {
            "strategy_type": "pullback",
            "engine_type": "pullback",
            "capital_allocation_pct": 0.30,
            # 손절 -4 → -4.5%: R:R 1:1.11 → 1:1.25 으로 살짝 완화해 노이즈 흡수.
            "stop_loss_pct": -0.045,
            "take_profit_pct": 0.05,
            "partial_exit_levels": [0.02, 0.04, 0.05],
            # morning_exit 10:30 → 11:00: 눌림 반등 종목은 11:00 전후까지 추가 모멘텀 기회 흔함.
            "morning_exit_hour": 11,
            "morning_exit_minute": 0,
            "max_holdings": 6,
            "exit_rules": {
                "stop_loss": {"is_enabled": True, "mode": "fixed", "pct": -0.045},
                "take_profit": {"is_enabled": True, "mode": "fixed", "pct": 0.05},
                "partial_take_profit": {
                    "is_enabled": True,
                    "levels": [
                        {"pct": 0.02, "sell_ratio": 0.33},
                        {"pct": 0.04, "sell_ratio": 0.33},
                        {"pct": 0.05, "sell_ratio": 1.0},
                    ],
                },
                "trailing_stop": {"is_enabled": False},
                "max_hold": {"is_enabled": False},
                "no_reaction": {"is_enabled": False},
                "fast_fail": {"is_enabled": False},
                "force_exit": {"is_enabled": True, "hour": 11, "minute": 0},
            },
            "scanner": {
                "high_change_min": 0.07,
                # 14일 분석에서 high_change_pct ≤ 16% 종목이 승률 60%(베이스 47.6%) +
                # 평균 +1.42%. 30%대 급등 후 눌림은 -10%대 손실 케이스가 많아 상한 추가.
                "high_change_max": 0.20,
                "pullback_min": 0.05,
                "pullback_max": 0.10,
                "min_trading_value": 50000000000,
                "ma_short": 5,
                "ma_long": 20,
                "max_bearish_candles": 3,
                "min_score": 50,
                "max_candidates": 10,
                "scan_universe_limit": 60,
            },
            "position_sizing": {
                "min_ratio": 0.20,
                "base_ratio": 0.30,
                "max_ratio": 0.45,
                "tier_max_threshold": 80,
                "tier_base_threshold": 50,
            },
            "risk": {
                "max_concurrent_holdings": 6,
            },
            "guide": {
                "summary": (
                    "당일 +7% 이상 급등 후 고점 대비 -5%~-10% 눌림을 보이되 "
                    "추세를 유지하는 종목에 종가 매수하여 익일 반등을 노리는 전략."
                ),
                "buyTiming": (
                    "15:10 등락률/거래량 상위에서 눌림 패턴 스캔. AI가 눌림의 질 평가(70점 이상) 후 15:20~15:30 매수."
                ),
                "holdTiming": "다음 날 09:00부터 분할 익절(+2%/+4%/+5%) 또는 손절(-4.5%)",
                "sellTiming": "손절 -4.5% / 분할 익절 3단계 / 11:00 미상승 시 전량 매도",
            },
        },
    },
    {
        "name": "daytrading_strategy",
        "display_name": "데이트레이딩",
        "category": "strategy",
        "color": "amber",
        "sort_order": 1,
        "scan_tag": "[데이트레이딩",
        "is_active": True,
        "config": {
            "strategy_type": "daytrading",
            "engine_type": "daytrading",
            "capital_allocation_pct": 0.10,
            "max_holdings": 3,
            "orb_candle_count": 30,
            "orb_volume_ratio": 1.5,  # C: 2.0 → 1.5 (돌파 거래량 기준 완화)
            "trading_windows": {
                "orb_start": "09:00",
                "orb_entry_start": "09:30",
                "orb_end": "10:30",
                "pullback_start": "10:30",  # ORB 종료 직후부터 VWAP 진입 가능 (기존 14:00 → 스캔 dead zone 제거)
                "pullback_end": "14:30",
                "force_exit_start": "15:00",
                "force_exit_end": "15:05",
            },
            "screening": {
                "min_trading_value": 5_000_000_000,  # 300억 → 50억 (현실 시장 반영)
                "min_volume_change_ratio": 2.0,
                "min_change_rate": 0.02,
                "max_change_rate": 0.10,
                "max_spread_pct": 0.015,
                "scan_pool_size": 100,
            },
            "entry_filters": {
                "max_intraday_pullback_pct": 0.08,  # B: 0.04 → 0.08 (고점 대비 눌림 한도 완화)
                "min_recent_up_candles": 2,
                "require_above_vwap": True,
                "max_rsi": 75,
                # 상한가 근접 차단 — 고영 098460 +30% 체결 재발 방지.
                # 데이트레이딩 full TP 4.5% 기준 이론 상한 1.30/1.045−1 ≈ 0.2440, 슬리피지 여유 반영 0.24.
                "max_change_pct": 0.24,
                # OR 폭 필터 — OR 폭이 OR 중앙가 대비 이 비율 미만이면 가짜 돌파 위험으로 당일 ORB 진입 차단.
                # 0.005 = 0.5%. 변동성 큰 종목은 자연스럽게 통과, 횡보 종목만 차단.
                "min_or_width_pct": 0.005,
                # 직전 5분 추세 게이트 — 매수 시점 직전 5분간 가격 변화율이 임계 이하면 차단.
                # 운영 데이터(2026-05-04 한온시스템 직전 5분 -2.21% 하락 중 진입 → 즉시 SL hit)
                # 기반. VWAP 되돌림 신호("하락 후 회복" 패턴) 와의 충돌을 줄이기 위해 -2.0% 로
                # 완화 — 일반적 pullback(-0.5~-1.5%) 은 통과, 강한 추세 지속만 차단.
                # 0 = 비활성. -0.020 = -2.0% 이하 하락 시 차단 (보수 -1.5% / 절충 -2.0% / 느슨 -2.5%).
                "min_pre5m_change_pct": -0.020,
                # 신선한 모멘텀 게이트 — 진입 직전 N분 안에 일중 신고가 갱신된 종목만 통과.
                # 운영 데이터(2026-05-04) 분석에서 LOSS 다수가 일중 변동 5~12% 거의 끝난 후
                # 모멘텀 소진된 후반에 진입(직전 30분 변동 2.5~5.4%, hold 변동 1.7~3.2%).
                # 가설 30분 기준 + 1순위(volume_ratio 2.0)와 동시 적용 시 풀 과축소 방지 위해 45분.
                # 0 = 비활성.
                "min_recent_high_window_min": 45,
            },
            "vwap_pullback": {
                "vwap_range_pct": 0.005,  # A: 0.003 → 0.005 (VWAP 허용 범위 확장)
                "pullback_volume_ratio": 0.7,  # A: 0.5 → 0.7 (눌림 거래량 허용 완화)
                "min_recent_up_candles": 2,
            },
            "exit_rules": {
                "stop_loss": {"is_enabled": True, "mode": "fixed", "pct": -0.022, "atr_multiplier": 2.0},
                "take_profit": {"is_enabled": True, "mode": "fixed", "pct": 0.045},
                "partial_take_profit": {
                    "is_enabled": True,
                    "levels": [{"pct": 0.025, "sell_ratio": 0.4}],
                },
                "trailing_stop": {"is_enabled": False},
                "max_hold": {"is_enabled": False},
                "no_reaction": {"is_enabled": False},
                "fast_fail": {"is_enabled": False, "minutes": 3, "threshold_pct": 0.0},
                "force_exit": {"is_enabled": False},
                "custom": {"vwap_exit": True, "post_partial_vwap_exit": True},
            },
            # 포지션 사이징: slot-balanced 방식 (잔여자본 ÷ 남은슬롯) — tier 제거
            "risk": {
                "max_concurrent_holdings": 3,
                "consecutive_loss_cooldown_min": 30,
                "same_stock_loss_cooldown_min": 20,
                "max_loss_per_stock_per_day": 2,
            },
            "regime": {
                "market_crash_threshold": -0.015,
                "index_flat_threshold": 0.001,
                "vkospi_caution_threshold": 28,
                "vkospi_block_threshold": 35,
                "min_active_stocks": 0,
            },
            "ai": {
                "role": "block_only",
                "top_n_candidates": 5,
            },
            "guide": {
                "summary": (
                    "09:00~09:30 오프닝 레인지 확정 후, 09:30~10:30에 OR 고가 돌파 종목에 진입해 "
                    "당일 1~3% 수익을 목표로 청산하는 인트라데이 스윙 전략."
                ),
                "buyTiming": (
                    "09:00~09:30 첫 30분봉 고가/저가로 오프닝 레인지 확정. "
                    "09:30~10:30에 OR 고가 돌파 + VWAP 위 + 거래량 2배 확인 시 매수. "
                    "오후 보조 진입: 14:00~14:30 VWAP 눌림 재개 패턴. "
                    "배분액 = 전략자본 × 1/최대보유수 (신호당 균등, slot-balanced)"
                ),
                "holdTiming": (
                    "손절 -2.2%(ATR×2.0 중 좁은 쪽) / 빠른 실패 3분 / VWAP+저점 이탈 / "
                    "1차 익절 +2.5%(40%) → 잔량 VWAP 이탈 또는 2차 익절 +4.5% 전량."
                ),
                "sellTiming": "15:00 미청산 포지션 강제 청산 시작, 15:05까지 전량 종료. overnight 보유 금지.",
            },
        },
    },
]


async def seed_strategy_configs(db: AsyncSession) -> None:
    """시드 데이터 중 DB에 없는 항목만 추가"""
    existing_configs = await db.execute(select(StrategyConfig.name))
    existing_names = {r.name for r in existing_configs.all()}
    added = 0
    for seed in SEED_CONFIGS:
        if seed["name"] not in existing_names:
            db.add(StrategyConfig(**seed))
            added += 1
    if added:
        await db.commit()


async def reset_to_defaults(db: AsyncSession) -> None:
    """전략 설정을 시스템 기본값으로 초기화"""
    existing_configs = await db.execute(select(StrategyConfig))
    existing_by_name = {cfg.name: cfg for cfg in existing_configs.scalars().all()}

    for seed in SEED_CONFIGS:
        existing = existing_by_name.get(seed["name"])
        if existing:
            existing.display_name = seed["display_name"]
            existing.category = seed["category"]
            existing.config = seed["config"]
            existing.is_active = seed["is_active"]
            existing.color = seed.get("color")
            existing.sort_order = seed.get("sort_order", 99)
            existing.scan_tag = seed.get("scan_tag")
        else:
            db.add(StrategyConfig(**seed))
    await db.commit()
