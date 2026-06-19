from types import SimpleNamespace

import pytest

from app.domains.portfolio.services import PortfolioService
from app.external.kis.models import BalanceItem, BalanceSummary


class _FakeRedis:
    async def get(self, _key):
        return "mock"


class _FakeKisStock:
    async def get_balance(self):
        return BalanceSummary(
            total_eval_amount=10_003_000,
            stock_eval_amount=2_003_000,
            total_profit_loss=-11_442,
            deposit=8_000_000,
            purchase_amount=2_000_000,
            net_asset=10_003_000,
            items=[
                BalanceItem(
                    stock_code="005930",
                    stock_name="삼성전자",
                    quantity=10,
                    sellable_quantity=10,
                    average_price=200_000,
                    current_price=200_300,
                    eval_amount=2_003_000,
                    profit_loss=3_000,
                    profit_rate=0.15,
                ),
            ],
        )


class _FakeDB:
    async def execute(self, _stmt):
        return SimpleNamespace(scalars=lambda: SimpleNamespace(all=lambda: []))


class _FakeDBWithHoldings:
    """select(Holding) 결과를 주입하는 페이크 DB."""

    def __init__(self, holdings):
        self._holdings = holdings

    async def execute(self, _stmt):
        return SimpleNamespace(scalars=lambda: SimpleNamespace(all=lambda: self._holdings))


@pytest.mark.asyncio
async def test_get_balance_uses_holding_profit_sum_over_kis_summary(monkeypatch):
    async def _fake_create_kis_stock(_redis):
        return _FakeKisStock()

    monkeypatch.setattr("app.domains.portfolio.services.create_kis_stock", _fake_create_kis_stock)

    balance = await PortfolioService.get_balance(_FakeRedis(), _FakeDB())

    assert balance.total_profit_loss == 3_000
    assert balance.total_profit_rate == 0.15


@pytest.mark.asyncio
async def test_get_balance_expands_one_item_per_strategy(monkeypatch):
    """한 종목을 2개 전략으로 보유하면 전략별 실제 매수정보로 2개 아이템이 나온다."""

    async def _fake_create_kis_stock(_redis):
        return _FakeKisStock()

    monkeypatch.setattr("app.domains.portfolio.services.create_kis_stock", _fake_create_kis_stock)

    holdings = [
        SimpleNamespace(
            stock_code="005930",
            stock_name="삼성전자",
            strategy_type="swing",
            quantity=6,
            average_buy_price=200_000,
            trading_mode="mock",
        ),
        SimpleNamespace(
            stock_code="005930",
            stock_name="삼성전자",
            strategy_type="scalping",
            quantity=4,
            average_buy_price=199_000,
            trading_mode="mock",
        ),
    ]

    balance = await PortfolioService.get_balance(_FakeRedis(), _FakeDBWithHoldings(holdings))

    samsung = [i for i in balance.items if i.stock_code == "005930"]
    assert len(samsung) == 2  # KIS는 1개 포지션이지만 전략 수만큼 전개

    by_strategy = {i.strategy_type: i for i in samsung}
    assert set(by_strategy) == {"swing", "scalping"}

    # 각 전략의 '실제 매수 정보'(수량·평단)가 그대로 노출
    assert by_strategy["swing"].quantity == 6
    assert by_strategy["swing"].average_price == 200_000
    assert by_strategy["scalping"].quantity == 4
    assert by_strategy["scalping"].average_price == 199_000

    # 현재가(200_300, KIS 공통) 기준 전략별 평가/손익 계산
    assert by_strategy["swing"].current_price == 200_300
    assert by_strategy["swing"].eval_amount == 200_300 * 6
    assert by_strategy["swing"].profit_loss == (200_300 - 200_000) * 6
    assert by_strategy["scalping"].profit_loss == (200_300 - 199_000) * 4


class _SeqResult:
    """`.all()` 과 `.scalars().all()` 을 모두 지원하는 페이크 결과."""

    def __init__(self, rows):
        self._rows = rows

    def all(self):
        return self._rows

    def scalars(self):
        return SimpleNamespace(all=lambda: self._rows)


class _FakeDBSeq:
    """execute 호출 순서대로 결과 배치를 반환하는 페이크 DB."""

    def __init__(self, batches):
        self._batches = list(batches)

    async def execute(self, _stmt):
        rows = self._batches.pop(0) if self._batches else []
        return _SeqResult(rows)


@pytest.mark.asyncio
async def test_get_holdings_detail_expands_one_row_per_strategy(monkeypatch):
    """보유종목 상세도 한 종목을 2개 전략으로 보유하면 전략별 행 2개로 분리된다 (대시보드와 동일)."""
    from datetime import datetime, timezone

    async def _fake_create_kis_stock(_redis):
        return _FakeKisStock()

    monkeypatch.setattr("app.domains.portfolio.services.create_kis_stock", _fake_create_kis_stock)

    created = datetime(2026, 6, 18, tzinfo=timezone.utc)
    holdings = [
        SimpleNamespace(
            stock_code="005930",
            stock_name="삼성전자",
            strategy_type="swing",
            quantity=6,
            average_buy_price=200_000,
            trading_mode="mock",
            created_at=created,
        ),
        SimpleNamespace(
            stock_code="005930",
            stock_name="삼성전자",
            strategy_type="scalping",
            quantity=4,
            average_buy_price=199_000,
            trading_mode="mock",
            created_at=created,
        ),
    ]
    # execute 순서: Holding → Trade(reason) → Disclosure
    db = _FakeDBSeq([holdings, [], []])

    details = await PortfolioService.get_holdings_detail(db, _FakeRedis())

    samsung = [d for d in details if d.stock_code == "005930"]
    assert len(samsung) == 2  # KIS는 1개 포지션이지만 전략 수만큼 전개

    by_strategy = {d.strategy_type: d for d in samsung}
    assert set(by_strategy) == {"swing", "scalping"}

    # 전략별 실제 매수정보 + KIS 공통 현재가(200_300) 기준 손익
    assert by_strategy["swing"].quantity == 6
    assert by_strategy["swing"].average_price == 200_000
    assert by_strategy["swing"].eval_amount == 200_300 * 6
    assert by_strategy["swing"].profit_loss == (200_300 - 200_000) * 6
    assert by_strategy["scalping"].quantity == 4
    assert by_strategy["scalping"].profit_loss == (200_300 - 199_000) * 4


class _FakeDBTradeSeq:
    """execute 호출 순서대로 trade 목록을 반환하는 페이크 DB (오늘 매도 → 전체 이력)."""

    def __init__(self, batches):
        self._batches = list(batches)

    async def execute(self, _stmt):
        batch = self._batches.pop(0) if self._batches else []
        return SimpleNamespace(scalars=lambda: SimpleNamespace(all=lambda: batch))


def _t(tid, side, price, qty, created_at, code="095610", strategy="pullback"):
    return SimpleNamespace(
        id=tid,
        stock_code=code,
        stock_name="테스",
        side=side,
        price=price,
        quantity=qty,
        created_at=created_at,
        executed_at=created_at,
        status="filled",
        strategy_type=strategy,
        trading_mode="real",
        kis_order_no=None,
    )


@pytest.mark.asyncio
async def test_today_realized_profit_matches_lifo_not_wac():
    """오늘 실현손익은 종목별 손익(LIFO)과 같은 기준이어야 한다.

    테스(095610) 회귀: 고아 매수 10주@139,200이 남은 상태에서 최근 lot
    4주@173,400을 분할익절. WAC(이동평균)는 평단을 148,971로 섞어 +126k로
    부풀리지만 LIFO는 최근 lot에 매칭해 +28,684(+4.14%)가 맞다.
    """
    from datetime import datetime, timedelta, timezone

    now = datetime.now(timezone.utc)
    history = [
        _t("b_orphan", "buy", 139200, 10, now - timedelta(days=6)),
        _t("b_recent", "buy", 173400, 4, now - timedelta(days=1)),
        _t("s1", "sell", 177800, 1, now),
        _t("s2", "sell", 181000, 1, now + timedelta(seconds=1)),
        _t("s3", "sell", 182500, 2, now + timedelta(seconds=2)),
    ]
    today_sells = [t for t in history if t.side == "sell"]
    db = _FakeDBTradeSeq([today_sells, history])

    profit, rate = await PortfolioService._calc_realized_profit_from_db(db, "real")

    # LIFO: 28,684원/+4.14% — WAC였다면 +126,4xx/+21%대
    assert 25_000 < profit < 32_000
    assert 3.5 < rate < 5.0
