import { useQuery } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import { Spinner } from "@/shared/ui/Spinner";
import { EmptyState } from "@/shared/ui/EmptyState";
import { Badge } from "@/shared/ui/Badge";
import { apiClient } from "@/shared/api/client";
import { portfolioApi } from "@/entities/portfolio/api";
import { formatKrw, formatPercent } from "@/shared/lib/format-number";
import { formatDateTime } from "@/shared/lib/format-date";
import { getStrategyLabel } from "@/shared/lib/strategy-label";

interface HoldingDetail {
  stockCode: string;
  stockName: string;
  strategyType: string | null;
  quantity: number;
  averagePrice: number;
  currentPrice: number;
  evalAmount: number;
  profitLoss: number;
  profitRate: number;
  daysHeld: number;
  exitDueAt: string | null;
  stopLossPrice: number;
  takeProfitPrice: number;
  eventType: string | null;
  reportNm: string | null;
  aiScore: number | null;
  enteredAt: string | null;
}

const EVENT_LABELS: Record<string, string> = {
  earnings: "실적",
  contract: "수주",
  buyback: "자사주",
  approval: "승인",
  other: "기타",
};

export function Component() {
  const { data: details, isLoading: isDetailLoading } = useQuery({
    queryKey: ["portfolio", "holdings-detail"],
    queryFn: () => apiClient.get<HoldingDetail[]>("/portfolios/holdings-detail").then((r) => r.data),
    refetchInterval: 30_000,
  });

  const { data: balanceData } = useQuery({
    queryKey: ["portfolio", "balance"],
    queryFn: () => portfolioApi.getBalance().then((r) => r.data),
    refetchInterval: 30_000,
  });

  const isLoading = isDetailLoading;
  const items = details ?? [];

  const totalEval = balanceData?.totalEvalAmount ?? 0;
  const totalProfitLoss = balanceData?.totalProfitLoss ?? 0;

  const summaryText = `총 평가금액 ${formatKrw(totalEval)} · 평가손익 ${formatKrw(totalProfitLoss)}`;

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
        ) : items.length === 0 ? (
          <EmptyState icon="💼" message="보유 종목이 없습니다" description="매수가 체결되면 여기에 표시됩니다" />
        ) : (
          <div className="overflow-x-auto">
            <table className="ui-table">
              <thead>
                <tr>
                  <th>종목</th>
                  <th className="text-right">수량</th>
                  <th className="text-center">전략</th>
                  <th className="text-right">평균매입가</th>
                  <th className="text-right">현재가</th>
                  <th className="text-right">수익률</th>
                  <th className="text-center">보유일</th>
                  <th className="text-center hidden md:table-cell">유형</th>
                  <th className="text-right hidden md:table-cell">손절선</th>
                  <th className="text-right hidden md:table-cell">익절선</th>
                  <th className="text-center hidden lg:table-cell">만기</th>
                </tr>
              </thead>
              <tbody>
                {items.map((h) => {
                  const plColor = h.profitLoss > 0 ? "c-up" : h.profitLoss < 0 ? "c-down" : "";
                  const nearStopLoss = h.currentPrice <= h.stopLossPrice * 1.02;
                  const nearTakeProfit = h.currentPrice >= h.takeProfitPrice * 0.98;

                  return (
                    <tr key={h.stockCode}>
                      <td className="whitespace-nowrap">
                        <Link to={`/stocks/${h.stockCode}`} className="hover:text-gold transition-colors">
                          <span className="font-medium">{h.stockName}</span>
                          <span className="text-tx-3 text-xs ml-1.5 num">{h.stockCode}</span>
                        </Link>
                        {h.reportNm && (
                          <p className="text-[10px] text-tx-3 mt-0.5 line-clamp-1 max-w-[200px]" title={h.reportNm}>
                            {h.reportNm}
                          </p>
                        )}
                      </td>
                      <td className="text-center">
                        {h.strategyType && <Badge variant="default">{getStrategyLabel(h.strategyType)}</Badge>}
                      </td>
                      <td className="text-right num">{h.quantity.toLocaleString()}</td>
                      <td className="text-right num">{formatKrw(h.averagePrice)}</td>
                      <td className="text-right num">{formatKrw(h.currentPrice)}</td>
                      <td className="text-right">
                        <span className={`num font-semibold ${plColor}`}>
                          {formatPercent(h.profitRate)}
                        </span>
                        <p className={`text-[10px] num ${plColor}`}>
                          {h.profitLoss >= 0 ? "+" : ""}{formatKrw(h.profitLoss)}
                        </p>
                      </td>
                      <td className="text-center">
                        <span className={`num text-sm font-semibold ${h.daysHeld >= 8 ? "text-gold" : ""}`}>
                          {h.daysHeld}
                        </span>
                        <span className="text-[10px] text-tx-3 ml-0.5">일</span>
                      </td>
                      <td className="text-center hidden md:table-cell">
                        {h.eventType ? (
                          <Badge variant="info">{EVENT_LABELS[h.eventType] ?? h.eventType}</Badge>
                        ) : "-"}
                        {h.aiScore != null && (
                          <p className="text-[10px] num text-tx-3 mt-0.5">{h.aiScore.toFixed(1)}점</p>
                        )}
                      </td>
                      <td className={`text-right num hidden md:table-cell ${nearStopLoss ? "c-down font-semibold" : "text-tx-3"}`}>
                        {formatKrw(h.stopLossPrice)}
                      </td>
                      <td className={`text-right num hidden md:table-cell ${nearTakeProfit ? "c-up font-semibold" : "text-tx-3"}`}>
                        {formatKrw(h.takeProfitPrice)}
                      </td>
                      <td className="text-center num text-xs text-tx-3 hidden lg:table-cell whitespace-nowrap">
                        {h.exitDueAt ? formatDateTime(h.exitDueAt) : "-"}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </div>
  );
}
