import { useQuery } from "@tanstack/react-query";
import { portfolioApi } from "@/entities/portfolio/api";
import { Card } from "@/shared/ui/Card";
import { formatKrw } from "@/shared/lib/format-number";
import { getPnlClass } from "@/shared/lib/pnl-color";

function fmtSigned(amount: number): string {
  const formatted = formatKrw(Math.abs(amount));
  return amount >= 0 ? `+${formatted}` : `-${formatted}`;
}

export function PerformanceSummary() {
  const { data: todayData } = useQuery({
    queryKey: ["portfolio", "today-trades"],
    queryFn: () => portfolioApi.getTodayTrades().then((r) => r.data),
    refetchInterval: 30_000,
  });

  const buyCount = todayData?.buyCount ?? 0;
  const sellCount = todayData?.sellCount ?? 0;
  const buyAmount = todayData?.buyAmount ?? 0;
  const sellAmount = todayData?.sellAmount ?? 0;
  const totalCount = todayData?.totalCount ?? 0;
  const realizedProfit = todayData?.realizedProfit ?? 0;
  const profitColor = getPnlClass(realizedProfit, "text-tx-2");

  return (
    <Card title="오늘 거래 요약">
      <div className="grid grid-cols-2 md:grid-cols-4 gap-x-6 gap-y-4">
        {/* 당일 거래 */}
        <div>
          <p className="text-[11px] text-tx-3 mb-1">거래</p>
          <p className="text-base font-bold num">
            {totalCount}<span className="text-xs font-normal text-tx-3 ml-0.5">건</span>
          </p>
          <p className="text-[11px] text-tx-3 mt-0.5">
            매수 {buyCount} · 매도 {sellCount}
          </p>
        </div>

        {/* 매수금 */}
        <div>
          <p className="text-[11px] text-tx-3 mb-1">매수금</p>
          <p className="text-base font-bold num c-up">{formatKrw(buyAmount)}</p>
        </div>

        {/* 매도금 */}
        <div>
          <p className="text-[11px] text-tx-3 mb-1">매도금</p>
          <p className="text-base font-bold num c-down">{formatKrw(sellAmount)}</p>
        </div>

        {/* 오늘 실현손익 */}
        <div>
          <p className="text-[11px] text-tx-3 mb-1">오늘 손익</p>
          <p className={`text-base font-bold num ${profitColor}`}>
            {fmtSigned(realizedProfit)}
          </p>
        </div>
      </div>
    </Card>
  );
}

export default PerformanceSummary;
