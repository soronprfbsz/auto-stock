import { useQuery } from "@tanstack/react-query";
import Spinner from "@/shared/ui/Spinner";
import TradeStatusBadge from "@/entities/trade/ui/TradeStatusBadge";
import { tradeApi } from "@/entities/trade/api";
import { formatKrw, formatQuantity } from "@/shared/lib/format-number";
import { formatDateTime } from "@/shared/lib/format-date";
import usePagination from "@/shared/hooks/usePagination";

export default function TradeTable() {
  const { page, perPage, handleNextPage, handlePrevPage } = usePagination();

  const { data, isLoading } = useQuery({
    queryKey: ["trades", page, perPage],
    queryFn: () => tradeApi.getList({ page, perPage }).then((r) => r.data),
  });

  if (isLoading) {
    return (
      <div className="flex justify-center p-8">
        <Spinner />
      </div>
    );
  }
  if (!data) return null;

  return (
    <div>
      <div className="overflow-x-auto">
        <table className="w-full text-left text-sm">
          <thead>
            <tr className="border-b border-border">
              <th className="px-3 py-3 text-xs text-text-muted uppercase tracking-wider font-medium">시간</th>
              <th className="px-3 py-3 text-xs text-text-muted uppercase tracking-wider font-medium">종목</th>
              <th className="px-3 py-3 text-xs text-text-muted uppercase tracking-wider font-medium">구분</th>
              <th className="px-3 py-3 text-xs text-text-muted uppercase tracking-wider font-medium text-right">수량</th>
              <th className="px-3 py-3 text-xs text-text-muted uppercase tracking-wider font-medium text-right">가격</th>
              <th className="px-3 py-3 text-xs text-text-muted uppercase tracking-wider font-medium text-right">금액</th>
              <th className="px-3 py-3 text-xs text-text-muted uppercase tracking-wider font-medium">상태</th>
            </tr>
          </thead>
          <tbody>
            {data.items.map((t) => (
              <tr key={t.id} className="border-b border-border hover:bg-elevated/30 transition-colors duration-150">
                <td className="px-3 py-2.5 text-xs text-text-muted font-mono">
                  {formatDateTime(t.createdAt)}
                </td>
                <td className="px-3 py-2.5 font-medium text-text-primary">{t.stockName}</td>
                <td className="px-3 py-2.5">
                  <span
                    className={`text-xs font-semibold font-mono ${
                      t.side === "buy" ? "text-profit" : "text-loss"
                    }`}
                  >
                    {t.side === "buy" ? "매수" : "매도"}
                  </span>
                </td>
                <td className="px-3 py-2.5 text-right font-mono text-text-secondary">
                  {formatQuantity(t.quantity)}
                </td>
                <td className="px-3 py-2.5 text-right font-mono text-text-secondary">
                  {formatKrw(t.price)}
                </td>
                <td className="px-3 py-2.5 text-right font-mono text-text-primary">
                  {formatKrw(t.totalAmount)}
                </td>
                <td className="px-3 py-2.5">
                  <TradeStatusBadge status={t.status} />
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {data.pagination && (
        <div className="mt-4 flex items-center justify-between text-xs text-text-muted px-1">
          <span>총 {data.pagination.totalCount}건</span>
          <div className="flex items-center gap-2">
            <button
              onClick={handlePrevPage}
              disabled={page <= 1}
              className="px-3 py-1.5 rounded-lg border border-border text-text-secondary hover:bg-elevated/50 hover:text-text-primary disabled:opacity-30 disabled:cursor-not-allowed transition-all duration-150"
            >
              이전
            </button>
            <span className="font-mono px-2">
              {page} / {data.pagination.totalPages}
            </span>
            <button
              onClick={handleNextPage}
              disabled={page >= data.pagination.totalPages}
              className="px-3 py-1.5 rounded-lg border border-border text-text-secondary hover:bg-elevated/50 hover:text-text-primary disabled:opacity-30 disabled:cursor-not-allowed transition-all duration-150"
            >
              다음
            </button>
          </div>
        </div>
      )}
    </div>
  );
}
