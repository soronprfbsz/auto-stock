import { useQuery } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import { Spinner } from "@/shared/ui/Spinner";
import { EmptyState } from "@/shared/ui/EmptyState";
import { Badge } from "@/shared/ui/Badge";
import { apiClient } from "@/shared/api/client";
import { formatKrw, formatSignedKrwWithRate } from "@/shared/lib/format-number";
import { getPnlClass } from "@/shared/lib/pnl-color";
import { formatDateTime } from "@/shared/lib/format-date";
import { getStrategyLabel, getStrategyColor } from "@/shared/lib/strategy-label";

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

  const isLoading = isDetailLoading;
  const items = details ?? [];

  // 보유종목만의 평가금액/손익 (계좌 전체가 아닌 보유종목 합계)
  const holdingsEval = items.reduce((sum, h) => sum + h.evalAmount, 0);
  const holdingsPnl = items.reduce((sum, h) => sum + h.profitLoss, 0);
  const holdingsCostBasis = items.reduce((sum, h) => sum + (h.averagePrice * h.quantity), 0);
  const holdingsPnlRate = holdingsCostBasis > 0 ? (holdingsPnl / holdingsCostBasis) * 100 : 0;

  const summaryText = `총 평가금액 ${formatKrw(holdingsEval)} · 평가손익 ${formatSignedKrwWithRate(holdingsPnl, holdingsPnlRate)}`;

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
          <>
          <div className="space-y-2 p-3 md:hidden">
            {items.map((h) => {
              const plColor = getPnlClass(h.profitLoss);
              return (
                <div key={h.stockCode} className="rounded-lg bg-bg px-3 py-3">
                  <div className="flex items-start justify-between gap-3">
                    <div className="min-w-0">
                      <Link to={`/stocks/${h.stockCode}`} className="hover:text-gold transition-colors">
                        <span className="font-medium">{h.stockName}</span>
                        <span className="text-tx-3 text-xs ml-1.5 num">{h.stockCode}</span>
                      </Link>
                      <div className="flex flex-wrap items-center gap-1.5 mt-1">
                        {h.strategyType && <span className={`text-[10px] font-medium ${getStrategyColor(h.strategyType)}`}>{getStrategyLabel(h.strategyType)}</span>}
                        <span className="text-[10px] text-tx-3">{h.quantity.toLocaleString()}주</span>
                        <span className="text-[10px] text-tx-3">{h.daysHeld}일 보유</span>
                      </div>
                    </div>
                    <div className={`num text-sm font-semibold shrink-0 ${plColor}`}>
                      {formatSignedKrwWithRate(h.profitLoss, h.profitRate)}
                    </div>
                  </div>
                  <div className="grid grid-cols-2 gap-2 mt-3 text-xs">
                    <div className="rounded-md bg-card px-2.5 py-2">
                      <p className="text-tx-3 mb-1">평균매입가</p>
                      <p className="num">{formatKrw(h.averagePrice)}</p>
                    </div>
                    <div className="rounded-md bg-card px-2.5 py-2">
                      <p className="text-tx-3 mb-1">현재가</p>
                      <p className="num">{formatKrw(h.currentPrice)}</p>
                    </div>
                    <div className="rounded-md bg-card px-2.5 py-2">
                      <p className="text-tx-3 mb-1">손절선</p>
                      <p className="num">{formatKrw(h.stopLossPrice)}</p>
                    </div>
                    <div className="rounded-md bg-card px-2.5 py-2">
                      <p className="text-tx-3 mb-1">익절선</p>
                      <p className="num">{formatKrw(h.takeProfitPrice)}</p>
                    </div>
                  </div>
                </div>
              );
            })}
          </div>
          <div className="hidden md:block overflow-x-auto">
            <table className="ui-table">
              <thead>
                <tr>
                  <th>종목</th>
                  <th className="text-right">수량</th>
                  <th className="text-center">전략</th>
                  <th className="text-right">평균매입가</th>
                  <th className="text-right">현재가</th>
                  <th className="text-right">손익</th>
                  <th className="text-center">보유일</th>
                  <th className="text-center hidden md:table-cell">유형</th>
                  <th className="text-right hidden md:table-cell">손절선</th>
                  <th className="text-right hidden md:table-cell">익절선</th>
                  <th className="text-center hidden lg:table-cell">만기</th>
                </tr>
              </thead>
              <tbody>
                {items.map((h) => {
                  const plColor = getPnlClass(h.profitLoss);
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
                        {h.strategyType && <span className={`text-[10px] font-medium ${getStrategyColor(h.strategyType)}`}>{getStrategyLabel(h.strategyType)}</span>}
                      </td>
                      <td className="text-right num">{h.quantity.toLocaleString()}</td>
                      <td className="text-right num">{formatKrw(h.averagePrice)}</td>
                      <td className="text-right num">{formatKrw(h.currentPrice)}</td>
                      <td className="text-right">
                        <span className={`num font-semibold ${plColor}`}>
                          {formatSignedKrwWithRate(h.profitLoss, h.profitRate)}
                        </span>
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
          </>
        )}
      </div>
    </div>
  );
}
