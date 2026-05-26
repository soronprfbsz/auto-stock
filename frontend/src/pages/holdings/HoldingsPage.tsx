import { useQuery } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import { Spinner } from "@/shared/ui/Spinner";
import { EmptyState } from "@/shared/ui/EmptyState";
import { apiClient } from "@/shared/api/client";
import { formatKrw, formatSignedKrwWithRate } from "@/shared/lib/format-number";
import { getPnlClass } from "@/shared/lib/pnl-color";
import { formatDateTime } from "@/shared/lib/format-date";
import { getStrategyLabel, getStrategyColor } from "@/shared/lib/strategy-label";
import { useLivePrices } from "@/shared/hooks/useLivePrices";
import { applyLivePrice } from "@/shared/lib/apply-live-price";

interface HoldingDetail {
  stockCode: string;
  stockName: string;
  strategyType: string | null;
  tradeReason: string | null;
  quantity: number;
  averagePrice: number;
  currentPrice: number;
  evalAmount: number;
  profitLoss: number;
  profitRate: number;
  daysHeld: number;
  exitDueAt: string | null;
  eventType: string | null;
  reportNm: string | null;
  aiScore: number | null;
  enteredAt: string | null;
}


export function Component() {
  const { data: details, isLoading: isDetailLoading } = useQuery({
    queryKey: ["portfolio", "holdings-detail"],
    queryFn: () => apiClient.get<HoldingDetail[]>("/portfolios/holdings-detail").then((r) => r.data),
    refetchInterval: 30_000,
  });

  const isLoading = isDetailLoading;
  const rawItems = details ?? [];

  // 실시간 현재가 (/ticks WS) → 행마다 currentPrice/평가금액/손익 즉시 갱신.
  // WS 가격 없으면 REST 값(currentPrice) 그대로.
  const livePrices = useLivePrices(rawItems.map((h) => h.stockCode));
  const items = rawItems.map((h) => applyLivePrice(h, livePrices[h.stockCode]));

  // 보유종목만의 평가금액/손익 (계좌 전체가 아닌 보유종목 합계) — live 적용 후 재계산
  const holdingsEval = items.reduce((sum, h) => sum + h.evalAmount, 0);
  const holdingsPnl = items.reduce((sum, h) => sum + h.profitLoss, 0);
  const holdingsCostBasis = items.reduce((sum, h) => sum + (h.averagePrice * h.quantity), 0);
  const holdingsPnlRate = holdingsCostBasis > 0 ? (holdingsPnl / holdingsCostBasis) * 100 : 0;

  const summaryText = `총 매수금액 ${formatKrw(holdingsCostBasis)} · 평가금액 ${formatKrw(holdingsEval)} · 평가손익 ${formatSignedKrwWithRate(holdingsPnl, holdingsPnlRate)}`;

  return (
    <div className="space-y-4 md:space-y-5">
      <div className="animate-in">
        <h1 className="text-lg md:text-xl font-bold">보유 종목</h1>
        <p className="text-xs md:text-sm text-text-3 mt-0.5">
          현재 보유 중인 종목 현황 · <span className="num text-text-2">{summaryText}</span>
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
                      <Link to={`/stocks/${h.stockCode}`} className="hover:text-brand transition-colors">
                        <span className="font-medium">{h.stockName}</span>
                        <span className="text-text-3 text-xs ml-1.5 num">{h.stockCode}</span>
                      </Link>
                      <div className="flex flex-wrap items-center gap-1.5 mt-1">
                        {h.strategyType && <span className={`text-[10px] font-medium ${getStrategyColor(h.strategyType)}`}>{getStrategyLabel(h.strategyType)}</span>}
                        <span className="text-[10px] text-text-3">{h.quantity.toLocaleString()}주</span>
                        {h.enteredAt && <span className="text-[10px] text-text-3">{formatDateTime(h.enteredAt)}</span>}
                      </div>
                      {h.tradeReason && <p className="text-[10px] text-text-3 mt-1 line-clamp-1">{h.tradeReason}</p>}
                    </div>
                    <div className={`num text-sm font-semibold shrink-0 ${plColor}`}>
                      {formatSignedKrwWithRate(h.profitLoss, h.profitRate)}
                    </div>
                  </div>
                  <div className="grid grid-cols-2 gap-2 mt-3 text-xs">
                    <div className="rounded-md bg-surface px-2.5 py-2">
                      <p className="text-text-3 mb-1">평균매입가</p>
                      <p className="num">{formatKrw(h.averagePrice)}</p>
                    </div>
                    <div className="rounded-md bg-surface px-2.5 py-2">
                      <p className="text-text-3 mb-1">현재가</p>
                      <p className="num">{formatKrw(h.currentPrice)}</p>
                    </div>
                    <div className="rounded-md bg-surface px-2.5 py-2">
                      <p className="text-text-3 mb-1">매입금액</p>
                      <p className="num">{formatKrw(h.averagePrice * h.quantity)}</p>
                    </div>
                    <div className="rounded-md bg-surface px-2.5 py-2">
                      <p className="text-text-3 mb-1">평가금액</p>
                      <p className="num">{formatKrw(h.evalAmount)}</p>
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
                  <th>매수일</th>
                  <th>종목</th>
                  <th className="text-center">전략</th>
                  <th>사유</th>
                  <th className="text-right">수량</th>
                  <th className="text-right">평균매입가</th>
                  <th className="text-right">현재가</th>
                  <th className="text-right">매입금액</th>
                  <th className="text-right">평가금액</th>
                  <th className="text-right">손익</th>
                </tr>
              </thead>
              <tbody>
                {items.map((h) => {
                  const plColor = getPnlClass(h.profitLoss);

                  return (
                    <tr key={h.stockCode}>
                      <td className="num text-xs text-text-3 whitespace-nowrap">
                        {h.enteredAt ? formatDateTime(h.enteredAt) : "-"}
                      </td>
                      <td className="whitespace-nowrap">
                        <Link to={`/stocks/${h.stockCode}`} className="hover:text-brand transition-colors">
                          <span className="font-medium">{h.stockName}</span>
                          <span className="text-text-3 text-xs ml-1.5 num">{h.stockCode}</span>
                        </Link>
                        {h.reportNm && (
                          <p className="text-[10px] text-text-3 mt-0.5 line-clamp-1 max-w-[200px]" title={h.reportNm}>
                            {h.reportNm}
                          </p>
                        )}
                      </td>
                      <td className="text-center">
                        {h.strategyType && <span className={`text-[10px] font-medium ${getStrategyColor(h.strategyType)}`}>{getStrategyLabel(h.strategyType)}</span>}
                      </td>
                      <td className="max-w-[160px]">
                        {h.tradeReason && <span className="text-[10px] text-text-3 line-clamp-1" title={h.tradeReason}>{h.tradeReason}</span>}
                      </td>
                      <td className="text-right num">{h.quantity.toLocaleString()}</td>
                      <td className="text-right num">{formatKrw(h.averagePrice)}</td>
                      <td className="text-right num">{formatKrw(h.currentPrice)}</td>
                      <td className="text-right num">{formatKrw(h.averagePrice * h.quantity)}</td>
                      <td className="text-right num">{formatKrw(h.evalAmount)}</td>
                      <td className="text-right">
                        <span className={`num font-semibold ${plColor}`}>
                          {formatSignedKrwWithRate(h.profitLoss, h.profitRate)}
                        </span>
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
