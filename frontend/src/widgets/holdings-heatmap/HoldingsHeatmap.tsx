import { useQuery } from "@tanstack/react-query";
import { useNavigate } from "react-router-dom";
import { portfolioApi } from "@/entities/portfolio";
import { Spinner } from "@/shared/ui/Spinner";
import { EmptyState } from "@/shared/ui/EmptyState";
import { formatKrw } from "@/shared/lib/format-number";
import { PnlText } from "@/shared/ui/PnlText";
import { getStrategyLabel, getStrategyColor } from "@/shared/lib/strategy-label";
import { useLivePrices } from "@/shared/hooks/useLivePrices";
import { applyLivePrice } from "@/shared/lib/apply-live-price";

function tileColor(profitRate: number): string {
  const intensity = Math.min(1, Math.abs(profitRate) / 16);
  const alpha = 0.10 + intensity * 0.55;
  if (profitRate >= 0) return `rgba(208, 50, 56, ${alpha})`;  // up = red
  return `rgba(56, 200, 255, ${alpha})`;                      // down = blue/cyan
}

export function HoldingsHeatmap() {
  const navigate = useNavigate();
  const { data, isLoading } = useQuery({
    queryKey: ["balance"],
    queryFn: () => portfolioApi.getBalance().then((r) => r.data),
    refetchInterval: 30_000,
  });

  const items = data?.items ?? [];
  // 실시간 현재가 (stock_code → price). /ticks WS로 갱신, 없으면 REST 값 사용.
  const livePrices = useLivePrices(items.map((h) => h.stockCode));

  const totalCost = items.reduce((s, h) => s + h.averagePrice * h.quantity, 0) || 1;

  return (
    <section className="ui-card">
      <header className="flex items-center justify-between px-5 pt-4.5 pb-2">
        <h2 className="text-[14px] font-bold text-text">보유 종목</h2>
        <span className="text-[11px] text-text-3">박스 크기 = 평가금액 · {items.length}개</span>
      </header>
      {isLoading ? (
        <div className="p-6 flex justify-center"><Spinner /></div>
      ) : !items.length ? (
        <EmptyState message="보유 종목이 없습니다" />
      ) : (
        <div className="flex flex-wrap gap-1.5 p-3" style={{ minHeight: 230 }}>
          {items.map((raw) => {
            const h = applyLivePrice(raw, livePrices[raw.stockCode]);
            const weight = (h.averagePrice * h.quantity) / totalCost;
            const { evalAmount, profitLoss, profitRate } = h;
            return (
              <button
                key={h.stockCode}
                onClick={() => navigate(`/stocks/${h.stockCode}`)}
                className="flex flex-col text-left border border-line rounded-2xl p-3.5 transition-[filter] hover:[filter:brightness(1.05)]"
                style={{
                  flexGrow: weight * 100,
                  minWidth: 120,
                  minHeight: 110,
                  backgroundColor: tileColor(profitRate),
                }}
              >
                <span className="text-[14px] font-bold text-text">{h.stockName}</span>
                {h.strategyType && (
                  <span className={`text-[10px] font-semibold mt-0.5 ${getStrategyColor(h.strategyType)}`}>
                    {getStrategyLabel(h.strategyType)}
                  </span>
                )}
                <PnlText
                  profit={profitLoss}
                  rate={profitRate}
                  className="font-display mt-auto text-[18px]"
                />
                <span className="text-[11px] text-text-3 num">{formatKrw(evalAmount)}</span>
              </button>
            );
          })}
        </div>
      )}
    </section>
  );
}
