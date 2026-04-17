"""진입/청산 시뮬레이션

각 공시에 대해:
- 진입: 공시일 다음 거래일 시초가 매수
- 보유: 설정된 거래일 수 (5/10/20/40)
- 청산: 익절(+15%), 손절(-8%), 트레일링(고점-7%), 보유만료 중 먼저 발생
"""

from __future__ import annotations

from dataclasses import dataclass

import pandas as pd
import structlog

logger = structlog.get_logger()


@dataclass
class TradeConfig:
    """시뮬레이션 설정"""

    min_score: int = 70  # 진입 임계값
    target_pct: float = 0.15  # 익절 +15%
    stop_pct: float = -0.08  # 손절 -8%
    trailing_peak_pct: float = -0.07  # 트레일링: 최고가 대비 -7%
    holding_days: int = 20  # 최대 보유 거래일


@dataclass
class TradeResult:
    """단일 시뮬레이션 결과"""

    rcept_no: str
    stock_code: str
    corp_name: str
    event_type: str
    proxy_score: int
    entry_date: str
    entry_price: float
    exit_date: str
    exit_price: float
    exit_reason: str  # "target" | "stop" | "trail" | "timeout"
    holding_days_actual: int
    return_pct: float
    max_favorable_pct: float  # 보유 중 최고 수익률
    max_adverse_pct: float  # 보유 중 최저 수익률


def _simulate_one(
    entry_price: float,
    path: list[dict],
    cfg: TradeConfig,
) -> tuple[str, int, float, float, float, float]:
    """단일 포지션 청산 시뮬레이션

    path: 진입 다음날부터 종가·고가·저가 시퀀스 [{date, open, high, low, close}, ...]

    Returns:
        (exit_reason, day_count, exit_price, return_pct, max_favorable_pct, max_adverse_pct)
    """
    peak = entry_price
    max_fav = 0.0
    max_adv = 0.0

    for day_idx, bar in enumerate(path[: cfg.holding_days], start=1):
        hi = float(bar["high"])
        lo = float(bar["low"])
        cl = float(bar["close"])
        # 일중 변동 추적
        fav = (hi - entry_price) / entry_price
        adv = (lo - entry_price) / entry_price
        max_fav = max(max_fav, fav)
        max_adv = min(max_adv, adv)

        # 손절 먼저 (보수적)
        if adv <= cfg.stop_pct:
            exit_price = entry_price * (1 + cfg.stop_pct)
            return ("stop", day_idx, exit_price, cfg.stop_pct, max_fav, max_adv)

        # 익절
        if fav >= cfg.target_pct:
            exit_price = entry_price * (1 + cfg.target_pct)
            return ("target", day_idx, exit_price, cfg.target_pct, max_fav, max_adv)

        # 트레일링 (peak - 7%)
        if hi > peak:
            peak = hi
        trail_level = peak * (1 + cfg.trailing_peak_pct)
        if lo <= trail_level and peak > entry_price:
            exit_price = trail_level
            ret = (exit_price - entry_price) / entry_price
            return ("trail", day_idx, exit_price, ret, max_fav, max_adv)

    # 타임아웃: 마지막 봉 종가
    if path:
        last = path[: cfg.holding_days][-1]
        exit_price = float(last["close"])
        ret = (exit_price - entry_price) / entry_price
        return ("timeout", min(cfg.holding_days, len(path)), exit_price, ret, max_fav, max_adv)
    return ("timeout", 0, entry_price, 0.0, 0.0, 0.0)


def simulate_trades(
    scored_df: pd.DataFrame,
    price_df: pd.DataFrame,
    cfg: TradeConfig,
) -> pd.DataFrame:
    """모든 진입 후보에 대해 시뮬레이션

    scored_df: score_proxy 적용된 DF (stock_code, rcept_dt, proxy_score, ...)
    price_df: 일봉 DF (stock_code, date, open, high, low, close)
    """
    candidates = scored_df[scored_df["proxy_score"] >= cfg.min_score].copy()
    if candidates.empty:
        logger.warning("진입 후보 0건", min_score=cfg.min_score)
        return pd.DataFrame()

    # stock_code별 정렬된 가격 시퀀스
    price_df = price_df.copy()
    price_df["date"] = pd.to_datetime(price_df["date"]).dt.date
    price_df = price_df.sort_values(["stock_code", "date"])

    # 빠른 조회를 위한 index
    price_by_code: dict[str, list[dict]] = {}
    for code, group in price_df.groupby("stock_code"):
        price_by_code[code] = group.to_dict("records")

    results: list[TradeResult] = []
    skipped = 0
    for rec in candidates.to_dict("records"):
        code = rec["stock_code"]
        rcept_dt = rec["rcept_dt"]  # "YYYYMMDD"
        # 공시일을 date로 변환
        try:
            dt_anno = pd.to_datetime(rcept_dt).date()
        except Exception:
            skipped += 1
            continue

        bars = price_by_code.get(code, [])
        if not bars:
            skipped += 1
            continue

        # 공시일 이후 첫 거래일의 시가로 진입
        future = [b for b in bars if b["date"] > dt_anno]
        if not future:
            skipped += 1
            continue
        entry_bar = future[0]
        entry_price = float(entry_bar["open"])
        if entry_price <= 0:
            skipped += 1
            continue

        # 진입 다음 봉부터 path (자체 bar의 high/low는 포함하여 당일 청산 가능하도록)
        # 진입 당일의 low/high도 평가에 사용
        path = future  # 진입일 포함 N일치 evaluation

        reason, days, exit_price, ret, fav, adv = _simulate_one(entry_price, path, cfg)

        results.append(
            TradeResult(
                rcept_no=rec["rcept_no"],
                stock_code=code,
                corp_name=rec["corp_name"],
                event_type=rec["event_type"],
                proxy_score=int(rec["proxy_score"]),
                entry_date=entry_bar["date"].isoformat(),
                entry_price=entry_price,
                exit_date=(
                    path[min(days, len(path)) - 1]["date"].isoformat()
                    if days > 0 and path
                    else entry_bar["date"].isoformat()
                ),
                exit_price=exit_price,
                exit_reason=reason,
                holding_days_actual=days,
                return_pct=ret,
                max_favorable_pct=fav,
                max_adverse_pct=adv,
            )
        )

    logger.info(
        "시뮬레이션 완료",
        candidates=len(candidates),
        trades=len(results),
        skipped=skipped,
        min_score=cfg.min_score,
        holding_days=cfg.holding_days,
    )
    return pd.DataFrame([t.__dict__ for t in results])
