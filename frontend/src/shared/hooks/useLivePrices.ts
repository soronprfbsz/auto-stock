import { useEffect, useState } from "react";
import { WS_BASE_URL } from "@/shared/config/constants";

/**
 * `/ticks` 웹소켓을 구독해 종목별 실시간 현재가를 반환한다.
 * - codes 배열이 비면 연결 안 함.
 * - codes가 바뀌면 기존 소켓 닫고 재연결 (codes를 join한 키로 effect 의존성).
 * - 동일 가격이 연속 도착하면 setState skip (불필요한 리렌더 방지).
 * - 메시지 파싱 실패는 조용히 무시.
 *
 * 호출자: REST로 받은 보유종목·후보 등에 livePrice를 덧씌워 평가금액/손익을 즉시 갱신.
 */
export function useLivePrices(codes: string[]): Record<string, number> {
  const [livePrices, setLivePrices] = useState<Record<string, number>>({});
  const codesKey = codes.join(",");

  useEffect(() => {
    if (!codesKey) return;
    const codeSet = new Set(codesKey.split(","));
    const ws = new WebSocket(`${WS_BASE_URL}/ticks`);
    ws.onmessage = (event) => {
      try {
        const msg = JSON.parse(event.data);
        if (!codeSet.has(msg.stock_code)) return;
        const price = Number(msg.current_price);
        if (!price) return;
        setLivePrices((prev) =>
          prev[msg.stock_code] === price ? prev : { ...prev, [msg.stock_code]: price },
        );
      } catch {
        /* ignore parse errors */
      }
    };
    return () => ws.close();
  }, [codesKey]);

  return livePrices;
}
