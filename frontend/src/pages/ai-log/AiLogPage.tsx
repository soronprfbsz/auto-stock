import { useQuery } from "@tanstack/react-query";
import Card from "@/shared/ui/Card";
import Spinner from "@/shared/ui/Spinner";
import DecisionBadge from "@/entities/ai-decision/ui/DecisionBadge";
import { aiDecisionApi } from "@/entities/ai-decision/api";
import { formatDateTime } from "@/shared/lib/format-date";
import usePagination from "@/shared/hooks/usePagination";

export function Component() {
    const { page, perPage, handleNextPage, handlePrevPage } = usePagination();

    const { data, isLoading } = useQuery({
        queryKey: ["ai-logs", page],
        queryFn: () => aiDecisionApi.getList({ page, perPage }).then((r) => r.data),
    });

    return (
        <div className="space-y-4">
            <h1 className="text-xl font-bold">AI 판단 로그</h1>
            <Card>
                {isLoading ? (
                    <div className="flex justify-center p-4"><Spinner /></div>
                ) : (
                    <div>
                        <table className="w-full text-left text-sm">
                            <thead className="border-b bg-gray-50 text-xs text-gray-500">
                                <tr>
                                    <th className="px-3 py-2">시간</th>
                                    <th className="px-3 py-2">종목</th>
                                    <th className="px-3 py-2">판단</th>
                                    <th className="px-3 py-2">신뢰도</th>
                                    <th className="px-3 py-2">모델</th>
                                    <th className="px-3 py-2">근거</th>
                                </tr>
                            </thead>
                            <tbody>
                                {data?.items.map((d) => (
                                    <tr key={d.id} className="border-b hover:bg-gray-50">
                                        <td className="px-3 py-2 text-xs text-gray-500">{formatDateTime(d.decidedAt)}</td>
                                        <td className="px-3 py-2 font-mono">{d.stockCode}</td>
                                        <td className="px-3 py-2"><DecisionBadge decision={d.decision} /></td>
                                        <td className="px-3 py-2">{d.confidence ? (d.confidence * 100).toFixed(0) + "%" : "-"}</td>
                                        <td className="px-3 py-2 text-xs">{d.provider}/{d.model}</td>
                                        <td className="px-3 py-2 max-w-xs truncate text-xs text-gray-500">{d.responseText}</td>
                                    </tr>
                                ))}
                            </tbody>
                        </table>
                        {data?.pagination && (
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
                )}
            </Card>
        </div>
    );
}
