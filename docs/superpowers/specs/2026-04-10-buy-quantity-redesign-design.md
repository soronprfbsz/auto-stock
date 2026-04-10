# 매수 수량 결정 체계 재설계 — 설계 문서

**날짜:** 2026-04-10
**상태:** 승인됨

---

## 1. 배경 및 문제

현재 모든 전략의 매수 수량 계산이 다음 패턴을 따른다:

```python
total_asset = await self._portfolio.get_total_asset()  # DB 보유종목 매입가 합산
if total_asset <= 0:
    total_asset = DEFAULT_INITIAL_CAPITAL  # 1,000만원 하드코딩
max_amount = int(total_asset * position_ratio)
quantity = max(1, max_amount // current_price)
```

### 문제점

1. **get_total_asset()이 매수가능금액이 아님** — 보유종목 매입가 합산이며, 보유 없으면 0 반환
2. **DEFAULT_INITIAL_CAPITAL 하드코딩 폴백** — 실제 계좌 자금과 무관한 1,000만원 기준
3. **capital_allocation_pct 미구현** — DB에 저장되지만 실제 수량 계산에 미반영
4. **GlobalRiskManager 미사용** — 생성만 하고 변수에 저장하지 않음 (multi_engine.py)
5. **수량 계산 로직 5중 분산** — 각 엔진에서 개별 구현, 동일 패턴 반복

## 2. 설계 결정 요약

| 항목 | 결정 | 근거 |
|------|------|------|
| 예수금 기준 | 장 시작 KIS API 조회 + 장중 로컬 차감 추적 | API 호출 최소화 + 정확성 균형 |
| 전략 배분 | DB `capital_allocation_pct` 고정 비율 | 단순하고 예측 가능 |
| AI 신뢰도 보정 | 없음 — 진입 판단에만 사용 | 수량 결정 로직 단순화 |
| 분할매수 | 없음 — 1회 매수 | 이번 재설계 범위를 수량 계산 체계에 집중 |
| 아키텍처 | 중앙 집중형 CapitalManager 신설 | SRP 준수, 로직 중복 제거 |
| get_total_asset() | 보유종목 평가 조회용으로만 유지 | 매수 수량 경로에서 제거 |
| API 실패 시 | 폴백 없이 매매 사이클 스킵 | 실제 예수금 모르면 매매하지 않는 원칙 |

## 3. CapitalManager 설계

### 3.1 인터페이스

```python
class CapitalManager:
    """전략별 매수 가용자금 및 수량 계산을 중앙 관리"""

    def __init__(self, kis_client: DomesticStock, allocations: dict[str, float]):
        self._kis = kis_client
        self._allocations = allocations          # {"scalping": 0.25, "daytrading": 0.25, ...}
        self._total_available: int = 0           # 장 시작 시 KIS 예수금
        self._used: dict[str, int] = {}          # 전략별 사용 중 금액

    async def initialize(self) -> None:
        """장 시작 시 KIS API로 예수금 조회하여 초기화"""
        balance = await self._kis.get_balance()
        self._total_available = balance.deposit
        self._used = {strategy: 0 for strategy in self._allocations}

    def get_allocated_capital(self, strategy: str) -> int:
        """전략의 총 배분금액"""
        pct = self._allocations.get(strategy, 0.0)
        return int(self._total_available * pct)

    def get_remaining_capital(self, strategy: str) -> int:
        """전략의 잔여 가용금액 (배분금 - 사용 중)"""
        return self.get_allocated_capital(strategy) - self._used.get(strategy, 0)

    def calculate_quantity(self, strategy: str, current_price: int, position_ratio: float) -> int:
        """매수 수량 계산: 잔여금 x position_ratio / 현재가"""
        remaining = self.get_remaining_capital(strategy)
        invest_amount = int(remaining * position_ratio)
        if invest_amount < current_price:
            return 0
        return invest_amount // current_price

    def reserve(self, strategy: str, amount: int) -> None:
        """매수 체결 후 사용금액 차감"""
        self._used[strategy] = self._used.get(strategy, 0) + amount

    def release(self, strategy: str, amount: int) -> None:
        """매도 체결 후 사용금액 복원"""
        self._used[strategy] = max(0, self._used.get(strategy, 0) - amount)

    @property
    def total_available(self) -> int:
        return self._total_available
```

### 3.2 생명주기 및 주입 경로

```
MultiStrategyEngine._run_cycle()
  │
  ├─ 1. DB에서 활성 전략 설정 로드 (기존)
  │     → allocations = {strategy: capital_allocation_pct, ...}
  │
  ├─ 2. CapitalManager 생성 + initialize()
  │     → KIS API 예수금 조회 (1회)
  │
  ├─ 3. GlobalRiskManager 생성 (기존, 이번에 실제 연결)
  │     → total_capital = capital_manager.total_available
  │
  └─ 4. 각 전략 엔진에 주입
        engine.set_capital_manager(capital_manager)
```

### 3.3 reserve/release 호출 시점

**매수 흐름:**
```
engine → calculate_quantity() 호출
       → 주문 요청 (OrderManager / SharedOrderGateway)
       → 체결 확인 후 capital_manager.reserve(strategy, 체결금액)
```

**매도 흐름:**
```
exit_manager → 매도 주문 체결
            → capital_manager.release(strategy, 체결금액)
```

## 4. 기존 코드 변경 상세

### 4.1 신규 파일

| 파일 | 내용 |
|------|------|
| `worker/trading/capital_manager.py` | CapitalManager 클래스 |

### 4.2 수정 파일

| 파일 | 변경 내용 |
|------|-----------|
| `worker/trading/multi_engine.py` | CapitalManager 생성 + initialize() + 각 엔진에 주입. GlobalRiskManager에 실제 total_capital 전달. 기존 미사용 GlobalRiskManager 버그 수정 |
| `strategy/scalping/engine.py` | 수량 계산을 `capital_manager.calculate_quantity("scalping", price, max_position_ratio)`로 대체 |
| `strategy/swing/engine.py` | 동적 position_ratio 계산은 유지, 수량 계산만 위임. 일반진입 + 추가매수 두 곳 모두 변경 |
| `strategy/daytrading/engine.py` | `capital_manager.calculate_quantity("daytrading", price, position_ratio)`로 대체 |
| `strategy/pullback/engine.py` | 동일 패턴 대체 |
| `strategy/closing_price/engine.py` | 동일 패턴 대체 |

### 4.3 reserve/release 연동

| 파일 | 변경 내용 |
|------|-----------|
| `executor/order_manager.py` 또는 `SharedOrderGateway` | 매수 체결 후 `capital_manager.reserve()` 호출 |
| 공통 매도 경로 (`strategy/*/exit_manager.py`) | 매도 체결 후 `capital_manager.release()` 호출 |

### 4.4 제거 대상

- 5개 엔진의 `total_asset = await self._portfolio.get_total_asset()` + `DEFAULT_INITIAL_CAPITAL` 폴백 패턴 (매수 수량 경로에서만)
- `DEFAULT_INITIAL_CAPITAL`은 다른 사용처가 없으면 제거

### 4.5 유지 대상

- `portfolio.get_total_asset()` — 보유종목 평가 조회용으로 유지
- `GlobalRiskManager` — 리스크 체크 전용으로 유지, total_capital만 CapitalManager에서 받음

## 5. 에러 처리 및 엣지 케이스

| 상황 | 처리 |
|------|------|
| KIS API 조회 실패 | 매매 사이클 스킵 (하드코딩 폴백 없음) |
| 잔여 가용금액 부족 | `calculate_quantity()` → 0 반환, 엔진이 매수 건너뜀 |
| 매수 미체결/취소 | reserve 호출하지 않음 (체결 확인 후에만) |
| 로컬 추적 불일치 | 다음 사이클의 `initialize()`에서 리셋 |
| 동시 접근 | 현재 순차 실행 구조이므로 Lock 불필요. 병렬 전환 시 asyncio.Lock 추가 |
| 장중 설정 리로드 | allocations만 갱신, total_available 유지. 비활성 전략의 _used는 즉시 해제하지 않음 |

## 6. 테스트 전략

### 6.1 단위 테스트 (`tests/unit/worker/trading/test_capital_manager.py`)

- `initialize()` — KIS API mock으로 예수금 설정 후 `total_available` 검증
- `get_allocated_capital()` — 배분 비율별 정확한 금액 검증
- `get_remaining_capital()` — reserve/release 후 잔여금 정확성
- `calculate_quantity()` — 가격대별 수량 (고가주 0주, 저가주 다수, 경계값)
- `reserve()` — 사용금액 누적 정확성

### 6.2 통합 테스트

- 엔진별 1개씩: CapitalManager 주입 후 매수 로직이 새 경로로 동작하는지 검증
- MultiEngine: 생성 → 주입 → reserve/release 전체 흐름
- KIS API 실패 시 사이클 스킵 확인
