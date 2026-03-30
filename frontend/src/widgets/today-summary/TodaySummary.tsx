import { useQuery } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import { Card } from "@/shared/ui/Card";
import { EmptyState } from "@/shared/ui/EmptyState";
import { tradeApi } from "@/entities/trade/api";
import { formatKrw } from "@/shared/lib/format-number";

export function TodaySummary() {
  const { data: stats } = useQuery({
    queryKey: ["trades", "stats"],
    queryFn: () => tradeApi.getStats().then((r) => r.data),
    refetchInterval: 30_000,
  });

  const { data: stockStats } = useQuery({
    queryKey: ["trades", "stats-by-stock"],
    queryFn: () => tradeApi.getStatsByStock().then((r) => r.data),
    refetchInterval: 60_000,
  });

  const todayTrades = stats?.todayTrades ?? 0;
  const todayOrders = stats?.todayOrders ?? 0;
  const todayProfit = stats?.todayProfit ?? 0;
  const profitColor = todayProfit > 0 ? "c-up" : todayProfit < 0 ? "c-down" : "text-tx-2";

  // 종목별 수익 기준 상위/하위
  const sorted = [...(stockStats?.items ?? [])].sort(
    (a, b) => b.totalProfit - a.totalProfit,
  );
  const topStocks = sorted.slice(0, 3);
  const bottomStocks = sorted.filter((s) => s.totalProfit < 0).slice(-2).reverse();

  return (
    <Card title="종목별 성과" className="h-full">
      {/* 오늘 요약 바 */}
      <div className="flex items-center justify-between mb-3 pb-2.5 border-b border-border">
        <div className="flex items-center gap-3">
          <div>
            <span className="text-[11px] text-tx-3">오늘 거래</span>
            <p className="text-sm font-bold num">{todayTrades}<span className="text-xs font-normal text-tx-3 ml-0.5">건</span></p>
            {todayOrders > 0 && <p className="text-[10px] text-tx-3 opacity-60 num">주문 {todayOrders}건</p>}
          </div>
          <div className="w-px h-7 bg-border" />
          <div>
            <span className="text-[11px] text-tx-3">오늘 손익</span>
            <p className={`text-sm font-bold num ${profitColor}`}>{formatKrw(todayProfit)}</p>
          </div>
        </div>
      </div>

      {!sorted.length ? (
        <EmptyState icon="📊" message="매매 데이터 없음" description="거래가 체결되면 종목별 성과가 표시됩니다" className="py-4" />
      ) : (
        <div className="space-y-1">
          {/* 수익 상위 */}
          {topStocks.map((s) => (
            <Link
              key={s.stockCode}
              to={`/stocks/${s.stockCode}`}
              className="flex items-center justify-between py-1.5 px-3 rounded-lg bg-bg text-[13px] hover:bg-elevated transition-colors"
            >
              <div>
                <span className="font-medium">{s.stockName}</span>
                <span className="text-tx-3 text-xs ml-1.5 num">{s.stockCode}</span>
              </div>
              <div className="flex items-center gap-3 num text-xs">
                <span className="text-tx-3">{s.totalTrades}건</span>
                <span className="text-tx-3">
                  {formatKrw(s.avgBuyPrice)}→{formatKrw(s.avgSellPrice)}
                </span>
                <span className={s.totalProfit >= 0 ? "c-up" : "c-down"}>
                  {formatKrw(s.totalProfit)}
                </span>
              </div>
            </Link>
          ))}

          {/* 손실 종목이 있으면 구분선 + 하위 표시 */}
          {bottomStocks.length > 0 && (
            <>
              <div className="border-t border-border my-1" />
              {bottomStocks.map((s) => (
                <Link
                  key={s.stockCode}
                  to={`/stocks/${s.stockCode}`}
                  className="flex items-center justify-between py-1.5 px-3 rounded-lg bg-bg text-[13px] hover:bg-elevated transition-colors"
                >
                  <div>
                    <span className="font-medium">{s.stockName}</span>
                    <span className="text-tx-3 text-xs ml-1.5 num">{s.stockCode}</span>
                  </div>
                  <div className="flex items-center gap-3 num text-xs">
                    <span className="text-tx-3">{s.totalTrades}건</span>
                    <span className="text-tx-3">
                      {formatKrw(s.avgBuyPrice)}→{formatKrw(s.avgSellPrice)}
                    </span>
                    <span className="c-down">{formatKrw(s.totalProfit)}</span>
                  </div>
                </Link>
              ))}
            </>
          )}
        </div>
      )}
    </Card>
  );
}

export default TodaySummary;
