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
        "is_active": True,
        "config": {
            "strategy_type": "scalping",
            "engine_type": "scalping",
            "capital_allocation_pct": 0.10,
            "min_signal_count": 2,
            "min_buy_signal_count": 2,
            "max_opposing_signals": 1,
            "min_data_length": 5,
            "max_daily_entries_per_stock": 4,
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
            "exit_rules": {
                "stop_loss": {
                    "is_enabled": True,
                    "mode": "atr",
                    "atr_multiplier": 2.0,
                    "min_pct": -0.008,
                    "max_pct": -0.013,
                },
                "take_profit": {"is_enabled": True, "mode": "fixed", "pct": 0.02, "atr_multiplier": 2.0},
                "partial_take_profit": {
                    "is_enabled": True,
                    "levels": [{"pct": 0.01, "sell_ratio": 0.4}],
                },
                "trailing_stop": {
                    "is_enabled": True,
                    "atr_multiplier": 1.5,
                    "is_activate_after_partial": True,
                },
                "max_hold": {"is_enabled": True, "mode": "minutes", "value": 20},
                "breakeven_exit": {"is_enabled": True, "trigger_minutes": 10},
                "no_reaction": {"is_enabled": False},
                "fast_fail": {"is_enabled": True, "minutes": 5, "threshold_pct": 0.0},
                "force_exit": {"is_enabled": False},
            },
            "screener": {
                "polling_interval_sec": 60,
                "min_volume_change_rate": 100.0,
                "min_change_rate": 2.0,
                "max_change_rate": 15.0,
                "max_price": 500000,
                "min_trading_value": 300000000,
                "max_spread_pct": 0.015,
                "quality_check_limit": 4,
                "quality_cache_ttl_sec": 180,
                "candidate_retention_sec": 300,
                "max_candidates": 20,
            },
            "position_sizing": {
                "min_ratio": 0.25,
                "base_ratio": 0.35,
                "max_ratio": 0.50,
            },
            "risk": {
                "max_concurrent_holdings": 6,
            },
            "guide": {
                "summary": (
                    "당일 강세 모멘텀 종목(+2% 이상, 거래량 2배 이상)에서 "
                    "장중 단기 과매도 눌림이 발생할 때 진입해 빠른 반등을 포착합니다."
                ),
                "buyTiming": (
                    "RSI(9)≤35 과매도 + 볼린저밴드 하단 이탈 + 거래량 2배 이상 신호가 "
                    "동시에 발생하고 호가 매수우위 확인 시 매수."
                ),
                "holdTiming": (
                    "레짐 필터(KOSPI 급락·갭하락·하락추세)와 품질 필터(거래대금·스프레드·호가) "
                    "통과 후 AI가 추세 반전 징후 없음을 확인한 종목만 진입."
                ),
                "sellTiming": "익절 +2% / 분할 +1% / 손절 -0.8~-1.3% / 빠른 실패 5분 / 최대 보유 12분",
            },
        },
    },
    {
        "name": "scalping_momentum_strategy",
        "display_name": "모멘텀 스캘핑",
        "category": "strategy",
        "color": "red",
        "sort_order": 1,
        "scan_tag": None,
        "is_active": True,
        "config": {
            "strategy_type": "scalping_momentum",
            "engine_type": "scalping_momentum",
            "capital_allocation_pct": 0.10,
            "skip_ai": True,
            "min_data_length": 20,
            "volume_lookback_bars": 20,
            "position_sizing": {
                # PM G1: 항상 max 고정 50%. min/base는 사용하지 않으나 스키마 호환 유지.
                "min_ratio": 0.50,
                "base_ratio": 0.50,
                "max_ratio": 0.50,
                "tier_max_threshold": 80,
                "tier_base_threshold": 50,
            },
            "risk": {
                "max_concurrent_holdings": 6,
                # PM G3: 섹터 관련 로직 전체 비활성
                "forbid_same_sector": False,
            },
            "entry": {
                "rsi_min": 50.0,
                "rsi_max": 70.0,
                "prev_close_gain_min_pct": 0.005,
                "prev_close_gain_max_pct": 0.05,
                "require_ma_alignment": True,
                "require_above_vwap": True,
                "require_breakout_high": True,
                "breakout_lookback_days": 5,
                "candle_interval_min": 5,
                "require_bullish_close": True,
                # PM G3: 섹터 모멘텀 평가 비활성 (향후 섹터 ETF 매핑 추가 시 재활성)
                "sector_momentum_min_pct": None,
            },
            "sessions": [
                {
                    "name": "pre_open",
                    "start": "09:00",
                    "end": "09:10",
                    "volume_multiplier": None,
                    "entry_allowed": False,
                },
                {
                    "name": "morning",
                    "start": "09:10",
                    "end": "10:30",
                    "volume_multiplier": 3.0,
                    "entry_allowed": True,
                },
                {
                    "name": "lunch",
                    "start": "10:30",
                    "end": "14:00",
                    # PM E2: 4.0 → 3.5 하향
                    "volume_multiplier": 3.5,
                    "entry_allowed": True,
                },
                {
                    "name": "afternoon",
                    "start": "14:00",
                    "end": "15:00",
                    "volume_multiplier": 3.0,
                    "entry_allowed": True,
                },
                {
                    "name": "late_close",
                    "start": "15:00",
                    "end": "15:20",
                    "volume_multiplier": None,
                    "entry_allowed": False,
                },
            ],
            "eod_force_exit": {"hour": 15, "minute": 20},
            "screener": {
                "universe_size": 300,
                "min_avg_trading_value_krw": 10_000_000_000,
                "exclude_flags": ["managed", "halted", "spac", "preferred"],
                "rescan_interval_sec": 60,
                "dynamic_filter": {
                    "volume_ratio_min": 2.5,
                    "price_vs_prev_close_min_pct": 0.005,
                    "price_vs_prev_close_max_pct": 0.05,
                    "require_ma_alignment": True,
                    # PM G3: 섹터 모멘텀 비활성
                    "sector_momentum_min_pct": None,
                },
            },
            "exit_rules": {
                "stop_loss": {"is_enabled": True, "mode": "fixed", "pct": -0.008},
                "take_profit": {"is_enabled": False, "mode": "fixed", "pct": 0.0},
                "partial_take_profit": {
                    "is_enabled": True,
                    "levels": [
                        {"pct": 0.008, "sell_ratio": 0.5},
                        {"pct": 0.015, "sell_ratio": 0.3},
                    ],
                },
                "trailing_stop": {
                    "is_enabled": True,
                    # H2 신규 필드
                    "mode": "fixed_pct",
                    "pct": -0.005,
                    "activate_after_partial": True,
                    "remaining_ratio": 0.2,
                },
                "max_hold": {"is_enabled": True, "mode": "minutes", "value": 20},
                "no_reaction": {"is_enabled": False},
                "fast_fail": {"is_enabled": False},
                "force_exit": {"is_enabled": True, "hour": 15, "minute": 20},
                "custom": {
                    "signal_exit": {
                        "volume_dry_up_bars": 3,
                        "volume_dry_up_ratio": 0.5,
                        "bearish_candle_streak": 2,
                        "require_vwap_break": True,
                        "rsi_drop_below": 50.0,
                    },
                    "index_crash_exit_pct": -0.01,
                },
            },
            "daily_risk": {
                "daily_loss_halt_pct": -0.02,
                "consecutive_losses_for_halt": 3,
                "next_day_size_reduction": 0.5,
                "weekly_loss_halt_pct": -0.05,
            },
            "guide": {
                "summary": (
                    "거래량 급증과 가격 상승 추세에 편승하는 5분봉 모멘텀 스캘핑. "
                    "분할 익절 50/30 + 고점 대비 -0.5% 트레일링 20% 로 소수익을 누적."
                ),
                "buyTiming": (
                    "5분봉 양봉 종가, RSI 50~70, 전일 대비 +0.5~+5%, 정배열, VWAP 위, "
                    "세션별 거래량(3.0x / 3.5x / 3.0x) 충족 시 AND 진입."
                ),
                "holdTiming": ("분할 익절 + 고점 트레일링. 20분 타임스톱 / 15:20 EOD 강제 청산."),
                "sellTiming": ("손절 -0.8% / 1차 +0.8% 50% / 2차 +1.5% 30% / 트레일링 -0.5% 20% / 20분 / EOD 15:20"),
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
            "scan_universe_limit": 300,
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
                    "15:40 장 마감 후 KOSPI 대형주 300종목의 일봉 RSI를 계산합니다. "
                    "RSI<32 + 3개월 성과 0% 이상 + 모멘텀 점수≥30인 종목을 후보로 등록. "
                    "다음 날 09:10~09:20에 진입 (VKOSPI 높으면 포지션 50% 축소)."
                ),
                "holdTiming": "매일 14:00에 청산 조건(익절/볼린저상단/RSI70/손절/기간만료)을 체크합니다.",
                "sellTiming": "익절 +3% / 볼린저 상단 도달 / RSI≥70(평균회귀 완료) / Soft Stop -5% / 최대 10거래일",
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
            "morning_exit_hour": 10,
            "morning_exit_minute": 0,
            "max_holdings": 6,
            "exit_rules": {
                "stop_loss": {"is_enabled": True, "mode": "fixed", "pct": -0.05},
                "take_profit": {"is_enabled": True, "mode": "fixed", "pct": 0.05},
                "partial_take_profit": {"is_enabled": False, "levels": []},
                "trailing_stop": {"is_enabled": False},
                "max_hold": {"is_enabled": False},
                "no_reaction": {"is_enabled": False},
                "fast_fail": {"is_enabled": False},
                "force_exit": {"is_enabled": True, "hour": 10, "minute": 0},
            },
            "scanner": {
                "volume_ratio_max": 1.0,
                "high_change_min": 0.07,
                "ma_period": 60,
                "min_trading_value": 500000000,
                "bb_period": 20,
                "bb_num_std": 2.0,
                "max_candidates": 10,
                "scan_universe_limit": 120,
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
                "sellTiming": "손절 -5% / 익절 +3~5% / 10:00 미상승 시 전량 매도",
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
            "capital_allocation_pct": 0.20,
            "stop_loss_pct": -0.03,
            "take_profit_pct": 0.07,
            "morning_exit_hour": 10,
            "morning_exit_minute": 0,
            "max_holdings": 6,
            "exit_rules": {
                "stop_loss": {"is_enabled": True, "mode": "fixed", "pct": -0.03},
                "take_profit": {"is_enabled": True, "mode": "fixed", "pct": 0.07},
                "partial_take_profit": {"is_enabled": False, "levels": []},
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
                "close_vs_high_min": 0.93,
                "close_vs_high_exclude": 0.90,
                "high_lookback": 20,
                "min_trading_value": 500000000,
                "max_candidates": 10,
                "scan_universe_limit": 120,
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
                "holdTiming": "다음 날 09:00부터 손절(-3%)/익절(+5~10%) 체크",
                "sellTiming": "손절 -3% / 익절 +5~10% / 10:00 미상승 시 전량 매도",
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
            "stop_loss_pct": -0.04,
            "take_profit_pct": 0.05,
            "partial_exit_levels": [0.02, 0.04, 0.05],
            "morning_exit_hour": 10,
            "morning_exit_minute": 30,
            "max_holdings": 6,
            "exit_rules": {
                "stop_loss": {"is_enabled": True, "mode": "fixed", "pct": -0.04},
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
                "force_exit": {"is_enabled": True, "hour": 10, "minute": 30},
            },
            "scanner": {
                "high_change_min": 0.07,
                "pullback_min": 0.05,
                "pullback_max": 0.10,
                "min_trading_value": 50000000000,
                "ma_short": 5,
                "ma_long": 20,
                "max_bearish_candles": 3,
                "min_score": 50,
                "max_candidates": 10,
                "scan_universe_limit": 120,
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
                "holdTiming": "다음 날 09:00부터 분할 익절(+2%/+4%/+5%) 또는 손절(-4%)",
                "sellTiming": "손절 -4% / 분할 익절 3단계 / 10:30 미상승 시 전량 매도",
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
            "max_holdings": 6,
            "orb_candle_count": 30,
            "orb_volume_ratio": 2.0,
            "trading_windows": {
                "orb_start": "09:00",
                "orb_entry_start": "09:30",
                "orb_end": "10:30",
                "pullback_start": "14:00",
                "pullback_end": "14:30",
                "force_exit_start": "15:00",
                "force_exit_end": "15:05",
            },
            "screening": {
                "min_trading_value": 30_000_000_000,
                "min_volume_change_ratio": 2.0,
                "min_change_rate": 0.02,
                "max_change_rate": 0.10,
                "max_spread_pct": 0.01,
                "scan_pool_size": 100,
            },
            "entry_filters": {
                "max_intraday_pullback_pct": 0.04,
                "min_recent_up_candles": 2,
                "require_above_vwap": True,
                "max_rsi": 75,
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
            "position_sizing": {
                "min_ratio": 0.30,
                "base_ratio": 0.40,
                "max_ratio": 0.50,
            },
            "risk": {
                "max_concurrent_holdings": 6,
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
                    "오후 보조 진입: 14:00~14:30 VWAP 눌림 재개 패턴."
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
