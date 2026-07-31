"""KIS ↔ DB holding 동기화 + 비활성 전략 청산 컴포넌트.

multi_engine.py에서 분리. 비즈니스 로직은 그대로 유지하며,
DB 세션과 Redis 클라이언트는 생성자 주입으로 받는다.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

import structlog
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.stock.code import normalize_stock_code
from app.external.kis.domestic_stock import KisDomesticStock

if TYPE_CHECKING:
    from app.domains.portfolio.models import Holding

logger = structlog.get_logger()


def _find_exact_quantity_subset(holdings: list[Holding], target_quantity: int) -> list[Holding] | None:
    """KIS 총수량과 정확히 일치하는 전략 holding 조합을 찾는다."""
    if target_quantity <= 0:
        return []

    matches: list[Holding] = []

    def _search(index: int, selected: list[Holding], quantity: int) -> bool:
        if quantity == target_quantity:
            matches.extend(selected)
            return True
        if quantity > target_quantity or index >= len(holdings):
            return False
        for idx in range(index, len(holdings)):
            if _search(idx + 1, [*selected, holdings[idx]], quantity + holdings[idx].quantity):
                return True
        return False

    return matches if _search(0, [], 0) else None


class HoldingSync:
    """KIS 잔고와 DB Holding을 동기화하고 비활성 전략 보유를 청산한다."""

    def __init__(self, db: AsyncSession, redis_client: Any) -> None:
        self._db = db
        self._redis = redis_client

    def _sync_single_holding_metadata(self, holding: Holding, item: Any, *, skip_avg_sync: bool = False) -> int:
        """단일 전략 보유 종목의 메타데이터를 KIS 잔고와 동기화. 변경 건수 반환.

        전략별 평단은 내부 거래 이력이 source of truth(단일 창구 가정)다. 다른 전략이
        같은 종목을 추가 매수한 직후에는 KIS 총잔고가 혼합 평단으로 보이므로, 그 값으로
        덮으면 전략별 평단이 오염된다(2026-05-27 396500).

        규칙:
        - 수량이 KIS와 일치 → 다른 전략 추가분 없음(혼합/race 아님) → 실 체결가(KIS 평단)
          보정 허용(unconfirmed→filled 슬리피지 보정).
        - 단, ``skip_avg_sync``(최근 둘 이상 전략이 매수한 종목)이면 KIS 계좌 평단이 이미
          혼합돼 있어 수량이 일치해도 전략별 평단으로 부정확하다 — 평단 보존. (2026-06-12
          CR홀딩스: daytrading 194주 당일 청산 후 swing 51주만 남아 수량은 일치하나 KIS
          평단 4771이 swing 실매수가 4745를 오염시킨 사례.)
        - 수량 불일치 → 다른 전략 holding 미반영 가능 → 내부 평단·수량 보존, 로깅만.
        - 종목명은 항상 동기화.
        """
        changed = 0
        new_name = item.stock_name or holding.stock_name
        if holding.stock_name != new_name:
            holding.stock_name = new_name
            changed += 1
        if holding.quantity == item.quantity:
            if skip_avg_sync:
                logger.info(
                    "KIS 동기화: 멀티 전략 종목 — KIS 혼합 평단 덮어쓰기 스킵(전략별 평단 보존)",
                    stock_code=holding.stock_code,
                    strategy_type=holding.strategy_type,
                    internal_avg=holding.average_buy_price,
                    kis_avg=item.average_price,
                )
            elif holding.average_buy_price != item.average_price:
                holding.average_buy_price = item.average_price
                changed += 1
        else:
            logger.info(
                "KIS 동기화: 단일 전략 수량 불일치 — 내부 이력 신뢰(평단 보존)",
                stock_code=holding.stock_code,
                strategy_type=holding.strategy_type,
                db_quantity=holding.quantity,
                kis_quantity=item.quantity,
            )
        return changed

    async def _multi_strategy_buy_codes(self, trading_mode: str, days: int = 30) -> set[str]:
        """최근 ``days`` 일 내 둘 이상 전략이 매수한 종목코드 집합.

        이 종목들은 KIS 계좌 이동평균 평단이 여러 전략 매수로 혼합돼 있어(한 전략이
        전량 매도해도 안 풀림) 전략별 평단으로 쓸 수 없다 → KIS 평단 동기화 대상에서
        제외한다. 과보호(이미 단일 전략으로 회귀한 종목 포함)는 내부 평단 보존이라 안전.
        """
        from datetime import datetime, timedelta, timezone

        from sqlalchemy import func, select

        from app.domains.trade.models import Trade

        since = datetime.now(timezone.utc) - timedelta(days=days)
        rows = (
            (
                await self._db.execute(
                    select(Trade.stock_code)
                    .where(
                        Trade.side == "buy",
                        Trade.trading_mode == trading_mode,
                        Trade.strategy_type.isnot(None),
                        Trade.created_at >= since,
                    )
                    .group_by(Trade.stock_code)
                    .having(func.count(func.distinct(Trade.strategy_type)) > 1)
                )
            )
            .scalars()
            .all()
        )
        return {normalize_stock_code(c) for c in rows}

    async def _find_recent_strategy_type(self, stock_code: str, trading_mode: str) -> str | None:
        """전략 타입을 추정 — 우선순위 기반 매핑.

        매수 trade가 reconciler에 의해 일시적으로 'rejected'로 강등된 케이스에도
        오늘 매수 시도가 있었던 전략을 정확히 찾을 수 있도록 다음 순서로 본다:

        0) 현재 net-open 포지션(매수[filled/simulated/unconfirmed] − 확정매도[filled/simulated])이
           양수인 전략 (실제 잔여 보유 = 가장 신뢰)
           — KIS 잔고가 살아 있는 종목은 누군가 그 포지션을 아직 안 닫은 것이다. 같은 종목을
             다른 전략이 당일 왕복 청산(net 0)했더라도 그 전략으로 오귀속되지 않게 한다.
        1) 오늘 disclosure 의 is_representative=True 항목 (가장 신뢰)
           — 예약형 전략(closing/breakout/pullback/swing)의 매수 후보로 선정된 종목은
             rcept_no prefix 로 strategy_type 을 정확히 도출할 수 있다.
        2) 오늘 trade (status 무관) 의 가장 최근 시도
           — reconciler 가 rejected 로 강등했어도 매수 의도가 있었던 전략으로 매핑.
        3) 과거 filled/simulated/unconfirmed trade 의 가장 최근 (기존 fallback)

        정규화 이전에 저장된 trade 레코드(예: Q530107)도 매칭하기 위해 원본 코드와
        정규화된 코드 양쪽으로 검색한다.
        """
        from datetime import datetime, timezone

        from sqlalchemy import and_, case, func, select

        from app.common.market.timezone import KST
        from app.domains.disclosure.models import Disclosure
        from app.domains.trade.models import Trade

        normalized_code = normalize_stock_code(stock_code)
        code_candidates = {stock_code.strip(), normalized_code}
        today_kst = datetime.now(KST)
        today_str = today_kst.strftime("%Y%m%d")
        today_start_utc = today_kst.replace(hour=0, minute=0, second=0, microsecond=0).astimezone(timezone.utc)

        # 0) 실제 net-open 포지션을 가진 전략 우선.
        #    KIS 잔고가 살아 있는데 holding 레코드가 없어 이 함수가 호출되는 상황(복구/미확정)에서는
        #    "누가 그 잔여 포지션을 보유 중인가"가 가장 신뢰할 수 있는 귀속 근거다. 매도는 확정
        #    (filled/simulated)만 카운트한다 — unconfirmed 매도는 KIS 미체결이라 잔고가 그대로
        #    남아 있으므로 차감하면 안 된다. (2026-06-01 353200: breakout net=8[손절 미체결] vs
        #    scalping_vwap net=0[당일 왕복] → breakout 귀속. 복수면 최대 보유분 전략.)
        net_open = func.coalesce(
            func.sum(
                case(
                    (
                        and_(Trade.side == "buy", Trade.status.in_(["filled", "simulated", "unconfirmed"])),
                        Trade.quantity,
                    ),
                    (and_(Trade.side == "sell", Trade.status.in_(["filled", "simulated"])), -Trade.quantity),
                    else_=0,
                )
            ),
            0,
        )
        net_open_strategy = (
            await self._db.execute(
                select(Trade.strategy_type)
                .where(
                    Trade.stock_code.in_(code_candidates),
                    Trade.strategy_type.isnot(None),
                    Trade.trading_mode == trading_mode,
                )
                .group_by(Trade.strategy_type)
                .having(net_open > 0)
                .order_by(net_open.desc())
                .limit(1)
            )
        ).scalar_one_or_none()
        if net_open_strategy:
            return net_open_strategy

        # 1) 오늘 disclosure 의 representative 매핑
        rep = (
            await self._db.execute(
                select(Disclosure)
                .where(
                    Disclosure.stock_code.in_(code_candidates),
                    Disclosure.rcept_dt == today_str,
                    Disclosure.is_representative == True,  # noqa: E712
                    Disclosure.trading_mode == trading_mode,
                )
                .order_by(Disclosure.entered_at.desc().nulls_last())
                .limit(1)
            )
        ).scalar_one_or_none()
        if rep is not None and rep.rcept_no:
            rcept = rep.rcept_no
            for prefix, strategy in (
                ("closing_", "closing_price"),
                ("breakout_", "breakout"),
                ("pullback_", "pullback"),
            ):
                if rcept.startswith(prefix):
                    return strategy
            if rep.report_nm and "[RSI모멘텀" in rep.report_nm:
                return "swing_rsi_momentum"
            return "swing"

        # 2) 오늘 trade — status 무관 (rejected 포함)
        today_trade = (
            await self._db.execute(
                select(Trade)
                .where(
                    Trade.stock_code.in_(code_candidates),
                    Trade.side == "buy",
                    Trade.strategy_type.isnot(None),
                    Trade.trading_mode == trading_mode,
                    Trade.created_at >= today_start_utc,
                )
                .order_by(Trade.created_at.desc())
                .limit(1)
            )
        ).scalar_one_or_none()
        if today_trade is not None:
            return today_trade.strategy_type

        # 3) 과거 체결 이력 (기존 fallback)
        recent_trade = (
            await self._db.execute(
                select(Trade)
                .where(
                    Trade.stock_code.in_(code_candidates),
                    Trade.status.in_(["filled", "simulated", "unconfirmed"]),
                    Trade.strategy_type.isnot(None),
                    Trade.trading_mode == trading_mode,
                )
                .order_by(Trade.created_at.desc())
                .limit(1)
            )
        ).scalar_one_or_none()
        return recent_trade.strategy_type if recent_trade else None

    async def sync_with_kis(self, kis_stock: KisDomesticStock, is_mock: bool = False) -> int:
        """KIS 잔고와 DB Holding 동기화. 변경 건수 반환."""
        from sqlalchemy import select

        from app.domains.portfolio.models import Holding
        from app.domains.trade.models import Trade

        balance = await kis_stock.get_balance()
        kis_map = {normalize_stock_code(item.stock_code): item for item in balance.items}
        trading_mode = "mock" if is_mock else "real"
        all_holdings = (
            (await self._db.execute(select(Holding).where(Holding.trading_mode == trading_mode))).scalars().all()
        )
        db_map: dict[str, list[Holding]] = {}
        for holding in all_holdings:
            db_map.setdefault(normalize_stock_code(holding.stock_code), []).append(holding)
        changed = 0
        # 평단 오염 방지: 둘 이상 전략이 매수한 종목은 KIS 혼합 평단 덮어쓰기를 스킵한다.
        multi_strategy_codes = await self._multi_strategy_buy_codes(trading_mode)

        # DB에만 있고 KIS에 없음 → 삭제
        # 장중에는 모의/실전 모두 "당일 매수" 보호 (KIS 잔고 반영 지연 방지).
        # 실전도 매수 주문 직후 KIS balance에 반영되기까지 수 초 지연이 있어
        # 그 사이 sync 주기가 돌면 유령 holding으로 잘못 판정돼 삭제될 수 있다.
        # 장외 시간에는 KIS를 source of truth로 신뢰하고 유령 정리.
        from datetime import datetime, timezone

        from app.common.market.timezone import now_kst as _now_kst

        today_start = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
        now_kst = _now_kst()
        now_min = now_kst.hour * 60 + now_kst.minute
        is_during_market = 9 * 60 <= now_min <= 18 * 60  # 09:00~18:00 (동시호가 매수 정산 지연 보호)
        for code, holdings in db_map.items():
            if code not in kis_map:
                for h in holdings:
                    code_variants = {code, h.stock_code}
                    # 장중: 당일 전략별 순 매수 수량이 양수면 보호 (부분 매도 고려).
                    # 장외 시간에는 KIS 잔고를 신뢰하고 유령 삭제.
                    if is_during_market:
                        from sqlalchemy import func as _func

                        # 매수 의도 보호: filled/simulated/unconfirmed 뿐 아니라 rejected 도 포함.
                        # reconciler 가 KIS 잔고 반영 지연으로 일시적으로 강등한 today's trade 까지
                        # 보호해야 holding 이 잘못 삭제되어 unknown 으로 재INSERT 되는 사이클을 끊는다.
                        buy_qty = (
                            await self._db.execute(
                                select(_func.coalesce(_func.sum(Trade.quantity), 0)).where(
                                    Trade.stock_code.in_(code_variants),
                                    Trade.side == "buy",
                                    Trade.status.in_(["filled", "simulated", "unconfirmed", "rejected"]),
                                    Trade.created_at >= today_start,
                                    Trade.trading_mode == trading_mode,
                                    Trade.strategy_type == h.strategy_type,
                                )
                            )
                        ).scalar() or 0
                        sell_qty = (
                            await self._db.execute(
                                select(_func.coalesce(_func.sum(Trade.quantity), 0)).where(
                                    Trade.stock_code.in_(code_variants),
                                    Trade.side == "sell",
                                    Trade.status.in_(["filled", "simulated", "unconfirmed"]),
                                    Trade.created_at >= today_start,
                                    Trade.trading_mode == trading_mode,
                                    Trade.strategy_type == h.strategy_type,
                                )
                            )
                        ).scalar() or 0
                        if buy_qty > sell_qty:
                            logger.info(
                                "KIS 동기화: 장중 당일 전략별 잔여 수량 보호",
                                stock_code=code,
                                strategy_type=h.strategy_type,
                                net_qty=buy_qty - sell_qty,
                            )
                            continue
                    await self._db.delete(h)
                    changed += 1
                    logger.warning("KIS 동기화: 유령 holding 삭제", stock_code=code, strategy_type=h.strategy_type)

        # KIS에 있는 종목 → 수량/가격 보정 또는 신규 추가
        for code, item in kis_map.items():
            # 가능수량 0 = 이미 전량 매도됨 (결제 미완료 상태) → DB holding 삭제
            # 단, 당일 순매수가 양수인 종목은 정산 지연일 수 있으므로 보호
            if item.sellable_quantity <= 0 and item.quantity > 0:
                holdings_for_code = db_map.get(code, [])
                for h in holdings_for_code:
                    # 모의/실전 모두: 당일 순매수가 양수면 "정산 지연" 간주하고 보호.
                    # (T+0 결제 계좌 외 일부 종목은 당일 재매도 불가로 sellable=0이 될 수 있음)
                    from sqlalchemy import case as _case
                    from sqlalchemy import func as _func2

                    code_variants = {code, h.stock_code}
                    from sqlalchemy import and_ as _and_

                    # sellable=0 은 (a) 실제 전량 매도 후 결제 지연, (b) 미체결 매도주문이 수량을
                    # 잠근 경우 모두에서 발생한다. 둘을 가르는 기준은 "실제 체결된 매도가 포지션을
                    # 줄였는가"다. 전 기간 confirmed net-open(매수 filled/sim/unconfirmed − 매도
                    # filled/sim)으로 본다:
                    #  - 매도는 filled/simulated 만 카운트 — unconfirmed 매도는 KIS 미체결이라 잔고를
                    #    줄이지 않았고(그래서 sellable=0), 이를 차감하면 멀쩡한 보유를 "매도 완료"로
                    #    오판해 삭제한다(2026-06-18 088350 한화생명: 전날 매수→당일 limit 미체결).
                    #  - 당일 필터를 두지 않는다 — 오버나이트 전략(pullback/closing/breakout/swing)은
                    #    매수가 전날이라 당일 스코프로는 매수가 0으로 빠져 net 이 음수가 된다.
                    net_open = (
                        await self._db.execute(
                            select(
                                _func2.coalesce(
                                    _func2.sum(
                                        _case(
                                            (
                                                _and_(
                                                    Trade.side == "buy",
                                                    Trade.status.in_(["filled", "simulated", "unconfirmed"]),
                                                ),
                                                Trade.quantity,
                                            ),
                                            (
                                                _and_(
                                                    Trade.side == "sell",
                                                    Trade.status.in_(["filled", "simulated"]),
                                                ),
                                                -Trade.quantity,
                                            ),
                                            else_=0,
                                        )
                                    ),
                                    0,
                                )
                            ).where(
                                Trade.stock_code.in_(code_variants),
                                Trade.trading_mode == trading_mode,
                                Trade.strategy_type == h.strategy_type,
                            )
                        )
                    ).scalar() or 0
                    if net_open > 0:
                        logger.info(
                            "KIS 동기화: 미체결 매도로 잠긴 보유 보존 (가능수량=0, net-open>0)",
                            stock_code=code,
                            strategy_type=h.strategy_type,
                            net_open=net_open,
                        )
                        continue
                    await self._db.delete(h)
                    changed += 1
                    logger.info(
                        "KIS 동기화: 매도 완료 종목 정리 (가능수량=0)",
                        stock_code=code,
                        hldg_qty=item.quantity,
                        strategy_type=h.strategy_type,
                    )
                continue

            holdings = db_map.get(code, [])
            if holdings:
                if len(holdings) == 1:
                    # 단일 전략 보유 종목 메타데이터 동기화. 다른 전략이 같은 종목을 추가
                    # 매수한 직후(holding 반영 전/race)에는 KIS 총잔고가 혼합 평단으로 보여,
                    # 이를 덮으면 전략별 평단이 오염된다(2026-05-27 396500). 수량이 일치할
                    # 때만(= 혼합/race 아님) 실 체결가 보정을 허용한다.
                    h = holdings[0]
                    changed += self._sync_single_holding_metadata(h, item, skip_avg_sync=code in multi_strategy_codes)
                    # 전략이 미확정인 경우에만 최근 체결 이력으로 보정한다.
                    recent_strategy = await self._find_recent_strategy_type(code, trading_mode)
                    if recent_strategy and h.strategy_type == "unknown":
                        logger.info(
                            "KIS 동기화: unknown strategy_type 보정",
                            stock_code=code,
                            old=h.strategy_type,
                            new=recent_strategy,
                        )
                        h.strategy_type = recent_strategy
                        changed += 1
                else:
                    # 같은 종목을 여러 전략이 보유 중이면 KIS 총잔고를 특정 전략에 덮어쓰면 안 된다.
                    # 다만 KIS 총수량과 일부 전략 holding 조합이 정확히 일치하면 나머지는 stale holding으로 정리한다.
                    total_db_quantity = sum(h.quantity for h in holdings)
                    holdings_to_keep = holdings
                    if total_db_quantity != item.quantity:
                        exact_subset = _find_exact_quantity_subset(holdings, item.quantity)
                        if exact_subset is not None:
                            keep_ids = {id(h) for h in exact_subset}
                            for h in holdings:
                                if id(h) not in keep_ids:
                                    await self._db.delete(h)
                                    changed += 1
                                    logger.warning(
                                        "KIS 동기화: 복수 전략 stale holding 삭제",
                                        stock_code=code,
                                        strategy_type=h.strategy_type,
                                        quantity=h.quantity,
                                        kis_quantity=item.quantity,
                                    )
                            holdings_to_keep = exact_subset

                    for h in holdings_to_keep:
                        if item.stock_name and h.stock_name != item.stock_name:
                            h.stock_name = item.stock_name
                            changed += 1
                    if total_db_quantity != item.quantity and holdings_to_keep is holdings:
                        logger.warning(
                            "KIS 동기화: 복수 전략 보유 수량 불일치 — 전략별 holding 보존",
                            stock_code=code,
                            kis_quantity=item.quantity,
                            db_quantity=total_db_quantity,
                            strategies={h.strategy_type: h.quantity for h in holdings},
                        )
            else:
                # KIS 잔고가 실제로 남아 있으면 최근 매도 이력이 있어도 Holding을 복구한다.
                # 부분 매도 직후 DB holding이 사라진 경우 recent_sell만으로 복구를 막으면
                # 잔여 물량이 unmanaged 상태가 되어 손절/익절이 영구히 멈출 수 있다.
                # KIS를 source of truth로 보고 현재 잔고를 우선 반영한다.
                strategy = await self._find_recent_strategy_type(code, trading_mode) or "unknown"
                self._db.add(
                    Holding(
                        stock_code=code,
                        stock_name=item.stock_name,
                        strategy_type=strategy,
                        quantity=item.quantity,
                        average_buy_price=item.average_price,
                        trading_mode=trading_mode,
                    )
                )
                changed += 1
                logger.info("KIS 동기화: holding 추가", stock_code=code, strategy=strategy)

        # 변경이 없어도 commit 한다. 이 함수는 시작하자마자 holding·trade 를 SELECT 하는데
        # AsyncSession 은 SELECT 만으로도 autobegin 하므로, 변경 0(=주기 동기화의 대부분)
        # 경로에서 트랜잭션이 열린 채 다음 호출까지 남는다. 그 열린 트랜잭션이 두 테이블에
        # ACCESS SHARE 락을 쥐고 있어 배포 시 자동 실행되는 alembic DDL 을 막을 수 있고,
        # xmin horizon 이 멈춰 autovacuum 도 무력화된다(2026-07-31 라이브 실측).
        await self._db.commit()
        return changed

    async def global_sync(self, kis_stock: KisDomesticStock, is_mock: bool = False) -> None:
        """엔진 시작 시 전체 holding을 KIS 잔고와 동기화."""
        try:
            changed = await self.sync_with_kis(kis_stock, is_mock=is_mock)
            logger.info("글로벌 잔고 동기화 완료", changed=changed)
        except Exception as e:
            logger.error("글로벌 잔고 동기화 실패 (무시)", error=str(e))

    async def liquidate_inactive(
        self,
        kis_stock: KisDomesticStock,
        active_types: set[str],
        mode: str,
    ) -> None:
        """비활성 전략의 보유 종목을 자동 청산.

        전략을 끄면 해당 전략의 엔진이 시작되지 않아 청산 로직이 작동하지 않음.
        엔진 시작 전에 비활성 전략의 holding을 시장가 매도.
        """
        from sqlalchemy import select

        from app.domains.portfolio.models import Holding
        from app.worker.trading.executor.base_executor import BaseOrderExecutor

        try:
            all_holdings = (await self._db.execute(select(Holding).where(Holding.trading_mode == mode))).scalars().all()
            inactive_holdings = []
            for h in all_holdings:
                if h.strategy_type == "unknown":
                    logger.warning(
                        "전략 미확정 holding은 자동 청산 제외",
                        stock_code=h.stock_code,
                        quantity=h.quantity,
                    )
                    continue
                if h.strategy_type not in active_types:
                    inactive_holdings.append(h)

            if not inactive_holdings:
                # 위 SELECT 로 열린 트랜잭션을 닫고 나간다(조기 반환이 흔한 경로다).
                await self._db.commit()
                return

            executor = BaseOrderExecutor(kis_stock, self._db)
            for h in inactive_holdings:
                logger.warning(
                    "비활성 전략 보유종목 청산",
                    stock_code=h.stock_code,
                    strategy_type=h.strategy_type,
                    quantity=h.quantity,
                )
                try:
                    trade = await executor.execute_order(
                        h.strategy_type,
                        h.stock_code,
                        h.stock_name,
                        "sell",
                        h.quantity,
                        0,
                        estimated_price=h.average_buy_price,
                        trading_mode=mode,
                    )
                    if trade.status in ("filled", "simulated", "rejected"):
                        await self._db.delete(h)
                        await self._db.commit()
                        logger.info("비활성 전략 청산 완료", stock_code=h.stock_code)
                except Exception as e:
                    logger.error("비활성 전략 청산 실패", stock_code=h.stock_code, error=str(e))
            # 주문이 하나도 성사되지 않으면 위 commit 이 한 번도 안 돌아 트랜잭션이 남는다.
            await self._db.commit()
        except Exception as e:
            # rollback 없이 나가면 세션이 abort 상태로 굳어 이후 이 세션의 모든 쿼리가
            # PendingRollbackError 로 실패한다(공유 세션이라 파급이 크다).
            logger.error("비활성 전략 청산 전체 실패", error=str(e))
            try:
                await self._db.rollback()
            except Exception:
                pass
