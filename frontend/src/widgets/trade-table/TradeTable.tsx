import { useState, useEffect } from "react";
import { useQuery } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import { Spinner } from "@/shared/ui/Spinner";
import { EmptyState } from "@/shared/ui/EmptyState";
import { portfolioApi } from "@/entities/portfolio";
import { tradeApi } from "@/entities/trade";
import { formatKrw, formatQuantity } from "@/shared/lib/format-number";
import { PnlText } from "@/shared/ui/PnlText";
import { formatDateTime } from "@/shared/lib/format-date";
import { getStrategyLabel, getStrategyColor } from "@/shared/lib/strategy-label";
import { dateRangeToParams, type DateRange } from "@/shared/ui/DateRangeFilter";

const PER_PAGE = 10;

interface TradeTableProps {
  dateRange?: DateRange;
}

export default function TradeTable({ dateRange }: TradeTableProps) {
  const [page, setPage] = useState(1);

  const dateParams = dateRange ? dateRangeToParams(dateRange) : undefined;

  useEffect(() => { setPage(1); }, [dateRange?.from, dateRange?.to]);

  // 기본 모드: 오늘 KIS 당일 체결 + 오늘 DB trade union.
  // KIS 모의는 일부 매수가 체결 내역에 안 잡히는 한계가 있어 DB 로 보완한다.
  const todayStr = new Date().toISOString().slice(0, 10);

  const { data: kisExecutions, isLoading: kisLoading } = useQuery({
    queryKey: ["portfolio", "executions"],
    queryFn: () => portfolioApi.getExecutions().then((r) => r.data),
    refetchInterval: 30_000,
    enabled: !dateRange,
  });

  const { data: todayDbTrades, isLoading: todayDbLoading } = useQuery({
    queryKey: ["trades", "today"],
    queryFn: () =>
      tradeApi
        .getList({ from: todayStr, to: todayStr, perPage: 200 })
        .then((r) => r.data.items),
    refetchInterval: 30_000,
    enabled: !dateRange,
  });

  const { data: tradeData, isLoading: tradeLoading } = useQuery({
    queryKey: ["trades", "list", dateRange?.from, dateRange?.to],
    queryFn: () => tradeApi.getList({ ...dateParams, perPage: 100 }).then((r) => r.data.items),
    refetchInterval: 60_000,
    enabled: !!dateRange,
  });

  const isLoading = dateRange ? tradeLoading : kisLoading || todayDbLoading;

  // Trade와 Execution 모두 동일한 필드(stockCode, stockName, side, price, quantity, totalAmount, executedAt, strategyType)를 공유
  const mapTradeToExecution = (t: import("@/entities/trade/model/types").Trade) => ({
    orderNo: t.kisOrderNo ?? t.id,
    stockCode: t.stockCode,
    stockName: t.stockName,
    side: t.side,
    quantity: t.quantity,
    price: t.price,
    totalAmount: t.totalAmount,
    executedAt: t.executedAt ?? t.createdAt,
    strategyType: t.strategyType,
    tradeReason: t.tradeReason,
    realizedProfit: t.realizedProfit,
    realizedProfitRate: t.realizedProfitRate,
  });

  let executions;
  if (dateRange) {
    executions = (tradeData ?? []).map(mapTradeToExecution);
  } else {
    // KIS 체결 (권위 있는 출처) + DB 보완 (KIS 가 누락한 체결을 채움)
    const kisItems = kisExecutions ?? [];
    const kisOrderNoSet = new Set(
      kisItems.map((e) => e.orderNo).filter((n): n is string => Boolean(n)),
    );
    const FILLED_STATUSES = new Set(["filled", "simulated", "unconfirmed"]);
    const dbOnly = (todayDbTrades ?? [])
      .filter(
        (t) =>
          FILLED_STATUSES.has(t.status) &&
          !(t.kisOrderNo && kisOrderNoSet.has(t.kisOrderNo)),
      )
      .map(mapTradeToExecution);
    executions = [...kisItems, ...dbOnly].sort((a, b) => {
      const aT = a.executedAt ?? "";
      const bT = b.executedAt ?? "";
      return bT.localeCompare(aT);
    });
  }
  const items = executions;
  const totalPages = Math.ceil(items.length / PER_PAGE);
  const pageItems = items.slice((page - 1) * PER_PAGE, page * PER_PAGE);

  return (
    <div className="ui-card">
      <div className="flex items-center px-5 py-3 border-b border-line">
        <span className="text-sm font-semibold text-text-2">체결 내역</span>
        <span className="text-[10px] text-text-3 ml-2">{dateRange ? "DB 기간 조회" : "KIS 당일 + DB 보완"}</span>
      </div>
      {isLoading ? (
        <Spinner />
      ) : !items.length ? (
        <EmptyState icon="📋" message="오늘 매매 이력이 없습니다" description="체결된 주문이 여기에 표시됩니다" />
      ) : (
        <>
          <div className="space-y-2 md:hidden px-3 py-3">
            {pageItems.map((e, i) => (
              <div key={`${e.orderNo}-${i}`} className="rounded-lg bg-bg px-3 py-2.5">
                <div className="flex items-start justify-between gap-3">
                  <div className="min-w-0">
                    <Link to={`/stocks/${e.stockCode}`} className="hover:text-brand transition-colors">
                      <span className="font-medium">{e.stockName}</span>
                      <span className="text-text-3 text-xs ml-1 num">{e.stockCode}</span>
                    </Link>
                    <div className="flex flex-wrap items-center gap-1.5 mt-1">
                      <span className={`text-xs font-semibold ${e.side === "buy" ? "c-up" : "c-down"}`}>
                        {e.side === "buy" ? "매수" : "매도"}
                      </span>
                      {e.strategyType && <span className={`text-[10px] font-medium ${getStrategyColor(e.strategyType)}`}>{getStrategyLabel(e.strategyType)}</span>}
                      {e.tradeReason && <span className="text-[10px] text-text-3">{e.tradeReason}</span>}
                    </div>
                  </div>
                  <div className="text-right num text-xs shrink-0">
                    <p className="text-text-2">{formatKrw(e.price)}</p>
                    <p className="text-text-3">{formatQuantity(e.quantity)}주</p>
                  </div>
                </div>
                <div className="flex items-center justify-between gap-3 mt-2 text-[11px]">
                  <span className="num text-text-3">{e.executedAt ? formatDateTime(e.executedAt) : "-"}</span>
                  <div className="flex items-center gap-2">
                    {e.side === "sell" && e.realizedProfit != null && (
                      <PnlText profit={e.realizedProfit} rate={e.realizedProfitRate} className="text-[11px]" />
                    )}
                    <span className="num text-text-2">{formatKrw(e.totalAmount)}</span>
                  </div>
                </div>
              </div>
            ))}
          </div>
          <div className="hidden md:block overflow-x-auto">
            <table className="ui-table w-full">
              <thead>
                <tr>
                  <th className="text-center whitespace-nowrap">시간</th>
                  <th>종목</th>
                  <th className="text-center whitespace-nowrap hidden sm:table-cell">전략</th>
                  <th className="text-center whitespace-nowrap">구분</th>
                  <th className="text-center whitespace-nowrap hidden lg:table-cell">사유</th>
                  <th className="text-right whitespace-nowrap hidden sm:table-cell">수량</th>
                  <th className="text-right whitespace-nowrap">가격</th>
                  <th className="text-right whitespace-nowrap hidden md:table-cell">금액</th>
                  <th className="text-right whitespace-nowrap">손익</th>
                </tr>
              </thead>
              <tbody>
                {pageItems.map((e, i) => (
                  <tr key={`${e.orderNo}-${i}`}>
                    <td className="text-center num text-text-3 text-xs whitespace-nowrap">
                      {e.executedAt ? formatDateTime(e.executedAt) : "-"}
                    </td>
                    <td className="whitespace-nowrap">
                      <Link to={`/stocks/${e.stockCode}`} className="hover:text-brand transition-colors">
                        <span className="font-medium">{e.stockName}</span>
                        <span className="text-text-3 text-xs ml-1 num">{e.stockCode}</span>
                      </Link>
                    </td>
                    <td className="text-center whitespace-nowrap hidden sm:table-cell">
                      {e.strategyType && <span className={`text-[10px] font-medium ${getStrategyColor(e.strategyType)}`}>{getStrategyLabel(e.strategyType)}</span>}
                    </td>
                    <td className="text-center whitespace-nowrap">
                      <span className={`text-xs font-semibold ${e.side === "buy" ? "c-up" : "c-down"}`}>
                        {e.side === "buy" ? "매수" : "매도"}
                      </span>
                    </td>
                    <td className="text-center whitespace-nowrap hidden lg:table-cell">
                      {e.tradeReason && <span className="text-[10px] text-text-3">{e.tradeReason}</span>}
                    </td>
                    <td className="text-right num text-text-2 whitespace-nowrap hidden sm:table-cell">
                      {formatQuantity(e.quantity)}
                    </td>
                    <td className="text-right num text-text-2 whitespace-nowrap">
                      {formatKrw(e.price)}
                    </td>
                    <td className="text-right num font-medium whitespace-nowrap hidden md:table-cell">
                      {formatKrw(e.totalAmount)}
                    </td>
                    <td className="text-right num whitespace-nowrap">
                      {e.side === "sell" && e.realizedProfit != null ? (
                        <PnlText profit={e.realizedProfit} rate={e.realizedProfitRate} className="text-[11px]" />
                      ) : (
                        <span className="text-text-3">-</span>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          {items.length > 0 && (
            <div className="px-3 md:px-5 py-3 flex items-center justify-between text-xs text-text-3 border-t border-line">
              <span>총 <span className="num text-text-2">{items.length}</span>건</span>
              {totalPages > 1 && (
                <div className="flex items-center gap-3">
                  <button onClick={() => setPage((p) => Math.max(1, p - 1))} disabled={page <= 1} className="text-text-3 hover:text-text transition-colors disabled:opacity-30 px-1">이전</button>
                  <span className="num text-text-2">{page} / {totalPages}</span>
                  <button onClick={() => setPage((p) => Math.min(totalPages, p + 1))} disabled={page >= totalPages} className="text-text-3 hover:text-text transition-colors disabled:opacity-30 px-1">다음</button>
                </div>
              )}
            </div>
          )}
        </>
      )}
    </div>
  );
}
