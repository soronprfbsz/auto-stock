import { useQuery } from "@tanstack/react-query";
import { Spinner } from "@/shared/ui/Spinner";
import { EmptyState } from "@/shared/ui/EmptyState";
import { Badge } from "@/shared/ui/Badge";
import { portfolioApi } from "@/entities/portfolio/api";
import { strategyApi } from "@/entities/strategy/api";
import { formatKrw, formatPercent, formatQuantity } from "@/shared/lib/format-number";

export function Component() {
  const {
    data: balanceData,
    isLoading: isBalanceLoading,
    isError: isBalanceError,
  } = useQuery({
    queryKey: ["portfolio", "balance"],
    queryFn: () => portfolioApi.getBalance().then((r) => r.data),
    refetchInterval: 30_000,
  });

  // fallback: 잔고 API 실패 시 기존 DB 보유종목 데이터 사용
  const {
    data: holdingsData,
    isLoading: isHoldingsLoading,
  } = useQuery({
    queryKey: ["holdings"],
    queryFn: () => portfolioApi.getHoldings().then((r) => r.data),
    refetchInterval: 30_000,
    enabled: isBalanceError,
  });

  const { data: strategyConfigs } = useQuery({
    queryKey: ["strategy-configs"],
    queryFn: () => strategyApi.getList(),
  });
  const activeConfig = strategyConfigs?.find((c) => c.category === "strategy" && c.isActive)?.config;
  const activeStrategyType = (activeConfig?.strategyType || activeConfig?.strategy_type || "swing") as string;

  const isLoading = isBalanceLoading || (isBalanceError && isHoldingsLoading);
  const useBalance = !isBalanceError && !!balanceData;

  const totalEval = balanceData?.totalEvalAmount ?? 0;
  const totalProfitLoss = balanceData?.totalProfitLoss ?? 0;
  const totalInvest = holdingsData?.items.reduce((sum, h) => sum + h.totalInvestAmount, 0) ?? 0;

  const summaryText = useBalance
    ? `총 평가금액 ${formatKrw(totalEval)} · 평가손익 ${formatKrw(totalProfitLoss)}`
    : `총 투자금액 ${formatKrw(totalInvest)}`;

  const itemCount = useBalance
    ? balanceData.items.length
    : (holdingsData?.items.length ?? 0);

  return (
    <div className="space-y-4 md:space-y-5">
      <div className="animate-in">
        <h1 className="text-lg md:text-xl font-bold">보유 종목</h1>
        <p className="text-xs md:text-sm text-tx-3 mt-0.5">
          현재 보유 중인 종목 현황 · <span className="num text-tx-2">{summaryText}</span>
        </p>
      </div>

      <div className="ui-card animate-in delay-1">
        {isLoading ? (
          <Spinner />
        ) : itemCount === 0 ? (
          <EmptyState icon="💼" message="보유 종목이 없습니다" description="매수가 체결되면 여기에 표시됩니다" />
        ) : useBalance ? (
          <div className="overflow-x-auto">
            <table className="ui-table">
              <thead>
                <tr>
                  <th>종목코드</th>
                  <th>종목명</th>
                  <th className="text-right">수량</th>
                  <th className="text-right">평균매입가</th>
                  <th className="text-right hidden sm:table-cell">현재가</th>
                  <th className="text-right hidden sm:table-cell">평가금액</th>
                  <th className="text-right">수익률</th>
                </tr>
              </thead>
              <tbody>
                {balanceData.items.map((item) => (
                  <tr key={item.stockCode}>
                    <td className="num text-gold text-sm">{item.stockCode}</td>
                    <td className="font-medium">{item.stockName}</td>
                    <td className="text-right num">{formatQuantity(item.quantity)}</td>
                    <td className="text-right num">{formatKrw(item.averagePrice)}</td>
                    <td className="text-right num hidden sm:table-cell">{formatKrw(item.currentPrice)}</td>
                    <td className="text-right num hidden sm:table-cell">{formatKrw(item.evalAmount)}</td>
                    <td className="text-right">
                      <Badge variant={item.profitRate >= 0 ? "success" : "danger"}>
                        {formatPercent(item.profitRate)}
                      </Badge>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : (
          /* fallback: 기존 DB 기반 테이블 */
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
                {holdingsData!.items.map((h) => (
                  <tr key={h.id} className={h.strategyType !== activeStrategyType ? "opacity-60" : ""}>
                    <td className="num text-gold text-sm">{h.stockCode}</td>
                    <td className="font-medium">
                      {h.stockName}
                      {h.strategyType !== activeStrategyType && (
                        <Badge variant="warning" className="ml-2">비활성 전략</Badge>
                      )}
                    </td>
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
