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
        <table className="v-table">
          <thead>
            <tr>
              <th>시간</th>
              <th>종목</th>
              <th>구분</th>
              <th className="text-right">수량</th>
              <th className="text-right">가격</th>
              <th className="text-right">금액</th>
              <th>상태</th>
            </tr>
          </thead>
          <tbody>
            {data.items.map((t) => (
              <tr key={t.id}>
                <td className="num text-tx-3 text-xs whitespace-nowrap">
                  {formatDateTime(t.createdAt)}
                </td>
                <td className="font-medium text-tx">{t.stockName}</td>
                <td>
                  <span
                    className={`text-xs font-semibold num ${
                      t.side === "buy" ? "text-lime" : "text-red"
                    }`}
                  >
                    {t.side === "buy" ? "매수" : "매도"}
                  </span>
                </td>
                <td className="text-right num text-tx-2">
                  {formatQuantity(t.quantity)}
                </td>
                <td className="text-right num text-tx-2">
                  {formatKrw(t.price)}
                </td>
                <td className="text-right num text-tx font-medium">
                  {formatKrw(t.totalAmount)}
                </td>
                <td>
                  <TradeStatusBadge status={t.status} />
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {data.pagination && (
        <div className="mt-4 flex items-center justify-between text-xs text-tx-3 px-1">
          <span>총 <span className="num text-tx-2">{data.pagination.totalCount}</span>건</span>
          <div className="flex items-center gap-3">
            <button
              onClick={handlePrevPage}
              disabled={page <= 1}
              className="text-tx-3 hover:text-tx transition-colors disabled:opacity-30 disabled:cursor-not-allowed"
            >
              이전
            </button>
            <span className="num text-tx-2 px-1">
              {page} / {data.pagination.totalPages}
            </span>
            <button
              onClick={handleNextPage}
              disabled={page >= data.pagination.totalPages}
              className="text-tx-3 hover:text-tx transition-colors disabled:opacity-30 disabled:cursor-not-allowed"
            >
              다음
            </button>
          </div>
        </div>
      )}
    </div>
  );
}
