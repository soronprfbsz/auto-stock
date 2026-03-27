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

    if (isLoading) return <div className="flex justify-center p-8"><Spinner /></div>;
    if (!data) return null;

    return (
        <div>
            <div className="overflow-x-auto">
                <table className="w-full text-left text-sm">
                    <thead className="border-b bg-gray-50 text-xs text-gray-500">
                        <tr>
                            <th className="px-3 py-2">시간</th>
                            <th className="px-3 py-2">종목</th>
                            <th className="px-3 py-2">구분</th>
                            <th className="px-3 py-2 text-right">수량</th>
                            <th className="px-3 py-2 text-right">가격</th>
                            <th className="px-3 py-2 text-right">금액</th>
                            <th className="px-3 py-2">상태</th>
                        </tr>
                    </thead>
                    <tbody>
                        {data.items.map((t) => (
                            <tr key={t.id} className="border-b hover:bg-gray-50">
                                <td className="px-3 py-2 text-xs text-gray-500">{formatDateTime(t.createdAt)}</td>
                                <td className="px-3 py-2 font-medium">{t.stockName}</td>
                                <td className="px-3 py-2">
                                    <span className={t.side === "buy" ? "text-red-600" : "text-blue-600"}>
                                        {t.side === "buy" ? "매수" : "매도"}
                                    </span>
                                </td>
                                <td className="px-3 py-2 text-right">{formatQuantity(t.quantity)}</td>
                                <td className="px-3 py-2 text-right">{formatKrw(t.price)}</td>
                                <td className="px-3 py-2 text-right">{formatKrw(t.totalAmount)}</td>
                                <td className="px-3 py-2"><TradeStatusBadge status={t.status} /></td>
                            </tr>
                        ))}
                    </tbody>
                </table>
            </div>
            {data.pagination && (
                <div className="mt-3 flex items-center justify-between text-sm text-gray-500">
                    <span>총 {data.pagination.totalCount}건</span>
                    <div className="flex gap-2">
                        <button onClick={handlePrevPage} disabled={page <= 1} className="rounded border px-3 py-1 disabled:opacity-30">이전</button>
                        <span>{page} / {data.pagination.totalPages}</span>
                        <button onClick={handleNextPage} disabled={page >= data.pagination.totalPages} className="rounded border px-3 py-1 disabled:opacity-30">다음</button>
                    </div>
                </div>
            )}
        </div>
    );
}
