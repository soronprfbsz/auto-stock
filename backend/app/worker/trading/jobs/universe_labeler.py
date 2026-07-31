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
# 15:00 강제청산 시작(force_exit_start) — 이 전략이 실제로 들고 있는 마지막 시각이다.
# 종가(15:30)까지의 수익률은 전략이 보유하지 않는 구간을 포함하므로 참고용.
_FORCE_EXIT_TIME = "150000"


@dataclass
class IntradayLabels:
    """스냅샷 시각 기준 당일 forward 경로.

    ret_1400_pct 가 None = 스냅샷이 14:00 이후라 그 라벨이 존재할 수 없는 경우.
    0 으로 채우면 "14시에 본전이었다"는 가짜 관측이 된다.
    """

    ret_1400_pct: float | None
    # 15:00 강제청산 시각 — **주 지표**. 전략이 실제로 보유하는 마지막 시점이다.
    ret_1500_pct: float | None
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
    # KIS 분봉의 `stck_cntg_hour` 는 **봉의 시작 시각**이다. 스냅샷이 09:33:47 이면
    # 09:33 봉은 관측 이전 47초를 포함하므로, 그 봉을 forward 에 넣으면 이미 지나간
    # 고가/저가가 MFE·MAE·sl_touch 에 섞인다. 오염량이 종목 변동성에 비례해
    # "변동성 큰 종목이 MFE 가 높다"는 방향성 편향을 만들므로 — 랭킹 축을 검증하는
    # 도구에서는 치명적이다. 최대 60초의 forward 를 잃더라도 편향 없는 쪽을 택한다.
    forward = [b for b in ordered if b.time > from_key]
    if not forward:
        return None

    # `<= from_key` 로 잡으면 prior[-1] 이 스냅샷 자신의 봉이 되고, 그 종가는 HH:MM:59
    # — 관측보다 최대 59초 **미래**다. 모멘텀 유니버스에선 그 드리프트가 평균 양(+)이라
    # "정합이 깨졌는지" 보려고 넣은 필드가 늘 양의 편향을 보이게 된다.
    prior = [b for b in ordered if b.time < from_key]
    bar_ref_price = prior[-1].close_price if prior else forward[0].open_price or forward[0].close_price

    highest = max(b.high_price for b in forward)
    lowest = min(b.low_price for b in forward)
    mfe_pct = (highest - ref_price) / ref_price
    mae_pct = (lowest - ref_price) / ref_price

    def _ret_at(cutoff: str) -> float | None:
        upto = [b for b in forward if b.time <= cutoff]
        return (upto[-1].close_price - ref_price) / ref_price if upto else None

    return IntradayLabels(
        ret_1400_pct=_ret_at(_LOCK_TIME),
        ret_1500_pct=_ret_at(_FORCE_EXIT_TIME),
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
    max_stocks: int = 300,
) -> int:
    """해당 거래일의 미라벨 유니버스 스냅샷에 라벨을 채운다. Returns: 갱신 행 수.

    종목당 KIS 분봉 1회 조회(내부적으로 ~13회 배치)라 비용이 종목 수에 비례한다.
    호출은 `minute_by_date` = BATCH_SCAN 우선순위라 주문·청산·잔고·실시간 스캔에
    자리를 내주고, 초당 한도는 REST 클라이언트의 레이트리미터가 처리한다.
    max_stocks 로 상한을 두되, 잘린 종목 수를 로그에 남긴다 — 조용한 절단은
    "전수 계측"이라는 전제를 깨뜨린다. 상한 초과분은 다음 실행의 소급 처리에서
    회수되므로 영구 결손은 아니다.

    **어느 경로로 나가든 트랜잭션을 닫는다**(try/finally). SELECT 만 한 세션도
    autobegin 으로 트랜잭션이 열리는데, 이 잡은 하루 1회 도는 장수명 전용 세션이라
    열어둔 채 반환하면 다음 실행(=다음 영업일)까지 idle-in-transaction 으로 남아
    scan_detail 락으로 alembic DDL 을 막고 autovacuum 을 무력화한다.
    """
    try:
        return await _label_day(db, kis_stock, day=target_date or now_kst().date(), max_stocks=max_stocks)
    finally:
        try:
            await db.commit()
        except Exception:
            await db.rollback()


async def _label_day(db: AsyncSession, kis_stock: KisDomesticStock, *, day: date, max_stocks: int) -> int:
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
        # 멱등 판정은 `labels` 가 아니라 `labels_status` 로 한다 — 라벨을 붙일 수 없는
        # 행도 "처리됨"으로 남겨야 매 실행마다 같은 종목을 다시 조회하지 않는다.
        if (row.context or {}).get("labels_status"):
            continue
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
    status_counts: dict[str, int] = {}

    def _mark(row: ScanDetail, status: str, labels: IntradayLabels | None = None) -> None:
        """처리 결과를 항상 남긴다 — 실패 사유를 구분 못 하면 결측 편향을 진단할 수 없다.

        라벨 실패는 무작위가 아니라 VI 발동·거래정지 종목에 몰리는데, 그게 정확히
        이 유니버스의 극단 무버다. 사유 없이 `labels` 부재로만 남기면 "아직 미처리",
        "분봉 없음", "forward 없음", "조회 실패"가 DB 상 완전히 같아진다.
        """
        # jsonb 는 in-place 변경을 감지하지 못하므로 새 dict 로 교체한다.
        patch: dict = {"labels_status": status}
        if labels is not None:
            patch["labels"] = asdict(labels)
        row.context = {**(row.context or {}), **patch}
        status_counts[status] = status_counts.get(status, 0) + 1

    for code in codes:
        try:
            bars = await kis_stock.get_minutes_by_date(code, date_str)
        except Exception as e:
            logger.debug("유니버스 라벨링 분봉 조회 실패", stock_code=code, error=str(e))
            # 일시적 장애일 수 있으므로 상태를 남기지 않는다 — 다음 실행에서 재시도.
            continue

        for row in by_code[code]:
            if not bars:
                _mark(row, "no_bars")
                continue
            created = row.created_at
            if created.tzinfo is None:
                created = created.replace(tzinfo=timezone.utc)
            labels = compute_labels(
                bars,
                from_hhmm=created.astimezone(KST).strftime("%H%M"),
                ref_price=row.price_at_event or 0,
            )
            if labels is None:
                _mark(row, "no_forward_bars")
                continue
            _mark(row, "ok", labels)
            updated += 1
        await db.commit()

    logger.info(
        "유니버스 스냅샷 라벨링",
        date=date_str,
        stocks=len(codes),
        updated=updated,
        status=status_counts,
        strategy="daytrading",
    )
    return updated
