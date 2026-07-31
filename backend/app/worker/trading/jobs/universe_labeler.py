"""Stage 0 라벨링 — 유니버스 스냅샷에 당일 실현 경로를 붙이는 장마감 배치.

`scan_detail.price_after_5m/10m`(price_backfill) 은 스캘핑용 짧은 호라이즌이라
daytrading 의 실제 보유(진입 ~ 14:00 익절마감 / 종가 강제청산)를 대표하지 못한다.
그래서 라벨은 KIS 과거일 1분봉(`get_minutes_by_date`)을 리플레이해 붙인다 —
`price_history` 는 갭이 많고 (stock_code, recorded_at) 인덱스도 없어 경로 재구성에
부적합하다.

라벨은 **종목별 forward 경로**다: 스냅샷 시각 이후의 14:00 수익률·종가 수익률·
MFE(최대 미실현 이익)·MAE(최대 미실현 손실)·손절 도달 여부. 청산룰을 통과한
실현손익이 아니라 원경로이므로, 스코어 후보의 횡단면 랭킹(IC) 검증용이지
"이 스코어로 얼마 벌었다"의 근거가 아니다 — 그건 Stage 2 shadow 가 답한다.

계측 전용이며 매매에 관여하지 않는다. 멱등이라 재실행해도 이미 라벨된 행은 건너뛴다.
"""

from dataclasses import asdict, dataclass
from datetime import date, datetime, timedelta, timezone
from datetime import time as dt_time

import structlog
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.market.timezone import KST, now_kst
from app.domains.scan_detail.models import ScanDetail
from app.external.kis.domestic_stock import KisDomesticStock
from app.external.kis.models import MinutePrice
from app.worker.trading.strategy.daytrading.universe_snapshot import SNAPSHOT_PHASE

logger = structlog.get_logger()

# 라이브 daytrading 고정 손절(-2.2%). 라벨의 sl_touch 기준.
STOP_LOSS_PCT = -0.022

# 14:00 익절마감(time_profit_lock) 시각 — 분봉 시간 문자열 비교용.
_LOCK_TIME = "140000"


@dataclass
class IntradayLabels:
    """스냅샷 시각 기준 당일 forward 경로.

    ret_1400_pct 가 None = 스냅샷이 14:00 이후라 그 라벨이 존재할 수 없는 경우.
    0 으로 채우면 "14시에 본전이었다"는 가짜 관측이 된다.
    """

    ret_1400_pct: float | None
    ret_close_pct: float | None
    mfe_pct: float
    mae_pct: float
    sl_touch: bool
    bars: int
    # 스냅샷 시각 분봉의 종가 — 순위 API 가격(price_at_event)과 크게 벌어지면
    # 시각 정합이 깨진 것이므로 분석에서 걸러낼 수 있게 남긴다.
    bar_ref_price: int


def _is_valid(bar: MinutePrice) -> bool:
    """KIS 가 빈 봉을 0 으로 주는 경우가 있다 — MAE 가 -100% 로 오염되는 것을 막는다."""
    return bar.close_price > 0 and bar.high_price > 0 and bar.low_price > 0


def compute_labels(bars: list[MinutePrice], *, from_hhmm: str, ref_price: int) -> IntradayLabels | None:
    """스냅샷 시각(HHMM) 이후 분봉 경로에서 라벨을 계산한다.

    스냅샷 이전 봉은 제외한다 — 섞으면 '이미 지나간 수익'을 라벨에 넣는 셈이 된다.
    forward 봉이 없거나 기준가가 없으면 None(라벨 불가).
    """
    if ref_price <= 0:
        return None

    ordered = sorted((b for b in bars if _is_valid(b)), key=lambda b: b.time)
    from_key = f"{from_hhmm}00"
    forward = [b for b in ordered if b.time >= from_key]
    if not forward:
        return None

    prior = [b for b in ordered if b.time <= from_key]
    bar_ref_price = prior[-1].close_price if prior else forward[0].open_price or forward[0].close_price

    highest = max(b.high_price for b in forward)
    lowest = min(b.low_price for b in forward)
    mfe_pct = (highest - ref_price) / ref_price
    mae_pct = (lowest - ref_price) / ref_price

    at_lock = [b for b in forward if b.time <= _LOCK_TIME]
    ret_1400_pct = (at_lock[-1].close_price - ref_price) / ref_price if at_lock else None

    return IntradayLabels(
        ret_1400_pct=ret_1400_pct,
        ret_close_pct=(forward[-1].close_price - ref_price) / ref_price,
        mfe_pct=mfe_pct,
        mae_pct=mae_pct,
        sl_touch=mae_pct <= STOP_LOSS_PCT,
        bars=len(forward),
        bar_ref_price=bar_ref_price,
    )


async def label_universe_snapshots(
    db: AsyncSession,
    kis_stock: KisDomesticStock,
    *,
    target_date: date | None = None,
    max_stocks: int = 150,
) -> int:
    """해당 거래일의 미라벨 유니버스 스냅샷에 라벨을 채운다. Returns: 갱신 행 수.

    종목당 KIS 분봉 1회 조회(내부적으로 ~13회 배치)라 비용이 종목 수에 비례한다.
    호출은 `minute_by_date` = BATCH_SCAN 우선순위라 주문·청산·잔고·실시간 스캔에
    자리를 내주고, 초당 한도는 REST 클라이언트의 레이트리미터가 처리한다.
    max_stocks 로 상한을 두되, 잘린 종목 수를 로그에 남긴다 — 조용한 절단은
    "전수 계측"이라는 전제를 깨뜨린다.
    """
    day = target_date or now_kst().date()
    start = datetime.combine(day, dt_time.min, tzinfo=KST)
    rows = (
        (
            await db.execute(
                select(ScanDetail)
                .where(
                    ScanDetail.strategy_type == "daytrading",
                    ScanDetail.phase == SNAPSHOT_PHASE,
                    ScanDetail.created_at >= start,
                    ScanDetail.created_at < start + timedelta(days=1),
                    ScanDetail.price_at_event.isnot(None),
                )
                .order_by(ScanDetail.created_at)
            )
        )
        .scalars()
        .all()
    )

    by_code: dict[str, list[ScanDetail]] = {}
    for row in rows:
        if (row.context or {}).get("labels"):
            continue  # 멱등 — 이미 라벨된 행은 건너뛴다
        by_code.setdefault(row.stock_code, []).append(row)
    if not by_code:
        return 0

    codes = list(by_code)
    if len(codes) > max_stocks:
        logger.warning(
            "유니버스 라벨링 상한 초과 — 일부 종목 미처리",
            total=len(codes),
            limit=max_stocks,
            skipped=len(codes) - max_stocks,
            strategy="daytrading",
        )
        codes = codes[:max_stocks]

    date_str = day.strftime("%Y%m%d")
    updated = 0
    for code in codes:
        try:
            bars = await kis_stock.get_minutes_by_date(code, date_str)
        except Exception as e:
            logger.debug("유니버스 라벨링 분봉 조회 실패", stock_code=code, error=str(e))
            continue
        if not bars:
            continue

        touched = False
        for row in by_code[code]:
            created = row.created_at
            if created.tzinfo is None:
                created = created.replace(tzinfo=timezone.utc)
            labels = compute_labels(
                bars,
                from_hhmm=created.astimezone(KST).strftime("%H%M"),
                ref_price=row.price_at_event or 0,
            )
            if labels is None:
                continue
            # jsonb 는 in-place 변경을 감지하지 못하므로 새 dict 로 교체한다.
            row.context = {**(row.context or {}), "labels": asdict(labels)}
            updated += 1
            touched = True
        if touched:
            await db.commit()

    if not updated:
        await db.commit()  # SELECT 로 열린 트랜잭션 종료 (idle-in-transaction 방지)
    logger.info("유니버스 스냅샷 라벨링", date=date_str, stocks=len(codes), updated=updated, strategy="daytrading")
    return updated
