import { useQuery } from "@tanstack/react-query";
import { Spinner } from "@/shared/ui/Spinner";
import { EmptyState } from "@/shared/ui/EmptyState";
import { portfolioApi } from "@/entities/portfolio/api";
import { formatKrw } from "@/shared/lib/format-number";

export function Component() {
  const { data, isLoading } = useQuery({
    queryKey: ["holdings"],
    queryFn: () => portfolioApi.getHoldings().then((r) => r.data),
    refetchInterval: 30_000,
  });

  const totalInvest = data?.items.reduce((sum, h) => sum + h.totalInvestAmount, 0) ?? 0;

  return (
    <div className="space-y-4 md:space-y-5">
      <div className="animate-in">
        <h1 className="text-lg md:text-xl font-bold">보유 종목</h1>
        <p className="text-xs md:text-sm text-tx-3 mt-0.5">
          현재 보유 중인 종목 현황 · 총 투자금 <span className="num text-tx-2">{formatKrw(totalInvest)}</span>
        </p>
      </div>

      <div className="ui-card animate-in delay-1">
        {isLoading ? (
          <Spinner />
        ) : !data?.items?.length ? (
          <EmptyState icon="💼" message="보유 종목이 없습니다" description="매수가 체결되면 여기에 표시됩니다" />
        ) : (
          <div className="overflow-x-auto">
            <table className="ui-table">
              <thead>
                <tr>
                  <th>종목코드</th>
                  <th>종목명</th>
                  <th className="text-right">수량</th>
                  <th className="text-right">평균 매수가</th>
                  <th className="text-right hidden sm:table-cell">투자금액</th>
                </tr>
              </thead>
              <tbody>
                {data.items.map((h) => (
                  <tr key={h.id}>
                    <td className="num text-blue text-sm">{h.stockCode}</td>
                    <td className="font-medium">{h.stockName}</td>
                    <td className="text-right num">{h.quantity.toLocaleString()}</td>
                    <td className="text-right num">{formatKrw(h.averageBuyPrice)}</td>
                    <td className="text-right num text-tx-2 hidden sm:table-cell">{formatKrw(h.totalInvestAmount)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </div>
  );
}
