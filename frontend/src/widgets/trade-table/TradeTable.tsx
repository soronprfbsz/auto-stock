import { useQuery } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import { Spinner } from "@/shared/ui/Spinner";
import { EmptyState } from "@/shared/ui/EmptyState";
import { Badge } from "@/shared/ui/Badge";
import TradeStatusBadge from "@/entities/trade/ui/TradeStatusBadge";
import { tradeApi } from "@/entities/trade/api";
import { formatKrw, formatQuantity } from "@/shared/lib/format-number";
import { formatDateTime } from "@/shared/lib/format-date";
import usePagination from "@/shared/hooks/usePagination";

const STRATEGY_LABELS: Record<string, string> = {
  swing: "공시",
  swing_rsi_momentum: "RSI",
  scalping: "스캘핑",
};

export default function TradeTable() {
  const { page, perPage, handleNextPage, handlePrevPage } = usePagination();

  const { data, isLoading } = useQuery({
    queryKey: ["trades", page, perPage],
    queryFn: () => tradeApi.getList({ page, perPage }).then((r) => r.data),
    refetchInterval: 60_000,
  });

  return (
    <div className="ui-card">
      <div className="flex items-center px-5 py-3 border-b border-border">
        <span className="text-sm font-semibold text-tx-2">최근 매매</span>
      </div>
      {isLoading ? (
        <Spinner />
      ) : !data?.items?.length ? (
        <EmptyState icon="📋" message="매매 이력이 없습니다" description="체결된 주문이 여기에 표시됩니다" />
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
                  <th className="text-center whitespace-nowrap hidden sm:table-cell">상태</th>
                </tr>
              </thead>
              <tbody>
                {data.items.map((t) => (
                  <tr key={t.id}>
                    <td className="text-center num text-tx-3 text-xs whitespace-nowrap">
                      {formatDateTime(t.createdAt)}
                    </td>
                    <td className="whitespace-nowrap">
                      <Link to={`/stocks/${t.stockCode}`} className="hover:text-gold transition-colors">
                        <span className="font-medium">{t.stockName}</span>
                        <span className="text-tx-3 text-xs ml-1 num">{t.stockCode}</span>
                      </Link>
                    </td>
                    <td className="text-center whitespace-nowrap hidden sm:table-cell">
                      {t.strategyType && <Badge variant="default">{STRATEGY_LABELS[t.strategyType] ?? t.strategyType}</Badge>}
                    </td>
                    <td className="text-center whitespace-nowrap">
                      <span className={`text-xs font-semibold ${t.side === "buy" ? "c-up" : "c-down"}`}>
                        {t.side === "buy" ? "매수" : "매도"}
                      </span>
                    </td>
                    <td className="text-right num text-tx-2 whitespace-nowrap hidden sm:table-cell">
                      {formatQuantity(t.quantity)}
                    </td>
                    <td className="text-right num text-tx-2 whitespace-nowrap">
                      {formatKrw(t.price)}
                    </td>
                    <td className="text-right num font-medium whitespace-nowrap hidden md:table-cell">
                      {formatKrw(t.totalAmount)}
                    </td>
                    <td className="text-center whitespace-nowrap hidden sm:table-cell">
                      <TradeStatusBadge status={t.status} />
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          {data?.pagination && data.pagination.totalCount > 0 && (
            <div className="px-3 md:px-5 py-3 flex items-center justify-between text-xs text-tx-3 border-t border-border">
              <span>총 <span className="num text-tx-2">{data.pagination.totalCount}</span>건</span>
              <div className="flex items-center gap-2 md:gap-3">
                <button onClick={handlePrevPage} disabled={page <= 1} className="text-tx-3 hover:text-tx transition-colors disabled:opacity-30 disabled:cursor-not-allowed px-1">이전</button>
                <span className="num text-tx-2 px-1">{page} / {data.pagination.totalPages}</span>
                <button onClick={handleNextPage} disabled={page >= data.pagination.totalPages} className="text-tx-3 hover:text-tx transition-colors disabled:opacity-30 disabled:cursor-not-allowed px-1">다음</button>
              </div>
            </div>
          )}
        </>
      )}
    </div>
  );
}
