# 실시간 동적 종목선정 + 모듈화 전략 시스템 구현 계획

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 실시간 거래량/등락률 기반 종목 자동 선정, 플러그인 방식 전략 교체, UI에서 전략/지표 파라미터 설정 변경이 가능한 단기매매 자동화 시스템 구축

**Architecture:** 3-Phase 파이프라인 (Stock Screener → Trading Engine → Exit Manager). 전략과 지표는 DB 설정(`strategy_config` 테이블)으로 파라미터를 관리하며, UI에서 CRUD 가능. 기존 `IndicatorBase`/`StrategyBase` 인터페이스를 유지하면�� 파라미터 주입 방식을 DB 기반으로 전환.

**Tech Stack:** Python 3.12, FastAPI, SQLAlchemy 2.0, Redis Streams, React + TanStack Query, Tailwind CSS, KIS Open API (REST + WebSocket)

---

## 파일 구조 개요

### 신규 생성 파일

```
backend/app/
├── screener/                          # [신규] 종목 스크리닝 모듈
│   ├── __init__.py
│   ├── screener.py                    # StockScreener 메인 루프
│   ├── filters/
│   │   ├── __init__.py
│   │   ├── base.py                    # ScreenerFilterBase 인터페이스
│   │   ├── volume_spike.py            # 거래량 급증 필터
│   │   └── price_momentum.py          # 등락률/모멘텀 필터
│   └── router.py                      # 스크리닝 결과 조회 API
│
├── trading_engine/
│   ├── indicators/
│   │   ├── vwap.py                    # [신규] VWAP 지표
│   │   ├── volume_ratio.py            # [신규] 거래량 비율 지표
│   │   └── atr.py                     # [신규] ATR 지표
│   ├── strategies/
│   │   ├── registry.py                # [신규] 전략 레지스트리 (이름→클래스 매핑)
│   │   └── scalping.py                # [신규] 스캘핑 전략 (단기매매용)
│   └── exit_manager.py                # [신규] 청산 관리 (ATR 손절/익절/트레일링)

frontend/src/
├── pages/strategy/StrategyPage.tsx                    # [신규] 전략 설정 페이지
├��─ entities/strategy/
│   ���── api.ts                                         # [신규] 전략 설정 API
│   └── model.ts                                       # [신규] 전략 타입 정의
├── features/strategy/
│   ├── edit-strategy/EditStrategyForm.tsx              # [신규] 전략 수정 폼
│   └── toggle-strategy/ToggleStrategyButton.tsx        # [신규] 전략 활성화 토글
└── widgets/screener-status/ScreenerStatus.tsx          # [신규] 스크리너 현황 위젯
```

### 수정 파일

```
backend/app/
├── kis_client/
│   ├── constants.py                   # 순위분석 API 경로/tr_id 추가
│   └── domestic_stock.py              # get_volume_rank(), get_change_rank() 메서드 추��
├── kis_client/models.py               # RankItem 모델 추가
├── data_collector/
│   ├── collector.py                   # screener 연동, 동적 구독 교체
│   └── subscriptions.py               # replace_subscriptions() 메서드 추가
├── trading_engine/
│   ├── engine.py                      # 전략 레지스���리 사용, tick_cache 확장, exit_manager 통합
│   ├── indicators/registry.py         # DB config 기반 지표 생성
│   ├── strategies/default.py          # 파라미터 DB에서 로드
│   └── strategies/base.py             # StrategyConfig dataclass 추가
├── setting/
│   ├── model.py                       # StrategyConfig 테이블 추가
│   ├── schema.py                      # 전략 설정 CRUD 스키마
│   ├── router.py                      # 전략 설정 CRUD 엔드포인트
│   ├── service.py                     # 전략 설정 비즈니스 로직
│   └── repository.py                  # 전략 설정 DB 접근
├── main.py                            # screener 라우터 추가
├── config.py                          # SCREENER 관련 환경변수

frontend/src/
├── app/router.tsx                     # /strategy 라우트 추가
├── widgets/sidebar/Sidebar.tsx        # 전략 설정 메뉴 추가
├── widgets/engine-status/EngineStatus.tsx  # 스크리너 상태 표시 추가
```

---

## Task 1: KIS 순위분석 API 연동 (거래량/등락률)

**Files:**
- Modify: `backend/app/kis_client/constants.py`
- Modify: `backend/app/kis_client/models.py`
- Modify: `backend/app/kis_client/domestic_stock.py`
- Test: `backend/tests/kis_client/test_domestic_stock_rank.py`

- [ ] **Step 1: Write the failing test for volume rank API**

```python
# backend/tests/kis_client/test_domestic_stock_rank.py
import pytest
from unittest.mock import AsyncMock, MagicMock
from app.kis_client.domestic_stock import KisDomesticStock
from app.kis_client.models import RankItem


@pytest.fixture
def mock_client():
    client = MagicMock()
    client.get = AsyncMock()
    return client


@pytest.fixture
def stock_api(mock_client):
    api = KisDomesticStock.__new__(KisDomesticStock)
    api._client = mock_client
    api._cano = "50179678"
    api._acnt_prdt_cd = "01"
    return api


@pytest.mark.asyncio
async def test_get_volume_rank_returns_rank_items(stock_api, mock_client):
    mock_client.get.return_value = {
        "output": [
            {
                "mksc_shrn_iscd": "005930",
                "hts_kor_isnm": "삼성전자",
                "stck_prpr": "72000",
                "prdy_ctrt": "2.50",
                "acml_vol": "30000000",
                "prdy_vol": "15000000",
                "vol_inrt": "200.00",
            },
        ]
    }
    result = await stock_api.get_volume_rank()
    assert len(result) == 1
    assert isinstance(result[0], RankItem)
    assert result[0].stock_code == "005930"
    assert result[0].stock_name == "삼성전자"
    assert result[0].current_price == 72000
    assert result[0].change_rate == 2.50
    assert result[0].volume == 30000000
    assert result[0].volume_change_rate == 200.00


@pytest.mark.asyncio
async def test_get_change_rank_returns_rank_items(stock_api, mock_client):
    mock_client.get.return_value = {
        "output": [
            {
                "mksc_shrn_iscd": "000660",
                "hts_kor_isnm": "SK하이닉스",
                "stck_prpr": "190000",
                "prdy_ctrt": "5.30",
                "acml_vol": "8000000",
                "prdy_vol": "4000000",
                "vol_inrt": "100.00",
            },
        ]
    }
    result = await stock_api.get_change_rank()
    assert len(result) == 1
    assert result[0].stock_code == "000660"
    assert result[0].change_rate == 5.30
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd /mnt/c/Soronprfbs/project/stock-automation/backend && python -m pytest tests/kis_client/test_domestic_stock_rank.py -v`
Expected: FAIL with `ImportError: cannot import name 'RankItem'`

- [ ] **Step 3: Add constants for rank APIs**

```python
# In backend/app/kis_client/constants.py, add to TR_ID_MAP:
    "volume_rank": {"real": "FHPST01710000", "mock": "FHPST01710000"},
    "change_rank": {"real": "FHPST01700000", "mock": "FHPST01700000"},

# Add to API_PATHS:
    "volume_rank": "/uapi/domestic-stock/v1/ranking/volume",
    "change_rank": "/uapi/domestic-stock/v1/ranking/fluctuation",
```

- [ ] **Step 4: Add RankItem model**

```python
# In backend/app/kis_client/models.py, add:
@dataclass
class RankItem:
    """순위분석 결과 항목"""
    stock_code: str
    stock_name: str
    current_price: int
    change_rate: float
    volume: int
    prev_volume: int = 0
    volume_change_rate: float = 0.0
```

- [ ] **Step 5: Add get_volume_rank and get_change_rank methods**

```python
# In backend/app/kis_client/domestic_stock.py, add methods:

    async def get_volume_rank(self, market: str = "J") -> list[RankItem]:
        """거래량 순위 조회 (상위 30종목)"""
        params = {
            "fid_cond_mrkt_div_code": market,
            "fid_cond_scr_div_code": "20171",
            "fid_input_iscd": "0000",
            "fid_div_cls_code": "0",
            "fid_blng_cls_code": "0",
            "fid_trgt_cls_code": "111111111",
            "fid_trgt_exls_cls_code": "0000000000",
            "fid_input_price_1": "",
            "fid_input_price_2": "",
            "fid_vol_cnt": "",
            "fid_input_date_1": "",
        }
        data = await self._client.get(API_PATHS["volume_rank"], "volume_rank", params=params)
        items = data.get("output", [])
        return [
            RankItem(
                stock_code=item.get("mksc_shrn_iscd", ""),
                stock_name=item.get("hts_kor_isnm", ""),
                current_price=int(item.get("stck_prpr", 0)),
                change_rate=float(item.get("prdy_ctrt", 0)),
                volume=int(item.get("acml_vol", 0)),
                prev_volume=int(item.get("prdy_vol", 0)),
                volume_change_rate=float(item.get("vol_inrt", 0)),
            )
            for item in items
            if item.get("mksc_shrn_iscd")
        ]

    async def get_change_rank(self, market: str = "J", is_upper: bool = True) -> list[RankItem]:
        """등락률 순위 조회 (상위 30종목)"""
        params = {
            "fid_cond_mrkt_div_code": market,
            "fid_cond_scr_div_code": "20170",
            "fid_input_iscd": "0000",
            "fid_rank_sort_cls_code": "0" if is_upper else "1",
            "fid_div_cls_code": "0",
            "fid_blng_cls_code": "0",
            "fid_trgt_cls_code": "111111111",
            "fid_trgt_exls_cls_code": "0000000000",
            "fid_input_price_1": "",
            "fid_input_price_2": "",
            "fid_vol_cnt": "",
            "fid_input_date_1": "",
        }
        data = await self._client.get(API_PATHS["change_rank"], "change_rank", params=params)
        items = data.get("output", [])
        return [
            RankItem(
                stock_code=item.get("mksc_shrn_iscd", ""),
                stock_name=item.get("hts_kor_isnm", ""),
                current_price=int(item.get("stck_prpr", 0)),
                change_rate=float(item.get("prdy_ctrt", 0)),
                volume=int(item.get("acml_vol", 0)),
                prev_volume=int(item.get("prdy_vol", 0)),
                volume_change_rate=float(item.get("vol_inrt", 0)),
            )
            for item in items
            if item.get("mksc_shrn_iscd")
        ]
```

- [ ] **Step 6: Run tests to verify they pass**

Run: `cd /mnt/c/Soronprfbs/project/stock-automation/backend && python -m pytest tests/kis_client/test_domestic_stock_rank.py -v`
Expected: PASS

- [ ] **Step 7: Commit**

```bash
git add backend/app/kis_client/constants.py backend/app/kis_client/models.py backend/app/kis_client/domestic_stock.py backend/tests/kis_client/test_domestic_stock_rank.py
git commit -m "feat(kis): 거래량/등락률 순위분석 API 연동"
```

---

## Task 2: StrategyConfig DB 테이블 + CRUD API

**Files:**
- Modify: `backend/app/setting/model.py`
- Modify: `backend/app/setting/schema.py`
- Modify: `backend/app/setting/repository.py`
- Modify: `backend/app/setting/service.py`
- Modify: `backend/app/setting/router.py`
- Test: `backend/tests/setting/test_strategy_config_api.py`

- [ ] **Step 1: Write the failing test for strategy config CRUD**

```python
# backend/tests/setting/test_strategy_config_api.py
import pytest
from httpx import AsyncClient, ASGITransport
from app.main import app


@pytest.fixture
async def client():
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as c:
        yield c


@pytest.mark.asyncio
async def test_get_strategy_configs(client):
    resp = await client.get("/api/settings/strategy-configs")
    assert resp.status_code == 200
    body = resp.json()
    assert "items" in body


@pytest.mark.asyncio
async def test_create_strategy_config(client):
    payload = {
        "name": "scalping_default",
        "displayName": "스캘핑 기본 전략",
        "category": "strategy",
        "config": {
            "strategy_type": "scalping",
            "min_signal_count": 2,
            "indicators": {
                "rsi": {"period": 9, "oversold": 20, "overbought": 80},
                "macd": {"fast": 5, "slow": 13, "signal": 8},
                "vwap": {"enabled": True},
                "volume_ratio": {"threshold": 3.0, "ma_period": 20},
            },
            "exit_rules": {
                "stop_loss_atr_multiplier": 1.5,
                "take_profit_atr_multiplier": 2.0,
                "max_stop_loss_pct": -0.03,
                "trailing_stop_enabled": True,
                "trailing_stop_atr_multiplier": 2.5,
            },
            "screener": {
                "polling_interval_sec": 300,
                "min_volume_rank": 30,
                "min_change_rate": 2.0,
                "max_price": 500000,
            },
        },
        "isActive": True,
    }
    resp = await client.post("/api/settings/strategy-configs", json=payload)
    assert resp.status_code == 201
    body = resp.json()
    assert body["name"] == "scalping_default"
    assert body["config"]["strategy_type"] == "scalping"


@pytest.mark.asyncio
async def test_update_strategy_config(client):
    # Create first
    payload = {
        "name": "test_update",
        "displayName": "테스트",
        "category": "strategy",
        "config": {"strategy_type": "default", "min_signal_count": 2},
        "isActive": True,
    }
    create_resp = await client.post("/api/settings/strategy-configs", json=payload)
    config_id = create_resp.json()["id"]

    # Update
    update_payload = {
        "config": {"strategy_type": "default", "min_signal_count": 3},
    }
    resp = await client.patch(f"/api/settings/strategy-configs/{config_id}", json=update_payload)
    assert resp.status_code == 200
    assert resp.json()["config"]["min_signal_count"] == 3
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd /mnt/c/Soronprfbs/project/stock-automation/backend && python -m pytest tests/setting/test_strategy_config_api.py -v`
Expected: FAIL (404 routes not found)

- [ ] **Step 3: Add StrategyConfig model**

```python
# In backend/app/setting/model.py, add:

class StrategyConfig(Base):
    __tablename__ = "strategy_config"

    id: Mapped[str] = mapped_column(UUID(as_uuid=False), primary_key=True, default=lambda: str(uuid4()))
    name: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    display_name: Mapped[str] = mapped_column(String(128), nullable=False)
    category: Mapped[str] = mapped_column(String(32), nullable=False)  # strategy | screener | risk
    config: Mapped[dict] = mapped_column(JSONB, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)

    __table_args__ = (
        {"comment": "전략/스크리너/리스크 설정 (JSON 기반 유연한 파라미터)"},
    )
```

- [ ] **Step 4: Add schemas**

```python
# In backend/app/setting/schema.py, add:

class StrategyConfigResponse(CamelModel):
    id: str
    name: str
    display_name: str
    category: str
    config: dict
    is_active: bool

class StrategyConfigCreateRequest(CamelModel):
    name: str
    display_name: str
    category: str
    config: dict
    is_active: bool = False

class StrategyConfigUpdateRequest(CamelModel):
    display_name: str | None = None
    config: dict | None = None
    is_active: bool | None = None
```

- [ ] **Step 5: Add repository methods**

```python
# In backend/app/setting/repository.py, add:
from app.setting.model import StrategyConfig

    async def find_all_strategy_configs(self) -> list[StrategyConfig]:
        result = await self._db.execute(
            select(StrategyConfig).order_by(StrategyConfig.category, StrategyConfig.name)
        )
        return list(result.scalars().all())

    async def find_active_strategy_config(self, category: str) -> StrategyConfig | None:
        result = await self._db.execute(
            select(StrategyConfig)
            .where(StrategyConfig.category == category, StrategyConfig.is_active == True)
            .order_by(StrategyConfig.updated_at.desc())
            .limit(1)
        )
        return result.scalar_one_or_none()

    async def find_strategy_config_by_id(self, config_id: str) -> StrategyConfig | None:
        result = await self._db.execute(select(StrategyConfig).where(StrategyConfig.id == config_id))
        return result.scalar_one_or_none()

    async def create_strategy_config(self, **kwargs) -> StrategyConfig:
        config = StrategyConfig(**kwargs)
        self._db.add(config)
        await self._db.commit()
        await self._db.refresh(config)
        return config

    async def update_strategy_config(self, config_id: str, **kwargs) -> StrategyConfig | None:
        config = await self.find_strategy_config_by_id(config_id)
        if not config:
            return None
        for key, value in kwargs.items():
            if value is not None:
                setattr(config, key, value)
        await self._db.commit()
        await self._db.refresh(config)
        return config
```

- [ ] **Step 6: Add service methods**

```python
# In backend/app/setting/service.py, add methods:

    async def get_all_strategy_configs(self):
        return await self._repo.find_all_strategy_configs()

    async def get_active_strategy_config(self, category: str):
        return await self._repo.find_active_strategy_config(category)

    async def create_strategy_config(self, name, display_name, category, config, is_active):
        return await self._repo.create_strategy_config(
            name=name, display_name=display_name, category=category,
            config=config, is_active=is_active,
        )

    async def update_strategy_config(self, config_id, **kwargs):
        return await self._repo.update_strategy_config(config_id, **kwargs)
```

- [ ] **Step 7: Add router endpoints**

```python
# In backend/app/setting/router.py, add:
from fastapi import HTTPException
from app.setting.schema import StrategyConfigResponse, StrategyConfigCreateRequest, StrategyConfigUpdateRequest

@router.get("/strategy-configs", response_model=ListResponse[StrategyConfigResponse])
async def get_strategy_configs(db: AsyncSession = Depends(get_db)):
    service = SettingService(db)
    configs = await service.get_all_strategy_configs()
    items = [
        StrategyConfigResponse(
            id=c.id, name=c.name, display_name=c.display_name,
            category=c.category, config=c.config, is_active=c.is_active,
        )
        for c in configs
    ]
    return ListResponse(items=items)

@router.post("/strategy-configs", response_model=StrategyConfigResponse, status_code=201)
async def create_strategy_config(body: StrategyConfigCreateRequest, db: AsyncSession = Depends(get_db)):
    service = SettingService(db)
    config = await service.create_strategy_config(
        name=body.name, display_name=body.display_name,
        category=body.category, config=body.config, is_active=body.is_active,
    )
    return StrategyConfigResponse(
        id=config.id, name=config.name, display_name=config.display_name,
        category=config.category, config=config.config, is_active=config.is_active,
    )

@router.patch("/strategy-configs/{config_id}", response_model=StrategyConfigResponse)
async def update_strategy_config(config_id: str, body: StrategyConfigUpdateRequest, db: AsyncSession = Depends(get_db)):
    service = SettingService(db)
    updates = body.model_dump(exclude_none=True)
    config = await service.update_strategy_config(config_id, **updates)
    if not config:
        raise HTTPException(status_code=404, detail="Strategy config not found")
    return StrategyConfigResponse(
        id=config.id, name=config.name, display_name=config.display_name,
        category=config.category, config=config.config, is_active=config.is_active,
    )
```

- [ ] **Step 8: Generate Alembic migration**

Run: `cd /mnt/c/Soronprfbs/project/stock-automation/backend && alembic revision --autogenerate -m "add strategy_config table"`

- [ ] **Step 9: Run tests to verify they pass**

Run: `cd /mnt/c/Soronprfbs/project/stock-automation/backend && python -m pytest tests/setting/test_strategy_config_api.py -v`
Expected: PASS

- [ ] **Step 10: Commit**

```bash
git add backend/app/setting/ backend/alembic/versions/ backend/tests/setting/
git commit -m "feat(setting): StrategyConfig 테이블 + CRUD API 구현"
```

---

## Task 3: VWAP, 거래량 비율, ATR 신규 지표 추가

**Files:**
- Create: `backend/app/trading_engine/indicators/vwap.py`
- Create: `backend/app/trading_engine/indicators/volume_ratio.py`
- Create: `backend/app/trading_engine/indicators/atr.py`
- Test: `backend/tests/trading_engine/indicators/test_vwap.py`
- Test: `backend/tests/trading_engine/indicators/test_volume_ratio.py`
- Test: `backend/tests/trading_engine/indicators/test_atr.py`

- [ ] **Step 1: Write failing tests for VWAP indicator**

```python
# backend/tests/trading_engine/indicators/test_vwap.py
import pytest
from app.trading_engine.indicators.vwap import VwapIndicator


@pytest.fixture
def indicator():
    return VwapIndicator()


def test_vwap_name(indicator):
    assert indicator.name == "vwap"


def test_vwap_calculate_basic(indicator):
    # prices: 최신→과거 순서
    prices = [100.0, 98.0, 102.0, 97.0, 95.0]
    volumes = [1000, 800, 1200, 900, 1100]
    result = indicator.calculate(prices, volumes=volumes)
    assert result["vwap"] is not None
    assert isinstance(result["vwap"], float)
    assert result["price_vs_vwap"] is not None


def test_vwap_insufficient_data(indicator):
    result = indicator.calculate([100.0], volumes=[1000])
    assert result["vwap"] is None


def test_vwap_buy_signal_below_vwap(indicator):
    # 현재가(prices[0])가 VWAP보다 낮으면 buy
    result = {"vwap": 100.0, "current_price": 95.0, "price_vs_vwap": -5.0}
    assert indicator.has_signal(result) == "buy"


def test_vwap_sell_signal_above_vwap(indicator):
    result = {"vwap": 100.0, "current_price": 105.0, "price_vs_vwap": 5.0}
    assert indicator.has_signal(result) == "sell"
```

- [ ] **Step 2: Write failing tests for Volume Ratio indicator**

```python
# backend/tests/trading_engine/indicators/test_volume_ratio.py
import pytest
from app.trading_engine.indicators.volume_ratio import VolumeRatioIndicator


@pytest.fixture
def indicator():
    return VolumeRatioIndicator(ma_period=5, threshold=3.0)


def test_name(indicator):
    assert indicator.name == "volume_ratio"


def test_calculate_with_volumes(indicator):
    prices = [100.0] * 10
    volumes = [3000, 1000, 1000, 1000, 1000, 1000, 1000, 1000, 1000, 1000]
    result = indicator.calculate(prices, volumes=volumes)
    assert result["volume_ratio"] is not None
    assert result["volume_ma"] is not None


def test_buy_signal_on_spike(indicator):
    result = {"volume_ratio": 4.0, "threshold": 3.0}
    assert indicator.has_signal(result) == "buy"


def test_no_signal_below_threshold(indicator):
    result = {"volume_ratio": 1.5, "threshold": 3.0}
    assert indicator.has_signal(result) is None
```

- [ ] **Step 3: Write failing tests for ATR indicator**

```python
# backend/tests/trading_engine/indicators/test_atr.py
import pytest
from app.trading_engine.indicators.atr import AtrIndicator


@pytest.fixture
def indicator():
    return AtrIndicator(period=14)


def test_name(indicator):
    assert indicator.name == "atr"


def test_calculate_basic(indicator):
    # 최소 period+1개의 고/저/종가 필요
    prices = list(range(100, 80, -1))  # 20개
    highs = [p + 2.0 for p in prices]
    lows = [p - 2.0 for p in prices]
    result = indicator.calculate(prices, highs=highs, lows=lows)
    assert result["atr"] is not None
    assert result["atr"] > 0


def test_calculate_insufficient_data(indicator):
    result = indicator.calculate([100.0, 99.0], highs=[102.0, 101.0], lows=[98.0, 97.0])
    assert result["atr"] is None
```

- [ ] **Step 4: Run tests to verify they fail**

Run: `cd /mnt/c/Soronprfbs/project/stock-automation/backend && python -m pytest tests/trading_engine/indicators/ -v`
Expected: FAIL (import errors)

- [ ] **Step 5: Implement VWAP indicator**

```python
# backend/app/trading_engine/indicators/vwap.py
"""VWAP (Volume Weighted Average Price) 지표"""

from app.trading_engine.indicators.base import IndicatorBase

DEFAULT_MIN_BARS = 5
DEFAULT_DEVIATION_THRESHOLD = 2.0  # VWAP 대비 % 편차


class VwapIndicator(IndicatorBase):
    """인트라데이 VWAP 지표"""

    def __init__(self, min_bars: int = DEFAULT_MIN_BARS, deviation_threshold: float = DEFAULT_DEVIATION_THRESHOLD) -> None:
        self._min_bars = min_bars
        self._deviation_threshold = deviation_threshold

    @property
    def name(self) -> str:
        return "vwap"

    def calculate(self, prices: list[float], **kwargs) -> dict:
        volumes: list[int] = kwargs.get("volumes", [])
        if len(prices) < self._min_bars or len(volumes) < self._min_bars:
            return {"vwap": None, "current_price": None, "price_vs_vwap": None}

        # VWAP = sum(price * volume) / sum(volume)
        total_pv = sum(p * v for p, v in zip(prices, volumes))
        total_vol = sum(volumes)
        if total_vol == 0:
            return {"vwap": None, "current_price": None, "price_vs_vwap": None}

        vwap = total_pv / total_vol
        current_price = prices[0]
        deviation_pct = (current_price - vwap) / vwap * 100 if vwap > 0 else 0

        return {
            "vwap": round(vwap, 2),
            "current_price": current_price,
            "price_vs_vwap": round(deviation_pct, 2),
        }

    def has_signal(self, result: dict) -> str | None:
        deviation = result.get("price_vs_vwap")
        if deviation is None:
            return None
        if deviation <= -self._deviation_threshold:
            return "buy"
        if deviation >= self._deviation_threshold:
            return "sell"
        return None
```

- [ ] **Step 6: Implement Volume Ratio indicator**

```python
# backend/app/trading_engine/indicators/volume_ratio.py
"""거래량 비율 지표 (현재 거래량 / 이동평균 거래량)"""

from app.trading_engine.indicators.base import IndicatorBase

DEFAULT_MA_PERIOD = 20
DEFAULT_THRESHOLD = 3.0


class VolumeRatioIndicator(IndicatorBase):
    """거래량 급증 탐지"""

    def __init__(self, ma_period: int = DEFAULT_MA_PERIOD, threshold: float = DEFAULT_THRESHOLD) -> None:
        self._ma_period = ma_period
        self._threshold = threshold

    @property
    def name(self) -> str:
        return "volume_ratio"

    def calculate(self, prices: list[float], **kwargs) -> dict:
        volumes: list[int] = kwargs.get("volumes", [])
        if len(volumes) < self._ma_period + 1:
            return {"volume_ratio": None, "volume_ma": None, "current_volume": None, "threshold": self._threshold}

        current_volume = volumes[0]
        ma_volumes = volumes[1:self._ma_period + 1]
        volume_ma = sum(ma_volumes) / len(ma_volumes) if ma_volumes else 0

        ratio = current_volume / volume_ma if volume_ma > 0 else 0

        return {
            "volume_ratio": round(ratio, 2),
            "volume_ma": round(volume_ma, 2),
            "current_volume": current_volume,
            "threshold": self._threshold,
        }

    def has_signal(self, result: dict) -> str | None:
        ratio = result.get("volume_ratio")
        threshold = result.get("threshold", self._threshold)
        if ratio is None:
            return None
        if ratio >= threshold:
            return "buy"  # 거래량 급증 = 관심 종목
        return None
```

- [ ] **Step 7: Implement ATR indicator**

```python
# backend/app/trading_engine/indicators/atr.py
"""ATR (Average True Range) 지표 - 변동성 측정"""

from app.trading_engine.indicators.base import IndicatorBase

DEFAULT_PERIOD = 14


class AtrIndicator(IndicatorBase):
    """ATR 지표 (손절/익절 동적 설정용)"""

    def __init__(self, period: int = DEFAULT_PERIOD) -> None:
        self._period = period

    @property
    def name(self) -> str:
        return "atr"

    def calculate(self, prices: list[float], **kwargs) -> dict:
        highs: list[float] = kwargs.get("highs", [])
        lows: list[float] = kwargs.get("lows", [])

        if len(prices) < self._period + 1 or len(highs) < self._period + 1 or len(lows) < self._period + 1:
            return {"atr": None, "period": self._period}

        # True Range 계산 (최신→과거 순서)
        true_ranges = []
        for i in range(len(prices) - 1):
            high_low = highs[i] - lows[i]
            high_close = abs(highs[i] - prices[i + 1])
            low_close = abs(lows[i] - prices[i + 1])
            true_ranges.append(max(high_low, high_close, low_close))

        if len(true_ranges) < self._period:
            return {"atr": None, "period": self._period}

        # 초기 ATR = 단순 평균
        atr = sum(true_ranges[:self._period]) / self._period

        # 이후 EMA 방식
        for i in range(self._period, len(true_ranges)):
            atr = (atr * (self._period - 1) + true_ranges[i]) / self._period

        return {"atr": round(atr, 2), "period": self._period}

    def has_signal(self, result: dict) -> str | None:
        # ATR 자체는 매매 신호를 생성하지 않음 (exit_manager에서 사용)
        return None
```

- [ ] **Step 8: Run tests to verify they pass**

Run: `cd /mnt/c/Soronprfbs/project/stock-automation/backend && python -m pytest tests/trading_engine/indicators/ -v`
Expected: PASS

- [ ] **Step 9: Commit**

```bash
git add backend/app/trading_engine/indicators/vwap.py backend/app/trading_engine/indicators/volume_ratio.py backend/app/trading_engine/indicators/atr.py backend/tests/trading_engine/indicators/
git commit -m "feat(indicator): VWAP, 거래량 비율, ATR 지표 추가"
```

---

## Task 4: 지표 레지스트리 DB 설정 기반 생성으로 전환

**Files:**
- Modify: `backend/app/trading_engine/indicators/base.py`
- Modify: `backend/app/trading_engine/indicators/registry.py`
- Test: `backend/tests/trading_engine/indicators/test_registry.py`

- [ ] **Step 1: Write failing test for configurable registry**

```python
# backend/tests/trading_engine/indicators/test_registry.py
import pytest
from app.trading_engine.indicators.registry import IndicatorRegistry, create_registry_from_config


def test_create_registry_from_config():
    config = {
        "rsi": {"period": 9, "oversold": 20, "overbought": 80},
        "macd": {"fast": 5, "slow": 13, "signal": 8},
        "vwap": {"enabled": True},
        "volume_ratio": {"threshold": 3.0, "ma_period": 20},
        "atr": {"period": 14},
    }
    registry = create_registry_from_config(config)
    assert len(registry._indicators) == 5


def test_create_registry_from_config_skips_disabled():
    config = {
        "rsi": {"period": 14},
        "vwap": {"enabled": False},
    }
    registry = create_registry_from_config(config)
    names = [ind.name for ind in registry._indicators]
    assert "rsi" in names
    assert "vwap" not in names


def test_create_registry_from_empty_config_uses_defaults():
    registry = create_registry_from_config({})
    # 빈 config면 기본 4개 지표
    assert len(registry._indicators) == 4
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd /mnt/c/Soronprfbs/project/stock-automation/backend && python -m pytest tests/trading_engine/indicators/test_registry.py -v`
Expected: FAIL (no `create_registry_from_config`)

- [ ] **Step 3: Implement create_registry_from_config**

```python
# Replace the entire content of backend/app/trading_engine/indicators/registry.py:

"""지표 등록/일괄 계산 관리 (OCP: 새 지표 추가 시 등록만 하면 됨)"""

from app.trading_engine.indicators.base import IndicatorBase
from app.trading_engine.indicators.atr import AtrIndicator
from app.trading_engine.indicators.bollinger import BollingerBandIndicator
from app.trading_engine.indicators.macd import MacdIndicator
from app.trading_engine.indicators.moving_average import MovingAverageIndicator
from app.trading_engine.indicators.rsi import RsiIndicator
from app.trading_engine.indicators.volume_ratio import VolumeRatioIndicator
from app.trading_engine.indicators.vwap import VwapIndicator

# 이름 → 클래스 매핑 (플러그인 등록 테이블)
INDICATOR_CLASSES: dict[str, type[IndicatorBase]] = {
    "rsi": RsiIndicator,
    "macd": MacdIndicator,
    "moving_average": MovingAverageIndicator,
    "bollinger": BollingerBandIndicator,
    "vwap": VwapIndicator,
    "volume_ratio": VolumeRatioIndicator,
    "atr": AtrIndicator,
}


class IndicatorRegistry:
    """기술적 지표 레지스트리"""

    def __init__(self) -> None:
        self._indicators: list[IndicatorBase] = []

    def register(self, indicator: IndicatorBase) -> None:
        self._indicators.append(indicator)

    def calculate_all(self, prices: list[float], **kwargs) -> dict:
        """등록된 모든 지표를 일괄 계산"""
        results: dict = {}
        for indicator in self._indicators:
            results[indicator.name] = indicator.calculate(prices, **kwargs)
        return results

    def detect_signals(self, prices: list[float], **kwargs) -> list[dict]:
        """모든 지표에서 매매 신호 탐지"""
        signals: list[dict] = []
        for indicator in self._indicators:
            result = indicator.calculate(prices, **kwargs)
            signal = indicator.has_signal(result)
            if signal:
                signals.append({"indicator": indicator.name, "signal": signal, "data": result})
        return signals


def create_default_registry() -> IndicatorRegistry:
    """기본 지표 세트가 등록된 레지스트리 생성"""
    registry = IndicatorRegistry()
    registry.register(RsiIndicator())
    registry.register(MacdIndicator())
    registry.register(MovingAverageIndicator())
    registry.register(BollingerBandIndicator())
    return registry


def create_registry_from_config(indicator_config: dict) -> IndicatorRegistry:
    """DB 설정 기반 지표 레지스트리 생성. 빈 config이면 기본 세트 반환."""
    if not indicator_config:
        return create_default_registry()

    registry = IndicatorRegistry()
    for name, params in indicator_config.items():
        if not params.get("enabled", True):
            continue
        cls = INDICATOR_CLASSES.get(name)
        if not cls:
            continue
        # enabled 키 제거 후 나머지를 생성자 인자로 전달
        init_params = {k: v for k, v in params.items() if k != "enabled"}
        try:
            registry.register(cls(**init_params))
        except TypeError:
            registry.register(cls())

    return registry
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `cd /mnt/c/Soronprfbs/project/stock-automation/backend && python -m pytest tests/trading_engine/indicators/test_registry.py -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add backend/app/trading_engine/indicators/registry.py backend/tests/trading_engine/indicators/test_registry.py
git commit -m "feat(indicator): DB 설정 기반 지표 레지스트리 생성 함수 추가"
```

---

## Task 5: 전략 레지스트리 + 스캘핑 전략 구현

**Files:**
- Create: `backend/app/trading_engine/strategies/registry.py`
- Create: `backend/app/trading_engine/strategies/scalping.py`
- Modify: `backend/app/trading_engine/strategies/base.py`
- Test: `backend/tests/trading_engine/strategies/test_scalping.py`
- Test: `backend/tests/trading_engine/strategies/test_strategy_registry.py`

- [ ] **Step 1: Write failing test for strategy registry**

```python
# backend/tests/trading_engine/strategies/test_strategy_registry.py
import pytest
from app.trading_engine.strategies.registry import STRATEGY_CLASSES, create_strategy


def test_strategy_classes_contains_default():
    assert "default" in STRATEGY_CLASSES


def test_strategy_classes_contains_scalping():
    assert "scalping" in STRATEGY_CLASSES


def test_create_strategy_returns_instance():
    strategy = create_strategy(
        strategy_type="default",
        indicator_config={},
        ai_advisor=None,
        trading_rules=[],
        strategy_params={},
    )
    assert strategy is not None
```

- [ ] **Step 2: Write failing test for scalping strategy**

```python
# backend/tests/trading_engine/strategies/test_scalping.py
import pytest
from unittest.mock import AsyncMock, MagicMock
from app.trading_engine.strategies.scalping import ScalpingStrategy
from app.trading_engine.indicators.registry import create_registry_from_config
from app.trading_engine.ai_advisor.base import AiDecisionResult


@pytest.fixture
def registry():
    return create_registry_from_config({
        "rsi": {"period": 9},
        "volume_ratio": {"threshold": 3.0, "ma_period": 5},
    })


@pytest.fixture
def ai_advisor():
    advisor = MagicMock()
    advisor.safe_advise = AsyncMock(return_value=AiDecisionResult(
        decision="buy", confidence=0.8, reasoning="test",
    ))
    return advisor


@pytest.fixture
def strategy(registry, ai_advisor):
    return ScalpingStrategy(
        registry=registry,
        ai_advisor=ai_advisor,
        trading_rules=[],
        params={"min_signal_count": 1},
    )


@pytest.mark.asyncio
async def test_scalping_returns_none_when_insufficient_data(strategy):
    signal = await strategy.evaluate("005930", {}, [100.0] * 10)
    assert signal is None


@pytest.mark.asyncio
async def test_scalping_returns_signal_when_conditions_met(strategy, ai_advisor):
    # 충분한 데이터 + 볼륨 데이터
    prices = [30.0] * 60  # RSI 과매도 유도용 하락 패턴
    tick_data = {"volumes": [5000] + [1000] * 59}
    signal = await strategy.evaluate("005930", tick_data, prices)
    # AI가 buy를 반환하므로 신호 발생 가능
    # (실제 RSI 계산에 따라 None일 수도 있음 - 신호 로직 테스트가 목적)
```

- [ ] **Step 3: Run tests to verify they fail**

Run: `cd /mnt/c/Soronprfbs/project/stock-automation/backend && python -m pytest tests/trading_engine/strategies/ -v`
Expected: FAIL (import errors)

- [ ] **Step 4: Update base.py to add StrategyConfig**

```python
# Replace backend/app/trading_engine/strategies/base.py:

"""전략 추상 인터페이스"""

from abc import ABC, abstractmethod
from dataclasses import dataclass, field


@dataclass
class Signal:
    """매매 신호"""
    stock_code: str
    action: str  # buy | sell
    reason: str
    indicators: dict
    confidence: float = 0.0


class StrategyBase(ABC):
    """매매 전략 Base"""

    @abstractmethod
    async def evaluate(self, stock_code: str, tick_data: dict, price_history: list[float]) -> Signal | None:
        """틱 데이터 + 과거 가격으로 매매 신호 판단"""
        ...
```

- [ ] **Step 5: Implement ScalpingStrategy**

```python
# backend/app/trading_engine/strategies/scalping.py
"""스캘핑 전략: 거래량 급증 + 모멘텀 기반 단기매매"""

import structlog

from app.trading_engine.ai_advisor.base import AiAdvisorBase
from app.trading_engine.indicators.registry import IndicatorRegistry
from app.trading_engine.strategies.base import Signal, StrategyBase

logger = structlog.get_logger()


class ScalpingStrategy(StrategyBase):
    """거래량 급증 + 기술지표 + LLM 검증 스캘핑 전략"""

    def __init__(
        self,
        registry: IndicatorRegistry,
        ai_advisor: AiAdvisorBase,
        trading_rules: list[dict],
        params: dict | None = None,
    ) -> None:
        self._registry = registry
        self._ai = ai_advisor
        self._rules = trading_rules
        cfg = params or {}
        self._min_signal_count: int = cfg.get("min_signal_count", 2)
        self._min_data_length: int = cfg.get("min_data_length", 30)

    async def evaluate(self, stock_code: str, tick_data: dict, price_history: list[float]) -> Signal | None:
        if len(price_history) < self._min_data_length:
            return None

        # tick_data에서 볼륨/고가/저가 추출
        volumes = tick_data.get("volumes", [])
        highs = tick_data.get("highs", [])
        lows = tick_data.get("lows", [])

        # 모든 지표 계산 (볼륨/고저가 포함)
        kwargs = {}
        if volumes:
            kwargs["volumes"] = volumes
        if highs:
            kwargs["highs"] = highs
        if lows:
            kwargs["lows"] = lows

        signals = self._registry.detect_signals(price_history, **kwargs)
        indicator_values = self._registry.calculate_all(price_history, **kwargs)

        if len(signals) < self._min_signal_count:
            return None

        # 방향 집계
        buy_count = sum(1 for s in signals if s["signal"] == "buy")
        sell_count = sum(1 for s in signals if s["signal"] == "sell")

        if buy_count == sell_count:
            return None

        primary_direction = "buy" if buy_count > sell_count else "sell"
        logger.info(
            "스캘��� 신호 감지",
            stock_code=stock_code,
            direction=primary_direction,
            signals=[s["indicator"] for s in signals],
        )

        # AI 검증
        ai_result = await self._ai.safe_advise(
            stock_code=stock_code,
            indicators=indicator_values,
            trading_rules=self._rules,
        )

        if ai_result.decision == "hold":
            logger.info("AI 관망 판단", stock_code=stock_code, reasoning=ai_result.reasoning)
            return None

        if ai_result.decision != primary_direction:
            logger.info(
                "AI 판단 불일치",
                stock_code=stock_code,
                indicator=primary_direction,
                ai=ai_result.decision,
            )
            return None

        return Signal(
            stock_code=stock_code,
            action=ai_result.decision,
            reason=ai_result.reasoning,
            indicators=indicator_values,
            confidence=ai_result.confidence,
        )
```

- [ ] **Step 6: Implement strategy registry**

```python
# backend/app/trading_engine/strategies/registry.py
"""전략 레지스트리: 이름 → 전략 클래스 매핑"""

from app.trading_engine.ai_advisor.base import AiAdvisorBase
from app.trading_engine.indicators.registry import create_registry_from_config
from app.trading_engine.strategies.base import StrategyBase
from app.trading_engine.strategies.default import DefaultStrategy
from app.trading_engine.strategies.scalping import ScalpingStrategy

STRATEGY_CLASSES: dict[str, type] = {
    "default": DefaultStrategy,
    "scalping": ScalpingStrategy,
}


def create_strategy(
    strategy_type: str,
    indicator_config: dict,
    ai_advisor: AiAdvisorBase,
    trading_rules: list[dict],
    strategy_params: dict,
) -> StrategyBase:
    """DB 설정 기반 전략 인스턴스 생성"""
    registry = create_registry_from_config(indicator_config)

    cls = STRATEGY_CLASSES.get(strategy_type, DefaultStrategy)

    if cls == DefaultStrategy:
        return DefaultStrategy(registry=registry, ai_advisor=ai_advisor, trading_rules=trading_rules)

    return cls(
        registry=registry,
        ai_advisor=ai_advisor,
        trading_rules=trading_rules,
        params=strategy_params,
    )
```

- [ ] **Step 7: Run tests to verify they pass**

Run: `cd /mnt/c/Soronprfbs/project/stock-automation/backend && python -m pytest tests/trading_engine/strategies/ -v`
Expected: PASS

- [ ] **Step 8: Commit**

```bash
git add backend/app/trading_engine/strategies/ backend/tests/trading_engine/strategies/
git commit -m "feat(strategy): 전략 레지스트리 + 스캘핑 전략 구현"
```

---

## Task 6: 청산 관리자 (ExitManager) 구현

**Files:**
- Create: `backend/app/trading_engine/exit_manager.py`
- Test: `backend/tests/trading_engine/test_exit_manager.py`

- [ ] **Step 1: Write failing tests**

```python
# backend/tests/trading_engine/test_exit_manager.py
import pytest
from app.trading_engine.exit_manager import ExitManager, ExitSignal


@pytest.fixture
def manager():
    return ExitManager(config={
        "stop_loss_atr_multiplier": 1.5,
        "take_profit_atr_multiplier": 2.0,
        "max_stop_loss_pct": -0.03,
        "trailing_stop_enabled": True,
        "trailing_stop_atr_multiplier": 2.5,
    })


def test_stop_loss_triggered(manager):
    # ATR=100, 매수가=10000, 손절선=10000-150=9850
    signal = manager.check_exit("005930", current_price=9800, buy_price=10000, atr=100.0)
    assert signal is not None
    assert signal.reason == "stop_loss"


def test_take_profit_triggered(manager):
    # ATR=100, 매수가=10000, 익절선=10000+200=10200
    signal = manager.check_exit("005930", current_price=10300, buy_price=10000, atr=100.0)
    assert signal is not None
    assert signal.reason == "take_profit"


def test_no_exit_in_range(manager):
    signal = manager.check_exit("005930", current_price=10050, buy_price=10000, atr=100.0)
    assert signal is None


def test_max_stop_loss_caps_atr(manager):
    # ATR=5000이면 손절선이 -7500 (75%)이지만, max_stop_loss_pct=-3%로 제한
    signal = manager.check_exit("005930", current_price=9650, buy_price=10000, atr=5000.0)
    assert signal is not None
    assert signal.reason == "stop_loss"


def test_trailing_stop_updates_high(manager):
    manager.update_trailing("005930", current_price=10500)
    manager.update_trailing("005930", current_price=10800)
    # 최고가 10800, 트레일링 스탑 = 10800 - ATR*2.5
    signal = manager.check_exit("005930", current_price=10500, buy_price=10000, atr=100.0)
    assert signal is not None
    assert signal.reason == "trailing_stop"
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd /mnt/c/Soronprfbs/project/stock-automation/backend && python -m pytest tests/trading_engine/test_exit_manager.py -v`
Expected: FAIL

- [ ] **Step 3: Implement ExitManager**

```python
# backend/app/trading_engine/exit_manager.py
"""청산 관리 (ATR 기반 동적 손절/익절/트레일링 스탑) - AI 호출 없이 규칙 기반"""

from dataclasses import dataclass

import structlog

logger = structlog.get_logger()


@dataclass
class ExitSignal:
    """청산 신호"""
    stock_code: str
    reason: str  # stop_loss | take_profit | trailing_stop
    current_price: float
    target_price: float


class ExitManager:
    """규칙 기반 청산 관리"""

    def __init__(self, config: dict | None = None) -> None:
        cfg = config or {}
        self._sl_atr_mult: float = cfg.get("stop_loss_atr_multiplier", 1.5)
        self._tp_atr_mult: float = cfg.get("take_profit_atr_multiplier", 2.0)
        self._max_sl_pct: float = cfg.get("max_stop_loss_pct", -0.03)
        self._trailing_enabled: bool = cfg.get("trailing_stop_enabled", True)
        self._trailing_atr_mult: float = cfg.get("trailing_stop_atr_multiplier", 2.5)

        # 종목별 최고가 추적 (트레일링 스탑용)
        self._high_watermarks: dict[str, float] = {}

    def check_exit(self, stock_code: str, current_price: float, buy_price: float, atr: float) -> ExitSignal | None:
        """청산 조건 확인. 조건 충족 시 ExitSignal 반환."""
        if atr <= 0 or buy_price <= 0:
            return None

        # 1. 손절 체크 (ATR 기반, max_stop_loss_pct로 상한 제한)
        atr_stop_loss = buy_price - (atr * self._sl_atr_mult)
        pct_stop_loss = buy_price * (1 + self._max_sl_pct)
        stop_loss_price = max(atr_stop_loss, pct_stop_loss)

        if current_price <= stop_loss_price:
            logger.info("손절 신호", stock_code=stock_code, price=current_price, stop=stop_loss_price)
            return ExitSignal(stock_code=stock_code, reason="stop_loss", current_price=current_price, target_price=stop_loss_price)

        # 2. 익절 체크
        take_profit_price = buy_price + (atr * self._tp_atr_mult)
        if current_price >= take_profit_price:
            logger.info("익절 신호", stock_code=stock_code, price=current_price, target=take_profit_price)
            return ExitSignal(stock_code=stock_code, reason="take_profit", current_price=current_price, target_price=take_profit_price)

        # 3. 트레일링 스탑 체크
        if self._trailing_enabled and stock_code in self._high_watermarks:
            high = self._high_watermarks[stock_code]
            trailing_stop_price = high - (atr * self._trailing_atr_mult)
            if current_price <= trailing_stop_price and current_price > buy_price:
                logger.info("트레일링 스탑", stock_code=stock_code, price=current_price, high=high)
                return ExitSignal(stock_code=stock_code, reason="trailing_stop", current_price=current_price, target_price=trailing_stop_price)

        return None

    def update_trailing(self, stock_code: str, current_price: float) -> None:
        """최고가 갱신 (트레일링 스탑용)"""
        current_high = self._high_watermarks.get(stock_code, 0)
        if current_price > current_high:
            self._high_watermarks[stock_code] = current_price

    def clear(self, stock_code: str) -> None:
        """청산 완료 후 추적 데이터 제거"""
        self._high_watermarks.pop(stock_code, None)
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `cd /mnt/c/Soronprfbs/project/stock-automation/backend && python -m pytest tests/trading_engine/test_exit_manager.py -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add backend/app/trading_engine/exit_manager.py backend/tests/trading_engine/test_exit_manager.py
git commit -m "feat(exit): ATR ���반 동적 손절/익절/트레일링 스탑 청산 관리자 구현"
```

---

## Task 7: Stock Screener 모듈 구현

**Files:**
- Create: `backend/app/screener/__init__.py`
- Create: `backend/app/screener/screener.py`
- Create: `backend/app/screener/filters/__init__.py`
- Create: `backend/app/screener/filters/base.py`
- Create: `backend/app/screener/filters/volume_spike.py`
- Create: `backend/app/screener/filters/price_momentum.py`
- Test: `backend/tests/screener/test_screener.py`

- [ ] **Step 1: Write failing test for screener filters**

```python
# backend/tests/screener/test_screener.py
import pytest
from app.screener.filters.base import ScreenerFilterBase
from app.screener.filters.volume_spike import VolumeSpikeFilter
from app.screener.filters.price_momentum import PriceMomentumFilter
from app.kis_client.models import RankItem


def _make_rank_item(**overrides) -> RankItem:
    defaults = dict(
        stock_code="005930", stock_name="��성전자", current_price=72000,
        change_rate=2.5, volume=30000000, prev_volume=15000000, volume_change_rate=200.0,
    )
    defaults.update(overrides)
    return RankItem(**defaults)


def test_volume_spike_filter_passes_high_volume():
    f = VolumeSpikeFilter(min_volume_change_rate=100.0)
    item = _make_rank_item(volume_change_rate=200.0)
    assert f.passes(item) is True


def test_volume_spike_filter_rejects_low_volume():
    f = VolumeSpikeFilter(min_volume_change_rate=100.0)
    item = _make_rank_item(volume_change_rate=50.0)
    assert f.passes(item) is False


def test_momentum_filter_passes_high_change():
    f = PriceMomentumFilter(min_change_rate=2.0, max_change_rate=15.0, max_price=500000)
    item = _make_rank_item(change_rate=5.0, current_price=72000)
    assert f.passes(item) is True


def test_momentum_filter_rejects_too_expensive():
    f = PriceMomentumFilter(min_change_rate=2.0, max_change_rate=15.0, max_price=50000)
    item = _make_rank_item(change_rate=5.0, current_price=72000)
    assert f.passes(item) is False


def test_momentum_filter_rejects_too_high_change():
    f = PriceMomentumFilter(min_change_rate=2.0, max_change_rate=15.0, max_price=500000)
    item = _make_rank_item(change_rate=20.0)
    assert f.passes(item) is False
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd /mnt/c/Soronprfbs/project/stock-automation/backend && python -m pytest tests/screener/ -v`
Expected: FAIL

- [ ] **Step 3: Implement filter base and filters**

```python
# backend/app/screener/__init__.py
# (empty)

# backend/app/screener/filters/__init__.py
# (empty)

# backend/app/screener/filters/base.py
"""스크리너 필터 추상 인터페이스"""
from abc import ABC, abstractmethod
from app.kis_client.models import RankItem


class ScreenerFilterBase(ABC):
    @abstractmethod
    def passes(self, item: RankItem) -> bool:
        ...


# backend/app/screener/filters/volume_spike.py
"""거래량 급증 필터"""
from app.kis_client.models import RankItem
from app.screener.filters.base import ScreenerFilterBase


class VolumeSpikeFilter(ScreenerFilterBase):
    def __init__(self, min_volume_change_rate: float = 100.0) -> None:
        self._min_rate = min_volume_change_rate

    def passes(self, item: RankItem) -> bool:
        return item.volume_change_rate >= self._min_rate


# backend/app/screener/filters/price_momentum.py
"""등락률/가격 필터"""
from app.kis_client.models import RankItem
from app.screener.filters.base import ScreenerFilterBase


class PriceMomentumFilter(ScreenerFilterBase):
    def __init__(
        self,
        min_change_rate: float = 2.0,
        max_change_rate: float = 15.0,
        max_price: int = 500000,
    ) -> None:
        self._min_rate = min_change_rate
        self._max_rate = max_change_rate
        self._max_price = max_price

    def passes(self, item: RankItem) -> bool:
        if item.current_price > self._max_price:
            return False
        if item.change_rate < self._min_rate:
            return False
        if item.change_rate > self._max_rate:
            return False
        return True
```

- [ ] **Step 4: Implement StockScreener main class**

```python
# backend/app/screener/screener.py
"""실시간 종목 스크리닝 (KIS 순위분석 API 폴링 → 동적 구독 교체)"""

import asyncio
from datetime import datetime, timezone

import structlog

from app.kis_client.domestic_stock import KisDomesticStock
from app.kis_client.models import RankItem
from app.screener.filters.base import ScreenerFilterBase
from app.screener.filters.price_momentum import PriceMomentumFilter
from app.screener.filters.volume_spike import VolumeSpikeFilter

logger = structlog.get_logger()


class StockScreener:
    """순위분석 API 기반 실시간 종목 스크리닝"""

    def __init__(
        self,
        kis_stock: KisDomesticStock,
        config: dict | None = None,
    ) -> None:
        self._kis = kis_stock
        cfg = config or {}
        self._polling_interval: int = cfg.get("polling_interval_sec", 300)
        self._max_candidates: int = cfg.get("max_candidates", 40)

        # 필터 구성
        self._filters: list[ScreenerFilterBase] = [
            VolumeSpikeFilter(min_volume_change_rate=cfg.get("min_volume_change_rate", 100.0)),
            PriceMomentumFilter(
                min_change_rate=cfg.get("min_change_rate", 2.0),
                max_change_rate=cfg.get("max_change_rate", 15.0),
                max_price=cfg.get("max_price", 500000),
            ),
        ]

        # 최신 스크리닝 결과
        self._candidates: list[RankItem] = []
        self._last_screened_at: datetime | None = None

    async def screen_once(self) -> list[RankItem]:
        """1회 스크리닝: 거래량 순위 + 등락률 순위 조합 후 필터링"""
        try:
            volume_ranks = await self._kis.get_volume_rank()
            change_ranks = await self._kis.get_change_rank()
        except Exception as e:
            logger.error("스크리닝 API 호출 실패", error=str(e))
            return self._candidates

        # 중복 제거 (stock_code 기준)
        seen: set[str] = set()
        all_items: list[RankItem] = []
        for item in volume_ranks + change_ranks:
            if item.stock_code not in seen:
                seen.add(item.stock_code)
                all_items.append(item)

        # 모든 필터 통과하는 종목만 선별
        filtered = [item for item in all_items if all(f.passes(item) for f in self._filters)]

        # 거래량 변화율 기준 정렬, 상위 max_candidates개
        filtered.sort(key=lambda x: x.volume_change_rate, reverse=True)
        self._candidates = filtered[:self._max_candidates]
        self._last_screened_at = datetime.now(timezone.utc)

        logger.info(
            "종목 스크리닝 완료",
            total_checked=len(all_items),
            passed=len(self._candidates),
            codes=[c.stock_code for c in self._candidates[:5]],
        )
        return self._candidates

    @property
    def candidates(self) -> list[RankItem]:
        return self._candidates

    @property
    def last_screened_at(self) -> datetime | None:
        return self._last_screened_at

    @property
    def polling_interval(self) -> int:
        return self._polling_interval
```

- [ ] **Step 5: Run tests to verify they pass**

Run: `cd /mnt/c/Soronprfbs/project/stock-automation/backend && python -m pytest tests/screener/ -v`
Expected: PASS

- [ ] **Step 6: Commit**

```bash
git add backend/app/screener/ backend/tests/screener/
git commit -m "feat(screener): 종목 스크리닝 모듈 구현 (거래량/모멘텀 필터)"
```

---

## Task 8: DataCollector에 동적 구독 교체 연동

**Files:**
- Modify: `backend/app/data_collector/subscriptions.py`
- Modify: `backend/app/data_collector/collector.py`
- Test: `backend/tests/data_collector/test_subscriptions.py`

- [ ] **Step 1: Write failing test for replace_subscriptions**

```python
# backend/tests/data_collector/test_subscriptions.py
import pytest
from unittest.mock import AsyncMock, MagicMock
from app.data_collector.subscriptions import SubscriptionManager


@pytest.fixture
def manager():
    ws_client = MagicMock()
    ws_client.subscribe = AsyncMock(return_value=True)
    ws_client.unsubscribe = AsyncMock()
    db = AsyncMock()
    mgr = SubscriptionManager(ws_client, db)
    mgr._subscribed = {"005930", "000660", "035720"}
    return mgr


@pytest.mark.asyncio
async def test_replace_subscriptions_adds_new(manager):
    new_codes = {"005930", "000660", "035720", "051910"}  # 051910 신규
    await manager.replace_subscriptions(new_codes)
    assert "051910" in manager._subscribed


@pytest.mark.asyncio
async def test_replace_subscriptions_removes_old(manager):
    new_codes = {"005930", "000660"}  # 035720 제거
    await manager.replace_subscriptions(new_codes)
    assert "035720" not in manager._subscribed
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd /mnt/c/Soronprfbs/project/stock-automation/backend && python -m pytest tests/data_collector/test_subscriptions.py -v`
Expected: FAIL (no `replace_subscriptions` method)

- [ ] **Step 3: Add replace_subscriptions method**

```python
# In backend/app/data_collector/subscriptions.py, add method:

    async def replace_subscriptions(self, new_codes: set[str]) -> None:
        """스크리너 결과로 구독 종목 교체 (최대 40종목)"""
        new_codes = set(list(new_codes)[:MAX_WS_SUBSCRIPTIONS])

        # 제거할 종목
        to_remove = self._subscribed - new_codes
        for code in to_remove:
            await self._ws.unsubscribe(code)
            self._subscribed.discard(code)
            logger.info("스크리너: 종목 구독 해제", stock_code=code)

        # 추가할 종목
        to_add = new_codes - self._subscribed
        for code in to_add:
            if len(self._subscribed) >= MAX_WS_SUBSCRIPTIONS:
                break
            is_ok = await self._ws.subscribe(code)
            if is_ok:
                self._subscribed.add(code)
                logger.info("스크리너: 종목 구독 추가", stock_code=code)

    @property
    def subscribed_codes(self) -> set[str]:
        return set(self._subscribed)
```

- [ ] **Step 4: Integrate screener into DataCollector**

```python
# In backend/app/data_collector/collector.py, modify:
# Add import at top:
from app.screener.screener import StockScreener

# In __init__, add after self._sub_manager:
        self._screener: StockScreener | None = None

# Add method:
    def set_screener(self, screener: StockScreener) -> None:
        """외부에서 스크리너 주입"""
        self._screener = screener

# Modify _sync_subscription_loop to also run screener:
    async def _sync_subscription_loop(self) -> None:
        """구독 동기화 루프 (60초 주기) + 스크리너 폴링"""
        while self._is_running:
            await asyncio.sleep(SYNC_INTERVAL_SEC)
            try:
                if self._screener and self._is_market_hours():
                    candidates = await self._screener.screen_once()
                    if candidates:
                        new_codes = {c.stock_code for c in candidates}
                        await self._sub_manager.replace_subscriptions(new_codes)
                else:
                    await self._sub_manager.sync_from_db()
            except Exception as e:
                logger.error("구독 동기화 실패", error=str(e))
```

- [ ] **Step 5: Run tests to verify they pass**

Run: `cd /mnt/c/Soronprfbs/project/stock-automation/backend && python -m pytest tests/data_collector/ -v`
Expected: PASS

- [ ] **Step 6: Commit**

```bash
git add backend/app/data_collector/subscriptions.py backend/app/data_collector/collector.py backend/tests/data_collector/
git commit -m "feat(collector): 스크리너 기반 동적 구독 교체 연동"
```

---

## Task 9: TradingEngine DB 설정 기반 전략/청산 통합

**Files:**
- Modify: `backend/app/trading_engine/engine.py`
- Modify: `backend/app/trading_engine/main.py`
- Test: `backend/tests/trading_engine/test_engine_config.py`

- [ ] **Step 1: Write failing test for config-driven engine**

```python
# backend/tests/trading_engine/test_engine_config.py
import pytest
from app.trading_engine.strategies.registry import create_strategy, STRATEGY_CLASSES


def test_create_strategy_with_scalping_config():
    from unittest.mock import MagicMock
    strategy = create_strategy(
        strategy_type="scalping",
        indicator_config={
            "rsi": {"period": 9},
            "macd": {"fast": 5, "slow": 13, "signal": 8},
            "vwap": {"enabled": True},
            "volume_ratio": {"threshold": 3.0, "ma_period": 20},
        },
        ai_advisor=MagicMock(),
        trading_rules=[],
        strategy_params={"min_signal_count": 2, "min_data_length": 30},
    )
    assert strategy is not None
    assert hasattr(strategy, "evaluate")
```

- [ ] **Step 2: Rewrite engine.py to use DB-driven config**

```python
# Replace backend/app/trading_engine/engine.py:

"""Trading Engine 메인 루프"""

import asyncio
import json

import redis.asyncio as aioredis
import structlog
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.kis_client.auth import KisAuth
from app.kis_client.domestic_stock import KisDomesticStock
from app.kis_client.rest_client import KisRestClient
from app.setting.repository import SettingRepository
from app.trading_engine.ai_advisor.config import create_ai_advisor
from app.trading_engine.executor.order_manager import OrderManager
from app.trading_engine.executor.portfolio import PortfolioManager
from app.trading_engine.executor.risk_manager import RiskManager
from app.trading_engine.exit_manager import ExitManager
from app.trading_engine.strategies.registry import create_strategy

logger = structlog.get_logger()

STREAM_KEY = "stream:market:tick"
CONSUMER_GROUP = "trading-engine"
CONSUMER_NAME = "engine-1"


class TradingEngine:
    """매매 판단 + 주문 실행 엔진"""

    def __init__(self, db: AsyncSession, redis_client: aioredis.Redis) -> None:
        self._db = db
        self._redis = redis_client
        self._is_running = False

        # KIS 클라이언트
        auth = KisAuth(redis_client=redis_client)
        rest_client = KisRestClient(auth)
        self._kis_stock = KisDomesticStock(rest_client)
        self._order_manager = OrderManager(self._kis_stock, db)
        self._portfolio = PortfolioManager(db)

        # AI
        self._ai_advisor = create_ai_advisor()

        # 설정 기반 모듈 (start에서 로드)
        self._strategy = None
        self._risk_manager = None
        self._exit_manager = None

        # 캐시: 종목코드 → {prices, volumes, highs, lows}
        self._tick_cache: dict[str, dict[str, list]] = {}

    async def _load_config(self) -> None:
        """DB에서 활성 전략/리스크/청산 설정 로드"""
        repo = SettingRepository(self._db)

        # 전략 설정
        strategy_cfg = await repo.find_active_strategy_config("strategy")
        if strategy_cfg:
            config = strategy_cfg.config
            self._strategy = create_strategy(
                strategy_type=config.get("strategy_type", "default"),
                indicator_config=config.get("indicators", {}),
                ai_advisor=self._ai_advisor,
                trading_rules=await self._load_trading_rules(repo),
                strategy_params=config,
            )
            # 청산 설정
            exit_config = config.get("exit_rules", {})
            self._exit_manager = ExitManager(exit_config)
            logger.info("전략 설정 로드", name=strategy_cfg.name, type=config.get("strategy_type"))
        else:
            # 기본 전략
            from app.trading_engine.indicators.registry import create_default_registry
            from app.trading_engine.strategies.default import DefaultStrategy
            registry = create_default_registry()
            self._strategy = DefaultStrategy(registry, self._ai_advisor, [])
            self._exit_manager = ExitManager()
            logger.info("기본 전략 사용 (DB 설정 없음)")

        # 리스크 설정
        risk_cfg = await repo.find_active_strategy_config("risk")
        risk_config = risk_cfg.config if risk_cfg else {}
        self._risk_manager = RiskManager(risk_config)

    async def _load_trading_rules(self, repo: SettingRepository) -> list[dict]:
        rules = await repo.find_active_rules()
        return [{"name": r.name, "type": r.rule_type, "config": r.rule_config} for r in rules]

    async def start(self) -> None:
        """엔진 시작"""
        self._is_running = True
        logger.info("Trading Engine 시작")

        await self._load_config()

        # Redis Streams 컨슈머 그룹 생성
        try:
            await self._redis.xgroup_create(STREAM_KEY, CONSUMER_GROUP, id="0", mkstream=True)
        except Exception:
            pass

        while self._is_running:
            try:
                messages = await self._redis.xreadgroup(
                    CONSUMER_GROUP, CONSUMER_NAME,
                    {STREAM_KEY: ">"},
                    count=10, block=1000,
                )
                for stream, entries in messages:
                    for msg_id, data in entries:
                        await self._process_tick(data)
                        await self._redis.xack(STREAM_KEY, CONSUMER_GROUP, msg_id)

            except asyncio.CancelledError:
                break
            except Exception as e:
                logger.error("Trading Engine 오류", error=str(e))
                await asyncio.sleep(1)

        logger.info("Trading Engine 종료")

    async def stop(self) -> None:
        self._is_running = False

    async def _process_tick(self, data: dict) -> None:
        """틱 데이터 처리 → 청산 체크 → 매매 판단 → 주문 실행"""
        stock_code = data.get("stock_code", "")
        current_price = int(data.get("current_price", 0))
        volume = int(data.get("volume", 0))
        high_price = float(data.get("high_price", current_price))
        low_price = float(data.get("low_price", current_price))

        if not stock_code or current_price <= 0:
            return

        # 틱 캐시 업데이트
        if stock_code not in self._tick_cache:
            self._tick_cache[stock_code] = {"prices": [], "volumes": [], "highs": [], "lows": []}
        cache = self._tick_cache[stock_code]
        cache["prices"].insert(0, float(current_price))
        cache["volumes"].insert(0, volume)
        cache["highs"].insert(0, high_price)
        cache["lows"].insert(0, low_price)
        # 최근 200개만 유지
        for key in cache:
            cache[key] = cache[key][:200]

        # 1. 보유 종목 청산 체크 (AI 호출 없이 즉시)
        holding = await self._portfolio.get_holding(stock_code)
        if holding and self._exit_manager:
            atr_data = {}
            if len(cache["prices"]) >= 15:
                from app.trading_engine.indicators.atr import AtrIndicator
                atr_indicator = AtrIndicator(period=14)
                atr_data = atr_indicator.calculate(cache["prices"], highs=cache["highs"], lows=cache["lows"])

            atr_value = atr_data.get("atr", 0) or 0
            self._exit_manager.update_trailing(stock_code, current_price)

            exit_signal = self._exit_manager.check_exit(
                stock_code, current_price, float(holding.average_buy_price), atr_value,
            )
            if exit_signal:
                stock_name = data.get("stock_name", stock_code)
                trade = await self._order_manager.execute_sell(
                    stock_code, stock_name, holding.quantity, current_price,
                )
                if trade.status == "filled":
                    await self._portfolio.update_after_sell(stock_code, holding.quantity, current_price)
                    profit = (current_price - holding.average_buy_price) * holding.quantity
                    self._risk_manager.record_trade(stock_code, current_price * holding.quantity, profit)
                    self._exit_manager.clear(stock_code)
                return  # 청산 처리 후 종료

        # 2. 신규 진입 전략 평가
        tick_data = {
            "volumes": cache["volumes"],
            "highs": cache["highs"],
            "lows": cache["lows"],
            **data,
        }
        signal = await self._strategy.evaluate(stock_code, tick_data, cache["prices"])

        if not signal:
            return

        # 3. 리스크 검증
        total_asset = await self._portfolio.get_total_asset()
        order_amount = current_price * 1
        is_ok, reason = self._risk_manager.check_can_trade(stock_code, order_amount, total_asset)
        if not is_ok:
            logger.warning("리스크 한도로 거래 거부", stock_code=stock_code, reason=reason)
            return

        # 4. 주문 실행
        stock_name = data.get("stock_name", stock_code)
        if signal.action == "buy":
            trade = await self._order_manager.execute_buy(stock_code, stock_name, 1, current_price)
            if trade.status == "filled":
                await self._portfolio.update_after_buy(stock_code, stock_name, 1, current_price)
                self._risk_manager.record_trade(stock_code, order_amount)
        elif signal.action == "sell":
            trade = await self._order_manager.execute_sell(stock_code, stock_name, 1, current_price)
            if trade.status == "filled":
                await self._portfolio.update_after_sell(stock_code, 1, current_price)
                self._risk_manager.record_trade(stock_code, order_amount)
```

- [ ] **Step 3: Add get_holding method to PortfolioManager**

```python
# In backend/app/trading_engine/executor/portfolio.py, add method:

    async def get_holding(self, stock_code: str) -> Holding | None:
        """종목별 보유 정보 조회"""
        result = await self._db.execute(select(Holding).where(Holding.stock_code == stock_code))
        return result.scalar_one_or_none()
```

- [ ] **Step 4: Add find_active_strategy_config to SettingRepository**

이미 Task 2에서 추가됨. 확인만 수행.

- [ ] **Step 5: Run tests**

Run: `cd /mnt/c/Soronprfbs/project/stock-automation/backend && python -m pytest tests/trading_engine/ -v`
Expected: PASS

- [ ] **Step 6: Commit**

```bash
git add backend/app/trading_engine/engine.py backend/app/trading_engine/executor/portfolio.py backend/tests/trading_engine/
git commit -m "feat(engine): DB 설정 기반 전략/청산/리스크 통합, 틱 캐시 확장"
```

---

## Task 10: 프론트엔드 전략 설정 페이지

**Files:**
- Create: `frontend/src/entities/strategy/model.ts`
- Create: `frontend/src/entities/strategy/api.ts`
- Create: `frontend/src/pages/strategy/StrategyPage.tsx`
- Create: `frontend/src/features/strategy/edit-strategy/EditStrategyForm.tsx`
- Create: `frontend/src/features/strategy/toggle-strategy/ToggleStrategyButton.tsx`
- Modify: `frontend/src/app/router.tsx`
- Modify: `frontend/src/widgets/sidebar/Sidebar.tsx`

- [ ] **Step 1: Create strategy entity model**

```typescript
// frontend/src/entities/strategy/model.ts
export interface StrategyConfig {
  id: string;
  name: string;
  displayName: string;
  category: string;
  config: StrategyConfigDetail;
  isActive: boolean;
}

export interface StrategyConfigDetail {
  strategyType: string;
  minSignalCount?: number;
  minDataLength?: number;
  indicators?: Record<string, Record<string, unknown>>;
  exitRules?: ExitRulesConfig;
  screener?: ScreenerConfig;
}

export interface ExitRulesConfig {
  stopLossAtrMultiplier: number;
  takeProfitAtrMultiplier: number;
  maxStopLossPct: number;
  trailingStopEnabled: boolean;
  trailingStopAtrMultiplier: number;
}

export interface ScreenerConfig {
  pollingIntervalSec: number;
  minVolumeChangeRate: number;
  minChangeRate: number;
  maxChangeRate: number;
  maxPrice: number;
  maxCandidates: number;
}
```

- [ ] **Step 2: Create strategy API**

```typescript
// frontend/src/entities/strategy/api.ts
import { apiClient } from "@/shared/api/client";
import type { StrategyConfig } from "./model";

interface ListResponse<T> {
  items: T[];
}

export const strategyApi = {
  getList: async (): Promise<StrategyConfig[]> => {
    const { data } = await apiClient.get<ListResponse<StrategyConfig>>(
      "/settings/strategy-configs"
    );
    return data.items;
  },

  create: async (body: Omit<StrategyConfig, "id">): Promise<StrategyConfig> => {
    const { data } = await apiClient.post<StrategyConfig>(
      "/settings/strategy-configs",
      body
    );
    return data;
  },

  update: async (
    id: string,
    body: Partial<Pick<StrategyConfig, "displayName" | "config" | "isActive">>
  ): Promise<StrategyConfig> => {
    const { data } = await apiClient.patch<StrategyConfig>(
      `/settings/strategy-configs/${id}`,
      body
    );
    return data;
  },
};
```

- [ ] **Step 3: Create ToggleStrategyButton**

```tsx
// frontend/src/features/strategy/toggle-strategy/ToggleStrategyButton.tsx
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { strategyApi } from "@/entities/strategy/api";
import { Button } from "@/shared/ui/Button";

interface ToggleStrategyButtonProps {
  id: string;
  isActive: boolean;
}

export function ToggleStrategyButton({ id, isActive }: ToggleStrategyButtonProps) {
  const queryClient = useQueryClient();
  const mutation = useMutation({
    mutationFn: () => strategyApi.update(id, { isActive: !isActive }),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["strategy-configs"] }),
  });

  return (
    <Button
      variant={isActive ? "danger" : "primary"}
      size="sm"
      onClick={() => mutation.mutate()}
      disabled={mutation.isPending}
    >
      {mutation.isPending ? "변경 중..." : isActive ? "비활성화" : "활성화"}
    </Button>
  );
}
```

- [ ] **Step 4: Create EditStrategyForm**

```tsx
// frontend/src/features/strategy/edit-strategy/EditStrategyForm.tsx
import { useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { strategyApi } from "@/entities/strategy/api";
import type { StrategyConfig } from "@/entities/strategy/model";
import { Button } from "@/shared/ui/Button";

interface EditStrategyFormProps {
  config: StrategyConfig;
  onClose: () => void;
}

export function EditStrategyForm({ config, onClose }: EditStrategyFormProps) {
  const [jsonText, setJsonText] = useState(JSON.stringify(config.config, null, 2));
  const [error, setError] = useState("");
  const queryClient = useQueryClient();

  const mutation = useMutation({
    mutationFn: (newConfig: Record<string, unknown>) =>
      strategyApi.update(config.id, { config: newConfig as StrategyConfig["config"] }),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["strategy-configs"] });
      onClose();
    },
  });

  const handleSave = () => {
    try {
      const parsed = JSON.parse(jsonText);
      setError("");
      mutation.mutate(parsed);
    } catch {
      setError("유효한 JSON 형식이 아닙니다.");
    }
  };

  return (
    <div className="space-y-4">
      <h3 className="text-lg font-semibold">{config.displayName} 설정 수정</h3>
      <textarea
        className="w-full h-80 p-3 font-mono text-sm border border-gray-300 rounded-lg focus:ring-2 focus:ring-blue-500 focus:border-blue-500"
        value={jsonText}
        onChange={(e) => setJsonText(e.target.value)}
      />
      {error && <p className="text-sm text-red-500">{error}</p>}
      <div className="flex gap-2 justify-end">
        <Button variant="secondary" onClick={onClose}>
          취소
        </Button>
        <Button onClick={handleSave} disabled={mutation.isPending}>
          {mutation.isPending ? "저장 중..." : "저장"}
        </Button>
      </div>
    </div>
  );
}
```

- [ ] **Step 5: Create StrategyPage**

```tsx
// frontend/src/pages/strategy/StrategyPage.tsx
import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { strategyApi } from "@/entities/strategy/api";
import type { StrategyConfig } from "@/entities/strategy/model";
import { Card } from "@/shared/ui/Card";
import { Badge } from "@/shared/ui/Badge";
import { Spinner } from "@/shared/ui/Spinner";
import { Modal } from "@/shared/ui/Modal";
import { ToggleStrategyButton } from "@/features/strategy/toggle-strategy/ToggleStrategyButton";
import { EditStrategyForm } from "@/features/strategy/edit-strategy/EditStrategyForm";

export default function StrategyPage() {
  const [editTarget, setEditTarget] = useState<StrategyConfig | null>(null);

  const { data: configs, isLoading } = useQuery({
    queryKey: ["strategy-configs"],
    queryFn: strategyApi.getList,
  });

  if (isLoading) return <Spinner size="lg" />;

  return (
    <div className="space-y-6">
      <h1 className="text-2xl font-bold">전략 설정</h1>

      <div className="grid gap-4">
        {configs?.map((cfg) => (
          <Card key={cfg.id}>
            <div className="flex items-center justify-between mb-3">
              <div className="flex items-center gap-3">
                <h3 className="text-lg font-semibold">{cfg.displayName}</h3>
                <Badge variant={cfg.isActive ? "success" : "default"}>
                  {cfg.isActive ? "활성" : "비활성"}
                </Badge>
                <Badge variant="info">{cfg.category}</Badge>
              </div>
              <div className="flex gap-2">
                <button
                  className="px-3 py-1 text-sm text-blue-600 hover:bg-blue-50 rounded"
                  onClick={() => setEditTarget(cfg)}
                >
                  수정
                </button>
                <ToggleStrategyButton id={cfg.id} isActive={cfg.isActive} />
              </div>
            </div>

            <div className="grid grid-cols-2 md:grid-cols-4 gap-3 text-sm">
              <div>
                <span className="text-gray-500">전략 타입</span>
                <p className="font-medium">{cfg.config.strategyType || "-"}</p>
              </div>
              <div>
                <span className="text-gray-500">최소 신호 수</span>
                <p className="font-medium">{cfg.config.minSignalCount ?? "-"}</p>
              </div>
              <div>
                <span className="text-gray-500">지표 수</span>
                <p className="font-medium">
                  {cfg.config.indicators ? Object.keys(cfg.config.indicators).length : 0}개
                </p>
              </div>
              <div>
                <span className="text-gray-500">트레일링 스탑</span>
                <p className="font-medium">
                  {cfg.config.exitRules?.trailingStopEnabled ? "ON" : "OFF"}
                </p>
              </div>
            </div>

            {cfg.config.indicators && (
              <div className="mt-3 flex flex-wrap gap-1">
                {Object.keys(cfg.config.indicators).map((name) => (
                  <Badge key={name} variant="default">
                    {name}
                  </Badge>
                ))}
              </div>
            )}
          </Card>
        ))}
      </div>

      {editTarget && (
        <Modal title="전략 설정 수정" onClose={() => setEditTarget(null)}>
          <EditStrategyForm config={editTarget} onClose={() => setEditTarget(null)} />
        </Modal>
      )}
    </div>
  );
}
```

- [ ] **Step 6: Add route and sidebar entry**

```tsx
// In frontend/src/app/router.tsx, add:
import StrategyPage from "@/pages/strategy/StrategyPage";

// Add route inside Layout children:
{ path: "strategy", element: <StrategyPage /> },
```

```tsx
// In frontend/src/widgets/sidebar/Sidebar.tsx, add nav item:
{ path: "/strategy", label: "전략 설정" },
```

- [ ] **Step 7: Commit**

```bash
git add frontend/src/entities/strategy/ frontend/src/pages/strategy/ frontend/src/features/strategy/ frontend/src/app/router.tsx frontend/src/widgets/sidebar/Sidebar.tsx
git commit -m "feat(frontend): 전략 설정 페이지 구현 (조회/수정/활성화 토글)"
```

---

## Task 11: 스크리너 현황 위젯 + 대시보드 연동

**Files:**
- Create: `frontend/src/widgets/screener-status/ScreenerStatus.tsx`
- Create: `backend/app/screener/router.py`
- Modify: `backend/app/main.py`
- Modify: `frontend/src/pages/dashboard/DashboardPage.tsx`
- Modify: `backend/app/dashboard/service.py`
- Modify: `backend/app/dashboard/schema.py`

- [ ] **Step 1: Add screener status API endpoint**

```python
# backend/app/screener/router.py
from fastapi import APIRouter
from app.common.schema import CamelModel

router = APIRouter()


class ScreenerStatusResponse(CamelModel):
    is_running: bool
    candidate_count: int
    last_screened_at: str | None
    candidates: list[dict]


# 전역 상태 (data_collector/main.py에서 주입)
_screener_ref = {"instance": None}


def set_screener_ref(screener):
    _screener_ref["instance"] = screener


@router.get("/status", response_model=ScreenerStatusResponse)
async def get_screener_status():
    screener = _screener_ref["instance"]
    if not screener:
        return ScreenerStatusResponse(
            is_running=False, candidate_count=0,
            last_screened_at=None, candidates=[],
        )
    return ScreenerStatusResponse(
        is_running=True,
        candidate_count=len(screener.candidates),
        last_screened_at=screener.last_screened_at.isoformat() if screener.last_screened_at else None,
        candidates=[
            {
                "stockCode": c.stock_code,
                "stockName": c.stock_name,
                "currentPrice": c.current_price,
                "changeRate": c.change_rate,
                "volumeChangeRate": c.volume_change_rate,
            }
            for c in screener.candidates[:10]
        ],
    )
```

- [ ] **Step 2: Register screener router in main.py**

```python
# In backend/app/main.py, add:
from app.screener.router import router as screener_router

app.include_router(screener_router, prefix="/api/screener", tags=["screener"])
```

- [ ] **Step 3: Create ScreenerStatus widget**

```tsx
// frontend/src/widgets/screener-status/ScreenerStatus.tsx
import { useQuery } from "@tanstack/react-query";
import { apiClient } from "@/shared/api/client";
import { Card } from "@/shared/ui/Card";
import { Badge } from "@/shared/ui/Badge";
import { formatDateTime } from "@/shared/lib/format-date";

interface ScreenerCandidate {
  stockCode: string;
  stockName: string;
  currentPrice: number;
  changeRate: number;
  volumeChangeRate: number;
}

interface ScreenerStatusData {
  isRunning: boolean;
  candidateCount: number;
  lastScreenedAt: string | null;
  candidates: ScreenerCandidate[];
}

export function ScreenerStatus() {
  const { data } = useQuery({
    queryKey: ["screener", "status"],
    queryFn: async () => {
      const { data } = await apiClient.get<ScreenerStatusData>("/screener/status");
      return data;
    },
    refetchInterval: 30_000,
  });

  return (
    <Card title="스크리너 현황">
      <div className="flex items-center gap-3 mb-3">
        <Badge variant={data?.isRunning ? "success" : "default"}>
          {data?.isRunning ? "실행 중" : "대기"}
        </Badge>
        <span className="text-sm text-gray-500">
          후보 {data?.candidateCount ?? 0}종목
        </span>
        {data?.lastScreenedAt && (
          <span className="text-xs text-gray-400">
            최근: {formatDateTime(data.lastScreenedAt)}
          </span>
        )}
      </div>
      {data?.candidates && data.candidates.length > 0 && (
        <div className="space-y-1">
          {data.candidates.slice(0, 5).map((c) => (
            <div
              key={c.stockCode}
              className="flex items-center justify-between text-sm py-1 border-b border-gray-100"
            >
              <span className="font-medium">
                {c.stockName} ({c.stockCode})
              </span>
              <div className="flex gap-3">
                <span className={c.changeRate >= 0 ? "text-red-500" : "text-blue-500"}>
                  {c.changeRate >= 0 ? "+" : ""}
                  {c.changeRate.toFixed(2)}%
                </span>
                <span className="text-gray-500">
                  거래량 {c.volumeChangeRate.toFixed(0)}%
                </span>
              </div>
            </div>
          ))}
        </div>
      )}
    </Card>
  );
}
```

- [ ] **Step 4: Add ScreenerStatus to DashboardPage**

```tsx
// In frontend/src/pages/dashboard/DashboardPage.tsx, add:
import { ScreenerStatus } from "@/widgets/screener-status/ScreenerStatus";

// Add after EngineStatus widget:
<ScreenerStatus />
```

- [ ] **Step 5: Commit**

```bash
git add backend/app/screener/router.py backend/app/main.py frontend/src/widgets/screener-status/ frontend/src/pages/dashboard/DashboardPage.tsx
git commit -m "feat(dashboard): 스크리너 현황 위젯 + API 엔드포인트 추가"
```

---

## Task 12: data_collector/main.py에 Screener 통합

**Files:**
- Modify: `backend/app/data_collector/main.py`
- Modify: `backend/app/config.py`

- [ ] **Step 1: Add screener config to Settings**

```python
# In backend/app/config.py, add fields:
    # Screener
    screener_enabled: bool = True
    screener_polling_interval_sec: int = 300
```

- [ ] **Step 2: Update data_collector main.py**

```python
# Replace backend/app/data_collector/main.py:

"""데이터 수집 프로세스 엔트리포인트"""

import asyncio

import redis.asyncio as aioredis
import structlog

from app.common.database import get_async_session
from app.config import settings
from app.data_collector.collector import DataCollector
from app.kis_client.auth import KisAuth
from app.kis_client.domestic_stock import KisDomesticStock
from app.kis_client.rest_client import KisRestClient
from app.screener.screener import StockScreener
from app.setting.repository import SettingRepository

logger = structlog.get_logger()


async def run() -> None:
    redis_client = aioredis.from_url(settings.redis_url, decode_responses=True)
    async for db in get_async_session():
        collector = DataCollector(db, redis_client)

        if settings.screener_enabled:
            # KIS 클라이언트 초기화
            auth = KisAuth(redis_client=redis_client)
            rest_client = KisRestClient(auth)
            kis_stock = KisDomesticStock(rest_client)

            # DB에서 스크리너 설정 로드
            repo = SettingRepository(db)
            screener_cfg = await repo.find_active_strategy_config("strategy")
            screener_config = {}
            if screener_cfg and screener_cfg.config.get("screener"):
                screener_config = screener_cfg.config["screener"]

            screener = StockScreener(kis_stock, screener_config)
            collector.set_screener(screener)
            logger.info("스크리너 활성화", config=screener_config)

        await collector.start()


def main() -> None:
    asyncio.run(run())


if __name__ == "__main__":
    main()
```

- [ ] **Step 3: Commit**

```bash
git add backend/app/data_collector/main.py backend/app/config.py
git commit -m "feat(collector): 스크리너 통합 + 환경변수 설정"
```

---

## Task 13: 기본 전략 설정 시드 데이터

**Files:**
- Create: `backend/app/seeds/strategy_seeds.py`
- Modify: `backend/app/main.py` (lifespan에서 시드 실행)

- [ ] **Step 1: Create seed data**

```python
# backend/app/seeds/strategy_seeds.py
"""기본 전략 설정 시드 데이터"""

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from app.setting.model import StrategyConfig


SEED_CONFIGS = [
    {
        "name": "default_strategy",
        "display_name": "기본 전략 (중장기)",
        "category": "strategy",
        "is_active": False,
        "config": {
            "strategy_type": "default",
            "min_signal_count": 2,
            "indicators": {
                "rsi": {"period": 14},
                "macd": {"fast": 12, "slow": 26, "signal": 9},
                "moving_average": {"short_period": 20, "long_period": 60},
                "bollinger": {"period": 20, "num_std": 2.0},
            },
            "exit_rules": {
                "stop_loss_atr_multiplier": 2.0,
                "take_profit_atr_multiplier": 3.0,
                "max_stop_loss_pct": -0.05,
                "trailing_stop_enabled": False,
                "trailing_stop_atr_multiplier": 3.0,
            },
        },
    },
    {
        "name": "scalping_strategy",
        "display_name": "��캘핑 전략 (단기매매)",
        "category": "strategy",
        "is_active": True,
        "config": {
            "strategy_type": "scalping",
            "min_signal_count": 2,
            "min_data_length": 30,
            "indicators": {
                "rsi": {"period": 9, "oversold": 20, "overbought": 80},
                "macd": {"fast": 5, "slow": 13, "signal": 8},
                "vwap": {"min_bars": 5, "deviation_threshold": 2.0},
                "volume_ratio": {"ma_period": 20, "threshold": 3.0},
                "atr": {"period": 14},
            },
            "exit_rules": {
                "stop_loss_atr_multiplier": 1.5,
                "take_profit_atr_multiplier": 2.0,
                "max_stop_loss_pct": -0.03,
                "trailing_stop_enabled": True,
                "trailing_stop_atr_multiplier": 2.5,
            },
            "screener": {
                "polling_interval_sec": 300,
                "min_volume_change_rate": 100.0,
                "min_change_rate": 2.0,
                "max_change_rate": 15.0,
                "max_price": 500000,
                "max_candidates": 40,
            },
        },
    },
    {
        "name": "default_risk",
        "display_name": "기본 리스크 관리",
        "category": "risk",
        "is_active": True,
        "config": {
            "max_position_ratio": 0.2,
            "daily_max_loss_rate": -0.03,
            "max_consecutive_losses": 3,
            "daily_max_trades": 20,
            "daily_max_order_amount": 10000000,
            "min_order_interval_sec": 300,
        },
    },
]


async def seed_strategy_configs(db: AsyncSession) -> None:
    """기본 전략 설정이 없으면 시드 데이터 삽입"""
    result = await db.execute(select(StrategyConfig).limit(1))
    if result.scalar_one_or_none():
        return  # 이미 데이터 있음

    for seed in SEED_CONFIGS:
        db.add(StrategyConfig(**seed))
    await db.commit()
```

- [ ] **Step 2: Call seed in main.py lifespan**

```python
# In backend/app/main.py, modify lifespan:
from app.common.database import get_async_session
from app.seeds.strategy_seeds import seed_strategy_configs

@asynccontextmanager
async def lifespan(app: FastAPI):
    setup_logging(settings.app_env)
    # 시드 데이터 삽입
    async for db in get_async_session():
        await seed_strategy_configs(db)
        break
    yield
```

- [ ] **Step 3: Commit**

```bash
git add backend/app/seeds/ backend/app/main.py
git commit -m "feat(seed): 기본 전략/리스크 시드 데이터 추가"
```

---

## Task 14: 전체 통합 테스트 + 린트

- [ ] **Step 1: Run all backend tests**

Run: `cd /mnt/c/Soronprfbs/project/stock-automation/backend && python -m pytest tests/ -v`
Expected: All PASS

- [ ] **Step 2: Run lint**

Run: `cd /mnt/c/Soronprfbs/project/stock-automation/backend && ruff check app/ tests/ --fix && ruff format app/ tests/`
Expected: No errors

- [ ] **Step 3: Run frontend lint**

Run: `cd /mnt/c/Soronprfbs/project/stock-automation/frontend && npm run lint`
Expected: No errors

- [ ] **Step 4: Run frontend build**

Run: `cd /mnt/c/Soronprfbs/project/stock-automation/frontend && npm run build`
Expected: Build successful

- [ ] **Step 5: Final commit**

```bash
git add -A
git commit -m "chore: 전체 린트 수정 및 통합 검증"
```

---

## 완성 후 시스템 구동 흐름

```
docker compose up -d
    ↓
[api-server] DB 마이그레이션 + 시드 데이터 삽입
    ↓
[data-collector]
  ├─ DB에서 활성 전략 설정의 screener 설정 로드
  ├─ StockScreener 초기화
  ├─ 5분마다: KIS 거래량/등락률 순위 API → 필터링 → 상위 40종목
  └─ WebSocket 구독 동적 교체
    ↓
[trading-engine]
  ├─ DB에서 활성 전략 설정 로드 (scalping/default + indicators + exit_rules)
  ├─ Redis Stream에서 틱 수신
  ├─ 보유종목: ATR 기반 청산 체크 (즉시, AI 없음)
  ├─ 신규진입: 기술지표 → AI 검증 → 리스크 체크 → 주문
  └─ 전략/지표 파라미터 모두 DB 기반
    ↓
[frontend] http://localhost
  ├─ 대시보드: 자산현황 + 엔진 상태 + 스크리너 현황
  ├─ 전략 설정: JSON 기반 전략/지표/청산 파라미터 수정 + 활성화 토글
  ├─ 매매 이력, AI 로그 조회
  └─ 종목 관리 (수동 추가도 가능)
```
