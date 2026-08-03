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
        "name": "closing_price_strategy",
        "display_name": "Dante(Core)",
        "category": "strategy",
        "color": "orange",
        "sort_order": 4,
        "scan_tag": "[종가베팅",
        # 2026-07-02 기본 비활성화: real 36종결 승률36%·건당 -0.89%·누적 -333,492
        # (단일 -18.1% 주말갭 손절이 -233K 지배). 오버나이트 갭 리스크가 구조적이고
        # 진입필터 변별력 0(AUC~0.487)이라 튜닝 레버 없음 → 중단.
        "is_active": False,
        "config": {
            "strategy_type": "closing_price",
            "engine_type": "closing_price",
            "capital_allocation_pct": 0.0,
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
            "capital_allocation_pct": 0.15,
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
                "max_change_rate": 0.20,  # 0.25→0.20: cf_daily N=209 0.20이 손실 44%↓(-2.95M→-1.66M) 최선, [0.20,0.25) 고변동추격 밴드 차단 (2026-06-04, 손실완화·net 여전 음수)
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
                # 진입 직전 실현변동성(직전 20일 close-to-close 수익률 stdev) 상한.
                # cf+라이브 5선 교차검증(2026-06-18): 고변동 돌파는 익일 갭다운(라이브 corr(vol,승) -0.548,
                # 저변동승률 88% vs 고변동 25%), cf보수 vol≤0.06 -1.74M→-0.73M·cf낙관 +1.38M(cf최적).
                # 2026-06-18 라이브 활성화(0.06, cf최적·최대승자 382800 절단 감수). 음EV 잔존=손실축소.
                "max_realized_vol": 0.06,
                # 전일 미국장(SPX) 레짐 게이트: 전일 SPX close-to-close < threshold 면 당일 진입 보류.
                # cf_daily --regime(2026-06-26) N=182: 전일 SPX<0 차단 시 net -0.149%→+0.037%(부호전환),
                # 차단분 63건 -0.499%. 전일 US는 KST 06시 마감이라 종가매수 전 확정(룩어헤드 없음).
                "regime_us_gate_enabled": True,
                "regime_us_threshold": 0.0,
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
            "capital_allocation_pct": 0.15,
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
                # 2026-05-26 추가 분석으로 0.20 → 0.18 강화(고 tercile ≥0.185 승률 33% vs 저·중 67~75%).
                "high_change_max": 0.18,
                "pullback_min": 0.05,
                # 2026-06-18 0.10 → 0.08 (깊은 눌림 >0.08 제거). cf-라이브-양모드 3중 정합 유일 레버
                # (cf 보수 Δ+199K·라이브[6] pullback tercile 고(깊음) 50%승=최악). forward-gate.
                "pullback_max": 0.08,
                "min_trading_value": 50000000000,
                "ma_short": 5,
                "ma_long": 20,
                "max_bearish_candles": 3,
                "min_score": 50,
                # 전일 미국장(SPX) 레짐 게이트(breakout과 동일). cf_daily --regime(2026-06-26)
                # N=33: US tercile 단조(저 -2.80%/고 +0.29%). 소표본이라 위험은 더 크나 방향 명확.
                # 2026-07-10 문턱 양수 스윕(N=32): th 0→+0.3% keep -0.707%→+0.234%(음→양·단조).
                # breakout과 달리 강상승일수록 좋음 → threshold +0.003 forward-gate 적용(되돌림=0).
                "regime_us_gate_enabled": True,
                "regime_us_threshold": 0.003,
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
                # 2026-06-16: 14:30→13:00 단축. 진입유형×시각 매칭에서 VWAP눌림 13시 진입 12건 17%승
                # -0.628%(최악), 12시는 +0.513%로 양호 → 오후(13시+) 눌림 진입 차단(오후 반납 구조 정합).
                # cf_daytrading은 청산 전용이라 진입창 변경 미검증·소표본·forward 관찰 전제(strategy-tuning.md).
                "pullback_end": "13:00",
                "force_exit_start": "15:00",
                "force_exit_end": "15:05",
                # 시간대별 진입 차단 — strategy-tuning.md §210 데이터(14시 14건 14% -14,933 손실 심화,
                # 12·13·15시는 + 수익)에 근거해 14시 한 시간을 진입 자체에서 차단. blackout 구간엔
                # _run_scan 호출 skip (KIS REST 폴링 안 함) + _process_tick의 신규 진입 평가 단락.
                # 보유 종목 청산은 정상 동작. 윈도우는 KST HH:MM start ≤ now < end 반개구간.
                "entry_blackout_windows": [{"start": "14:00", "end": "15:00"}],
            },
            "screening": {
                "min_trading_value": 5_000_000_000,  # 300억 → 50억 (현실 시장 반영)
                "min_volume_change_ratio": 2.0,
                "min_change_rate": 0.02,
                # 2026-07-30 0.10→0.075: 등락률 버킷 실현손익이 완전 단조 — 저(<5.06%) 5건 60%승
                # +25,260 / 중(5.06~7.58%) 9건 56% +15,180 / 고(>7.58%) 6건 0%승 -58,975.
                # 임계는 tercile 경계(0.0758)에 맞춰 최선 버킷인 중을 보존하도록 잡았다.
                # 기전: 고등락 종목은 1분 노이즈(금호타이어 073240 중위 2.0%)가 고정 손절 -2.2%를
                # 넘어 방향과 무관하게 진입 직후 손절이 뽑힌다(진입 6,564→3분 만에 -2.35% 손절).
                # 현행 0.10은 금호타이어 +9.82%를 0.18%p 차이로 통과시켰다. strategy-tuning.md 참조.
                "max_change_rate": 0.075,
                "max_spread_pct": 0.015,
                "scan_pool_size": 100,
            },
            "entry_filters": {
                "max_intraday_pullback_pct": 0.08,  # B: 0.04 → 0.08 (고점 대비 눌림 한도 완화)
                # 2026-05-29 [GE] not_enough_up_candles 과차단(+0.237%·51%상승·n=102 신뢰선) → 2→1.
                # 최근 3봉 중 양봉 1개면 통과 = 3봉 전부 음봉인 명백한 하락만 차단. (fallback 경로는 3 유지)
                "min_recent_up_candles": 1,
                "require_above_vwap": True,
                "max_rsi": 75,
                # 상한가 근접 차단 — 고영 098460 +30% 체결 재발 방지.
                # 데이트레이딩 full TP 4.5% 기준 이론 상한 1.30/1.045−1 ≈ 0.2440, 슬리피지 여유 반영 0.24.
                "max_change_pct": 0.24,
                # 진입 시점 과열 차단 — screening.max_change_rate(0.075)는 **스캔 시점 스냅샷**이라
                # 후보 통과 뒤 급등한 종목을 못 거른다(위 max_change_pct 는 상한가 근접 전용이라 0.24).
                # 2026-07-31 092190: 전일 대비 +11.4%(당일 최고가)에 매수 → 손절.
                # 0.12 = ORB 여지를 남기고 극단만 차단. 실측 +10% 초과 진입 4건 중 2건
                # (0148J0 +15.2%, 064260 +13.7%, 합 -22,605원)이 차단되고 이익 2건은 살아남는다.
                # ⚠ 근거는 약하다(n=4, 승2/패2) — breakout 은 오히려 high_change_min 을 0.12로
                # 올려서 이득을 봤다. 계측이 쌓이면 재검증할 것. 0 = 비활성.
                "max_entry_change_pct": 0.12,
                # OR 폭 필터 — OR 폭이 OR 중앙가 대비 이 비율 미만이면 가짜 돌파 위험으로 당일 ORB 진입 차단.
                # 0.005 = 0.5%. 변동성 큰 종목은 자연스럽게 통과, 횡보 종목만 차단.
                "min_or_width_pct": 0.005,
                # 직전 5분 모멘텀 게이트 — 매수 시점 직전 5분 변화율이 임계 미만이면 차단.
                # 2026-06-01 진입피처 백테스트(38라운드트립): 이긴 거래는 진입 직전 5분 모멘텀이
                # 뚜렷이 높았다(win +1.04% vs loss +0.35%). 음수→급락만 차단하던 것을 +0.1%
                # 상승 모멘텀 요구로 전환 — "VWAP 눌림 재개"가 실제 재개(직전 5분 +)일 때만 진입.
                # 0 = 비활성. 양수=상승 모멘텀 요구, 음수=급락 추세 차단(레거시).
                "min_pre5m_change_pct": 0.001,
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
                # 2026-05-29 [GE] not_enough_up_candles 과차단(VWAP 풀백 경로 동일 라벨) → 2→1.
                "min_recent_up_candles": 1,
            },
            "exit_rules": {
                "stop_loss": {"is_enabled": True, "mode": "fixed", "pct": -0.022, "atr_multiplier": 2.0},
                "take_profit": {"is_enabled": True, "mode": "fixed", "pct": 0.045},
                # 2026-08-03 익절 사다리 인하(1차 0.025→0.015): real 47RT 고점 분포에서 +2.5%
                # 도달이 12.8%뿐이라 사다리가 8건 중 7건에서 무장조차 안 됐다(strategy-tuning.md
                # §4-0e). cf Δ+13.12%p(vs LIVE모델)·홀드아웃 전/후반 양수. forward 30RT 후 재평가.
                "partial_take_profit": {
                    "is_enabled": True,
                    "levels": [{"pct": 0.015, "sell_ratio": 0.4}],
                },
                # 트레일링 익절(되밀림 보호): 발동 후 되밀리면 잔량 청산. 분할 직후 잔량에 작용.
                # 2026-08-03 발동 0.025→0.010·되밀림 0.015→0.010(위 사다리 인하와 한 세트 —
                # tp1 1.5와 묶어야 홀드아웃 양쪽 양수. 발동선 단독 1.5 인하는 06-11 Δ-4.02%p
                # 반증 유지). activation_pct/drop_pct 만 사용(mode 무관).
                "trailing_stop": {"is_enabled": True, "activation_pct": 0.010, "drop_pct": 0.010},
                # 시간 익절 마감(give-back 방어, 2026-06-01 분석): 14:00(KST) 이후 수익 포지션을
                # 전량 청산. 오전~정오 고점을 오후에 반납하던 패턴 차단(real cf time14:00 +3.94%p,
                # 승자 무손상). 진입 차단(blackout 14:00)과 대칭. 손절·전량익절(+4.5%) 우선.
                # n=23 근거라 forward 50건 축적 후 재평가.
                # 2026-06-12 min_pnl_pct 0.0→0.003: 트리거가 gross 기준(exit_manager.py:142)이라
                # gross (0, 0.229%] 포지션을 잠그면 왕복비용 차감 후 net 손실 확정(C5, deep-research).
                # 0.003(=0.3%)은 손익분기 +0.229% 위 — net 양수 마진 확보.
                "time_profit_lock": {"is_enabled": True, "hour": 14, "minute": 0, "min_pnl_pct": 0.003},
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
                # 폭락 차단은 **기본 비활성**. 2026-07-31 실측에서 -1.5% 는 현 레짐의
                # 꼬리가 아니고(거래일 23%·장중저가 42%), 차단의 손익 효과가 순열검정
                # p=0.42 로 무작위 가지치기와 구별되지 않았다. 켜려면 근거 먼저.
                "crash_block_enabled": False,
                "market_crash_threshold": -0.015,
                # index_flat_threshold·min_active_stocks 는 더 이상 읽지 않는다
                # (횡보 분기 삭제 — min_active_stocks=0 이라 구조적으로 발동 불가였음).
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
    {
        # 스캘핑(VWAP) — 오전 VWAP 회귀 5분 바운스 (2026-05-27 백테스트 C1 도입).
        # 구 scalping·scalping_morning 대체. 공유 틱 레이어(TickEngine) + entry_mode=range_and_vwap.
        # 진입: 오전(≤10시) & 전일比≤12% & 레인지하단(≤0.25) AND 당일 VWAP 근처(≤+0.2%).
        # 청산: 고정 300초(5분) + 재난 SL −2% (조기 TP/be_plus/trailing 없음 — 넓은 SL은 노이즈 무관).
        # ⚠️ 표본 3거래일·체제의존(평균회귀) → 손익보다 forward 데이터 수집이 1차 목적. 소액(0.05).
        "name": "free_issue_strategy",
        "display_name": "무상증자 드리프트",
        "category": "strategy",
        "color": "teal",
        "sort_order": 9,
        "scan_tag": None,
        # 2026-07-22 신규 도입(ADR 0004): DART 무상증자결정 원공시 익일 장전 동시호가(시가)
        # 진입 → 5거래일 고정보유 → 만기 장마감 동시호가(종가) 청산 + 재난손절 -10%.
        # 백테스트(shadow_dart_drift.py, 2년 N=66): h=5 시장조정 +4.52%(t=2.65)·승 68.8%·
        # 전 반기 양수. in-sample — 예산 0.05→0.20 상향(2026-07-24 사용자 지시),
        # 판정 트리거 종결 20건 or 6개월.
        "is_active": True,
        "config": {
            "strategy_type": "free_issue",
            "engine_type": "free_issue",
            "capital_allocation_pct": 0.20,
            "hold_days": 5,
            "stop_loss_pct": -0.10,
            "max_holdings": 2,
            "min_avg_trading_value": 1000000000,
            "min_price": 1000,
            "dedup_days": 10,
            "exit_rules": {
                "stop_loss": {"is_enabled": True, "mode": "fixed", "pct": -0.10},
                "take_profit": {"is_enabled": False},
                "partial_take_profit": {"is_enabled": False},
                "trailing_stop": {"is_enabled": False},
                "max_hold": {"is_enabled": True, "mode": "days", "value": 5},
                "no_reaction": {"is_enabled": False},
                "fast_fail": {"is_enabled": False},
                "force_exit": {"is_enabled": False},
            },
            "guide": {
                "summary": (
                    "무상증자결정 원공시(정정·유무상 제외) 종목을 익일 시가에 매수해 "
                    "5거래일 보유 후 종가에 파는 이벤트 드리프트 전략. AI 게이트 미사용."
                ),
                "buyTiming": "공시 익일 08:30~09:00 장전 동시호가 시장가 접수 → 09:00 시가 체결",
                "holdTiming": "5거래일 고정보유. 중간 익절 없음, 재난손절 -10%·철회공시 즉시청산만",
                "sellTiming": "만기일(D+5) 15:20 장마감 동시호가 매도(종가 체결)",
            },
        },
    },
    {
        "name": "scalping_vwap_strategy",
        "display_name": "스캘핑(VWAP)",
        "category": "strategy",
        "color": "pink",
        "sort_order": 8,
        "scan_tag": None,
        # 2026-07-02 기본 비활성화: real 88종결 승률41%·건당 -0.41%·누적 -218,224
        # (최근 30일 60종결 -181,061로 손실 지속). trailing/bounce guard/재진입캡/BE floor
        # 반복 튜닝에도 건당 음의 엣지 불변 → 중단.
        "is_active": False,
        "config": {
            "strategy_type": "scalping_vwap",
            # engine_type 은 코드에서 읽지 않는 문서용 필드. 후보 파이프라인은 콜렉터가 "scalping"
            # 네임스페이스로 하드코딩 생성하고 scalping_vwap 이 그 후보를 소비한다.
            "engine_type": "scalping",
            "capital_allocation_pct": 0.0,
            "min_signal_count": 2,
            "min_buy_signal_count": 2,
            "max_opposing_signals": 1,
            "min_data_length": 5,
            # 2026-06-01: 3→1. 같은 종목 하루 1회 진입(재진입 차단). 실거래 재진입
            # 4건 승률 0%·평균 -1.0%(첫 진입 47%·+0.27%) — VWAP 바운스 엣지 소진.
            "max_daily_entries_per_stock": 1,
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
            # UI 표시용 대표값 (실제 청산은 tick_exit). 고정 300초 + 재난 SL −2%.
            "exit_rules": {
                "take_profit": {"is_enabled": False, "mode": "fixed", "pct": 0.02},
                "stop_loss": {"is_enabled": True, "mode": "fixed", "pct": -0.02},
                "max_hold": {"is_enabled": True, "mode": "minutes", "value": 5},
            },
            "screener": {
                "polling_interval_sec": 60,
                "min_volume_change_rate": 100.0,
                "min_change_rate": 2.0,
                "max_change_rate": 12.0,  # 과열 추격 차단 (백테스트 change_pct≤12)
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
                # 2026-05-29 [GE] strength_low 과차단(막힌 틱 +0.375%·57%상승·n=123 신뢰선) → 100→80.
                # avg_exec_strength<80 만 차단, <56(80×0.7)은 strength_very_low 3분 블랙리스트(배율 유지).
                "min_exec_strength": 80.0,
                "max_change_pct": 12.0,  # 전일比 ≤12% (C1)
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
                # 오전 한정 전략 — 점심 게이트는 max_entry_hhmm(11:00)이 이미 차단하므로 비활성.
                "lunch_pause_start_hhmm": 0,
                "lunch_pause_end_hhmm": 0,
                "loss_streak_cooldown_min": 15,
                "loss_streak_hard_limit": 4,
                # 같은 종목 N회 손절 시 당일 추가 진입 차단. 레거시 scalping_strategy 에서 도입돼
                # 운영 효과를 본 게이트인데 t2→u3 마이그레이션에서 누락됐다. day-1 (2026-05-28)
                # 034220 2연패(-5,950/-1,360) 가 이 게이트가 필요한 패턴 — w5 마이그레이션 복원.
                "max_daily_losses_per_stock": 2,
                # 같은 종목 매도 직후 재매수 차단 (초)도 함께 복원. day-1 034220 09:29 손절→09:31
                # 재매수(-1,360) / 242040 10:57 익절→10:58 재매수(-3,550) 케이스 정확히 매칭.
                "post_sell_cooldown_sec": 300,
                # KST 09:00~+N분 동안 day/5min_downtrend·strength_low·below_vwap 4게이트 skip.
                # 분봉·VWAP·체결강도 baseline 미정착 구간 헛발동 회피 (cf.py +0.18~+0.83/건).
                "trend_gate_warmup_min": 30,
                "blacklist_ttl_min": {"low_tick_rate": 0},
                # ── 진입 모드 (scalping_vwap C1) ──
                "max_entry_hhmm": 1100,  # KST 11:00 이후 진입 차단 (백테스트 hour≤10 = 09:00~10:59)
                # range 0.25→0.4: vwap 조이기로 잃는 진입량 보전(cf [8] vwap 규율 하 range 완화 중립~양, 2026-06-16)
                "range_bottom_threshold": 0.4,  # 레인지 하단 40% 이내
                "entry_mode": "range_and_vwap",  # 레인지하단 AND 당일 VWAP 근처 (둘 다 필수, 확인신호 불요)
                # vwap_gap -0.005→-0.008: cf 운영점 단조개선(실트리거 51%→63%·shadow 53%→58%, 2026-06-16)
                "vwap_max_gap_pct": -0.008,  # 현재가 ≤ 당일 VWAP×0.992 (VWAP 0.8%↓ 진입만)
                # bounce-confirmation(2026-06-17): 신호 즉시진입(칼날) 대신 저점+0.5% 회복 확인 후 진입.
                # cf [5] net +0.018→+0.329, 케이뱅크 279570 손실진입 skip. 0=비활성. forward 검증 전제.
                "bounce_confirm_pct": 0.005,
                "bounce_confirm_window_sec": 120,
                # 모멘텀 가드(2026-06-18): 저점+0.5% 회복 tick 에서 최근 60초 추세(%)가 음수면
                # 진입 보류(데드캣 반등 회피). 0.0=flat-or-up 요구. None/미설정=비활성.
                # 우리기술/대한전선 손실진입(진입틱 recent_60s -0.80/-0.24) 대응. forward 검증 전제.
                "bounce_min_recent_60s_pct": 0.0,
            },
            # 매도전략: 고정 300초(5분) 보유 + 재난 SL −2%. 조기 익절 전부 비활성.
            # tp 미발동값(9.99) + no_momentum/be_plus/trailing 비활성 → timeout(300) 또는 −2% 만 발동.
            "tick_exit": {
                "orderbook_imbalance": {"tp": 9.99, "sl": -0.02, "timeout": 300},
                "strength_surge": {"tp": 9.99, "sl": -0.02, "timeout": 300},
                "range_bottom_entry": {"tp": 9.99, "sl": -0.02, "timeout": 300},
                "vwap_reversion_entry": {"tp": 9.99, "sl": -0.02, "timeout": 300},
                "tick_impulse": {"tp": 9.99, "sl": -0.02, "timeout": 300},
                "volume_spike": {"tp": 9.99, "sl": -0.02, "timeout": 300},
                "no_momentum_sec": 999999,  # 비활성 (timeout 300 이 항상 먼저 발동)
                "no_momentum_min_loss_pct": -0.02,
                "be_plus_sec": 999999,  # be_plus 비활성
                "be_plus_pct": 9.99,
                # 트레일링 익절 보호(2026-06-01): 고점 +1.5% 도달 후 1.0% 되밀리면 청산.
                # 고정 TP 없이 5분 태우는 구조라 +2% 고점이 -2% SL까지 반락하던 휩쏘 차단.
                # activation +1.5% 미만에서 반락하는 포지션은 보호 없이 SL/timeout 으로 감.
                "trailing_stop_activation_pct": 0.015,
                "trailing_stop_drop_pct": 0.01,
                # 손익분기 하한(2026-06-16 004310): 되밀린 현재가 pnl 이 +0.4% 미만이면
                # trailing 청산 건너뜀 → 1틱 오버슈트로 수수료 손해를 확정하지 않고
                # 재난 SL 에 위임. 왕복비용 ~0.21%+슬리피지 위. 0 이면 가드 비활성.
                "trailing_stop_min_floor_pct": 0.004,
                "min_sl_ticks": 3,
            },
            "risk": {
                "max_concurrent_holdings": 3,
                # 데이터 수집 단계 — −10%까지 열어둠. 검증 후 −3~−5%로 좁히는 것 권장.
                "daily_max_loss_rate": -0.10,
            },
            "guide": {
                "summary": (
                    "오전(09:00~11:00) 한정 VWAP 회귀 5분 바운스 스캘핑. 과열되지 않은(전일比 ≤12%) "
                    "종목이 레인지 하단이면서 당일 VWAP 근처/이하일 때 진입, 5분 보유 후 청산."
                ),
                "buyTiming": (
                    "KST 11:00 이전 + 전일比 ≤12% + 60초 레인지 하단 25% 이내 AND 현재가 ≤ 당일 VWAP×1.002. "
                    "배분액 = 전략자본 × 1/최대보유수 (slot-balanced)"
                ),
                "holdTiming": (
                    "고정 300초(5분) 보유 + 재난 손절 −2%. 고정 익절 없음(5분 바운스 수취), "
                    "단 고점 +1.5% 도달 후 1.0% 되밀리면 트레일링 청산."
                ),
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
