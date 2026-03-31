import { useQuery } from "@tanstack/react-query";
import { portfolioApi } from "@/entities/portfolio/api";
import { Card } from "@/shared/ui/Card";
import { formatKrw, formatPercent } from "@/shared/lib/format-number";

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

  const { data: balanceData } = useQuery({
    queryKey: ["portfolio", "balance"],
    queryFn: () => portfolioApi.getBalance().then((r) => r.data),
    refetchInterval: 30_000,
  });

  const buyCount = todayData?.buyCount ?? 0;
  const sellCount = todayData?.sellCount ?? 0;
  const buyAmount = todayData?.buyAmount ?? 0;
  const sellAmount = todayData?.sellAmount ?? 0;
  const totalCount = todayData?.totalCount ?? 0;
  const netBuy = buyAmount - sellAmount;
  const totalAsset = balanceData?.totalEvalAmount ?? 0;
  const netBuyRate = totalAsset > 0 ? (netBuy / totalAsset) * 100 : 0;

  const netColor = netBuy > 0 ? "c-up" : netBuy < 0 ? "c-down" : "text-tx-2";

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

        {/* 순매수 */}
        <div>
          <p className="text-[11px] text-tx-3 mb-1">순매수</p>
          <p className={`text-base font-bold num ${netColor}`}>
            {fmtSigned(netBuy)}
          </p>
          {totalAsset > 0 && (
            <p className={`text-[11px] num mt-0.5 ${netColor}`}>
              {formatPercent(netBuyRate)}
            </p>
          )}
        </div>
      </div>
    </Card>
  );
}

export default PerformanceSummary;
