import { useEffect, useRef, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { TrendingUp, TrendingDown, Minus } from "lucide-react";
import { Badge } from "@/shared/ui/Badge";
import { Spinner } from "@/shared/ui/Spinner";
import { stockApi } from "@/entities/stock/api";
import { formatKrw, formatPercent } from "@/shared/lib/format-number";
import { WS_BASE_URL } from "@/shared/config/constants";
import type { StockPrice } from "@/entities/stock/model";

interface PriceHeaderProps {
  stockCode: string;
}

export function PriceHeader({ stockCode }: PriceHeaderProps) {
  const [wsConnected, setWsConnected] = useState(false);
  const [livePrice, setLivePrice] = useState<StockPrice | null>(null);
  const wsRef = useRef<WebSocket | null>(null);

  const { data, isLoading } = useQuery({
    queryKey: ["stockPrice", stockCode],
    queryFn: () => stockApi.getPrice(stockCode).then((r) => r.data),
    refetchInterval: 30_000,
  });

  useEffect(() => {
    const ws = new WebSocket(`${WS_BASE_URL}/ticks`);
    wsRef.current = ws;
    let lastUpdate = 0;

    ws.onopen = () => setWsConnected(true);
    ws.onclose = () => setWsConnected(false);
    ws.onerror = () => setWsConnected(false);

    ws.onmessage = (event) => {
      try {
        const msg = JSON.parse(event.data);
        if (msg.stock_code !== stockCode) return;

        const now = Date.now();
        if (now - lastUpdate < 1000) return; // 1초 throttle
        lastUpdate = now;

        setLivePrice((prev) => {
          const currentPrice = Number(msg.current_price);
          const basePrice = data ? data.currentPrice - data.changePrice : prev?.currentPrice ?? 0;
          return {
            stockCode: msg.stock_code,
            stockName: prev?.stockName ?? data?.stockName ?? "",
            currentPrice,
            changePrice: basePrice ? currentPrice - basePrice : 0,
            changeRate: basePrice ? ((currentPrice - basePrice) / basePrice) * 100 : 0,
            volume: Number(msg.volume || prev?.volume || 0),
            openPrice: prev?.openPrice ?? data?.openPrice ?? 0,
            highPrice: Math.max(prev?.highPrice ?? 0, currentPrice),
            lowPrice: Math.min(prev?.lowPrice ?? Infinity, currentPrice),
          };
        });
      } catch {
        /* ignore parse errors */
      }
    };

    return () => {
      ws.close();
      wsRef.current = null;
    };
  }, [stockCode, data]);

  const price = livePrice ?? data;

  if (isLoading && !price) return <Spinner size="sm" />;
  if (!price) return null;

  const isUp = price.changePrice > 0;
  const isDown = price.changePrice < 0;
  const colorClass = isUp ? "text-red" : isDown ? "text-blue" : "text-tx-2";
  const Icon = isUp ? TrendingUp : isDown ? TrendingDown : Minus;

  return (
    <div className="ui-card animate-in delay-1">
      <div className="p-4 md:p-5 flex flex-col sm:flex-row sm:items-center gap-3 sm:gap-6">
        {/* current price */}
        <div className="flex items-baseline gap-3">
          <span className={`num text-2xl md:text-3xl font-bold ${colorClass}`}>
            {formatKrw(price.currentPrice)}
          </span>
        </div>

        {/* change info */}
        <div className="flex items-center gap-2">
          <Icon size={16} className={colorClass} />
          <span className={`num text-sm font-semibold ${colorClass}`}>
            {price.changePrice > 0 ? "+" : ""}
            {formatKrw(price.changePrice)}
          </span>
          <span className={`num text-sm ${colorClass}`}>
            ({formatPercent(price.changeRate)})
          </span>
        </div>

        {/* ws status */}
        <div className="sm:ml-auto">
          <Badge variant={wsConnected ? "live" : "default"}>
            {wsConnected ? "실시간" : "오프라인"}
          </Badge>
        </div>
      </div>
    </div>
  );
}

export default PriceHeader;
