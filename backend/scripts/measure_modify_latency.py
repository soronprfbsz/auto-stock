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


def _kr_tick_size(price: int) -> int:
    """한국 주식 호가단위 (일반 종목 기준).

    2,000 미만: 1
    2,000~5,000: 5
    5,000~20,000: 10
    20,000~50,000: 50
    50,000~200,000: 100
    200,000~500,000: 500
    500,000 이상: 1000
    """
    if price < 2_000:
        return 1
    if price < 5_000:
        return 5
    if price < 20_000:
        return 10
    if price < 50_000:
        return 50
    if price < 200_000:
        return 100
    if price < 500_000:
        return 500
    return 1_000


def _round_to_tick(price: int, tick: int) -> int:
    return (price // tick) * tick


async def _raw_post(client, path: str, tr_id_name: str, body: dict, max_retries: int = 8) -> tuple[dict, float]:
    """KisRestClient dispatcher 우회 POST.

    서버측 rate limit(EGW00201) 은 여전히 응답되므로 수동 backoff 재시도.
    Returns:
        (data, latency_ms) — **성공한 마지막 시도의 _request_once 호출 시간만** 반환.
        rate limit 재시도로 인한 sleep 시간은 제외된다.
    """
    from app.external.kis.exceptions import KisRateLimitedError

    delay = 0.8
    for attempt in range(max_retries):
        t0 = time.monotonic()
        try:
            data = await client._request_once("POST", path, tr_id_name, body=body)
            return data, (time.monotonic() - t0) * 1000
        except KisRateLimitedError:
            if attempt == max_retries - 1:
                raise
            await asyncio.sleep(delay)
            delay = min(delay * 1.5, 4.0)
    raise RuntimeError("unreachable")


async def _run(stock_code: str, quantity: int, iterations: int = 10, raw: bool = False) -> None:
    redis_url = os.environ.get("REDIS_URL", "redis://localhost:6379/0")
    redis_client = aioredis.from_url(redis_url, decode_responses=True)
    try:
        mode = await get_trading_mode(redis_client)
        if mode != "mock":
            print(f"[abort] 현재 trading_mode={mode!r} — 실전/운영 모드에서는 실행 금지.")
            sys.exit(2)

        auth = KisAuth(redis_client=redis_client, mode=mode)
        rest_client = KisRestClient(auth)
        stock = KisDomesticStock(rest_client)
        print(f"[mode] {'RAW (dispatcher 우회)' if raw else 'dispatched (기본)'}")

        # 1) 현재가 조회 → 체결 안 될 가격(현재가 -10%) 계산
        price_data = await stock.get_price(stock_code)
        current_price = int(price_data.current_price)
        if current_price <= 0:
            print("[abort] 현재가 조회 실패")
            sys.exit(3)

        tick = _kr_tick_size(current_price)
        floor_price = _round_to_tick(int(current_price * 0.90), tick)
        print(f"[info] {stock_code} 현재가={current_price:,} tick={tick} → 원주문가={floor_price:,} (체결 안 될 가격)")
        print("[note] KIS 정정은 1회당 원주문이 소멸되는 구조라 iteration 별로 buy→modify→cancel 사이클을 돈다.")

        # N회: buy → modify(측정) → cancel 사이클
        latencies: list[float] = []
        buy_latencies: list[float] = []

        # 주문 body 공통 필드 (raw 모드에서 _raw_post 에 그대로 전달)
        cano = stock._cano  # type: ignore[attr-defined]
        acnt_prdt_cd = stock._acnt_prdt_cd  # type: ignore[attr-defined]

        def _buy_body(price: int) -> dict:
            return {
                "CANO": cano,
                "ACNT_PRDT_CD": acnt_prdt_cd,
                "PDNO": stock_code,
                "ORD_DVSN": "00",
                "ORD_QTY": str(quantity),
                "ORD_UNPR": str(price),
            }

        def _modify_body(order_no: str, price: int) -> dict:
            return {
                "CANO": cano,
                "ACNT_PRDT_CD": acnt_prdt_cd,
                "KRX_FWDG_ORD_ORGNO": "",
                "ORGN_ODNO": order_no,
                "ORD_DVSN": "00",
                "RVSE_CNCL_DVSN_CD": "01",
                "ORD_QTY": str(quantity),
                "ORD_UNPR": str(price),
                "QTY_ALL_ORD_YN": "Y",
            }

        def _cancel_body(order_no: str) -> dict:
            return {
                "CANO": cano,
                "ACNT_PRDT_CD": acnt_prdt_cd,
                "KRX_FWDG_ORD_ORGNO": "",
                "ORGN_ODNO": order_no,
                "ORD_DVSN": "00",
                "RVSE_CNCL_DVSN_CD": "02",
                "ORD_QTY": str(quantity),
                "ORD_UNPR": "0",
                "QTY_ALL_ORD_YN": "Y",
            }

        from app.external.kis.constants import API_PATHS

        for i in range(1, iterations + 1):
            # (a) 원주문 접수
            try:
                if raw:
                    buy_data, buy_lat = await _raw_post(
                        rest_client, API_PATHS["order_cash"], "buy", _buy_body(floor_price)
                    )
                    order_no = (buy_data.get("output") or {}).get("ODNO", "")
                    buy_ok = bool(order_no)
                    buy_msg = buy_data.get("msg1", "")
                else:
                    t0 = time.monotonic()
                    buy_resp = await stock.buy_order(stock_code, quantity, price=floor_price)
                    buy_lat = (time.monotonic() - t0) * 1000
                    order_no = buy_resp.order_no
                    buy_ok = buy_resp.is_success
                    buy_msg = buy_resp.message
            except Exception as e:
                print(f"[#{i:02d}] buy 예외 — {e}")
                await asyncio.sleep(1.5 if raw else 0.5)
                continue
            buy_latencies.append(buy_lat)
            if not buy_ok:
                print(f"[#{i:02d}] buy FAIL: {buy_msg}")
                await asyncio.sleep(1.5 if raw else 0.5)
                continue

            # (b) 정정 (가격 -tick 내림) — 레이턴시 측정 대상
            new_price = floor_price - tick
            try:
                if raw:
                    mod_data, mod_lat = await _raw_post(
                        rest_client, API_PATHS["order_cancel"], "modify", _modify_body(order_no, new_price)
                    )
                    mod_ok = mod_data.get("rt_cd", "") == "0"
                    mod_msg = mod_data.get("msg1", "")
                    new_order_no = (mod_data.get("output") or {}).get("ODNO", "") or order_no
                else:
                    t1 = time.monotonic()
                    mod_resp = await stock.modify_order(order_no, stock_code, quantity, new_price)
                    mod_lat = (time.monotonic() - t1) * 1000
                    mod_ok = mod_resp.is_success
                    mod_msg = mod_resp.message
                    new_order_no = mod_resp.order_no or order_no
            except Exception as e:
                print(f"[#{i:02d}] modify 예외 — {e}")
                try:
                    if raw:
                        await _raw_post(rest_client, API_PATHS["order_cancel"], "cancel", _cancel_body(order_no))
                    else:
                        await stock.cancel_order(order_no, stock_code, quantity)
                except Exception:
                    pass
                await asyncio.sleep(1.5 if raw else 0.5)
                continue
            latencies.append(mod_lat)
            status = "ok" if mod_ok else f"FAIL:{mod_msg}"

            # (c) 취소
            try:
                if raw:
                    await _raw_post(rest_client, API_PATHS["order_cancel"], "cancel", _cancel_body(new_order_no))
                else:
                    await stock.cancel_order(new_order_no, stock_code, quantity)
            except Exception:
                pass

            print(f"[#{i:02d}] buy={buy_lat:6.1f}ms  modify={mod_lat:6.1f}ms  {status}")
            # raw 모드: 모의 4 req/s 제한 + dispatcher 우회로 자체 재시도가 없으므로
            # iteration 간 충분한 간격이 필요 (1 iter = 3 call = 0.75초 이상).
            await asyncio.sleep(2.5 if raw else 0.5)

        # 통계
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
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    raw = "--raw" in sys.argv
    stock_code = args[0]
    quantity = int(args[1]) if len(args) >= 2 else 1
    iterations = int(args[2]) if len(args) >= 3 else 10
    asyncio.run(_run(stock_code, quantity, iterations, raw=raw))


if __name__ == "__main__":
    main()
