import { useQuery } from "@tanstack/react-query";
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
    <div className="space-y-5">
      <div className="animate-enter">
        <h1 className="text-lg font-semibold text-tx">AI 판단 로그</h1>
      </div>

      <div className="v-card animate-enter delay-1">
        <div className="px-4 py-3 border-b border-white/[0.06]">
          <span className="text-[11px] font-medium uppercase tracking-[0.06em] text-tx-3">판단 이력</span>
        </div>
        {isLoading ? (
          <div className="flex justify-center p-12">
            <Spinner />
          </div>
        ) : (
          <div>
            <div className="overflow-x-auto">
              <table className="v-table">
                <thead>
                  <tr>
                    <th>시간</th>
                    <th>종목</th>
                    <th>판단</th>
                    <th>신뢰도</th>
                    <th>모델</th>
                    <th>근거</th>
                  </tr>
                </thead>
                <tbody>
                  {data?.items.map((d) => (
                    <tr key={d.id}>
                      <td className="num text-tx-3 text-xs whitespace-nowrap">
                        {formatDateTime(d.decidedAt)}
                      </td>
                      <td className="num text-blue text-sm">{d.stockCode}</td>
                      <td>
                        <DecisionBadge decision={d.decision} />
                      </td>
                      <td>
                        {d.confidence ? (
                          <span className="num text-blue text-sm">
                            {(d.confidence * 100).toFixed(0)}%
                          </span>
                        ) : (
                          <span className="text-tx-3">-</span>
                        )}
                      </td>
                      <td>
                        <span className="text-xs text-tx-3 num">{d.provider}</span>
                        <span className="text-xs text-tx-3 mx-1">/</span>
                        <span className="text-xs text-tx-2 num">{d.model}</span>
                      </td>
                      <td className="max-w-xs">
                        <span
                          className="text-xs text-tx-3 truncate block"
                          title={d.responseText ?? undefined}
                        >
                          {d.responseText}
                        </span>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            {data?.pagination && (
              <div className="px-4 py-3 flex items-center justify-between border-t border-white/[0.06]">
                <span className="text-xs text-tx-3">
                  총 <span className="num text-tx-2">{data.pagination.totalCount}</span>건
                </span>
                <div className="flex items-center gap-3 text-xs">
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
        )}
      </div>
    </div>
  );
}
