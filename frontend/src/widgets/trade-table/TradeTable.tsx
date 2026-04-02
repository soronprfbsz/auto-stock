import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import { Spinner } from "@/shared/ui/Spinner";
import { EmptyState } from "@/shared/ui/EmptyState";
import { Badge } from "@/shared/ui/Badge";
import { portfolioApi } from "@/entities/portfolio/api";
import { formatKrw, formatQuantity } from "@/shared/lib/format-number";
import { getStrategyLabel } from "@/shared/lib/strategy-label";

const PER_PAGE = 10;

function formatTime(orderTime: string): string {
  if (!orderTime || orderTime.length < 6) return orderTime || "-";
  return `${orderTime.slice(0, 2)}:${orderTime.slice(2, 4)}:${orderTime.slice(4, 6)}`;
}

export default function TradeTable() {
  const [page, setPage] = useState(1);

  const { data: executions, isLoading } = useQuery({
    queryKey: ["portfolio", "executions"],
    queryFn: () => portfolioApi.getExecutions().then((r) => r.data),
    refetchInterval: 30_000,
  });

  const items = executions ?? [];
  const totalPages = Math.ceil(items.length / PER_PAGE);
  const pageItems = items.slice((page - 1) * PER_PAGE, page * PER_PAGE);

  return (
    <div className="ui-card">
      <div className="flex items-center px-5 py-3 border-b border-border">
        <span className="text-sm font-semibold text-tx-2">최근 매매</span>
        <span className="text-[10px] text-tx-3 ml-2">KIS 당일 체결</span>
      </div>
      {isLoading ? (
        <Spinner />
      ) : !items.length ? (
        <EmptyState icon="📋" message="오늘 매매 이력이 없습니다" description="체결된 주문이 여기에 표시됩니다" />
      ) : (
        <>
          <div className="overflow-x-auto">
            <table className="ui-table w-full">
              <thead>
                <tr>
                  <th className="text-center whitespace-nowrap">시간</th>
                  <th>종목</th>
                  <th className="text-center whitespace-nowrap hidden sm:table-cell">전략</th>
                  <th className="text-center whitespace-nowrap">구분</th>
                  <th className="text-right whitespace-nowrap hidden sm:table-cell">수량</th>
                  <th className="text-right whitespace-nowrap">가격</th>
                  <th className="text-right whitespace-nowrap hidden md:table-cell">금액</th>
                </tr>
              </thead>
              <tbody>
                {pageItems.map((e, i) => (
                  <tr key={`${e.orderNo}-${i}`}>
                    <td className="text-center num text-tx-3 text-xs whitespace-nowrap">
                      {formatTime(e.orderTime)}
                    </td>
                    <td className="whitespace-nowrap">
                      <Link to={`/stocks/${e.stockCode}`} className="hover:text-gold transition-colors">
                        <span className="font-medium">{e.stockName}</span>
                        <span className="text-tx-3 text-xs ml-1 num">{e.stockCode}</span>
                      </Link>
                    </td>
                    <td className="text-center whitespace-nowrap hidden sm:table-cell">
                      {e.strategyType && <Badge variant="default">{getStrategyLabel(e.strategyType)}</Badge>}
                    </td>
                    <td className="text-center whitespace-nowrap">
                      <span className={`text-xs font-semibold ${e.side === "buy" ? "c-up" : "c-down"}`}>
                        {e.side === "buy" ? "매수" : "매도"}
                      </span>
                    </td>
                    <td className="text-right num text-tx-2 whitespace-nowrap hidden sm:table-cell">
                      {formatQuantity(e.quantity)}
                    </td>
                    <td className="text-right num text-tx-2 whitespace-nowrap">
                      {formatKrw(e.price)}
                    </td>
                    <td className="text-right num font-medium whitespace-nowrap hidden md:table-cell">
                      {formatKrw(e.totalAmount)}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          {items.length > 0 && (
            <div className="px-3 md:px-5 py-3 flex items-center justify-between text-xs text-tx-3 border-t border-border">
              <span>총 <span className="num text-tx-2">{items.length}</span>건</span>
              {totalPages > 1 && (
                <div className="flex items-center gap-3">
                  <button onClick={() => setPage((p) => Math.max(1, p - 1))} disabled={page <= 1} className="text-tx-3 hover:text-tx transition-colors disabled:opacity-30 px-1">이전</button>
                  <span className="num text-tx-2">{page} / {totalPages}</span>
                  <button onClick={() => setPage((p) => Math.min(totalPages, p + 1))} disabled={page >= totalPages} className="text-tx-3 hover:text-tx transition-colors disabled:opacity-30 px-1">다음</button>
                </div>
              )}
            </div>
          )}
        </>
      )}
    </div>
  );
}
