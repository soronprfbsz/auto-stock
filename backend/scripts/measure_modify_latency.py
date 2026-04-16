"""KIS 정정주문(modify_order) 레이턴시 실측 — B1 블로커 검증.

목적:
    정통 스캘핑 재설계의 핵심 대응책은 "사전 지정가 주문 접수 → 신호 확정 시
    가격 정정으로 즉시 체결" 패턴이다. 이 패턴이 성립하려면:
        1. 원주문 접수 후 즉시 정정 가능해야 함 (대기시간 없음)
        2. 정정 API 레이턴시 + KIS 처리 시간 < 200ms
        3. 동일 주문 다회 정정 허용

    본 스크립트는 KIS 모의계좌에서 실제 지정가 매수 주문을 체결되지 않을
    가격(현재가 - 10%) 에 접수한 뒤, modify_order 를 반복 호출하여 각 호출의
    wall-clock latency 를 측정한다. 마지막에는 주문을 취소해 정리한다.

사용법:
    backend 디렉토리에서:
        .venv/bin/python scripts/measure_modify_latency.py <종목코드> [수량]

    예: .venv/bin/python scripts/measure_modify_latency.py 005930 1

요구 조건:
    - .env 또는 환경변수에 KIS 모의 계정 키 설정 완료
    - 모의 모드 강제: TRADING_MODE=mock 환경변수 또는 Redis 에 저장된 모드가 mock
    - 한국 장중(09:00~15:30) — 장외에는 주문 거부됨

주의:
    실전 계정(real) 에서는 실행 금지. 스크립트 자체가 실전 모드를 감지하면
    즉시 종료한다.
"""

from __future__ import annotations

import asyncio
import os
import statistics
import sys
import time

import redis.asyncio as aioredis

from app.external.kis.auth import KisAuth, get_trading_mode
from app.external.kis.domestic_stock import KisDomesticStock
from app.external.kis.rest_client import KisRestClient


async def _run(stock_code: str, quantity: int, iterations: int = 10) -> None:
    redis_url = os.environ.get("REDIS_URL", "redis://localhost:6379/0")
    redis_client = aioredis.from_url(redis_url, decode_responses=True)
    try:
        mode = await get_trading_mode(redis_client)
        if mode != "mock":
            print(f"[abort] 현재 trading_mode={mode!r} — 실전/운영 모드에서는 실행 금지.")
            sys.exit(2)

        auth = KisAuth(redis_client=redis_client, mode=mode)
        stock = KisDomesticStock(KisRestClient(auth))

        # 1) 현재가 조회 → 체결 안 될 가격(현재가 -10%) 계산
        price_data = await stock.get_price(stock_code)
        current_price = int(price_data.current_price)
        if current_price <= 0:
            print("[abort] 현재가 조회 실패")
            sys.exit(3)

        floor_price = int(current_price * 0.90 // 10 * 10)  # 10원 단위 내림
        print(f"[info] {stock_code} 현재가={current_price:,} → 주문가={floor_price:,} (체결 안 될 가격)")

        # 2) 지정가 매수 주문 접수
        t0 = time.monotonic()
        buy_resp = await stock.buy_order(stock_code, quantity, price=floor_price)
        buy_latency = (time.monotonic() - t0) * 1000
        if not buy_resp.is_success:
            print(f"[abort] 매수 주문 실패: {buy_resp.message}")
            sys.exit(4)
        order_no = buy_resp.order_no
        print(f"[ok] 원주문 접수 order_no={order_no} latency={buy_latency:.1f}ms")

        # 3) N회 정정주문 호출 (가격을 -10.1%, -10.2%, ... 로 조금씩 변경)
        latencies: list[float] = []
        for i in range(1, iterations + 1):
            new_price = floor_price - (10 * i)  # 10원씩 내림 (여전히 체결 안 됨)
            t0 = time.monotonic()
            resp = await stock.modify_order(order_no, stock_code, quantity, new_price)
            lat = (time.monotonic() - t0) * 1000
            latencies.append(lat)
            status = "ok" if resp.is_success else f"FAIL: {resp.message}"
            print(f"[#{i:02d}] modify → {new_price:,}원  latency={lat:6.1f}ms  {status}")
            if not resp.is_success:
                # 정정 거부되면 이후 반복 의미 없음
                break
            await asyncio.sleep(0.1)  # 호출 간 100ms 간격

        # 4) 주문 취소 (정리)
        try:
            cancel_resp = await stock.cancel_order(order_no, stock_code, quantity)
            print(f"[cleanup] 주문 취소 success={cancel_resp.is_success} msg={cancel_resp.message}")
        except Exception as e:
            print(f"[cleanup-warn] 취소 실패: {e}")

        # 5) 통계
        if latencies:
            print()
            print("=== 정정주문 레이턴시 통계 ===")
            print(f"  호출 횟수:      {len(latencies)}")
            print(f"  min:            {min(latencies):.1f} ms")
            print(f"  median:         {statistics.median(latencies):.1f} ms")
            print(f"  mean:           {statistics.mean(latencies):.1f} ms")
            print(f"  max:            {max(latencies):.1f} ms")
            if len(latencies) >= 2:
                print(f"  stdev:          {statistics.stdev(latencies):.1f} ms")
            print()
            median = statistics.median(latencies)
            if median < 200:
                print(f"  ✅ 판정: 중앙값 {median:.0f}ms < 200ms — B1 대응 가능 (프리오더 정정 패턴 실현성 있음)")
            elif median < 500:
                print(f"  ⚠️  판정: 중앙값 {median:.0f}ms — 경계선. 네트워크/서버 상태에 따라 달라질 수 있음")
            else:
                print(f"  ❌ 판정: 중앙값 {median:.0f}ms ≥ 500ms — 프리오더 정정 패턴 비현실적")
    finally:
        await redis_client.aclose()


def main() -> None:
    if len(sys.argv) < 2:
        print(__doc__)
        sys.exit(1)
    stock_code = sys.argv[1]
    quantity = int(sys.argv[2]) if len(sys.argv) >= 3 else 1
    iterations = int(sys.argv[3]) if len(sys.argv) >= 4 else 10
    asyncio.run(_run(stock_code, quantity, iterations))


if __name__ == "__main__":
    main()
